"""**Can a run's conversation go on, from which run, and how** (JSW-177): one rule, for every run, and the one place that says
it. The page, ``jsw`` (both by the run's ``go_on``), the queue (``setup_runs.queue_run``), a job's own resumes and the start of a
run that waited all ask here; nobody else decides.

**A run's line** (``line``) is what goes on as one:

| the run | its line |
| -- | -- |
| an issue's | its kind's runs in that worktree |
| a playground's chat turn | its chat (``chains``) |
| Convert to issue | the playground's conversions |
| a planning run | its plan: the runs that go on from one another, never the project's other plans |
| a step on the Stack tab | that step's runs |

**From where**: the line's last run that has a conversation (``last_with_conversation``). One that never had any is passed
over, as if it had not been asked for: cancelled or failed while it was queued, or ended before Claude's first message
(``session_made``). So every later run of the line has the same answer.

**How** (``GoOn.how``):

| | when |
| -- | -- |
| ``resume`` | that run stopped on the usage limit |
| ``continue`` | it stopped short (cancelled, failed, lost), or finished and what was asked after it never started |
| ``changes`` | it finished: ask for changes |
| ``start`` | no run of the line has a conversation |

**Refused** (``GoOn.refused``), in words that name only a way there is. A QA run's too when the code moved since it looked at it
(``qa.moved_refusal``, from git's files, no git run). Not here: that little room is left in the conversation
(``context_limit.refusal``: the asker may go on), and what holds the worktree or the code at the moment, which is asked of a new
run and of one that goes on alike (``queue_run``; docs/architecture.md, *What lets a run in*).

**When.** Asked as the run is shown, as it is queued (under the project's lock) and as it starts (``at_start``): a resume can
wait for hours. Before a conversation goes on, a process of the run that the app had taken for lost is ended
(``end_process``), so one conversation never has two.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from django.utils import timezone

from . import context_limit, liveness
from .conversation_sync import claude_projects_dir, encode
from .models import JiraIssue, Run

RESUME, CONTINUE, CHANGES, START = "resume", "continue", "changes", "start"
CHAT, HANDOVER, CONVERT, PLAN = "playground", "handover", "convert", "assigner"
# What the person can do where a conversation can't go on, by the kind of run: each names what its page, and ``jsw``, have.
AFRESH = {CHAT: "start a new chat", PLAN: "plan a new request", CONVERT: "start it over"}


def afresh(kind: str) -> str:
    return AFRESH.get(kind, "start a fresh run")


def with_report(kind: str) -> str:
    """``afresh``, for a conversation at its context limit, or near it: what it left undone is in its report."""
    return {CHAT: afresh(CHAT), PLAN: "plan a new request with what its report says is left"}.get(
        kind, f"{afresh(kind)}, with its report as the note")


@dataclass(frozen=True)
class GoOn:
    run: Run | None  # from which
    how: str
    refused: str = ""

    def payload(self) -> dict:
        return {"from": self.run.pk if self.run is not None else None, "how": self.how, "refused": self.refused}


# --- the line, and where its conversation is ---------------------------------------------------------------------------------


def session_made(run: Run) -> bool:
    """Whether claude made ``run``'s session: its stream holds claude's own message (an ``assistant`` event), which
    claude writes to the session's transcript as it goes. A run that failed to spawn, was refused after its claim or
    was stopped before claude answered has none, and its session id, chosen at the claim, names a conversation claude
    never wrote: ``--resume`` on it answers ``No conversation found``. With no stream to read (an instance's copy of the
    database has none), a run whose process ran is taken to have one."""
    from .setup_runs import run_dir

    if not run.session_id:
        return False
    try:
        with open(run_dir(run) / "stream.jsonl", encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"assistant"' not in line:  # cheap skip
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict) and event.get("type") == "assistant":
                    return True
    except OSError:
        return run.pid is not None or run.status == "done" or bool(run.outcome)
    return False


def chains(rows) -> dict[int, int]:
    """Each run's chain, by its first run's id. ``rows``: ``(id, revises_id)``, oldest first (a run only ever revises an
    older one)."""
    found: dict[int, int] = {}
    for pk, revises in rows:
        found[pk] = found.get(revises, pk)
    return found


def last_with_conversation(rows: list[Run]) -> Run | None:
    """The latest of ``rows`` (a line, oldest first) whose session claude made: where the line goes on from."""
    return next((run for run in reversed(rows) if session_made(run)), None)


def _chain(run: Run, rows) -> list[Run]:
    ids = chains(rows.values_list("pk", "revises_id"))
    return list(rows.filter(pk__in=[pk for pk, first in ids.items() if first == ids.get(run.pk)]))


def plan(run: Run) -> list[Run]:
    """Every run of ``run``'s plan, oldest first: the first planning run, and each that went on from one of them."""
    return _chain(run, Run.objects.filter(project=run.project_id, kind=run.kind).order_by("created", "pk"))


def line(run: Run) -> list[Run]:
    """The runs of ``run``'s line, oldest first (the module's table)."""
    if run.kind == PLAN:
        return plan(run)
    rows = Run.objects.filter(project=run.project_id, kind=run.kind).order_by("created", "pk")
    if run.kind == CHAT:
        return _chain(run, rows.filter(instance=run.instance_id))
    if run.instance is not None:  # its worktree's, without those of a wiped one that was at the same path
        rows = run.instance.own_runs().filter(kind=run.kind).order_by("created", "pk")
    else:
        rows = rows.filter(checkout_path=run.checkout_path)
    return list(rows)


def counts(run: Run) -> bool:
    """Whether ``run``'s end says anything: it is under way, it finished, or it had a conversation. Else it is passed over."""
    return liveness.is_busy(run) or run.status == "done" or session_made(run)


def stands(run: Run | None) -> Run | None:
    """The run whose end counts where ``run`` is the last asked for: ``run`` itself, or, when it is passed over, the nearest
    one it went on from that isn't; ``run`` when there is none."""
    one = run
    while one is not None and not counts(one):
        one = one.revises
    return one or run


# --- the answer ----------------------------------------------------------------------------------------------------------------


def _how(found: Run | None, rows: list[Run]) -> str:
    if found is None:
        return START
    if found.outcome == "limit_stopped":
        return RESUME
    return CHANGES if found.status == "done" and rows[-1].pk == found.pk else CONTINUE


def no_place(kind: str, instance) -> str:
    """Why no run of ``kind``, new or going on, works in ``instance``'s worktree any more, or ever did; "" when one may."""
    from .setup_runs import ISSUE_KINDS

    if instance.retired:  # wiped, or gone: kept read-only (JSW-26)
        return instance.retired_refusal
    if kind == CHAT and (reason := _not_a_playground(instance)):
        return reason
    if kind == CONVERT and instance.kind != "playground":  # converted meanwhile
        from .convert import refusal

        return refusal(instance)
    if kind in ISSUE_KINDS:
        if instance.kind == "job":  # JSW-101: only its job's runs work there
            return "this is a job's environment: an issue's skill runs in an issue's worktree, not here"
        if instance.kind == "playground":  # JSW-122: no issue yet (Convert to issue makes it one)
            return "this is a playground: an issue's skill runs in an issue's worktree, not here"
        if instance.state == "stale":
            return "this instance's worktree is gone"
    return "" if os.path.isdir(instance.worktree_path) else "its worktree is gone from the disk"


def _not_a_playground(instance) -> str:
    # A chat turn (its message, or its usage-limit resume) only in a playground: once Convert made the row an issue's
    # (JSW-123), its rules would name a branch that is gone, in the issue's worktree (JSW-124).
    from .playground_chat import not_a_playground

    return not_a_playground(instance)


def deleted(run: Run) -> bool:
    """Whether Claude Code has deleted ``run``'s conversation from the disk, as it does with old ones. What can't be read isn't
    taken for deleted."""
    name, folders = f"{run.session_id}.jsonl", []
    config = os.environ.get("CLAUDE_CONFIG_DIR", "")
    for projects in dict.fromkeys((claude_projects_dir(), *([Path(config) / "projects"] if config else []))):
        if (projects / encode(run.checkout_path or run.project.repo_path) / name).exists():
            return False
        try:
            folders += [entry.path for entry in os.scandir(projects) if entry.is_dir()]
        except OSError:
            continue
    return bool(folders) and not any(os.path.exists(os.path.join(folder, name)) for folder in folders)


@dataclass(frozen=True)
class Line:
    """A line, read once: what every run of it is answered alike, however many runs are asked about (a chat's page asks for
    each of its turns)."""

    place: dict[int, int]  # each run's, oldest first
    found: Run | None  # from where it goes on
    how: str
    held: str  # why nothing goes on at all just now
    kept: str  # why ``found``'s conversation doesn't


def read_line(run: Run, rows: list[Run] | None = None) -> Line:
    """The line of ``run``; ``rows``: its runs (``line``), when the caller has them."""
    rows = line(run) if rows is None else rows
    found = last_with_conversation([one for one in rows if not liveness.is_busy(one)])
    held = _held(run, rows)
    return Line({one.pk: i for i, one in enumerate(rows)}, found, _how(found, rows), held,
                _kept(found) if found is not None and not held else "")


def conversation(run: Run, line: Line | None = None) -> GoOn:
    """How ``run``'s line goes on, whatever way its kind is asked by. ``line``: it read already, when the caller has it."""
    line = line or read_line(run)
    return GoOn(line.found, line.how, line.held or (_own(run, line) or line.kept if line.found is not None else ""))


def _held(run: Run, rows: list[Run]) -> str:
    if run.instance is not None and (reason := no_place(run.kind, run.instance)):
        return reason
    busy = next((one for one in reversed(rows) if liveness.is_busy(one)), None)
    if busy is None:
        return ""
    if busy.status == "cancelled":
        return f"run {busy.pk} is {liveness.STOPPING}: try again in a few seconds"
    return f"run {busy.pk} goes on here already: it is {busy.status}"


def _own(run: Run, line: Line) -> str:
    """Why the line doesn't go on from ``run`` itself."""
    if line.place.get(run.pk, len(line.place)) < line.place[line.found.pk]:
        return f"run {line.found.pk} came after run {run.pk}: go on from that one"
    return line.found.reply_closed or run.reply_closed  # its question was given up on (a request's Stop, JSW-35)


def _kept(found: Run) -> str:
    if deleted(found):
        return f"Claude Code has deleted the conversation of run {found.pk} from the disk: {afresh(found.kind)}"
    if reason := context_limit.refusal(found, anyway=True, fresh=with_report(found.kind)):
        return reason
    if found.kind == PLAN:  # its backlog request comes back with it, unless one of its items is somebody else's by now
        from .backlog import kept_from

        return kept_from(found)
    if found.kind == "qa" and found.instance is not None:
        from .qa import moved_refusal

        return moved_refusal(found.instance, found)
    return ""


def asks_its_line(run: Run) -> bool:
    """Whether ``answer`` for ``run`` depends on its line at all."""
    return run.status not in liveness.LIVE and run.kind != HANDOVER and not run.job_id and not run.attempt_id


def answer(run: Run, line: Line | None = None) -> GoOn | None:
    """What a person is offered for ``run``; None while it is queued or running: nothing has stopped."""
    if run.status in liveness.LIVE:
        return None
    if run.kind == HANDOVER:
        return GoOn(None, START, "a handover run reads a lead's conversation once: ask for another one in Settings, Lead")
    if run.job_id or run.attempt_id:
        found = run if session_made(run) else None
        whose = (f"job {run.job_id}'s, which goes on as one: its page has Retry and Resume" if run.job_id else
                 f"an agent of job {run.attempt.task.block.job_id}, which decides what comes next")
        return GoOn(found, _how(found, [run]), f"run {run.pk} is {whose}")
    found = conversation(run, line)
    if run.kind == CHAT and not found.refused and found.how != RESUME:
        return GoOn(found.run, found.how, f"run {run.pk} is a playground's chat turn: send the next message in its chat "
                                          f"(jsw playground say {run.instance_id})")
    return found


LONG_AGO = timedelta(days=1)


def long_ago(way: GoOn | None) -> dict | None:
    """What a person should know before a conversation goes on that ended more than a day ago: ``{ended, days, issue_done,
    request_failed}``, its issue's key when that is Done and its backlog request's id when that had failed. None when it ended
    since, or doesn't go on. Nothing is refused for it: the page asks once, ``jsw`` says it, and what the app resumes by itself
    asks nobody."""
    if way is None or way.run is None or way.refused or way.run.finished is None:
        return None
    run, since = way.run, timezone.now() - way.run.finished
    if since <= LONG_AGO:
        return None
    from .serializers import done_status

    issue = JiraIssue.objects.filter(project=run.project_id, key=run.issue_key).first() if run.issue_key else None
    request = None
    if run.kind == PLAN:
        from .backlog import request_of

        request = request_of(run)
    return {"ended": run.finished, "days": since.days,
            "issue_done": issue.key if issue is not None and issue.status == done_status(run.project, {}) else "",
            "request_failed": request.pk if request is not None and request.status == "failed" else None}


# --- as it starts ----------------------------------------------------------------------------------------------------------------


def end_process(found: Run, rows: list[Run] | None = None) -> str:
    """The process of ``found``, or of a run after it in its line, that lives on though the app took the run for lost: ended.
    Why the conversation can't go on, when it couldn't be ("" when nothing of it runs)."""
    for one in rows if rows is not None else [found]:
        if one.created < found.created or liveness.is_busy(one) or not liveness.process_alive(one):
            continue
        liveness.kill(one)
        if liveness.process_alive(one):
            return (f"run {one.pk}'s process still runs (pid {one.pid}), though the app lost it, and couldn't be ended: "
                    "try again in a few seconds")
    return ""


def at_start(run: Run) -> str:
    """Why ``run``, claimed and about to go on with the conversation of the one it revises, may not after all; "" when it may."""
    before = run.revises
    if run.job_id or run.attempt_id:  # its job decided that it goes on, and from which run
        return f"Claude Code has deleted the conversation of run {before.pk} from the disk" if deleted(before) \
            else end_process(before)
    rows = [one for one in line(run) if one.pk != run.pk]
    now = conversation(before, read_line(before, rows))
    if now.refused:
        return now.refused
    if now.run is None or now.run.pk != before.pk:
        return f"run {before.pk} isn't where this goes on from any more"
    return end_process(before, rows)
