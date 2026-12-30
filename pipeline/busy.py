"""Whether restarting Dagster now would kill work (JSW-97): ``python -m pipeline.busy``, which ``./stack`` runs, with the
Dagster home and the env file Dagster gets, before ``restart dagster|all`` (and so the workspace's ``./stack update``)
stops Dagster. The one busy check: both stacks use it, through ``restart``.

A restart kills Dagster's process group, its run workers with it. What that loses is

- **a Dagster run that isn't of a safe kind** (``SAFE_KINDS``: the syncs, the liveness sweep, the onboarding checks,
  the stations' pulls, every one of them idempotent and run again by its schedule or sensor; a pull stores a page only
  when it is complete), in any state from the sensor's request to its end: ``QUEUED``, ``NOT_STARTED``, ``STARTING``,
  ``STARTED`` or ``CANCELING``. A kind not in ``SAFE_KINDS``, a kind added later or a run with none counts as busy,
  the safe side; one whose worker process is gone (``dead_runs.worker_gone``) has nothing left to kill and doesn't
  count; ``BUSY_KINDS`` names the known ones so that ``pipeline/tests/test_busy.py`` can check every job's
  kind is classified;
- **an app row a Dagster run claims and a restart would lose** (``core.liveness.live_work``: skill runs, instance
  ops, setup and story actions, landings), queued or running, so one the sensor asked for and no process holds yet
  is seen too.

Prints one line, and exits by it: ``idle: …`` 0, ``busy: <what runs, each named>`` 3, ``unknown: <why>`` 4 (the
Dagster home has no ``dagster.yaml``, Postgres is down, a query fails: never read as idle). ``./stack`` reads any
other exit (a crash before ``main``) as unknown too.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dagster import DagsterInstance, DagsterRunStatus, RunsFilter

from .dead_runs import worker_gone
from .setup import (
    INSTANCE_OP_KEY,
    LANDING_KEY,
    RUN_KEY_TAG,
    SETUP_ACTION_KEY,
    SETUP_RUN_KEY,
    STORY_ACTION_KEY,
    row_of,
    setup_run_key,
)

KIND_TAG = "jsw/kind"
# Safe to interrupt: a restart loses nothing a later run doesn't redo. Every other kind counts as busy.
SAFE_KINDS = frozenset({"sync-git", "sync-jira", "sync-conversations", "sync-instances", "sync-project", "liveness",
                        "statuscheck", "station-sync"})
# Busy: the kinds a restart would kill mid-work. Listed only so a new job's kind is classified on purpose
# (pipeline/tests/test_busy.py); a kind in neither list counts as busy anyway.
BUSY_KINDS = frozenset({"setup-run", "setup-action", "story-action", "instance-op", "landing"})
# From the sensor's request to the end: a run Dagster holds that isn't finished.
COUNTED = (DagsterRunStatus.QUEUED, DagsterRunStatus.NOT_STARTED, DagsterRunStatus.STARTING,
           DagsterRunStatus.STARTED, DagsterRunStatus.CANCELING)
# An app row's Dagster run key (pipeline/setup.py's sensor), so a row and its run are named once.
ROW_KEYS = {"Run": SETUP_RUN_KEY, "InstanceOp": INSTANCE_OP_KEY, "SetupAction": SETUP_ACTION_KEY,
            "Landing": LANDING_KEY, "StoryAction": STORY_ACTION_KEY}

IDLE, BUSY, UNKNOWN = 0, 3, 4


def dagster_runs(instance: DagsterInstance) -> list[tuple[str | None, str | None, str, str]]:
    """The unfinished Dagster runs, less those whose worker is gone: ``[(kind, run key, run id, status)]``."""
    return [(run.tags.get(KIND_TAG), run.tags.get(RUN_KEY_TAG), run.run_id, run.status.value)
            for run in instance.get_runs(filters=RunsFilter(statuses=list(COUNTED))) if worker_gone(instance, run) is None]


def _row_key(key: str | None) -> str | None:
    """A run's key as its row's: a skill run asked for again (``setup-run-7-2``) is still row 7's."""
    row = row_of(key or "", SETUP_RUN_KEY)
    return setup_run_key(row[0]) if row is not None else key


def verdict(runs, work) -> tuple[int, str]:
    """``(exit code, line)`` from ``dagster_runs``'s runs and ``core.liveness.live_work``'s rows."""
    safe: dict[str, int] = {}
    busy: list[str] = []
    rows = {f"{ROW_KEYS.get(model, model)}{pk}": label for model, pk, label in work}
    for kind, key, run_id, status in runs:
        if kind in SAFE_KINDS:
            safe[kind] = safe.get(kind, 0) + 1
            continue
        dagster = f"in Dagster run {run_id[:8]} ({status})"
        name = rows.pop(_row_key(key), None) or key or kind or "a run with no jsw/kind"
        busy.append(f"{name} {dagster}")
    busy += rows.values()  # rows whose run Dagster doesn't hold (yet, or any more)
    if busy:
        return BUSY, f"busy: {len(busy)} would be killed: " + "; ".join(busy)
    said = "idle: nothing a restart would kill"
    if safe:
        said += " (only safe kinds run: " + ", ".join(f"{kind} ×{n}" for kind, n in sorted(safe.items())) + ")"
    return IDLE, said


def app_work() -> list[tuple[str, int, str]]:
    """``core.liveness.live_work``, in the app's database (the env file's)."""
    from . import django_env

    django_env.setup()
    from core.liveness import live_work

    return live_work()


def read(work=app_work) -> tuple[int, str]:
    home = os.environ.get("DAGSTER_HOME", "")
    if not home or not (Path(home) / "dagster.yaml").is_file():
        # Without its dagster.yaml DagsterInstance.get() would read an empty SQLite store: idle, wrongly.
        return UNKNOWN, f"unknown: no dagster.yaml in the Dagster home ({home or 'DAGSTER_HOME unset'})"
    try:
        with DagsterInstance.get() as instance:
            runs = dagster_runs(instance)
        rows = work()
    except Exception as e:  # noqa: BLE001 — anything unreadable is unknown, never idle
        first = (str(e).strip().splitlines() or [""])[0]
        return UNKNOWN, f"unknown: can't read what runs ({type(e).__name__}: {first[:200]})"
    return verdict(runs, rows)


def main() -> int:
    code, said = read()
    print(said)
    return code


if __name__ == "__main__":
    sys.exit(main())
