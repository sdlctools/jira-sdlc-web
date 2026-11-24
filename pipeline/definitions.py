"""The Dagster code location: ``dagster dev -m pipeline.definitions``."""

from dagster import Definitions

from .sync import schedules, sync_conversations, sync_git, sync_jira, sync_jira_full

defs = Definitions(jobs=[sync_git, sync_jira, sync_jira_full, sync_conversations], schedules=schedules)
