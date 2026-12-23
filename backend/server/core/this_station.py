"""This station, as a hub reads it (``GET station/``): its code, its Dagster, how its last ``./stack update`` ended.

What a hub needs to say a station is **ready** (``core.stations.readiness``), and nothing it could act with:

- ``repos``: each repo of this checkout (the workspace and its members, or this one alone) at its commit. The hub, which
  has the same repos, says how far each is from its own; this side never compares.
- ``dagster``: whether this app's Dagster runs, its daemons healthy (its own GraphQL, as its page shows them).
- ``update``: the record ``./stack update`` leaves (``stack.d/station.sh``: ``logs/stack/last-update``), by hand or as
  the PC started; null when none was made since the record exists. An instance has none: it is never updated.

Every part is null, never a guess, when it can't be read. A field may be added; a hub reads what it knows.
"""

from __future__ import annotations

import json
import subprocess
import urllib.request

from django.conf import settings

from . import instance_guard, stack_conf
from .safe_git import safe_git

WORKSPACE = "workspace"
ALONE = "jira-sdlc-web"
DAGSTER_TIMEOUT_S = 3.0
DAEMONS = "{instance{daemonHealth{allDaemonStatuses{daemonType required healthy}}}}"
# To this machine's own Dagster: never through a proxy.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def git(path: str, *args: str) -> str | None:
    try:
        found = safe_git(path, *args)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return found.stdout.strip() if found.returncode == 0 else None


def repo_paths() -> dict[str, str]:
    """Each repo of this checkout by the name both sides know it by: ``workspace`` and its members' paths, or this
    repository alone."""
    here = str(settings.REPO_DIR)
    root = git(here, "rev-parse", "--show-superproject-working-tree")
    if not root:
        return {ALONE: here}
    return {WORKSPACE: root, **{m: f"{root}/{m}" for m in stack_conf.members_of(root)}}


def head(path: str) -> str | None:
    return git(path, "rev-parse", "--verify", "HEAD")


def repos() -> list[dict]:
    found = []
    for name, path in repo_paths().items():
        if commit := head(path):
            found.append({"repo": name, "commit": commit, "branch": git(path, "branch", "--show-current") or ""})
    return found


def dagster() -> dict:
    """``{running, why}``: running when it answers and every daemon it needs is healthy."""
    request = urllib.request.Request(settings.DAGSTER_GRAPHQL_URL, data=json.dumps({"query": DAEMONS}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        with _OPENER.open(request, timeout=DAGSTER_TIMEOUT_S) as response:
            daemons = json.loads(response.read())["data"]["instance"]["daemonHealth"]["allDaemonStatuses"]
        sick = [str(d["daemonType"]) for d in daemons if d["required"] and not d["healthy"]]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {"running": False, "why": f"no answer: {getattr(exc, 'reason', None) or type(exc).__name__}"[:200]}
    if sick:
        return {"running": False, "why": f"not running yet, or stopped: {', '.join(sick).lower()}"[:200]}
    return {"running": True, "why": ""}


def last_update() -> dict | None:
    if instance_guard.is_instance():
        return None
    try:
        # A broken byte costs its character, never the record: a failed update has to be seen.
        text = settings.JSW_UPDATE_RECORD.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    found = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    if not found.get("at"):
        return None
    return {"at": found["at"], "ok": found.get("ok") == "1", "kind": found.get("kind", ""),
            "reason": found.get("reason", ""), "by": found.get("by", "")}


def payload() -> dict:
    return {"repos": repos(), "dagster": dagster(), "update": last_update()}
