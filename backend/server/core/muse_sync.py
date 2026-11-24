"""Sweep the Muse Code session store into ``MuseConversation`` rows.

Muse keeps every workspace's sessions in one tree (``JSW_MUSE_SESSIONS_DIR``, default
``~/.local/share/muse/sessions``): ``YYYY/MM/DD/<session id>/session.jsonl``, and a subagent's
own session under its parent's ``subagent/<id>/session.jsonl``. Which project a session belongs
to is inside the file (its workspace root, in the first lines), so the sweep is store-wide:

1. every file is matched to a workspace once; ``MuseSessionFile`` remembers the answer by size
   and modification time, so an unchanged file is never opened again;
2. a workspace that is a project's ``repo_path`` is its ``main-checkout``; one that is one of its
   worktrees (a ``worktree-<KEY>`` folder beside the project's git worktrees, or where its earlier
   Muse worktree sessions ran) is a ``worktree`` with that key; a branch named
   ``feature/<KEY>-…`` or ``hotfix/<KEY>-…`` gives the key otherwise;
3. a matched file whose rows are not current is hard-linked under ``data/`` and profiled
   (``muse_profile``), its rows replaced in one transaction.
"""

import os
import re
from datetime import UTC, datetime
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from . import muse_profile
from .conversation_sync import KEY_RE, keep_copy
from .events import emit
from .models import Conversation, MuseConversation, MuseSessionFile, Project

PROVIDER = "muse-code"
BRANCH_KEY_RE = re.compile(r"^(?:feature|hotfix)/([A-Za-z]+-[0-9]+)")


def store_dir() -> Path:
    return Path(os.path.expanduser(os.environ.get("JSW_MUSE_SESSIONS_DIR", "~/.local/share/muse/sessions")))


def session_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return sorted([*root.glob("*/*/*/*/session.jsonl"), *root.glob("*/*/*/*/subagent/*/session.jsonl")])


def ids_of(path: Path) -> tuple[str, str]:
    """``(session id, parent session id)``: a subagent's parent is the session it sits under."""
    sid = path.parent.name
    parent = path.parent.parent.parent.name if path.parent.parent.name == "subagent" else ""
    return sid, parent


def _mtime_iso(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm(path: str) -> str:
    return os.path.normpath(path) if path else ""


def owners(projects) -> tuple[dict, dict]:
    """``main``: repo path → project; ``worktree_dirs``: a folder holding a project's worktrees → project."""
    main, dirs = {}, {}
    for p in projects:
        main[_norm(p.repo_path)] = p
        for path in p.worktrees.values_list("path", flat=True):
            if _norm(path) != _norm(p.repo_path):
                dirs[_norm(os.path.dirname(path))] = p
    for f in MuseSessionFile.objects.filter(provenance="worktree").exclude(project=None).select_related("project"):
        dirs.setdefault(_norm(os.path.dirname(f.workspace)), f.project)
    return main, dirs


def place(workspace: str, branch: str, main: dict, dirs: dict) -> tuple[Project | None, str, str]:
    """``(project, provenance, known key)`` for a session's workspace and branch."""
    ws = _norm(workspace)
    if not ws:
        return None, "", ""
    if ws in main:
        project, provenance, key = main[ws], "main-checkout", ""
    elif os.path.dirname(ws) in dirs:
        project = dirs[os.path.dirname(ws)]
        name = os.path.basename(ws)
        m = KEY_RE.match(name.removeprefix("worktree-")) if name.startswith("worktree-") else None
        provenance, key = ("worktree", m.group(1)) if m else ("unknown", "")
    else:
        return None, "", ""
    if not key:
        m = BRANCH_KEY_RE.match(branch or "")
        key = m.group(1) if m else ""
    return project, provenance, key


def sync_muse_conversations() -> dict:
    projects = list(Project.objects.order_by("slug"))
    main, dirs = owners(projects)
    index = {f.path: f for f in MuseSessionFile.objects.all()}
    known = {
        (pid, sid): (size, mtime)
        for pid, sid, size, mtime in Conversation.objects.filter(provider=PROVIDER)
        .values_list("project_id", "session_id", "size_bytes", "source_mtime")
    }
    per_project = {p.slug: {"files": 0, "changed": 0, "unchanged": 0} for p in projects}
    files = session_files(store_dir())
    for path in files:
        size, mtime = path.stat().st_size, _mtime_iso(path)
        entry = index.get(str(path))
        if entry is None or (entry.size_bytes, entry.mtime) != (size, mtime):
            workspace, branch = muse_profile.workspace_of(muse_profile.read_events(path, limit=muse_profile.WORKSPACE_LINES))
            entry = entry or MuseSessionFile(path=str(path))
            entry.size_bytes, entry.mtime, entry.workspace, entry.branch = size, mtime, workspace, branch
        project, provenance, key = place(entry.workspace, entry.branch, main, dirs)
        entry.project, entry.provenance = project, provenance
        entry.save()
        if project is None:
            continue
        counts = per_project[project.slug]
        counts["files"] += 1
        sid, parent = ids_of(path)
        if known.get((project.pk, sid)) == (size, mtime):
            counts["unchanged"] += 1
            continue
        if not key and not entry.branch:
            # The branch can come late in the session: read it from the whole file before giving up on a key.
            _, entry.branch = muse_profile.workspace_of(muse_profile.read_events(path))
            entry.save(update_fields=["branch"])
            _, _, key = place(entry.workspace, entry.branch, main, dirs)
        copy_path = keep_copy(project, provenance, path, provider=PROVIDER, name=f"{sid}.jsonl")
        records = muse_profile.profile(path, project_key=project.jira_key, known_key=key)
        with transaction.atomic():
            Conversation.objects.filter(project=project, provider=PROVIDER, session_id=sid).delete()
            for r in records:
                MuseConversation.objects.create(
                    project=project, provider=PROVIDER, session_id=sid, provenance=provenance,
                    source_path=str(path), source_mtime=mtime, copy_path=copy_path, size_bytes=size,
                    parent_session_id=parent, is_subagent=bool(parent), models_used=r.pop("models"), **r,
                )
        counts["changed"] += 1
    with transaction.atomic():
        for p in projects:
            if per_project[p.slug]["files"]:
                emit("project.muse_synced", p, per_project[p.slug])
                if not p.collects_conversations:
                    p.collects_conversations = True
                    p.save(update_fields=["collects_conversations", "updated"])
        Project.objects.update(conversations_synced_at=timezone.now())
    return {"files": len(files), "projects": {k: v for k, v in per_project.items() if v["files"]}}
