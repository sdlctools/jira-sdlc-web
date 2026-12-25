"""The lead's open threads (backlog 992): what was agreed with or promised to the user, isn't finished, and is written
nowhere else. ``models.LeadThread``, one list, the lead seat's: the next lead has it as it is, and the user sees and
changes it in Settings → Lead.

**Not a second backlog**: what a backlog item, an issue or an idea already says stays there (the lead skill says so).

**Who writes** (``core.agent_views``): the live lead with its own token, and the user (``plan``, as every planning
write); a manager, an ended lead, a job's run and a station are refused. Anyone who may read reads. Every write takes
the seat's lock first, as a handover does (``agents.exchange``), so a lead that ends never writes after the next began.

**What the user changed is told to the lead** (``changed``). Each change the user makes takes the next number
(``LeadSeat.threads_rev``) and is kept on its thread (``user_rev``, ``user_change``) until the lead says it has read it.
While there is one, every answer the app gives the live lead says so (``unread``: ``core.front_door``,
``X-Jsw-Threads-Changed``, which ``jsw`` says after any command), so it doesn't hang on the lead remembering to ask.
Listing never clears it: an answer may be cut or thrown away on its way to the lead. The lead confirms the changes it
read by their numbers (``confirm``, ``jsw lead thread read N…``); a thread the user changed again since has a new
number, so its old one is refused and it is told again.

**The lead never writes over a change it hasn't read** (``_unread_refused``): its edit, close and reopen of such a
thread are refused (409), with the user's words. The user's writes are never refused for the lead's.

**May be finished** (``may_be_finished``), read each time, never stored, and never acted on: the thread hangs on
something that is done. An issue: Done. An idea or a backlog item: as the epics count them (``epics.item_progress``;
an idea promoted or dropped). A run: its issue is Done. A pull request: a landing of the app merged it, or its run's
issue is Done (GitHub isn't asked on a read). The lead or the user closes it.

Events: ``lead_thread.opened``, ``.edited``, ``.closed``, ``.reopened``, ``.read`` (``docs/events.md``).
"""

from __future__ import annotations

import re

from django.db import transaction
from django.utils import timezone

from . import agents
from .events import emit
from .models import AgentSession, BacklogItem, Idea, JiraIssue, Landing, LeadSeat, LeadThread, Run

TEXT_MAX = 1_000
WAITS_MAX = LeadThread._meta.get_field("waits_on").max_length
REF_MAX = LeadThread._meta.get_field("ref").max_length
ENDING_MAX = LeadThread._meta.get_field("ending").max_length
CLOSED_MAX = 100
CHANGES_FROM = 10_000  # the user's changes are numbered from here, so a thread's id given for a change's number is refused
USER, LEAD = "user", "lead"
STATUSES = ("open", "closed", "all")
FIELDS = ("text", "waits_on", "ref")
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-[0-9]+$")
ROW_RE = re.compile(r"^(idea|item|run):([0-9]{1,9})$")
PR_RE = re.compile(r"^https://github\.com/([^/\s]+/[^/\s]+)/pull/([0-9]+)$")
ROWS = {"idea": Idea, "item": BacklogItem, "run": Run}
REF_FORMS = ("an issue's key (JSW-12), idea:N, item:N (a backlog item), run:N, a pull request's address, or a page's: "
             "https://… or /projects/…")


class ThreadRefused(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# --- values --------------------------------------------------------------------------------------------------------


def _text(value, what: str, limit: int, *, required: bool = True) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ThreadRefused(f"{what} must be text")
    value = value.replace("\r\n", "\n").strip()
    if "\x00" in value:
        raise ThreadRefused(f"{what} can't hold a NUL character")
    if required and not value:
        raise ThreadRefused(f"say {what}")
    if len(value) > limit:
        raise ThreadRefused(f"{what} is longer than {limit} characters")
    return value


def _ref(value) -> str:
    """What a thread hangs on, as kept; "" for nothing. An idea, an item or a run must exist; an issue may be one the
    Jira sync hasn't read yet."""
    value = _text(value, "what it hangs on (ref)", REF_MAX, required=False)
    if not value:
        return ""
    if KEY_RE.match(value.upper()):
        return value.upper()
    if found := ROW_RE.match(value.lower()):
        kind, pk = found[1], int(found[2])
        if not ROWS[kind].objects.filter(pk=pk).exists():
            raise ThreadRefused(f"there is no {'backlog item' if kind == 'item' else kind} {pk}")
        return f"{kind}:{pk}"
    if re.match(r"^(https?://[^\s/]|/(?!/))[^\s\\]*$", value):
        return value.split("#")[0].rstrip("/") if PR_RE.match(value.split("#")[0].rstrip("/")) else value
    raise ThreadRefused(f"ref is {REF_FORMS} (got {value[:80]!r})")


VALUES = {"text": lambda v: _text(v, "what the thread is (text)", TEXT_MAX),
          "waits_on": lambda v: _text(v, 'who it waits on (waits_on: "user", "lead", or what else)', WAITS_MAX),
          "ref": _ref}


def _body(data) -> dict:
    if not isinstance(data, dict):
        raise ThreadRefused("body must be an object")
    return data


# --- the writes ----------------------------------------------------------------------------------------------------


def _seat(session: AgentSession | None) -> LeadSeat:
    """The seat, locked; ``session``: the lead that writes (None: the user), refused once it isn't the live one."""
    seat, _ = LeadSeat.objects.select_for_update().get_or_create(pk=agents.SEAT_PK)
    if session is not None:
        lead = agents.live_lead()
        if lead is None or lead.pk != session.pk:
            raise ThreadRefused(f"{session.label} isn't the live lead conversation: only the live lead keeps the open "
                                "threads", 403)
    return seat


def _locked(thread_id: int) -> LeadThread:
    row = LeadThread.objects.select_for_update().filter(pk=thread_id).first()
    if row is None:
        raise ThreadRefused(f"there is no thread {thread_id}", 404)
    return row


def _by_user(seat: LeadSeat, row: LeadThread, change: str) -> None:
    """The user's change, for the lead to read. One it never read of a thread it never saw stays ``added``."""
    fresh = row.user_change == "added"
    seat.threads_rev = max(seat.threads_rev, CHANGES_FROM) + 1
    seat.save(update_fields=["threads_rev"])
    row.user_change = "added" if fresh and change != "closed" else change
    row.user_rev = seat.threads_rev


def _unread_refused(row: LeadThread, session: AgentSession | None) -> None:
    """Refuses the lead's write on a thread whose last change of the user's it hasn't read, showing that change."""
    if session is None or not row.user_change:
        return
    did = f"they {row.user_change} it"
    if row.user_change == "closed":
        did += f": {row.ending}\n" if row.ending else ", without a word on how it ended. "
    else:
        did += ". "
    words = f"{did}It reads: {row.text} (waits on: {row.waits_on}; hangs on: {row.ref or 'nothing'})"
    raise ThreadRefused(f"the user changed thread {row.pk} and you haven't confirmed reading it, so nothing was written. "
                        f"Change {row.user_rev}, {words}\nGo by it, confirm it (jsw lead thread read {row.user_rev}), then "
                        "write what still holds", 409)


def _said(row: LeadThread, by: str, session: AgentSession | None) -> dict:
    return {"text": row.text, "waits_on": row.waits_on, "ref": row.ref, "by": by, "by_user": session is None}


def add(data, *, by: str, session: AgentSession | None) -> LeadThread:
    """A new open thread: ``{text, waits_on, ref?}``."""
    data = _body(data)
    values = {field: VALUES[field](data.get(field)) for field in FIELDS}
    with transaction.atomic():
        seat = _seat(session)
        row = LeadThread(by=by[:60], **values)
        if session is None:
            _by_user(seat, row, "added")
        row.save()
        emit("lead_thread.opened", row, _said(row, by, session))
    return row


def edit(thread_id: int, data, *, by: str, session: AgentSession | None) -> LeadThread:
    """An open thread's words, who it waits on or what it hangs on (``ref`` "" for nothing): each one given replaces its
    own. The same again changes nothing, and tells nobody."""
    data = _body(data)
    given = [field for field in FIELDS if field in data]
    if not given:
        raise ThreadRefused(f"nothing to change: give {', '.join(FIELDS)}")
    with transaction.atomic():
        seat = _seat(session)
        row = _locked(thread_id)
        _unread_refused(row, session)
        if row.closed_at is not None:
            raise ThreadRefused(f"thread {row.pk} is closed: reopen it first", 409)
        # A reference kept as it was isn't checked again: what it names may be gone by now.
        values = {field: VALUES[field](data[field]) for field in given if data[field] != getattr(row, field)}
        was = {field: getattr(row, field) for field, value in values.items() if value != getattr(row, field)}
        if not was:
            return row
        for field in was:
            setattr(row, field, values[field])
        if session is None:
            _by_user(seat, row, "edited")
        row.save()
        emit("lead_thread.edited", row, {**_said(row, by, session), "was": was})
    return row


def close(thread_id: int, data, *, by: str, session: AgentSession | None) -> LeadThread:
    """It is over: ``{ending}``, how it ended in a few words, which the lead always says and the user may leave out."""
    ending = _text(_body(data).get("ending"), "how it ended (ending)", ENDING_MAX, required=session is not None)
    with transaction.atomic():
        seat = _seat(session)
        row = _locked(thread_id)
        _unread_refused(row, session)
        if row.closed_at is not None:
            raise ThreadRefused(f"thread {row.pk} was closed already, by {row.closed_by}", 409)
        row.closed_at, row.closed_by, row.ending = timezone.now(), by[:60], ending
        if session is None:
            _by_user(seat, row, "closed")
        row.save()
        emit("lead_thread.closed", row, {**_said(row, by, session), "ending": ending})
    return row


def reopen(thread_id: int, *, by: str, session: AgentSession | None) -> LeadThread:
    with transaction.atomic():
        seat = _seat(session)
        row = _locked(thread_id)
        _unread_refused(row, session)
        if row.closed_at is None:
            raise ThreadRefused(f"thread {row.pk} is open", 409)
        ending, row.closed_at, row.closed_by, row.ending = row.ending, None, "", ""
        if session is None:
            _by_user(seat, row, "reopened")
        row.save()
        emit("lead_thread.reopened", row, {**_said(row, by, session), "ending": ending})
    return row


# --- what the user changed, and the lead has read -------------------------------------------------------------------


def confirm(data, *, session: AgentSession | None) -> dict:
    """The live lead says which of the user's changes it has read: ``{changes: [number, …]}``, each a ``number`` of
    ``changed``; all of them or none (409 when one isn't an unread change). Answers ``{read, unread}``, ``unread`` how
    many are left. The user's own look is nobody's: refused."""
    numbers = _body(data).get("changes")
    if not isinstance(numbers, list) or not numbers or any(type(n) is not int or n < 0 for n in numbers):
        raise ThreadRefused("changes is a list of the numbers the list's changed carries")
    if session is None:
        raise ThreadRefused("only the live lead says it has read the threads", 403)
    with transaction.atomic():
        seat = _seat(session)
        rows = {row.user_rev: row for row in LeadThread.objects.select_for_update().exclude(user_change="")}
        if wrong := sorted(set(numbers) - set(rows)):
            raise ThreadRefused(f"no unread change of the user's has the number {', '.join(map(str, wrong))} (read already, "
                                "changed again since, or never one): nothing was marked read. List the threads again: "
                                "changed has the numbers", 409)
        read = sorted(set(numbers))
        LeadThread.objects.filter(pk__in=[rows[n].pk for n in read]).update(user_change="")
        emit("lead_thread.read", seat, {"count": len(read), "by": agents.name_of(session)})  # the page's "not read yet" goes
    return {"read": read, "unread": unread()}


def unread() -> int:
    """How many threads have a change of the user's that no live lead said it has read."""
    return LeadThread.objects.exclude(user_change="").count()


# --- the list ------------------------------------------------------------------------------------------------------


def _rank(row: LeadThread) -> tuple:
    """The user's first, then the lead's, then what waits on something else; each the longest open first."""
    return ({USER: 0, LEAD: 1}.get(row.waits_on, 2), row.created, row.pk)


def listing(status: str = "open") -> dict:
    """``GET agent/lead/threads/``: ``{changed, threads, counts: {open, closed}}``. ``status``: ``open`` (the default),
    ``closed`` (the last closed first, ``CLOSED_MAX`` at most) or ``all`` (the open, then the closed). ``changed``: what
    the user changed that the lead hasn't said it has read (``confirm``, by ``number``), whatever ``status`` asks for,
    closed threads too: ``[{number, id, change, status, text, waits_on, ref, ending}]``, first, so that an answer shown
    only in part still shows it."""
    if status not in STATUSES:
        raise ThreadRefused(f"status is one of {', '.join(STATUSES)}")
    rows: list[LeadThread] = []
    if status != "closed":
        rows += sorted(LeadThread.objects.filter(closed_at__isnull=True), key=_rank)
    if status != "open":
        rows += LeadThread.objects.filter(closed_at__isnull=False).order_by("-closed_at", "-pk")[:CLOSED_MAX]
    changed = LeadThread.objects.exclude(user_change="").order_by("user_rev")
    return {"changed": [{"number": row.user_rev, "id": row.pk, "change": row.user_change, "status": _status(row),
                         "text": row.text, "waits_on": row.waits_on, "ref": row.ref, "ending": row.ending} for row in changed],
            "threads": payloads(rows),
            "counts": {"open": LeadThread.objects.filter(closed_at__isnull=True).count(),
                       "closed": LeadThread.objects.filter(closed_at__isnull=False).count()}}


def _status(row: LeadThread) -> str:
    return "open" if row.closed_at is None else "closed"


def payload(row: LeadThread) -> dict:
    return payloads([row])[0]


def payloads(rows: list[LeadThread]) -> list[dict]:
    """The threads as the page and ``jsw`` show them. ``link`` is what ``ref`` names (``_links``), null without one;
    ``user_change`` what the user did that the lead hasn't said it has read, "" when there is none."""
    links = _links({row.ref for row in rows if row.ref})
    out = []
    for row in rows:
        link = dict(links[row.ref]) if row.ref else None
        done = link.pop("done") if link is not None else False
        out.append({"id": row.pk, "text": row.text, "waits_on": row.waits_on, "ref": row.ref, "link": link,
                    "may_be_finished": done and row.closed_at is None, "status": _status(row), "by": row.by,
                    "created": row.created, "closed_at": row.closed_at, "closed_by": row.closed_by, "ending": row.ending,
                    "user_change": row.user_change})
    return out


def _links(refs: set[str]) -> dict[str, dict]:
    """What each ref names: ``{kind, label, title, state, path, url, done}``; ``path`` a page of the app, ``url`` one
    outside it (one of the two, or neither for something the app no longer has). A read per kind, not per thread."""
    from .epics import DONE, IDEA_DONE, item_progress
    from .stories import kinds_of

    def link(kind, label, *, title="", state="", path="", url="", done=False):
        return {"kind": kind, "label": label, "title": title, "state": state, "path": path, "url": url, "done": done}

    ids = {kind: [int(m[2]) for ref in refs if (m := ROW_RE.match(ref)) and m[1] == kind] for kind in ROWS}
    ideas = {row.pk: row for row in Idea.objects.select_related("project").filter(pk__in=ids["idea"])}
    items = {row.pk: row for row in BacklogItem.objects.select_related("project").filter(pk__in=ids["item"])}
    runs = {row.pk: row for row in Run.objects.select_related("project").filter(pk__in=ids["run"])}
    prs = {ref for ref in refs if PR_RE.match(ref)}
    merged = {url for urls in Landing.objects.exclude(merged=[]).values_list("merged", flat=True) for url in urls or []
              } if prs else set()
    pr_keys = dict(Run.objects.filter(pr_url__in=prs).exclude(issue_key="").values_list("pr_url", "issue_key")) if prs else {}
    keys = {ref for ref in refs if KEY_RE.match(ref)} | {row.issue_key for row in runs.values() if row.issue_key}
    keys |= {key for row in items.values() for key in row.issue_keys or []} | set(pr_keys.values())
    issues = {row.key: row for row in JiraIssue.objects.filter(key__in=keys)}
    categories = {key: row.status_category for key, row in issues.items()}
    kinds = kinds_of(issues.values())
    pages = {"epic": "epics", "story": "stories", "issue": "issues"}

    out = {}
    for ref in refs:
        if KEY_RE.match(ref):
            issue = issues.get(ref)
            out[ref] = link("issue", ref, title=issue.summary if issue else "", state=issue.status if issue else "",
                            path=f"/{pages[kinds[issue.pk]] if issue else 'issues'}/{ref}",
                            done=categories.get(ref) == "done")
        elif found := ROW_RE.match(ref):
            kind, pk = found[1], int(found[2])
            row = {"idea": ideas, "item": items, "run": runs}[kind].get(pk)
            if row is None:
                out[ref] = link(kind, str(pk))
            elif kind == "run":
                home = (f"/issues/{row.issue_key}" if row.issue_key else
                        f"/projects/{row.project.slug}/playgrounds/{row.instance_id}" if row.kind == "playground" and row.instance_id
                        else f"/projects/{row.project.slug}")
                out[ref] = link(kind, str(pk), title=row.issue_key, state=row.status, path=home,
                                done=categories.get(row.issue_key) == "done")
            else:
                tab = "ideas?idea" if kind == "idea" else "backlog?item"
                done = row.status in IDEA_DONE if kind == "idea" else item_progress(row, categories) == DONE
                out[ref] = link(kind, str(pk), title=row.title, state=row.status, done=done,
                                path=f"/projects/{row.project.slug}/{tab}={pk}")
        elif found := PR_RE.match(ref):
            landed = ref in merged
            out[ref] = link("pr", f"{found[1]}#{found[2]}", url=ref, state="merged" if landed else "",
                            done=landed or categories.get(pr_keys.get(ref)) == "done")
        else:
            inside = ref.startswith("/")
            out[ref] = link("page", ref, path=ref if inside else "", url="" if inside else ref)
    return out
