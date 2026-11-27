"""Dagster runs left for dead by a stop (JSW-27): ``python -m pipeline.dead_runs``, which ``./stack`` runs just before it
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
event has no worker: what would have started it stopped with Dagster.

Prints how many it marked (and their ids) on one line; exit 0 even when there were none.
"""

from __future__ import annotations

import re
import sys

from dagster import DagsterEventType, DagsterInstance, DagsterRunStatus, RunsFilter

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
