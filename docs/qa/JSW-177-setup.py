"""The scratch rows of docs/qa/JSW-177.md: runs that stopped in every way there is, in a project of their own on an instance.
Nothing runs. Fed to ``manage.py shell`` with ``QA`` naming the scratch folder; running it again starts the data over."""

import json
import os
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from core.models import BacklogItem, BacklogRequest, BacklogRequestItem, Instance, JiraIssue, Project, Run
from core.setup_runs import run_dir
from core.tests import claude_files as claude

assert settings.JSW_INSTANCE, "only on an instance"
Q, NOW = os.environ["QA"], timezone.now()


def ago(minutes):
    return NOW - timedelta(minutes=minutes)


project, _ = Project.objects.get_or_create(slug="qa-on", defaults={"name": "QA goes on", "repo_path": f"{Q}/repo", "jira_key": "ONA"})
BacklogRequest.objects.filter(project=project).delete()
BacklogItem.objects.filter(project=project).delete()
Run.objects.filter(project=project).delete()


def place(branch, kind, key=""):
    return Instance.objects.update_or_create(project=project, worktree_path=f"{Q}/worktree-{branch.split('/')[1]}", defaults={
        "kind": kind, "branch": branch, "issue_key": key, "state": "no_stack", "checked_at": NOW})[0]


def run(kind, started, ended, row=None, *, spoke=True, kept=True, says="Working.", size=120_000, **more):
    """A run that ended. ``spoke``: Claude answered in it, so it has a conversation; ``kept``: its file is on the disk."""
    where = row.worktree_path if row else ""
    made = Run.objects.create(**{
        "project": project, "kind": kind, "instance": row, "issue_key": row.issue_key if row else "", "requested_by": "ada", "checkout_path": where,
        "model": "claude-opus-5-6", "effort": "high", "started": ago(started) if spoke else None, "finished": ago(ended), "exit_code": 0,
        "activity": {"at": ago(ended).isoformat(), "tool": "", "turns": 40, "context": size, "window": 1_000_000, "limit": 900_000,
                     "share": size / 1_000_000, "cost_usd": 2.0, "model": "claude-opus-5-6"} if spoke else {},
        "context_limit": 900_000, "usage": {"context": size, "context_window": 1_000_000, "turns": 40, "model": "claude-opus-5-6"} if spoke else {}, **more})
    if not made.session_id and spoke:
        made.session_id = f"qa-on-{made.pk}"
    Run.objects.filter(pk=made.pk).update(created=ago(started), session_id=made.session_id)
    if spoke:
        run_dir(made).mkdir(parents=True, exist_ok=True)
        (run_dir(made) / "stream.jsonl").write_text(json.dumps(
            {"type": "assistant", "message": {"id": "m1", "content": [{"type": "text", "text": says}]}}) + "\n")
        if kept:
            claude.conversation(where or project.repo_path, made.session_id)
    return Run.objects.get(pk=made.pk)


CANCELLED = {"status": "cancelled", "error": "cancelled by ada", "exit_code": None}
LIMIT = {"status": "failed", "outcome": "limit_stopped", "error": "stopped on the usage limit (five_hour)", "exit_code": None,
         "limit_window": "five_hour", "limit_resets_at": NOW + timedelta(hours=3)}
NEVER = {"status": "failed", "spoke": False, "exit_code": None,
         "error": "Dagster couldn't start it: it tried 3 times, and the last try ended with: ImportError: cannot import name 'router'"}

# --- the issues -----------------------------------------------------------------------------------------------------------
issues = [("The basket keeps its rows", "limit"), ("Search by colour", "cancelled"), ("Export the orders", "never started"),
          ("Print an invoice", "failed"), ("Sort by price", "its conversation is gone"), ("Share a list", "went on"), ("Print the old lists", "long ago"),
          ("Round the prices", "QA looked at other code")]
rows = []
for n, (summary, how) in enumerate(issues, 1):
    JiraIssue.objects.update_or_create(project=project, key=f"ONA-{n}", defaults={
        "summary": summary, "type": "Task", "status": "Done" if how == "long ago" else "In Progress"})
    rows.append(place(f"feature/ONA-{n}", "issue", f"ONA-{n}"))

limited = run("executor", 60, 20, rows[0], **LIMIT)
cut = claude.Script(ago(50)).user("Read the basket.").says(call=("c", "Bash", {"command": "make"})).result("c")
claude.subagent(rows[0].worktree_path, limited.session_id, "qa1", cut.limit(), finished=True, meta={"description": "Reader of the basket"})
run("executor", 60, 20, rows[1], **CANCELLED)
stopped = run("executor", 90, 60, rows[2], **CANCELLED)
run("executor", 30, 29, rows[2], revises=stopped, note="Export the returned orders too.", **NEVER)
run("executor", 60, 20, rows[3], status="failed", error="exit 1: API Error: 529 Overloaded", exit_code=1)
run("executor", 60, 20, rows[4], kept=False, **CANCELLED)
first = run("executor", 200, 180, rows[5], **CANCELLED)
run("executor", 170, 120, rows[5], revises=first, session_id=first.session_id, note="Leave the old links as they are.", status="done",
    report="Lists can be shared.\n\nQA: none, because nothing shows in a browser", size=820_000)
run("reviewer", 100, 90, rows[5], size=820_000, **CANCELLED)
run("executor", 40 * 24 * 60 + 60, 40 * 24 * 60 + 20, rows[6], **CANCELLED)
run("executor", 100, 80, rows[7], status="done", report="Prices are rounded.")
run("qa", 70, 60, rows[7], heads={".": "a1b2c3d" + "0" * 33}, **CANCELLED)

# --- the Stack tab ----------------------------------------------------------------------------------------------------------
run("survey", 300, 280, **CANCELLED)
run("stack", 200, 180, **LIMIT)

# --- the backlog's requests ---------------------------------------------------------------------------------------------------


def request(title, planned_by, status, *titles, error="", keys=()):
    made = BacklogRequest.objects.create(project=project, title=title, text=f"## {title}\n\nPlan these.", status=status, run=planned_by,
                                         by="ada", error=error, issue_keys=list(keys))
    for at, one in enumerate(titles):
        item = one if isinstance(one, BacklogItem) else BacklogItem.objects.create(
            project=project, title=one, by="ada", status="in_request" if status == "planning" else "triaged", request=made if status == "planning" else None)
        BacklogRequestItem.objects.create(request=made, item=item, position=at)
    return made


kept = {"keys_kept_at": NOW}
waits = request("Faster lists", run("assigner", 90, 60, note="Plan faster lists.", issue_keys=["ONA-1", "ONA-2"], **kept, **LIMIT), "planning",
                "Lists load slowly", keys=["ONA-1", "ONA-2"])
back = request("Tidy the menu", run("assigner", 80, 50, note="Plan the menu.", **kept, **CANCELLED), "failed", "The menu wraps", error="cancelled by ada")
taken = request("Clearer prices", run("assigner", 70, 40, note="Plan the prices.", **kept, **CANCELLED), "failed", "Prices have no currency", error="cancelled by ada")
other = request("Prices, again", run("assigner", 30, 10, note="Plan the prices again.", **kept, **LIMIT), "planning")
item = taken.items.get()
BacklogItem.objects.filter(pk=item.pk).update(status="in_request", request=other)
BacklogRequestItem.objects.create(request=other, item=item, position=0)

# --- a playground: a conversion somebody stopped, and a chat whose subagents the limit stopped, with little room left ---------------
colours = place("playground/colours", "playground")
run("convert", 40, 30, colours, note="mode=playground-to-issue", **CANCELLED)
turn = run("playground", 60, 50, colours, note="Try warmer colours.", status="done", report="Warmer now.", size=820_000, says="Warmer now.")
for one, what in (("qa2", "Reader of the colours"), ("qa3", "Reader of the menu")):
    script = claude.Script(ago(55)).user("Read them.").says(call=("c", "Bash", {"command": "make"})).result("c")
    claude.subagent(colours.worktree_path, turn.session_id, one, script.limit(), finished=True, meta={"description": what})

print("qa-on playground", colours.pk, "requests", waits.pk, back.pk, taken.pk, other.pk, "item", item.pk)
