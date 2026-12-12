"""Review the issues an assigner run created (JSW-17): read one from Jira, edit its summary and description,
approve it.

Jira stays the system of record, so nothing here is a lifecycle of its own:

- **The issue is read live** through the plugin's ``jira.sh`` (``issue view``, ``issue comment list``) with
  ``JSW_JIRA_ROLE``; the read model's ``JiraIssue`` has no description, and the sync brings the new summary
  in on its next pass.
- **An edit** is ``jira.sh issue edit <KEY> [--summary S] [--adf-file F]``, as ``JSW_REVIEW_ROLE`` (the
  assigner, who made the issue), with only the fields that differ from what Jira holds. The description is
  Markdown here and ADF there (``core.adf_markdown``). An edit names what the editor started from: a field
  Jira changed since is refused (409), never overwritten.
- **An approval** is a comment on the issue whose first line is ``Issue approved by <name> at <UTC time>``
  (``issue comment add --body-file``), read back from its comments. ``<name>`` is the approver's as the app
  records it: a staff user's, or ``lead-3 for admin`` for the lead under its away box (JSW-55), spaces
  included. It is information only: nothing in
  the app or the plugin waits for it, and the executor and the reviewer run either way.

Only an issue an assigner run of this project created (``Run.issue_keys``) can be reviewed here, or a playground's
Convert to issue run (JSW-123: the run that made a converted issue is its assigner run, ``convert.MAKER_KINDS``).
"""

import json
import re
import tempfile
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

from django.conf import settings
from django.db import transaction

from . import adf_markdown, instance_guard
from .events import emit
from .jira_sync import JiraError, run_jira
from .models import JiraIssue, Project

KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-[0-9]+$")
APPROVAL_MARKER = "Issue approved"
# ``by`` is the approver's name as ``core.actors`` gives it: a staff user's (``admin``), or an agent's, which has
# spaces (``lead-3 for admin``, the lead under its away box, JSW-55). So it is everything up to `` at <UTC time>``.
APPROVAL_RE = re.compile(r"^Issue approved by (?P<by>.+?) at (?P<at>\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?Z)")
APPROVAL_NOTE = "Approval is information only: the executor and the reviewer run whether or not an issue is approved."
SUMMARY_MAX = 255  # Jira's limit
FIELDS = "summary,description,status,issuetype,updated"

# jira.sh's exit codes (its EX_*) → the answer here, and the reason the screen explains.
JIRA_EXITS = {3: (502, "auth"), 4: (404, "not_found"), 5: (400, "validation"), 6: (403, "forbidden")}


class ReviewError(Exception):
    def __init__(self, message: str, *, status: int = 400, reason: str = "invalid"):
        super().__init__(message)
        self.status, self.reason = status, reason


def reviewable_keys(project: Project) -> list[str]:
    """The issues this project's assigner runs (and Convert to issue runs) created, oldest run first, once each."""
    from .convert import MAKER_KINDS

    keys: list[str] = []
    for run in project.runs.filter(kind__in=MAKER_KINDS).order_by("created", "pk"):
        keys += [k for k in run.issue_keys or [] if isinstance(k, str)]
    return list(dict.fromkeys(keys))


def _check(project: Project, key: str) -> None:
    if not KEY_RE.match(key or ""):
        raise ReviewError(f"{key!r} isn't an issue key", reason="not_reviewable")
    if key not in reviewable_keys(project):
        raise ReviewError(f"{key} wasn't created by an assigner run of {project.slug} in this app",
                          status=404, reason="not_reviewable")


def _jira(project: Project, role: str, *args: str) -> str:
    """``jira.sh --role <role> <args…>``'s stdout; its failure, with its reason, as a ``ReviewError``.

    The plugin's contract: ``contract: jira`` in jira.sh, its cases in ``skills/_shared/contracts/jira.txt``
    (``core/tests/test_contracts.py``).
    """
    try:
        out = run_jira(project, role, *args)
    except JiraError as exc:
        raise ReviewError(str(exc), status=502, reason="jira") from exc
    if out.returncode != 0:
        status, reason = JIRA_EXITS.get(out.returncode, (502, "jira"))
        detail = out.stderr.strip()[-400:] or f"jira.sh exited {out.returncode}"
        raise ReviewError(f"jira.sh {' '.join(args[:2])} as {role}: {detail}", status=status, reason=reason)
    return out.stdout


def _json(text: str, what: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ReviewError(f"jira.sh printed no JSON for {what}", status=502, reason="jira") from exc
    if not isinstance(data, dict):
        raise ReviewError(f"jira.sh printed no JSON object for {what}", status=502, reason="jira")
    return data


def _plain(adf) -> str:
    """A comment's text, a line per paragraph or line break (enough to find its first line)."""
    if isinstance(adf, str):
        return adf
    lines: list[str] = []

    def walk(node, line: list[str]):
        for child in (node or {}).get("content") or []:
            if not isinstance(child, dict):
                continue
            if child.get("type") == "text":
                line.append(child.get("text") or "")
            elif child.get("type") == "hardBreak":
                line.append("\n")
            elif child.get("content"):
                inner: list[str] = []
                walk(child, inner)
                lines.append("".join(inner))

    top: list[str] = []
    walk(adf if isinstance(adf, dict) else {}, top)
    return "\n".join(([("".join(top))] if top else []) + lines)


def approval_of(comments: list) -> dict | None:
    """The latest approval among an issue's comments: ``{by, at, author, comment_id}``, else None. A comment
    a human wrote by hand that starts with the marker counts, with its author and time."""
    found = None
    for comment in comments or []:
        if not isinstance(comment, dict):
            continue
        first = _plain(comment.get("body")).strip().split("\n", 1)[0].strip()
        if not first.startswith(APPROVAL_MARKER):
            continue
        author = (comment.get("author") or {}).get("displayName") or ""
        m = APPROVAL_RE.match(first)
        found = {
            "by": m.group("by") if m else author,
            "at": m.group("at") if m else comment.get("created") or "",
            "author": author,
            "comment_id": str(comment.get("id") or ""),
        }
    return found


def _browse_url(project: Project, key: str) -> str:
    site = (project.jira_url or "").strip().rstrip("/")
    if not site:
        return ""
    return f"{site if re.match(r'^https?://', site) else 'https://' + site}/browse/{key}"


def _read(project: Project, key: str) -> dict:
    issue = _json(_jira(project, settings.JSW_JIRA_ROLE, "issue", "view", key, "--fields", FIELDS), key)
    comments = _json(_jira(project, settings.JSW_JIRA_ROLE, "issue", "comment", "list", key), f"{key}'s comments")
    fields = issue.get("fields") or {}
    description, kept = adf_markdown.to_markdown(fields.get("description"))
    return {
        "key": issue.get("key") or key,
        "url": _browse_url(project, key),
        "summary": fields.get("summary") or "",
        "description": description,
        # What the description holds that Markdown can't: kept as ```adf blocks, by type.
        "kept": kept,
        "status": (fields.get("status") or {}).get("name") or "",
        "type": (fields.get("issuetype") or {}).get("name") or "",
        "updated": fields.get("updated") or "",
        "approval": approval_of(comments.get("comments") or []),
        "roles": {"read": settings.JSW_JIRA_ROLE, "write": settings.JSW_REVIEW_ROLE},
        # Why this app doesn't save or approve it ("" = it does): on an instance, every issue but its own's (JSW-29).
        "read_only": instance_guard.issue_refusal(project, key),
    }


def read_issue(project: Project, key: str) -> dict:
    _check(project, key)
    return _read(project, key)


def _summary(value) -> str:
    if not isinstance(value, str):
        raise ReviewError("summary must be a string")
    value = value.strip()
    if not value:
        raise ReviewError("the summary can't be empty")
    if "\n" in value or "\r" in value:
        raise ReviewError("the summary is one line")
    if len(value) > SUMMARY_MAX:
        raise ReviewError(f"the summary is longer than {SUMMARY_MAX} characters")
    return value


def save_edits(project: Project, key: str, body: dict, *, by: str) -> dict:
    """Write what changed of ``body`` (``{summary?, description?, base: {summary, description}}``) to Jira."""
    _check(project, key)
    instance_guard.check(instance_guard.issue_refusal(project, key))  # JSW-29
    asked = {f: body[f] for f in ("summary", "description") if f in body and body[f] is not None}
    if not asked:
        raise ReviewError("say what to change: summary and/or description")
    if "summary" in asked:
        asked["summary"] = _summary(asked["summary"])
    if "description" in asked:
        if not isinstance(asked["description"], str):
            raise ReviewError("description must be a string (Markdown)")
        try:
            doc = adf_markdown.to_adf(asked["description"])
        except adf_markdown.MarkdownError as exc:
            raise ReviewError(f"the description: {exc}", reason="markdown") from exc
    base = body.get("base")
    if not isinstance(base, dict):
        raise ReviewError("base must be what the edit started from: {summary, description}")

    current = _read(project, key)
    changed = [f for f in asked if base.get(f) != current[f]]
    if changed:
        raise ReviewError(f"{key}'s {' and '.join(changed)} changed in Jira since this edit began: reload to see it",
                          status=409, reason="changed")
    fields = [f for f in asked if (asked[f] if f == "summary" else asked[f].strip()) != current[f]]
    if not fields:
        return current  # what Jira holds already

    args = ["issue", "edit", key]
    if "summary" in fields:
        args += ["--summary", asked["summary"]]
    with tempfile.TemporaryDirectory(prefix="jsw-review-") as tmp:
        if "description" in fields:
            adf = Path(tmp) / "description.json"
            adf.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            args += ["--adf-file", str(adf)]
        _jira(project, settings.JSW_REVIEW_ROLE, *args)
    with transaction.atomic():
        emit("issue.edited", project, {"key": key, "fields": fields, "by": by})
    return _read(project, key)


def approve(project: Project, key: str, *, by: str) -> tuple[dict, bool]:
    """Post the approval comment, unless the issue has one already: ``(issue, posted)``. Never an Epic's (JSW-96):
    it groups work, with no branch for an executor to take up."""
    _check(project, key)
    if JiraIssue.objects.filter(project=project, key=key, type__iexact="epic").exists():
        raise ReviewError(f"{key} is an Epic: it groups work and has no branch, so there is nothing to approve",
                          status=409, reason="epic")
    instance_guard.check(instance_guard.issue_refusal(project, key))  # JSW-29
    current = _read(project, key)
    if current["approval"] is not None:
        return current, False
    at = datetime.now(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with tempfile.TemporaryDirectory(prefix="jsw-review-") as tmp:
        note = Path(tmp) / "approval.txt"
        note.write_text(f"{APPROVAL_MARKER} by {by} at {at} (jira-sdlc-web).\n{APPROVAL_NOTE}\n", encoding="utf-8")
        _jira(project, settings.JSW_REVIEW_ROLE, "issue", "comment", "add", key, "--body-file", str(note))
    with transaction.atomic():
        emit("issue.approved", project, {"key": key, "by": by, "at": at})
    return _read(project, key), True
