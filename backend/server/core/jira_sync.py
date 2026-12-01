"""Read a project's Jira issues into the read model, through the plugin's own ``jira.sh``.

``jira.sh --role <role> raw GET <path>`` runs in the project's checkout, so it authenticates
with that project's own credentials (``.jst/jira-sdlc-tools.local.env``): the app never reads
them. Same questions as the GitHub Web Viewer's import: the enhanced search
(``/search/jql``, paged by ``nextPageToken``) for the issues, then one ``/issue/KEY?expand=
changelog`` per issue for its status transitions.

- **Incremental** (the default): the issues updated since the last sync, less a day of overlap
  (JQL dates are in the Jira user's time zone), upserted with their changelogs.
- **Full**: every issue; an issue Jira no longer returns is deleted here too.

Each issue's **"Blocks" links** (JSW-73) come with it (``issuelinks``): a story's "depends on" edges between its
features, kept as ``blocks`` (the issues that depend on it) and ``blocked_by`` (the ones it depends on). Other link
types are left out, as the plugin's ``jira.sh issue link list`` leaves them (``contracts/jira-links.txt``).

Each issue's **status category** (JSW-76) comes with its status: Jira's ``new``, ``indeterminate`` or ``done``, what an
epic's done and left count by, whatever the project names its statuses.

Jira is read outside any transaction; the rows change in one.
"""

import json
import subprocess
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import worker_proc
from .events import emit
from .models import JiraIssue, JiraStatusChange, Project

FIELDS = "summary,status,assignee,priority,issuetype,created,updated,parent,issuelinks"
BLOCKS = "Blocks"
PAGE_SIZE = 100
TIMEOUT_S = 60
OVERLAP = timedelta(days=1)


class JiraError(Exception):
    pass


def run_jira(project: Project, role: str, *args: str, timeout: int = TIMEOUT_S) -> subprocess.CompletedProcess:
    """``jira.sh --role <role> <args…>`` in the project's checkout: its own credentials, never read here.

    Its exit code is the answer's kind (0 ok, 3 auth, 4 not found, 5 validation, 8 no such
    transition, …); its stderr names a failure and never prints a token.

    The plugin's contract: ``contract: jira`` in jira.sh, its cases in ``skills/_shared/contracts/jira.txt``
    (``core/tests/test_contracts.py``).
    """
    script = settings.JSW_JIRA_SH
    if not script.is_file():
        raise JiraError(f"jira.sh not found at {script} (set JSW_PLUGIN_ROOT or JSW_JIRA_SH)")
    try:
        # Its own session, killed whole on a timeout; inside a setup action it heartbeats the row.
        return worker_proc.communicate(["bash", str(script), "--role", role, *args], timeout_s=timeout,
                                       cwd=project.repo_path, text=True, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        raise JiraError(f"jira.sh {' '.join(args[:2])} timed out after {timeout} s") from exc


def jira_get(project: Project, path: str, *, role: str | None = None) -> dict:
    """One GET under /rest/api/3 through the plugin's jira.sh, in the project's checkout."""
    try:
        out = run_jira(project, role or settings.JSW_JIRA_ROLE, "raw", "GET", path)
    except JiraError as exc:
        raise JiraError(f"{exc} on {path.split('?')[0]}") from exc
    if out.returncode != 0:
        # jira.sh's stderr names the failure (HTTP status, missing config); it never prints a token.
        raise JiraError(f"jira.sh exited {out.returncode}: {out.stderr.strip()[-400:]}")
    try:
        return json.loads(out.stdout)
    except json.JSONDecodeError as exc:
        raise JiraError(f"jira.sh printed no JSON for {path.split('?')[0]}") from exc


def search(project: Project, jql: str) -> list[dict]:
    issues, token = [], None
    while True:
        path = f"/search/jql?jql={quote(jql)}&maxResults={PAGE_SIZE}&fields={FIELDS}"
        if token:
            path += f"&nextPageToken={quote(token)}"
        page = jira_get(project, path)
        issues += page.get("issues") or []
        token = page.get("nextPageToken")
        if not token:
            return issues


def transitions(project: Project, key: str) -> list[dict]:
    issue = jira_get(project, f"/issue/{quote(key)}?expand=changelog&fields=status")
    out = []
    for history in (issue.get("changelog") or {}).get("histories") or []:
        for item in history.get("items") or []:
            if item.get("field") == "status":
                out.append({"at": history.get("created") or "", "from": item.get("fromString") or "",
                            "to": item.get("toString") or ""})
    return sorted(out, key=lambda t: t["at"])


def _name(value) -> str:
    return (value or {}).get("name") or "" if isinstance(value, dict) else ""


def blocks_links(fields: dict) -> tuple[list[str], list[str]]:
    """``(blocks, blocked_by)`` from an issue's ``issuelinks``, each sorted: an outward "Blocks" link names an issue this
    one blocks, an inward one an issue that blocks it (as ``jira.sh issue link list`` reads them)."""
    blocks, blocked_by = set(), set()
    for link in fields.get("issuelinks") or []:
        if not isinstance(link, dict) or (link.get("type") or {}).get("name") != BLOCKS:
            continue
        if key := (link.get("outwardIssue") or {}).get("key"):
            blocks.add(key)
        if key := (link.get("inwardIssue") or {}).get("key"):
            blocked_by.add(key)
    return sorted(blocks), sorted(blocked_by)


def _category(status) -> str:
    """Jira's category of a status (``new``, ``indeterminate``, ``done``): what "done" means whatever its name."""
    return ((status or {}).get("statusCategory") or {}).get("key") or "" if isinstance(status, dict) else ""


def upsert(project: Project, found: dict, history: list[dict]) -> JiraIssue:
    """One issue as the search gave it (``FIELDS``), and its status changes, into the read model (in a transaction)."""
    f = found.get("fields") or {}
    blocks, blocked_by = blocks_links(f)
    issue, _ = JiraIssue.objects.update_or_create(
        key=found["key"],
        defaults={
            "project": project,
            "summary": f.get("summary") or "",
            "type": _name(f.get("issuetype")),
            "status": _name(f.get("status")),
            "status_category": _category(f.get("status")),
            "assignee": (f.get("assignee") or {}).get("displayName") or "",
            "priority": _name(f.get("priority")),
            "parent_key": (f.get("parent") or {}).get("key") or "",
            "blocks": blocks,
            "blocked_by": blocked_by,
            "created": f.get("created") or "",
            "updated": f.get("updated") or "",
        },
    )
    issue.status_changes.all().delete()
    JiraStatusChange.objects.bulk_create(
        JiraStatusChange(issue=issue, at=t["at"], from_status=t["from"], to_status=t["to"]) for t in history
    )
    return issue


def read_one(project: Project, key: str) -> JiraIssue | None:
    """One issue read now, as the sync reads it (an issue the app just created in Jira, JSW-76: an epic), so the page
    that follows finds it before the next sync; None when Jira doesn't return it."""
    found = search(project, f"key = {key}")
    if not found:
        return None
    history = transitions(project, key)
    with transaction.atomic():
        return upsert(project, found[0], history)


def sync_project_jira(project: Project, *, full: bool = False) -> dict:
    if not project.jira_key:
        raise JiraError("the project has no Jira key")
    since = None if full or project.jira_synced_at is None else project.jira_synced_at - OVERLAP
    jql = f"project = {project.jira_key}"
    if since is not None:
        jql += f' AND updated >= "{since:%Y-%m-%d}"'
    jql += " ORDER BY created ASC"
    started = timezone.now()
    found = search(project, jql)
    histories = {i["key"]: transitions(project, i["key"]) for i in found}

    with transaction.atomic():
        seen = set()
        for i in found:
            upsert(project, i, histories[i["key"]])
            seen.add(i["key"])
        removed = 0
        if full:
            _, per_model = JiraIssue.objects.filter(project=project).exclude(key__in=seen).delete()
            removed = per_model.get("core.JiraIssue", 0)
            project.jira_full_synced_at = started
        project.jira_synced_at = started
        project.save(update_fields=["jira_synced_at", "jira_full_synced_at", "updated"])
        result = {"mode": "full" if full else "incremental", "since": since.isoformat() if since else None,
                  "issues": len(found), "removed": removed}
        emit("project.jira_synced", project, result)
    return result
