"""Sync jobs: the read model follows git, Jira and the assistants' transcripts.

Each op only calls a ``core`` sync function per project; it never writes rows itself. One
project's failure (a checkout gone, Jira refusing) is logged and the others carry on; the run
fails at the end if any project failed, so the Dagster UI shows it.

| job | schedule | what |
| -- | -- | -- |
| ``sync_git`` | every 15 min | commits, branches, worktrees (``core.git_sync``) |
| ``sync_jira`` | every 15 min | issues updated since the last sync (``core.jira_sync``) |
| ``sync_jira_full`` | 03:30 daily | every issue; drops what Jira no longer has |
| ``sync_conversations`` | every 15 min | new or grown Claude Code transcripts (``core.conversation_sync``), then the Muse Code store (``core.muse_sync``) |
| ``sync_instances`` | every 15 min, after ``sync_git`` | each issue worktree's instance: N, owner, ``./stack status`` (``core.instances``) |
"""

from dagster import DefaultScheduleStatus, Failure, OpExecutionContext, ScheduleDefinition, job, op

from . import django_env


def _each_project(context: OpExecutionContext, sync, errors: tuple[type[Exception], ...], **kwargs) -> dict:
    from core.models import Project

    results, failed = {}, []
    for project in Project.objects.order_by("slug"):
        try:
            results[project.slug] = sync(project, **kwargs)
        except errors as exc:
            context.log.warning(f"{project.slug}: {exc}")
            results[project.slug] = {"error": str(exc)}
            failed.append(project.slug)
    context.log.info(str(results))
    if failed:
        raise Failure(f"{len(failed)} project(s) failed: {', '.join(failed)}", metadata={"results": str(results)})
    return results


@op
def sync_git_all(context: OpExecutionContext) -> dict:
    django_env.setup()
    from core.git_sync import GitError, sync_project_git

    return _each_project(context, sync_project_git, (GitError,))


@op(config_schema={"full": bool})
def sync_jira_all(context: OpExecutionContext) -> dict:
    django_env.setup()
    from core.jira_sync import JiraError, sync_project_jira

    return _each_project(context, sync_project_jira, (JiraError,), full=context.op_config["full"])


@op
def sync_conversations_all(context: OpExecutionContext) -> dict:
    """Claude Code per project (each has its own folders), then the Muse store once (one tree for all)."""
    django_env.setup()
    from core.conversation_sync import sync_project_conversations
    from core.muse_sync import sync_muse_conversations

    claude = _each_project(context, sync_project_conversations, (OSError,))
    muse = sync_muse_conversations()
    context.log.info(f"muse: {muse}")
    return {"claude-code": claude, "muse-code": muse}


@op
def sync_instances_all(context: OpExecutionContext) -> dict:
    django_env.setup()
    from core.instances import InstanceSyncError, sync_project_instances

    return _each_project(context, sync_project_instances, (InstanceSyncError, OSError))


@job(tags={"jsw/kind": "sync-git"})
def sync_git():
    sync_git_all()


@job(tags={"jsw/kind": "sync-jira"}, config={"ops": {"sync_jira_all": {"config": {"full": False}}}})
def sync_jira():
    sync_jira_all()


@job(tags={"jsw/kind": "sync-jira"}, config={"ops": {"sync_jira_all": {"config": {"full": True}}}})
def sync_jira_full():
    sync_jira_all()


@job(tags={"jsw/kind": "sync-conversations"})
def sync_conversations():
    sync_conversations_all()


@job(tags={"jsw/kind": "sync-instances"})
def sync_instances():
    sync_instances_all()


# Running from the start (the read model follows the projects without anyone switching it on),
# staggered so no two start in the same minute.
_ON = DefaultScheduleStatus.RUNNING
schedules = [
    ScheduleDefinition(job=sync_git, cron_schedule="*/15 * * * *", default_status=_ON),
    ScheduleDefinition(job=sync_jira, cron_schedule="5-59/15 * * * *", default_status=_ON),
    ScheduleDefinition(job=sync_jira_full, cron_schedule="30 3 * * *", default_status=_ON),
    ScheduleDefinition(job=sync_conversations, cron_schedule="10-59/15 * * * *", default_status=_ON),
    # Two minutes after sync_git, so new worktrees have their rows.
    ScheduleDefinition(job=sync_instances, cron_schedule="2-59/15 * * * *", default_status=_ON),
]
