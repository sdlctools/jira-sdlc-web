"""Liveness (JSW-19): one rule for work that died, for the six lifecycles Dagster runs.

``Run`` (a skill run), ``InstanceOp``, ``StatusCheck``, ``SetupAction``, ``Landing`` (JSW-21) and ``StoryAction``
(JSW-73) are rows a Dagster run claims (``queued`` → ``running``) and finishes. When that run dies (the worker killed, Dagster
restarted, the machine rebooted) the row would stay live for good: a run's ``claude -p`` lives on
in its own process group, can still commit and push, keeps its asks pending and blocks the
worktree; a lost op disables every button of its instance. This module notices, by one rule:

| the row | lost when |
| -- | -- |
| ``queued`` | Dagster never received its run within ``QUEUED_LOST_AFTER``, or hasn't held it for that long (``dagster_seen_at``, the sensor's ``note_held``: a run waiting in Dagster's queue is seen every tick, however long the queue, JSW-18); a ``Run`` with a ``not_before`` (a resume after the usage limit's reset, JSW-47) counts from then, not from ``created`` |
| ``running`` | no heartbeat for ``RUNNING_LOST_AFTER``: every lifecycle beats every ``HEARTBEAT_S`` while it works, through its subprocesses too (``worker_proc.beating``) |
| a ``running`` ``Run`` | also: its process is gone (``Run.pid``, matched against the run's own marker) and it hasn't beaten for ``PROCESS_GONE_AFTER`` |
| a ``cancelled`` ``Run`` with no ``finished`` | it hasn't beaten for ``RUNNING_LOST_AFTER``: the worker that should have stopped it is gone |

Silence counts only while the database was up (``database_since``): with Postgres down nobody could beat, and Dagster could
hold nothing, so the clocks of every row start again when it does.

**A run whose stream holds its end isn't lost** (``ended_unseen``): it finished, or stopped on the usage limit, whatever its
process still did, and only its worker wasn't there to record
it (the database was down just then, Dagster was stopped). The sweep ends it from its stream, as its worker would have, with
its report, outcome and cost (``setup_runs.end_unwatched``). The queue functions leave it to the sweep: that end reads GitHub.

A lost row finishes ``failed`` with the reason in ``error`` and its ``*.finished`` event (a
cancelled one keeps its status and error, and gets ``finished``; a landing whose set had merged is ``done``,
``_finish_landing``). A lost run's process group is
killed first, but only when ``/proc/<pid>/cmdline`` still names the run's own MCP config (a pid
on its own word could be anyone's by now), and by that process's start from there on (``worker_proc.kill_group``: a number
given out again meanwhile is never hit); its asks expire and its MCP config (it holds the run's
token) is removed.

**A cancelled run holds what it works in until it has finished** (``BUSY``, JSW-177): its status says cancelled at once, but its
process ends on its next beat and its end is recorded after that. Whoever asks whether a worktree is free asks that.

A ``paused`` ``Landing`` (JSW-33: it met a merge conflict and waits for its resolution) isn't live: no Dagster run
holds it, so nothing here expires it; a new landing carries it on (``core.resolutions.resume``).

**Jobs** (JSW-62): the sweep also moves every live job of the project on (``core.jobs.advance_project``): a job's run
this module finished as lost is resumed there, once. Before that it releases the project's queued runs that wait for
the usage window once a later run proved it reopened (``core.usage_limit.release_window_waits``, JSW-64).

Its jobs of version 2 move on the same way, by their own mover (``core.machine_jobs.advance_project``).

**What moves on each minute** (JSW-68: a read endpoint only reads; state moves in the worker, this sweep or a
sensor). After the lost rows, the sweep expires the project's asks past their time that their worker didn't (it stopped
stepping; ``asks.expire_due_in``), drops an instances refresh asked for and never run (``refresh_lost``: the queued
rows' rule, with ``instances.refresh_lost``), and moves on the resolutions (``core.resolutions.advance``), the
planning backlog requests (``core.backlog.advance``) and the jobs. The ``liveness`` job also ends away grants past
their end first (``core.agents.expire_away``) and records the sign-in requests nobody answered in time
(``core.login_requests.end_due``). None of these runs on a page's GET.

**Who calls it.** The queue functions (``queue_run``, ``queue_op``, ``queue_check``,
``queue_action``, ``queue_landing``) expire their own scope before deciding what is busy, and the ``liveness`` job
(``pipeline/sync.py``, every minute) sweeps every project, so dead work is cleaned up without
anything new being queued.

**The bounds.** A run beats every 10 s, waiting on an ask or not (``worker_proc.run_in_group``),
so 45 s without one is 4 missed beats; with the sweep every minute a dead run is failed within
about two minutes. ``StatusCheck`` and ``SetupAction`` gained ``heartbeat_at`` for this rule
(migration 0019) rather than a bound on their duration, so a dead check stops blocking the next
one as quickly as a dead run.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from . import worker_proc  # and the asks where they are used: they lead to the jobs, which read this module
from .events import emit
from .models import InstanceOp, Landing, Project, Run, SetupAction, StatusCheck, StoryAction

log = logging.getLogger(__name__)

HEARTBEAT_S = 10
QUEUED_LOST_AFTER = timedelta(minutes=10)
RUNNING_LOST_AFTER = timedelta(seconds=45)
PROCESS_GONE_AFTER = timedelta(seconds=30)
KILL_GRACE_S = 5.0
LIVE = ("queued", "running")
STOPPING = "still stopping"
# The runs that hold what they work in: queued, running, or cancelled with the process still ending (JSW-177).
BUSY = Q(status__in=LIVE) | Q(status="cancelled", finished__isnull=True)
# How each of ``lost``'s reasons starts: a row it finished keeps its reason in ``error``, which ``was_lost`` reads back.
LOST_RUNNING = "lost: "
NEVER_STARTED = "never started within "
NOT_HELD = "Dagster hasn't held it for "
LOST_REASONS = (LOST_RUNNING, NEVER_STARTED, NOT_HELD)


def _span(after: timedelta) -> str:
    seconds = int(after.total_seconds())
    return f"{seconds // 60} min" if seconds % 60 == 0 else f"{seconds} s"


def database_since():
    """When the database started; None when it can't say (SQLite)."""
    if connection.vendor != "postgresql":
        return None
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_postmaster_start_time()")
        return cursor.fetchone()[0]


def _silent(since, now, after: timedelta) -> bool:
    """Nothing was written since ``since`` for more than ``after``, the database up all that time."""
    return now - since > after and ((up := database_since()) is None or now - up > after)


def queued_lost(created, seen, now, after: timedelta = QUEUED_LOST_AFTER) -> str:
    """Why a queued row counts as lost ("" while it doesn't): Dagster never received its run within
    ``after``, or hasn't held it for ``after``. One waiting in Dagster's queue is seen every tick."""
    if seen is None:
        return f"{NEVER_STARTED}{_span(after)} (is Dagster running?)" if _silent(created, now, after) else ""
    if _silent(seen, now, after):
        return f"{NOT_HELD}{_span(after)} (its run ended before it started, or Dagster stopped)"
    return ""


def note_held(model, pks: list[int]) -> int:
    """The sensor found Dagster holding these rows' runs (JSW-18): their queued clock restarts."""
    if not pks:
        return 0
    return model.objects.filter(pk__in=pks, status="queued").update(dagster_seen_at=timezone.now())


def beat(model, pk: int):
    """The heartbeat of a running row: records it; False once the row is no longer running (it was
    cancelled, or found lost). A beat that can't be written raises: its worker carries on (JSW-70,
    ``worker_proc.run_in_group``), and the next beat connects again (``reconnect_if_broken``)."""
    def beat_now() -> bool:
        reconnect_if_broken()
        return model.objects.filter(pk=pk, status="running").update(heartbeat_at=timezone.now()) == 1
    return beat_now


def beat_ending(run: Run) -> None:
    """The heartbeat of a run whose process is gone and whose end is being read, a cancelled one's too: until that is
    recorded, a sweep that found it silent would finish the row without it."""
    reconnect_if_broken()
    Run.objects.filter(pk=run.pk, status__in=("running", "cancelled"), finished__isnull=True).update(
        heartbeat_at=timezone.now())


def is_busy(run: Run) -> bool:
    """``BUSY``, of a row already read."""
    return run.status in LIVE or (run.status == "cancelled" and run.finished is None)


def standing(run: Run) -> str:
    """A busy run in a word: ``queued``, ``running`` or ``still stopping``."""
    return STOPPING if run.status == "cancelled" else run.status


def reconnect_if_broken() -> None:
    """A worker holds its database connection for as long as its row lives; after a database error (Postgres
    restarted) Django leaves the connection broken until a request starts or ends, and a worker has no request. Here,
    outside a transaction, one an error broke is closed, so the next query connects again (JSW-70, R-1); one the error
    left usable is kept, as Django's own ``close_if_unusable_or_obsolete`` would."""
    if not connection.errors_occurred or connection.in_atomic_block:
        return
    if connection.is_usable():
        connection.errors_occurred = False
    else:
        connection.close()


def _quiet(row, now, after: timedelta) -> bool:
    """``row`` hasn't beaten for more than ``after``."""
    return _silent(row.heartbeat_at or row.started or row.created, now, after)


def run_marker(run: Run) -> str:
    """What the run's ``claude -p`` command line carries that no other process's does: its own MCP
    config's path (``--mcp-config runs/setup-<id>/mcp.json``)."""
    from .setup_runs import run_dir

    return str(run_dir(run) / "mcp.json")


def process_alive(run: Run) -> bool | None:
    """Whether the run's process still runs; None when it has no recorded pid."""
    if not run.pid:
        return None
    return worker_proc.is_alive(run.pid, run_marker(run))


def lost(row, now=None) -> str:
    """Why a live row counts as lost ("" while it doesn't, or when it isn't live): the module's table."""
    now = now or timezone.now()
    if row.status == "queued":
        since = row.created
        if (not_before := getattr(row, "not_before", None)) is not None:  # it waits for the reset (JSW-47)
            if now < not_before:
                return ""
            since = max(since, not_before)
        return queued_lost(since, row.dagster_seen_at, now)
    if row.status != "running":
        return ""
    if _quiet(row, now, RUNNING_LOST_AFTER):
        return f"{LOST_RUNNING}no heartbeat for {_span(RUNNING_LOST_AFTER)} (its Dagster run died?)"
    if isinstance(row, Run) and _quiet(row, now, PROCESS_GONE_AFTER) and process_alive(row) is False:
        return f"{LOST_RUNNING}its process is gone and its Dagster run stopped answering"
    return ""


def was_lost(row) -> bool:
    """Whether this module finished ``row`` as lost: failed with one of ``lost``'s reasons, while it was queued (it never
    started, or Dagster stopped holding it) or running (no heartbeat, its process gone). A cancel it finished keeps its
    status, so it is a cancel, not this."""
    return row.status == "failed" and (row.error or "").startswith(LOST_REASONS)


def unfinished_cancel(run: Run, now=None) -> bool:
    """A run cancelled while it ran whose worker never stopped it (it would have, within a beat)."""
    now = now or timezone.now()
    return run.status == "cancelled" and run.finished is None and _quiet(run, now, RUNNING_LOST_AFTER)


def ended_unseen(run: Run) -> bool:
    """A run its worker no longer beats (``lost``'s rule) whose stream holds its end: it finished, unseen."""
    from .run_activity import ended, limit_stop
    from .setup_runs import run_dir

    if run.status != "running" or not lost(run):
        return False
    stream = run_dir(run) / "stream.jsonl"
    return ended(stream) or limit_stop(stream) is not None


def kill(run: Run) -> bool:
    """Kill the run's process group, when its pid still names the run's own process; whether it did."""
    start = worker_proc.own_start(run.pid, run_marker(run)) if run.pid else None
    if start is None:
        return False
    return worker_proc.kill_group(run.pid, start=start, grace_s=KILL_GRACE_S)


# --- finishing a lost row ------------------------------------------------------------------------


def _finish_run(pk: int) -> str | None:
    from . import asks
    from .setup_runs import event, run_dir

    with transaction.atomic():
        # ``of``: a row's order joins its project, whose row an event of any other act needs at its commit (JSW-177).
        run = Run.objects.select_for_update(of=("self",)).filter(pk=pk).first()
        if run is None:
            return None
        now = timezone.now()
        reason = lost(run, now)
        if (not reason and not unfinished_cancel(run, now)) or ended_unseen(run):
            return None
        killed = kill(run)
        (run_dir(run) / "mcp.json").unlink(missing_ok=True)  # it holds the run's token
        asks.expire_for_run(run.pk, "run lost" if reason else "run cancelled")
        if reason:
            run.status, run.error = "failed", reason
        run.finished = timezone.now()
        run.save(update_fields=["status", "error", "finished"])
        emit(event(run, "finished"), run, {"status": run.status, "error": run.error, "lost": True, "killed": killed})
    return reason or "cancelled"


def _finish_simple(model, event: str, extra):
    def finish(pk: int) -> str | None:
        with transaction.atomic():
            row = model.objects.select_for_update(of=("self",)).filter(pk=pk).first()  # as in _finish_run
            if row is None or not (reason := lost(row)):
                return None
            row.status, row.finished, row.error = "failed", timezone.now(), reason
            row.save(update_fields=["status", "finished", "error"])
            emit(event, row, {**extra(row), "status": "failed", "error": reason, "lost": True})
        return reason
    return finish


_finish_op_row = _finish_simple(InstanceOp, "instance_op.finished", lambda op: {"action": op.action})


def _finish_op(pk: int) -> str | None:
    """A lost op finished as any row; a job environment's then tells its job (JSW-101, review 3: a make lost after its
    job was cancelled left what it had started running)."""
    reason = _finish_op_row(pk)
    if reason:
        op = InstanceOp.objects.select_related("instance").filter(pk=pk).first()
        if op is not None and op.instance.kind == "job":
            from .jobs import env_op_ended

            env_op_ended(op.instance, op)
    return reason


def _finish_landing(pk: int) -> str | None:
    """A lost landing ends as ``landing.lost_end`` reads it (item 1018): ``done`` when its set has merged, else ``failed``
    with ``lost``'s reason first and which PRs merged. A worker that died in its merge call said nothing of what it had
    merged, so GitHub is asked first: outside the transaction, the row then locked and judged again."""
    from .landing import lost_end

    row = Landing.objects.select_related("project").filter(pk=pk).first()
    if row is None or not (reason := lost(row)):
        return None
    end = lost_end(row, reason)
    with transaction.atomic():
        row = Landing.objects.select_for_update().filter(pk=pk).first()
        if row is None or not lost(row):  # finished meanwhile, or its worker beats again
            return None
        row.finished = timezone.now()
        row.status, row.error, row.steps, row.merged = end["status"], end["error"], end["steps"], end["merged"]
        row.save(update_fields=["status", "finished", "error", "steps", "merged"])
        emit("landing.finished", row, {"key": row.issue_key, "status": row.status, "error": row.error,
                                       "merged": row.merged, "lost": True})
    return reason


FINISH = {
    Run: _finish_run,
    InstanceOp: _finish_op,
    StatusCheck: _finish_simple(StatusCheck, "statuscheck.finished", lambda check: {}),
    SetupAction: _finish_simple(SetupAction, "setup_action.finished", lambda action: {"kind": action.kind}),
    Landing: _finish_landing,
    StoryAction: _finish_simple(StoryAction, "story_action.finished",
                                lambda action: {"key": action.issue_key, "kind": action.kind, "target": action.target}),
}


def expire(rows) -> dict[int, str]:
    """Finish every lost row of ``rows`` (a queryset of one of the six models); ``{pk: reason}``.

    Each row is locked and judged again before it is touched, so a queue function and the sweep
    racing on one row finish it once. A lost landing is read again first (``_finish_landing``: the plugin and gh run), so
    never expire landings inside a transaction."""
    model = rows.model
    candidates = rows.filter(status__in=LIVE)
    if model is Run:
        candidates = rows.filter(status__in=(*LIVE, "cancelled"), finished__isnull=True)
    done = {}
    for pk in list(candidates.values_list("pk", flat=True)):
        reason = FINISH[model](pk)
        if reason:
            done[pk] = reason
    return done


def end_unseen(project: Project) -> list[int]:
    """The runs of ``project`` that finished with nobody to record it (``ended_unseen``), ended from their streams; a
    process that lingers after its result is killed first. The sweep's, one at a time."""
    from .setup_runs import end_unwatched

    done = []
    for run in project.runs.filter(status="running"):
        if not ended_unseen(run):
            continue
        kill(run)
        try:
            end_unwatched(run.pk)
            done.append(run.pk)
        except Exception:  # noqa: BLE001 - still running, its end still in its stream: the next sweep's
            log.exception("run %s: its end couldn't be recorded", run.pk)
    return done


# --- an instance's copied database (JSW-27) ----------------------------------------------------------


COPIED_LIVE = "copied from the main database while live, not run in this instance"
# The table ./stack's copy_main_db creates in an instance's database next to the restored copy: the copy's live work is
# still to be failed. Only a fresh copy has it (never the main database), and fail_copied_live drops it.
COPIED_MARKER = "jsw_copied_live_todo"
FINISHED_EVENT = {InstanceOp: "instance_op.finished", StatusCheck: "statuscheck.finished",
                  SetupAction: "setup_action.finished", Landing: "landing.finished",
                  StoryAction: "story_action.finished"}


class NotACopy(Exception):
    """``fail_copied_live`` on a database without ``COPIED_MARKER``: nothing was changed."""


def fail_copied_live() -> dict[str, int]:
    """An instance's first start (``./stack``'s copy step): the work its copy of the main database holds as live is
    the main app's, never this instance's, so it is failed here at once, ``COPIED_LIVE`` its error, rather than
    found lost by the sweep later. A ``cancelled`` run with no ``finished`` gets one. The copy's pending asks expire.

    It runs only on a database that holds ``COPIED_MARKER``, and drops it in the same transaction as the updates, so
    a second call, or a call on the main database (which never has it), raises ``NotACopy`` and changes nothing. That
    guard matters: it kills nothing itself, but on the database the live work's own workers beat, failing a row kills
    its work (``beat`` returns False once the row isn't ``running``, and a skill run's worker then kills its
    ``claude -p`` group). Nothing dies of it only in an instance's copy, whose live rows' workers are the main app's,
    beating the main database. ``{model name: rows}``."""
    from django.db import connection

    from . import asks
    from .setup_runs import event

    now, done, events = timezone.now(), {}, []
    with transaction.atomic():
        with connection.cursor() as cursor:
            if COPIED_MARKER not in connection.introspection.table_names(cursor):
                raise NotACopy("this database isn't an instance's fresh copy of the main one: nothing changed")
            cursor.execute(f'DROP TABLE "{COPIED_MARKER}"')  # first: a concurrent call waits on it, then fails
        for model in (Run, InstanceOp, StatusCheck, SetupAction, Landing, StoryAction):
            rows = list(model.objects.select_for_update().filter(status__in=LIVE))
            for row in rows:
                row.status, row.finished, row.error = "failed", now, COPIED_LIVE
                row.save(update_fields=["status", "finished", "error"])
            if model is Run:
                cancelled = list(Run.objects.select_for_update().filter(status="cancelled", finished__isnull=True))
                for run in cancelled:
                    run.finished, run.error = now, run.error or COPIED_LIVE
                    run.save(update_fields=["finished", "error"])
                for run in [*rows, *cancelled]:
                    asks.expire_for_run(run.pk, "copied while live")
                rows += cancelled
            done[model.__name__] = len(rows)
            for row in rows:
                kind = event(row, "finished") if model is Run else FINISHED_EVENT[model]
                events.append((kind, row, {"status": row.status, "error": row.error, "copied": True}))
        for kind, row, payload in events:
            emit(kind, row, payload)
    return done


# The lifecycles a Dagster restart would lose (JSW-97): every one above but ``StatusCheck``, whose job kind
# (``statuscheck``) is safe to interrupt (``pipeline/busy.py``'s ``SAFE_KINDS``).
RESTART_LOSES = (Run, InstanceOp, SetupAction, Landing, StoryAction)


def _work_label(row) -> str:
    status = "cancelled, stopping" if row.status == "cancelled" else row.status
    if isinstance(row, Run):
        return f"run {row.pk} ({' '.join(filter(None, (row.kind, row.issue_key)))}, {status})"
    if isinstance(row, InstanceOp):
        return f"instance op {row.pk} ({row.action}, {status})"
    if isinstance(row, SetupAction):
        return f"setup action {row.pk} ({row.kind}, {status})"
    if isinstance(row, Landing):
        return f"landing {row.pk} ({row.issue_key}, {status})"
    return f"story action {row.pk} ({row.kind} {row.target}, {status})"


def live_work() -> list[tuple[str, int, str]]:
    """What a Dagster restart would lose of the app's own rows (JSW-97, ``python -m pipeline.busy``): each
    ``RESTART_LOSES`` row that is queued or running (one the sensor asked Dagster for and its process hasn't claimed
    yet included), and a cancelled run still stopping (no ``finished``); never one that is lost already, its worker gone
    and only the sweep yet to finish it. ``[(model name, pk, label)]``, oldest first within a model. Only reads."""
    work = []
    for model in RESTART_LOSES:
        rows = model.objects.filter(status__in=LIVE)
        if model is Run:
            rows = Run.objects.filter(BUSY)
        work += [(model.__name__, row.pk, _work_label(row)) for row in rows.order_by("pk")
                 if not lost(row) and not (model is Run and unfinished_cancel(row))]
    return work


def refresh_lost(project: Project, now=None) -> str:
    """Why the instances refresh ``project`` asked for counts as lost ("" while it doesn't, or none waits): the queued
    row's rule, Dagster never ran it within ``QUEUED_LOST_AFTER`` (the sensor launches one per request)."""
    asked = project.instances_requested_at
    if asked is None or (project.instances_synced_at is not None and project.instances_synced_at >= asked):
        return ""
    return queued_lost(asked, None, now or timezone.now())


def _give_up_refresh(project: Project) -> str:
    """A lost refresh request is dropped, with its event (``instances.refresh_lost``): a new one may be asked."""
    with transaction.atomic():
        row = Project.objects.select_for_update().get(pk=project.pk)
        if not (reason := refresh_lost(row)):
            return ""
        asked = row.instances_requested_at
        row.instances_requested_at = None
        row.save(update_fields=["instances_requested_at"])
        emit("instances.refresh_lost", row, {"asked": asked.isoformat(), "error": reason})
    project.instances_requested_at = None
    return reason


def sweep(project: Project) -> dict:
    """Every lost row of ``project``'s six lifecycles finished (the ``liveness`` job, per project), then what moves on
    each minute (JSW-68: here, never on a read).

    A lost op may have left its instance other than the row says (a start that got halfway): the
    project's instances are read again. A refresh asked for and never run is dropped (``refresh_lost``)."""
    from . import asks
    from .instances import request_refresh

    found = {
        "ended": end_unseen(project),
        "runs": expire(project.runs.all()),
        "ops": expire(InstanceOp.objects.filter(instance__project=project)),
        "checks": expire(project.status_checks.all()),
        "actions": expire(project.setup_actions.all()),
        "landings": expire(project.landings.all()),
        "story_actions": expire(project.story_actions.all()),  # JSW-73
        # An ask past its time whose worker didn't expire it (it stopped stepping): its run still told within the minute.
        "asks": asks.expire_due_in(project),
    }
    if _give_up_refresh(project):
        found["refresh"] = [project.pk]
    if found["ops"]:
        request_refresh(project, by="liveness")
    # A resolution's review that couldn't start yet is queued, and one whose run was lost (now, or unseen) fails
    # (JSW-33). Each minute, whether or not this sweep found a lost run (JSW-68: the instance sync no longer does it).
    from .resolutions import advance

    advance(project)
    # A planning backlog request whose assigner run ended unseen (lost now, or while the app was down) moves (JSW-35).
    from .backlog import advance as backlog_advance

    backlog_advance(project)
    # A queued run waiting for the usage window goes once a later run proved it reopened (JSW-64).
    from .jobs import advance_project
    from .usage_limit import release_window_waits

    if released := release_window_waits(project):
        found["released"] = released
    # A job moves on from its recorded state (JSW-62): a lost node resumed, a step due queued, after a restart too.

    if moved := advance_project(project):
        found["jobs"] = moved
    # So does a job of version 2: an event that waits, an agent whose end nobody told of.
    from .machine_jobs import advance_project as advance_machine_jobs

    if moved := advance_machine_jobs(project):
        found["machine_jobs"] = moved
    return {kind: sorted(pks) for kind, pks in found.items() if pks}
