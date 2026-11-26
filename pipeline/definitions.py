"""The Dagster code location: ``dagster dev -m pipeline.definitions``."""

from dagster import Definitions

from .setup import setup_action, setup_queue, setup_run, statuscheck, sync_instances_project, sync_project
from .sync import schedules, sync_conversations, sync_git, sync_instances, sync_jira, sync_jira_full

defs = Definitions(
    jobs=[sync_git, sync_jira, sync_jira_full, sync_conversations, sync_instances, statuscheck, sync_project,
          setup_action, setup_run, sync_instances_project],
    schedules=schedules,
    sensors=[setup_queue],
)
