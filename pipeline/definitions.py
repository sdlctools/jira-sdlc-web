"""The Dagster code location: ``dagster dev -m pipeline.definitions``."""

from dagster import Definitions

from .setup import (
    instance_op,
    landing,
    setup_action,
    setup_queue,
    setup_run,
    statuscheck,
    story_action,
    sync_instances_project,
    sync_project,
)
from .stations import station_pulls, station_sync
from .sync import liveness, schedules, sync_conversations, sync_git, sync_instances, sync_jira, sync_jira_full

defs = Definitions(
    jobs=[sync_git, sync_jira, sync_jira_full, sync_conversations, sync_instances, statuscheck, sync_project,
          setup_action, setup_run, sync_instances_project, instance_op, landing, story_action, liveness,
          station_sync],
    schedules=schedules,
    sensors=[setup_queue, station_pulls],
)
