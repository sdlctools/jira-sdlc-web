"""Epics (JSW-76): the whole topic in one place, with what is done and what is left.

**The epic is Jira's**: an issue of the type Epic in the project, read from the read model (``JiraIssue``). Its issues
and stories are its children in Jira (their ``parent``), read from the read model too, never stored again here; a
story's features and state are its page's (``core.stories``). A new epic is made in Jira (``create``: ``jira.sh issue
create --type Epic`` as ``JSW_REVIEW_ROLE``, the assigner), never a Django-only epic, and read back at once.

**What Jira can't hold is linked here** (``EpicLink``): one row per link, typed by its kind: an ``idea``, a backlog
``item``, a backlog ``request``, a ``job`` (its id), or a ``ref`` (a doc path or a URL, design notes until a Docs
section exists, idea 21). A new kind (a doc, a decision: ideas 21 and 19) is a new kind, not a new field. A thing of
the app is on one epic at most: ``link`` to another epic moves it (``moved_from``); a ref may be on several.

**Links flow down** (``follow``, inside the change that makes the new thing): the items an epic's idea is promoted
into, and a request made of items that share one epic, are on that epic; a planned request on an epic sends its
assigner ``Epic: <KEY>`` (``assigner_text``), which files the issues it creates under the epic (JSW-75), so they are
the epic's children in Jira. A thing already on an epic keeps it.

**Done and left** (``progress``: ``done``, ``left`` or ``unknown``), derived on every read, never stored:

| kind | done when | else |
| -- | -- | -- |
| an issue or story | its Jira status category is ``done`` | ``left``; ``unknown`` before the sync read its category |
| an idea | promoted or dropped | ``left`` (parked included) |
| an idea's question | answered (withdrawn ones aren't counted) | ``left`` while open: a decision left |
| a backlog item | merged or rejected, or planned with every planned issue done | ``left`` (``unknown`` as its issues) |
| a request | failed or discarded, or planned with every issue done | ``left`` (``unknown`` as its issues) |
| a job | done or cancelled | ``left`` |

A ref has no state. The epic's own counts add every kind up, its open questions included.

Every link change emits its event through ``core.events.emit``, last in its transaction: ``epic.created`` (subject the
project), ``epic.linked`` and ``epic.unlinked`` (subject the link), each with ``key`` (the epic) and ``by``
(``docs/events.md``). A refusal (``EpicRefused``) emits none.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from django.conf import settings
from django.db import transaction

from . import adf_markdown, instance_guard
from .backlog import BacklogRefused
from .events import emit
from .models import BacklogItem, BacklogRequest, EpicLink, Idea, IdeaQuestion, JiraIssue, Job, Project
from .story_reads import EPIC_TYPE, kept, stories_among  # not .stories: it imports this module, through jobs (JSW-125)

KINDS = [k for k, _ in EpicLink.KINDS]
THINGS = ("idea", "item", "request", "job")  # the kinds whose target is one of the app's rows, by its id
MODELS = {"idea": Idea, "item": BacklogItem, "request": BacklogRequest, "job": Job}
REF_MAX = EpicLink._meta.get_field("target").max_length
SUMMARY_MAX = 255  # Jira's limit on a summary
DESCRIPTION_MAX = 20_000
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-[0-9]+$")
DONE, LEFT, UNKNOWN = "done", "left", "unknown"
ITEM_DONE = ("merged", "rejected")
REQUEST_DONE = ("failed", "discarded")
IDEA_DONE = ("promoted", "dropped")
JOB_DONE = ("done", "cancelled")


class EpicRefused(BacklogRefused):
    """Why the epics won't do it; ``status`` is the HTTP answer (400 a bad value, 404 none, 409 not in this state, 502
    Jira's failure). A ``BacklogRefused``, so the backlog's callers catch it too."""


# --- the epic ---------------------------------------------------------------------------------------------------------


def epics_qs(project: Project):
    return JiraIssue.objects.filter(project=project, type__iexact=EPIC_TYPE)


def not_an_epic(key: str) -> str:
    return f"{key} isn't an Epic of this project (as the Jira sync last read it)"


def epic_issue(project: Project, key: str) -> JiraIssue:
    found = epics_qs(project).filter(key=key).first() if isinstance(key, str) else None
    if found is None:
        raise EpicRefused(not_an_epic(key), 404)
    return found


def parse_created(out: str) -> str:
    """The new issue's key from ``jira.sh issue create``'s stdout (its last line: the key, nothing else).

    The plugin's contract: ``contract: jira`` in jira.sh, its ``issue-create`` case in
    ``skills/_shared/contracts/jira.txt`` (``core/tests/test_contracts.py``)."""
    lines = [line.strip() for line in (out or "").splitlines() if line.strip()]
    key = lines[-1] if lines else ""
    if not KEY_RE.match(key):
        raise EpicRefused(f"jira.sh issue create printed no issue key ({key[:80]!r})", 502)
    return key


def _text(value, field: str, limit: int, *, required: bool = False) -> str:
    from .backlog import _text as text

    try:
        return text(value, field, limit, required=required)
    except BacklogRefused as exc:
        raise EpicRefused(str(exc), exc.status) from None


def _by(by: str) -> str:
    from .backlog import _by as checked

    try:
        return checked(by)
    except BacklogRefused as exc:
        raise EpicRefused(str(exc), exc.status) from None


def create(project: Project, *, summary, description=None, by: str) -> dict:
    """A new Epic in the project's Jira (``jira.sh issue create --type Epic`` as ``JSW_REVIEW_ROLE``, the assigner: the
    role that files issues), its description Markdown converted to Jira's ADF, then read back into the read model:
    ``{key, read}`` (``read`` false when the read back failed: the next sync brings it)."""
    from .issue_review import ReviewError, _jira
    from .jira_sync import JiraError, read_one

    instance_guard.refuse("make an epic in Jira", path=f"/projects/{project.slug}")
    by = _by(by)
    summary = _text(summary, "summary", SUMMARY_MAX, required=True)
    if "\n" in summary:
        raise EpicRefused("the summary is one line", 400)
    description = _text(description, "description", DESCRIPTION_MAX)
    if not project.jira_key:
        raise EpicRefused(f"{project.slug} has no Jira project")
    args = ["issue", "create", "--project", project.jira_key, "--type", "Epic", "--summary", summary]
    with tempfile.TemporaryDirectory(prefix="jsw-epic-") as tmp:
        if description:
            try:
                doc = adf_markdown.to_adf(description)
            except adf_markdown.MarkdownError as exc:
                raise EpicRefused(f"the description: {exc}", 400) from None
            path = Path(tmp) / "description.json"
            path.write_text(json.dumps(doc), encoding="utf-8")
            args += ["--adf-file", str(path)]
        try:
            key = parse_created(_jira(project, settings.JSW_REVIEW_ROLE, *args))
        except ReviewError as exc:
            raise EpicRefused(str(exc), exc.status) from None
    try:
        read = read_one(project, key) is not None
    except JiraError:
        read = False
    with transaction.atomic():
        emit("epic.created", project, {"key": key, "summary": summary, "by": by, "read": read})
    return {"key": key, "read": read}


def description(project: Project, key: str) -> dict:
    """The epic as Jira holds it now (``jira.sh issue view``, read live: the read model keeps no description):
    ``{key, url, summary, status, description}``, the description as Markdown."""
    from .issue_review import ReviewError, _browse_url, _jira, _json

    epic_issue(project, key)
    try:
        issue = _json(_jira(project, settings.JSW_JIRA_ROLE, "issue", "view", key, "--fields",
                            "summary,status,description"), key)
    except ReviewError as exc:
        raise EpicRefused(str(exc), exc.status) from None
    fields = issue.get("fields") or {}
    text, _kept = adf_markdown.to_markdown(fields.get("description"))
    return {"key": key, "url": _browse_url(project, key), "summary": fields.get("summary") or "",
            "status": (fields.get("status") or {}).get("name") or "", "description": text}


# --- links ------------------------------------------------------------------------------------------------------------


def _kind(kind) -> str:
    if kind not in KINDS:
        raise EpicRefused(f"kind must be one of {', '.join(KINDS)}", 400)
    return kind


def _target(project: Project, kind: str, target) -> str:
    """The link's target as kept: a thing's id (it must be the project's), or a ref's text."""
    if kind == "ref":
        return _text(target, "ref", REF_MAX, required=True)
    named = isinstance(target, int) or (isinstance(target, str) and target.strip().isdigit())
    if isinstance(target, bool) or not named:
        raise EpicRefused(f"a {kind}'s link names its id", 400)
    pk = int(target)
    if not MODELS[kind].objects.filter(project=project, pk=pk).exists():
        raise EpicRefused(f"no {kind} {pk} in this project", 400)
    return str(pk)


def _emit(what: str, row: EpicLink, by: str, **extra) -> None:
    emit(f"epic.{what}", row, {"key": row.epic_key, "kind": row.kind, "target": row.target, "by": by, **extra})


def link(project: Project, key: str, kind, target, *, by: str) -> EpicLink:
    """Link ``target`` (a ``kind``) to the epic. A thing on another epic moves (``moved_from`` in the event); one on
    this epic already, or a ref here already, is refused (409)."""
    by = _by(by)
    epic_issue(project, key)
    kind = _kind(kind)
    target = _target(project, kind, target)
    with transaction.atomic():
        here = EpicLink.objects.select_for_update().filter(project=project, kind=kind, target=target)
        if here.filter(epic_key=key).exists():
            raise EpicRefused(f"{kind} {target} is on {key} already")
        moved_from = ""
        if kind in THINGS and (old := here.first()) is not None:
            moved_from = old.epic_key
            old.delete()
        row = EpicLink.objects.create(project=project, epic_key=key, kind=kind, target=target, by=by)
        _emit("linked", row, by, **({"moved_from": moved_from} if moved_from else {}))
    return row


def unlink(project: Project, key: str, kind, target, *, by: str) -> None:
    by = _by(by)
    kind = _kind(kind)
    target = (_text(target, "ref", REF_MAX, required=True) if kind == "ref"
              else str(target).strip() if isinstance(target, (int, str)) and not isinstance(target, bool) else "")
    with transaction.atomic():
        row = EpicLink.objects.select_for_update().filter(project=project, epic_key=key, kind=kind,
                                                          target=target).first()
        if row is None:
            raise EpicRefused(f"{kind} {target} isn't linked to {key}", 404)
        pk = row.pk
        row.delete()
        row.pk = pk  # the event's subject is the link that was
        _emit("unlinked", row, by)


def follow(project: Project, kind: str, target: int, key: str, *, by: str, via: str) -> EpicLink | None:
    """A link that flows down (in the caller's transaction): ``target`` takes the epic ``key`` unless it is on one
    already. ``via`` says where it came from (``idea:3``, ``items``)."""
    if not key or EpicLink.objects.filter(project=project, kind=kind, target=str(target)).exists():
        return None
    row = EpicLink.objects.create(project=project, epic_key=key, kind=kind, target=str(target), by=by)
    _emit("linked", row, by, via=via)
    return row


def epic_key_of(project_id: int, kind: str, target) -> str:
    return EpicLink.objects.filter(project_id=project_id, kind=kind, target=str(target)).values_list(
        "epic_key", flat=True).first() or ""


def shared_epic(project_id: int, kind: str, targets) -> str:
    """The one epic every one of ``targets`` that has one is on ("" when none has one, or they are on several)."""
    keys = set(EpicLink.objects.filter(project_id=project_id, kind=kind, target__in=[str(t) for t in targets])
               .values_list("epic_key", flat=True))
    return keys.pop() if len(keys) == 1 else ""


def brief_of(project_id: int, kind: str, target) -> dict | None:
    """The epic a thing is on, as its payload shows it: ``{key, summary}``, or None."""
    key = epic_key_of(project_id, kind, target)
    if not key:
        return None
    summary = JiraIssue.objects.filter(key=key).values_list("summary", flat=True).first() or ""
    return {"key": key, "summary": summary}


def assigner_text(req: BacklogRequest) -> str:
    """The request's text as its assigner reads it: ``Epic: <KEY>`` first when the request is on an epic, so the
    assigner files the issue or story it creates under that epic (JSW-75)."""
    key = epic_key_of(req.project_id, "request", req.pk)
    return f"Epic: {key}\n\n{req.text}" if key else req.text


# --- done and left ----------------------------------------------------------------------------------------------------


def issue_progress(category: str | None) -> str:
    if not category:
        return UNKNOWN
    return DONE if category == "done" else LEFT


def _keys_progress(categories: dict[str, str], keys: list[str]) -> str:
    """Planned issues: done when every one is, left when any is, else unknown (one not read yet). None planned: left."""
    if not keys:
        return LEFT
    found = [issue_progress(categories.get(k)) for k in keys]
    if all(p == DONE for p in found):
        return DONE
    return LEFT if LEFT in found else UNKNOWN


def item_progress(item: BacklogItem, categories: dict[str, str]) -> str:
    if item.status in ITEM_DONE:
        return DONE
    return _keys_progress(categories, item.issue_keys or []) if item.status == "planned" else LEFT


def request_progress(req: BacklogRequest, categories: dict[str, str]) -> str:
    if req.status in REQUEST_DONE:
        return DONE
    return _keys_progress(categories, req.issue_keys or []) if req.status == "planned" else LEFT


def _count(progresses) -> dict:
    out = {DONE: 0, LEFT: 0, UNKNOWN: 0}
    for p in progresses:
        out[p] += 1
    return out


def _sum(counts: list[dict]) -> dict:
    return {k: sum(c.get(k, 0) for c in counts) for k in (DONE, LEFT, UNKNOWN)}


def _categories(project: Project, keys) -> dict[str, str]:
    return dict(JiraIssue.objects.filter(project=project, key__in=list(keys)).values_list("key", "status_category"))


def _ids(links: list[EpicLink], kind: str) -> list[int]:
    return [int(link.target) for link in links if link.kind == kind and link.target.isdigit()]


def _gone(kind: str, link: EpicLink) -> dict:
    return {"id": int(link.target) if link.target.isdigit() else link.target, "gone": True, "progress": UNKNOWN}


def epic_payload(project: Project, key: str) -> dict:
    """The epic's page: the Jira epic, then each kind in one place, each row with its state and its progress, and the
    done and left per kind and for the whole epic."""
    from . import ideas as ideas_mod
    from .backlog import issues as planned_issues

    epic = epic_issue(project, key)
    children = list(JiraIssue.objects.filter(project=project, parent_key=key).order_by("key"))
    story_keys = stories_among(project, [c.key for c in children])
    features: dict[str, list[JiraIssue]] = {}
    for f in JiraIssue.objects.filter(project=project, parent_key__in=story_keys).order_by("key"):
        features.setdefault(f.parent_key, []).append(f)
    issues = []
    for child in children:
        row = {"key": child.key, "summary": child.summary, "type": child.type, "status": child.status,
               "status_category": child.status_category, "progress": issue_progress(child.status_category),
               "story": child.key in story_keys}
        if row["story"]:
            story = kept(project, child.key)
            plan = (story.plan or {}) if story is not None else {}
            states = {n.get("key"): n.get("state", "") for n in plan.get("features") or []}
            row["story_state"] = plan.get("state", "")
            row["features"] = [{"key": f.key, "summary": f.summary, "status": f.status,
                                "progress": issue_progress(f.status_category), "state": states.get(f.key, "")}
                               for f in features.get(child.key, [])]
        issues.append(row)

    links = list(EpicLink.objects.filter(project=project, epic_key=key).order_by("kind", "pk"))
    found = {kind: {o.pk: o for o in MODELS[kind].objects.filter(project=project, pk__in=_ids(links, kind))}
             for kind in THINGS}
    planned = [k for kind in ("item", "request") for o in found[kind].values() for k in (o.issue_keys or [])]
    categories = _categories(project, planned)

    ideas, items, requests, jobs, refs = [], [], [], [], []
    open_questions = {}
    if found["idea"]:
        for q in IdeaQuestion.objects.filter(idea_id__in=list(found["idea"]), status__in=("open", "answered")) \
                .order_by("idea_id", "number"):
            open_questions.setdefault(q.idea_id, []).append(q)
    decisions = []
    for link in links:
        base = {"link": link.pk, "by": link.by, "linked": link.created}
        if link.kind == "ref":
            refs.append({**base, "ref": link.target})
            continue
        obj = found[link.kind].get(int(link.target)) if link.target.isdigit() else None
        if obj is None:
            {"idea": ideas, "item": items, "request": requests, "job": jobs}[link.kind].append(
                {**base, **_gone(link.kind, link)})
            continue
        if link.kind == "idea":
            qs = open_questions.get(obj.pk, [])
            decisions += [DONE if q.status == "answered" else LEFT for q in qs]
            ideas.append({**base, **ideas_mod.brief(obj), "progress": DONE if obj.status in IDEA_DONE else LEFT,
                          "open_questions": [{"number": q.number, "text": q.text} for q in qs if q.status == "open"],
                          "answered_questions": sum(1 for q in qs if q.status == "answered")})
        elif link.kind == "item":
            items.append({**base, "id": obj.pk, "title": obj.title, "status": obj.status,
                          "progress": item_progress(obj, categories),
                          "issues": planned_issues(project.pk, obj.issue_keys or [])})
        elif link.kind == "request":
            requests.append({**base, "id": obj.pk, "title": obj.title, "status": obj.status,
                             "progress": request_progress(obj, categories),
                             "issues": planned_issues(project.pk, obj.issue_keys or [])})
        else:
            jobs.append({**base, "id": obj.pk, "title": obj.title or obj.skill or f"job {obj.pk}", "state": obj.state,
                         "progress": DONE if obj.state in JOB_DONE else LEFT})

    counts = {
        "issues": _count(r["progress"] for r in issues),
        "ideas": _count(r["progress"] for r in ideas),
        "decisions": _count(decisions),
        "items": _count(r["progress"] for r in items),
        "requests": _count(r["progress"] for r in requests),
        "jobs": _count(r["progress"] for r in jobs),
    }
    return {
        "key": key, "project": project.slug, "summary": epic.summary, "status": epic.status,
        "status_category": epic.status_category, "progress": issue_progress(epic.status_category),
        "issues": issues, "ideas": ideas, "items": items, "requests": requests, "jobs": jobs, "refs": refs,
        "counts": counts, "total": _sum(list(counts.values())),
        "read_only": instance_guard.refusal("act on an epic", key=key),
    }


def list_epics(project: Project) -> dict:
    """Every Epic of the project from the read model, newest first, with its done and left (the page's total)."""
    rows = []
    for epic in epics_qs(project).order_by("-created", "-key"):
        page = epic_payload(project, epic.key)
        rows.append({"key": epic.key, "summary": epic.summary, "status": epic.status,
                     "status_category": epic.status_category, "progress": page["progress"],
                     "total": page["total"], "counts": page["counts"],
                     "links": sum(len(page[k]) for k in ("ideas", "items", "requests", "jobs", "refs")),
                     "issues": len(page["issues"])})
    return {"epics": rows, "count": len(rows)}

