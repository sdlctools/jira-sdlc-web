"""Import the GitHub Web Viewer's history once (docs/architecture.md §9).

    manage.py import_viewer <viewer checkout> [--transcripts link|copy|skip] [--only SLUG ...]

Reads the viewer's committed export, ``src/data/projects/index.json`` and, per project,
``project.json``, ``history.json``, ``jira-tasks.json``, ``conversations.json`` and
``muse-conversations.json``. Each project is replaced whole in its own transaction (its
commits, branches, worktrees, issues, conversations and session costs), so a rerun converges.

``--transcripts`` brings the raw transcript copies (``data/conversations/<slug>/…`` in the
viewer, 2.3 GB on 2026-11-24) under ``JSW_DATA_ROOT/conversations/``: ``link`` hard-links them
(the default: no second copy, same filesystem required), ``copy`` copies, ``skip`` leaves them.
A conversation's ``copy_path`` is kept relative to ``JSW_DATA_ROOT`` either way.
"""

import json
import os
import shutil
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core.events import emit
from core.models import (
    Branch,
    Commit,
    Conversation,
    ImportRun,
    JiraIssue,
    JiraStatusChange,
    Project,
    SessionCost,
    Worktree,
)


def _read(path: Path):
    return json.loads(path.read_text()) if path.is_file() else None


def _s(value) -> str:
    return "" if value is None else str(value)


def _conversation(project, rec: dict) -> Conversation:
    """The record as its assistant's subclass row (unsaved). Muse's `tokensIn` includes its cached
    tokens (also in `tokensCacheRead`): stored uncached, as every row's input is."""
    muse = rec["provider"] == "muse-code"
    tokens_in = rec.get("tokensIn")
    if muse and tokens_in is not None and rec.get("tokensCacheRead"):
        tokens_in = max(tokens_in - rec["tokensCacheRead"], 0)
    own = (
        {"tokens_reasoning": rec.get("tokensReasoning"), "parent_session_id": _s(rec.get("parentSessionId")),
         "is_subagent": bool(rec.get("isSubagent"))}
        if muse
        else {"sidechain_turns": rec.get("sidechainTurns")}
    )
    return Conversation.class_for(rec["provider"])(
        **own,
        project=project,
        provider=rec["provider"],
        session_id=rec["id"],
        skill=_s(rec.get("skill")),
        issue_key=_s(rec.get("issueKey")),
        key_status=_s(rec.get("keyStatus")),
        provenance=_s(rec.get("provenance")),
        source_path=_s(rec.get("sourcePath")),
        source_mtime=_s(rec.get("sourceMtime")),
        copy_path=_s(rec.get("copyPath")).removeprefix("data/"),
        models_used=rec.get("models"),
        tokens_in=tokens_in,
        tokens_out=rec.get("tokensOut"),
        tokens_cache_read=rec.get("tokensCacheRead"),
        tokens_cache_write=rec.get("tokensCacheWrite"),
        skill_turns=rec.get("skillTurns"),
        tool_calls=rec.get("toolCalls"),
        tool_errors=rec.get("toolErrors"),
        tools=rec.get("tools"),
        first_ts=_s(rec.get("firstTs")),
        last_ts=_s(rec.get("lastTs")),
        wall_clock_s=rec.get("wallClockS"),
        last_turn_tokens=rec.get("lastTurnTokens"),
        client_version=_s(rec.get("clientVersion")),
        size_bytes=rec.get("sizeBytes"),
    )


class Command(BaseCommand):
    help = "Import the GitHub Web Viewer's committed export (one-time; reruns replace each project)."

    def add_arguments(self, parser):
        parser.add_argument("viewer", help="the github-web-viewer checkout")
        parser.add_argument("--transcripts", choices=["link", "copy", "skip"], default="link")
        parser.add_argument("--only", nargs="*", default=None, help="import only these slugs")

    def handle(self, viewer, transcripts, only, **options):
        root = Path(viewer).expanduser().resolve()
        export = root / "src" / "data" / "projects"
        index = _read(export / "index.json")
        if not index or "projects" not in index:
            raise CommandError(f"no viewer export at {export} (index.json missing or malformed)")
        run = ImportRun.objects.create(source=str(root))
        counts = {}
        try:
            for entry in index["projects"]:
                slug = entry["slug"]
                if only and slug not in only:
                    continue
                counts[slug] = self._import_project(export / slug, entry)
                if transcripts != "skip":
                    counts[slug]["transcripts"] = self._bring_transcripts(root, slug, transcripts)
                self.stdout.write(f"{slug}: {counts[slug]}")
        except Exception as exc:
            run.error = f"{type(exc).__name__}: {exc}"
            run.finished = timezone.now()
            run.counts = counts
            run.save()
            raise
        run.finished = timezone.now()
        run.counts = counts
        run.save()
        self.stdout.write(self.style.SUCCESS(f"imported {len(counts)} project(s)"))

    @transaction.atomic
    def _import_project(self, folder: Path, entry: dict) -> dict:
        info = _read(folder / "project.json") or {}
        git = info.get("git") or {}
        jira = info.get("jira") or {}
        history = _read(folder / "history.json") or []
        tasks = (_read(folder / "jira-tasks.json") or {}).get("tasks", [])
        convs = _read(folder / "conversations.json")
        muse = _read(folder / "muse-conversations.json")

        project, _ = Project.objects.update_or_create(
            slug=entry["slug"],
            defaults={
                "name": info.get("name") or entry.get("name") or entry["slug"],
                "repo_path": info.get("path") or entry.get("path") or "",
                "jira_key": jira.get("projectKey") or entry.get("projectKey") or "",
                "jira_url": jira.get("accountUrl") or "",
                "statuses": jira.get("statuses") or [],
                "remote": git.get("remote") or "",
                "default_base_branch": git.get("defaultBaseBranch") or "",
                "production_branch": git.get("productionBranch") or "",
                "current_branch": git.get("currentBranch") or "",
                "tip_sha": git.get("tipSha") or "",
                "commit_count": git.get("commitCount"),
                "collects_conversations": convs is not None or muse is not None,
                "imported_at": parse_datetime(info.get("importedAt") or entry.get("importedAt") or "")
                or timezone.now(),
            },
        )
        for model in (Branch, Worktree, Commit, Conversation, SessionCost):
            model.objects.filter(project=project).delete()
        JiraIssue.objects.filter(project=project).delete()

        Branch.objects.bulk_create(Branch(project=project, name=b) for b in sorted(set(git.get("branches") or [])))
        Worktree.objects.bulk_create(
            Worktree(project=project, path=w["path"], head=_s(w.get("head")), branch=_s(w.get("branch")),
                     locked=bool(w.get("locked")), prunable=bool(w.get("prunable")))
            for w in git.get("worktrees") or []
        )
        Commit.objects.bulk_create(
            # The export's `id` is the full hash (%H); its `sha` is the short one (%h).
            (Commit(project=project, sha=c["id"], author=_s(c.get("author")), date=_s(c.get("date")),
                    subject=_s(c.get("subject")), parents=c.get("parents") or [], refs=c.get("refs") or [])
             for c in history),
            batch_size=1000,
        )
        changes = []
        for t in tasks:
            issue = JiraIssue.objects.create(
                project=project, key=t["key"], summary=_s(t.get("summary")), type=_s(t.get("type")),
                status=_s(t.get("status")), assignee=_s(t.get("assignee")), priority=_s(t.get("priority")),
                parent_key=_s(t.get("parent")), created=_s(t.get("created")), updated=_s(t.get("updated")),
            )
            changes += [JiraStatusChange(issue=issue, at=_s(h.get("at")), from_status=_s(h.get("from")),
                                         to_status=_s(h.get("to"))) for h in t.get("statusHistory") or []]
        JiraStatusChange.objects.bulk_create(changes, batch_size=1000)

        records = [_conversation(project, r) for r in (convs or {}).get("conversations", [])]
        records += [_conversation(project, r) for r in (muse or {}).get("museConversations", [])]
        for record in records:  # subclass rows: bulk_create can't write multi-table inheritance
            record.save()
        costs = (convs or {}).get("sessionCosts", [])
        SessionCost.objects.bulk_create(
            SessionCost(
                project=project, session_id=c["sessionId"], total_cost_usd=c.get("totalCostUSD"),
                total_api_duration_ms=c.get("totalAPIDuration"), total_duration_ms=c.get("totalDuration"),
                total_lines_added=c.get("totalLinesAdded"), total_lines_removed=c.get("totalLinesRemoved"),
                start_time_ms=c.get("startTime"), has_unknown_model_cost=bool(c.get("hasUnknownModelCost")),
                model_usage=c.get("modelUsage") or [], raw=c,
            )
            for c in costs
        )
        # The export's issues are Jira as of its import: the first sync asks only for what changed since.
        project.jira_synced_at = project.imported_at
        project.save(update_fields=["jira_synced_at"])
        result = {"commits": len(history), "issues": len(tasks), "status_changes": len(changes),
                  "conversations": len(records), "session_costs": len(costs)}
        emit("project.imported", project, result)
        return result

    def _bring_transcripts(self, root: Path, slug: str, mode: str) -> int:
        src_root = root / "data" / "conversations" / slug
        if not src_root.is_dir():
            return 0
        dest_root = Path(settings.JSW_DATA_ROOT) / "conversations" / slug
        n = 0
        for dirpath, _, files in os.walk(src_root):
            for name in files:
                src = Path(dirpath) / name
                dest = dest_root / src.relative_to(src_root)
                if dest.exists():
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                if mode == "link":
                    try:
                        os.link(src, dest)
                    except OSError as exc:
                        raise CommandError(f"hard link failed ({exc}); rerun with --transcripts copy") from exc
                else:
                    shutil.copy2(src, dest)
                n += 1
        return n
