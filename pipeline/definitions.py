"""The Dagster code location: ``dagster dev -m pipeline.definitions``.

The main app's Dagster defines every job and sensor. An instance's (``JSW_INSTANCE`` set: only ``./stack`` writes it,
into the instance's own env file) only syncs (JSW-126): its Definitions hold the read-only syncs into its own database
(git, Jira, conversations, instances, the stations' pulls, liveness on its own rows) and ``sync_queue``, and none of
the acting jobs (``setup.ACTING_JOBS``: checks, setup steps, story steps, skill runs, instance ops, landings) nor their
sensor, ``setup_queue``. Never defined, so nothing the copied database holds is ever launched. Both have ``dead_workers``
(``pipeline/dead_runs.py``), which only ends runs.
"""

import os

from dagster import Definitions

from .dead_runs import dead_workers
from .setup import ACTING_JOBS, SYNC_JOBS, setup_queue, sync_queue
from .stations import station_pulls, station_sync
from .sync import liveness, schedules, sync_conversations, sync_git, sync_instances, sync_jira, sync_jira_full

SYNCS = [sync_git, sync_jira, sync_jira_full, sync_conversations, sync_instances, *SYNC_JOBS, liveness, station_sync]


def is_instance(environ=os.environ) -> bool:
    """Whether this Dagster is an instance's, read as ``settings.JSW_INSTANCE`` is (the process's environment)."""
    return bool(environ.get("JSW_INSTANCE", "").strip())


def build(instance: bool) -> Definitions:
    """The main app's Definitions, or (``instance``) an instance's: the syncs only."""
    if instance:
        return Definitions(jobs=SYNCS, schedules=schedules, sensors=[sync_queue, station_pulls, dead_workers])
    return Definitions(jobs=[*SYNCS, *ACTING_JOBS], schedules=schedules,
                       sensors=[sync_queue, setup_queue, station_pulls, dead_workers])


defs = build(is_instance())
