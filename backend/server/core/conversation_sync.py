"""Sweep a project's Claude Code transcripts into ``Conversation`` and ``SessionCost`` rows.

**Where a project's transcripts are.** Claude Code keeps a session under
``~/.claude/projects/<the cwd, every non-alphanumeric character a dash>/<session id>.jsonl``:

- the main checkout's folder is the encoded ``repo_path`` (``provenance`` ``main-checkout``);
- an issue worktree's is the encoded worktree path, ``…-worktree-<KEY>`` (``worktree``, the key
  given). Where the worktrees live (``WORKTREES_DIR``) is in the project's ``.local.env``, which
  the app never reads; so the sweep learns the prefixes from what isn't secret: the parent
  folders of the project's git worktrees, and the folders its known conversations came from.

**What it does per file**: a file whose size and modification time match its rows is skipped;
otherwise it is hard-linked under ``JSW_DATA_ROOT/conversations/<slug>/<provenance>/claude-code/``
(Claude Code deletes old transcripts; a hard link keeps this one at no cost, a copy when the link
can't be made), profiled (``conversation_profile``), and its rows replaced in one transaction.

A session's subagents (``<session id>/subagents/``, ``core.subagents``) make no rows; the files of those a playground
shows are hard-linked the same way (``playground_agents.keep_copies``).
"""

import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .conversation_profile import profile
from .events import emit
from .models import ClaudeConversation, Conversation, Project, SessionCost

PROVIDER = "claude-code"
KEY_RE = re.compile(r"^([A-Za-z][A-Za-z0-9]*-[0-9]+)")


def claude_projects_dir() -> Path:
    return Path(os.path.expanduser(os.environ.get("JSW_CLAUDE_PROJECTS_DIR", "~/.claude/projects")))


def encode(path: str) -> str:
    """A cwd as Claude Code names its folder: every character but a letter, a digit or a dash → ``-``."""
    return re.sub(r"[^A-Za-z0-9-]", "-", path.rstrip("/"))


def worktree_prefixes(project: Project) -> set[str]:
    """Folder-name prefixes (``…-worktree-``) of the project's issue worktrees, learned from git and history."""
    prefixes = set()
    for path in project.worktrees.values_list("path", flat=True):
        if os.path.normpath(path) != os.path.normpath(project.repo_path):
            prefixes.add(encode(os.path.dirname(path)) + "-worktree-")
    for src in (Conversation.objects.filter(project=project, provider=PROVIDER, provenance="worktree")
                .values_list("source_path", flat=True).distinct()):
        folder = os.path.basename(os.path.dirname(src))
        if "-worktree-" in folder:
            prefixes.add(folder[: folder.rindex("-worktree-")] + "-worktree-")
    return prefixes


def enumerate_transcripts(project: Project) -> list[tuple[str, str, Path]]:
    """``(provenance, known key, file)`` for every transcript of the project."""
    root = claude_projects_dir()
    found = []
    main = root / encode(project.repo_path)
    if main.is_dir():
        found += [("main-checkout", "", f) for f in sorted(main.glob("*.jsonl"))]
    prefixes = worktree_prefixes(project)
    if prefixes and root.is_dir():
        for folder in sorted(root.iterdir()):
            prefix = next((p for p in prefixes if folder.name.startswith(p)), None)
            if prefix is None or not folder.is_dir():
                continue
            m = KEY_RE.match(folder.name[len(prefix):])
            provenance, key = ("worktree", m.group(1)) if m else ("unknown", "")
            found += [(provenance, key, f) for f in sorted(folder.glob("*.jsonl"))]
    return found


def _mtime_iso(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def keep_copy(project: Project, provenance: str, src: Path, *, provider: str = PROVIDER, name: str | None = None) -> str:
    """Hard-link (else copy) the transcript into the data folder; the path relative to it."""
    rel = Path("conversations") / project.slug / provenance / provider / (name or src.name)
    dest = Path(settings.JSW_DATA_ROOT) / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if os.path.samefile(src, dest):
            return str(rel)
        dest.unlink()
    try:
        os.link(src, dest)
    except OSError:
        shutil.copy2(src, dest)
    return str(rel)


def sync_project_conversations(project: Project) -> dict:
    files = enumerate_transcripts(project)
    known = {}
    for sid, size, mtime in (Conversation.objects.filter(project=project, provider=PROVIDER)
                             .values_list("session_id", "size_bytes", "source_mtime")):
        known[sid] = (size, mtime)
    fresh = changed = 0
    for provenance, key, src in files:
        size, mtime = src.stat().st_size, _mtime_iso(src)
        if known.get(src.stem) == (size, mtime):
            fresh += 1
            continue
        copy_path = keep_copy(project, provenance, src)
        records, cost = profile(src, project_key=project.jira_key, known_key=key)
        with transaction.atomic():
            Conversation.objects.filter(project=project, provider=PROVIDER, session_id=src.stem).delete()
            for r in records:  # a subclass row each: bulk_create can't write multi-table inheritance
                ClaudeConversation.objects.create(
                    project=project, provider=PROVIDER, provenance=provenance, source_path=str(src),
                    source_mtime=mtime, copy_path=copy_path, size_bytes=size,
                    models_used=r.pop("models"), **r,
                )
            if cost is not None:
                SessionCost.objects.update_or_create(
                    project=project, session_id=cost.pop("session_id") or src.stem, defaults=cost
                )
        changed += 1
    from .playground_agents import keep_copies  # it reads through this module

    keep_copies(project)
    with transaction.atomic():
        project.collects_conversations = True
        project.conversations_synced_at = timezone.now()
        project.save(update_fields=["collects_conversations", "conversations_synced_at", "updated"])
        result = {"files": len(files), "changed": changed, "unchanged": fresh}
        emit("project.conversations_synced", project, result)
    return result
