"""What the board says, for the team-config form (jst-install 3b): fetched, not asked from memory.

Statuses are matched **literally** at runtime (``In progress`` is not ``In Progress``) and the
documented defaults are often absent (a board with ``Backlog`` and no ``To Do``), so the form
offers the board's own projects and, for the chosen one, its own statuses. Both are read through
the plugin's ``jira.sh`` in the project's checkout, as the executor (the read role the Jira sync
uses), and nothing is stored: they are suggestions for a human to choose from, never a default
the app picks.
"""

from __future__ import annotations

import re
from urllib.parse import quote

from .jira_sync import jira_get
from .models import Project

PAGE = 50
MAX_PAGES = 10
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,9}$")


def board_projects(project: Project) -> list[dict]:
    """Every Jira project the read credential sees: ``{key, name, type}``, as Jira lists them."""
    found, start = [], 0
    for _ in range(MAX_PAGES):
        page = jira_get(project, f"/project/search?startAt={start}&maxResults={PAGE}&orderBy=key")
        values = page.get("values") or []
        found += [{"key": v.get("key", ""), "name": v.get("name", ""),
                   "type": f"{v.get('projectTypeKey', '')}/{v.get('style', '')}".strip("/")} for v in values]
        start += len(values)
        if page.get("isLast", True) or not values:
            break
    return found


def board_statuses(project: Project, key: str) -> dict:
    """The chosen project's statuses across its issue types, once each in the order Jira gives them,
    with their category (``new``, ``indeterminate``, ``done``); and its standard issue types."""
    if not KEY_RE.match(key or ""):
        raise ValueError("a Jira project key: capital letters and digits")
    types = jira_get(project, f"/project/{quote(key)}/statuses")
    statuses: dict[str, str] = {}
    for issue_type in types if isinstance(types, list) else []:
        for status in issue_type.get("statuses") or []:
            name = status.get("name") or ""
            if name and name not in statuses:
                statuses[name] = (status.get("statusCategory") or {}).get("key", "")
    return {
        "key": key,
        "statuses": [{"name": n, "category": c} for n, c in statuses.items()],
        "issue_types": [t.get("name", "") for t in types if isinstance(t, dict) and not t.get("subtask")]
        if isinstance(types, list) else [],
    }
