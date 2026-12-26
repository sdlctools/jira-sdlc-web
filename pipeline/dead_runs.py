"""Dagster runs whose worker is gone: failed, before Dagster starts and while it runs.

**Left for dead by a stop** (JSW-27): ``python -m pipeline.dead_runs``, which ``./stack`` runs just before it
launches ``dagster dev`` (``start`` and ``restart``), with the Dagster home and the env file Dagster gets.

A stop (``./stack stop`` or ``restart``, a reboot) kills Dagster's process group, its run workers with it, and leaves
their runs ``STARTED`` (or ``STARTING``, ``CANCELING``) for good: ``run_monitoring`` (``pipeline/dagster.yaml``) only
catches a run that never starts, and the default run launcher can't check a worker's health. Each one-at-a-time kind
(``jsw/kind`` ``liveness``, the syncs, ``statuscheck``, ``setup-action``) then queues behind its dead run, the
liveness sweep never runs again, and nothing marks the app's rows lost.

So, while no Dagster runs yet (before the daemon takes a run), every run in one of those states whose worker process
is gone is marked failed, with a reason that says so; the app's own rows then follow through ``core.liveness`` (no
heartbeat). The worker's pid is the one its ``Started process for run (pid: N).`` event gives (``dagster._grpc.impl``);
it is gone unless ``/proc`` shows a live (not zombie) process of that pid whose command line names
``multiprocessing`` (the worker is a spawn child of the code server) or ``dagster``. A pid reused by another program
is gone; one reused by another Dagster worker counts as live and is left alone, the safe side. A run with no such
event has no worker: what would have started it stopped with Dagster. Prints how many it marked (and their ids) on one line; exit 0 even when there were none.

**While Dagster runs**: the ``dead_workers`` sensor, every 30 s, for a worker that died with the database down. Neither it
nor Dagster's code server could write that it ended, and the server's thread that watches the workers ends at its first
database error, so nothing in Dagster would ever say so: the run would hold its slots (its checkout's, its kind's, the
sweep's own) until a restart. Here only a worker known to be gone counts: a run with no worker yet is being started. A
sensor, not the liveness sweep, which is itself a run that may be the dead one. A skill run ``core.liveness`` finds lost has
its Dagster run ended by this, or, its worker alive after all, by that worker's next beat.
"""

from __future__ import annotations

import re
import sys

from dagster import (
    DagsterEventType,
    DagsterInstance,
    DagsterRun,
    DagsterRunStatus,
    DefaultSensorStatus,
    RunsFilter,
    SensorEvaluationContext,
    SkipReason,
    sensor,
)

STUCK = (DagsterRunStatus.STARTED, DagsterRunStatus.STARTING, DagsterRunStatus.CANCELING)
STARTED_RE = re.compile(r"^Started process for run \(pid: (\d+)\)")
MARKERS = (b"multiprocessing", b"dagster")


def worker_pid(instance: DagsterInstance, run_id: str) -> int | None:
    """The run worker's pid, from its ``Started process for run`` engine event (the last one); None without one."""
    pid = None
    for entry in instance.all_logs(run_id, of_type=DagsterEventType.ENGINE_EVENT):
        if m := STARTED_RE.match(entry.message or entry.user_message or ""):
            pid = int(m.group(1))
    return pid


def worker_alive(pid: int, proc: str = "/proc") -> bool:
    """A live process of ``pid`` that is a Dagster worker by its command line (the module's rule)."""
    if pid <= 0:
        return False
    try:
        with open(f"{proc}/{pid}/stat", encoding="utf-8") as f:
            stat = f.read()
        with open(f"{proc}/{pid}/cmdline", "rb") as f:
            cmdline = f.read()
    except OSError:
        return False
    fields = stat[stat.rfind(")") + 2:].split()
    if not fields or fields[0] in ("Z", "X"):
        return False
    return any(marker in cmdline for marker in MARKERS)


def worker_gone(instance: DagsterInstance, run: DagsterRun) -> int | None:
    """The pid of ``run``'s worker when it had one and it is gone; None while it lives, or before it has one."""
    if run.status not in STUCK:
        return None
    pid = worker_pid(instance, run.run_id)
    return pid if pid is not None and not worker_alive(pid) else None


def fail_gone(instance: DagsterInstance) -> list[str]:
    """The runs whose worker is gone, failed (their ids), while Dagster runs."""
    failed = []
    for run in instance.get_runs(filters=RunsFilter(statuses=list(STUCK))):
        pid = worker_gone(instance, run)
        # Read again: one that ended meanwhile wrote so before its worker went.
        if pid is None or (now := instance.get_run_by_id(run.run_id)) is None or now.status not in STUCK:
            continue
        instance.report_run_failed(now, message=f"Marked failed by the dead_workers sensor: its run worker (pid {pid}) is "
                                                "gone, and it couldn't say how it ended (was the database down?).")
        failed.append(run.run_id)
    return failed


@sensor(minimum_interval_seconds=30, default_status=DefaultSensorStatus.RUNNING)
def dead_workers(context: SensorEvaluationContext):
    """Ends the runs whose worker is gone; it launches none."""
    failed = fail_gone(context.instance)
    if failed:
        context.log.warning(f"their workers were gone, marked failed: {', '.join(failed)}")
    return SkipReason(f"{len(failed)} run(s) whose worker was gone marked failed" if failed else "every run has its worker")


def reason(pid: int | None) -> str:
    if pid is None:
        return ("Marked failed when Dagster started (./stack): it had no run worker, and what would have started it "
                "stopped with Dagster.")
    return f"Marked failed when Dagster started (./stack): its run worker (pid {pid}) is gone; Dagster stopped while it ran."


def fail_dead_runs(instance: DagsterInstance) -> tuple[list[str], list[str]]:
    """``(failed run ids, kept run ids)``: the stuck runs whose worker is gone are failed, the others kept."""
    failed, kept = [], []
    for run in instance.get_runs(filters=RunsFilter(statuses=list(STUCK))):
        pid = worker_pid(instance, run.run_id)
        if pid is not None and worker_alive(pid):
            kept.append(run.run_id)
            continue
        instance.report_run_failed(run, message=reason(pid))
        failed.append(run.run_id)
    return failed, kept


def main() -> int:
    with DagsterInstance.get() as instance:
        failed, kept = fail_dead_runs(instance)
    said = f"{len(failed)} run(s) left started with no worker marked failed"
    if failed:
        said += f" ({', '.join(run_id[:8] for run_id in failed)})"
    if kept:
        said += f"; {len(kept)} with a live worker left running"
    print(said)
    return 0


if __name__ == "__main__":
    sys.exit(main())
