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
| ``sync_instances`` | every 15 min, after ``sync_git`` | each issue worktree's instance: N, owner, ``./stack status`` (``core.instances``), then the story machine read for every tracked issue not merged yet and each story among them (``core.machine.read_project``, JSW-92); beside it, the hub's stations checked (``core.stations.check_all``, JSW-45) |
| ``liveness`` | every minute, skipped while one is still in progress | away grants past their end switched off (``core.agents.expire_away``), sign-in requests past their time recorded as ended (``core.login_requests.end_due``); then per project the lost runs, ops, checks and actions finished (``core.liveness.sweep``): work that died is cleaned up without anything new being queued, and what only moves on each minute moves (asks past their time, a lost refresh request, resolutions, backlog requests, jobs; JSW-68: never on a read) |

The liveness sweep is one of a kind like the syncs (``pipeline/dagster.yaml``), outside the skill
runs' cap; its schedule skips a tick while a sweep is queued or running, so sweeps never pile up.
"""

from dagster import (
    DagsterRunStatus,
    DefaultScheduleStatus,
    Failure,
    OpExecutionContext,
    RunRequest,
    RunsFilter,
    ScheduleDefinition,
    ScheduleEvaluationContext,
    SkipReason,
    job,
    op,
    schedule,
)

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


@op
def read_stories_all(context: OpExecutionContext, _instances: dict) -> dict:
    """After the instances: the story machine read again for every tracked issue not merged yet, and each story among
    them (JSW-92, ``core.machine.read_project``): a PR opened, a verdict, a merge done by hand show within the sync's
    period, and what the machine asks for is queued."""
    django_env.setup()
    from core.machine import read_project

    return _each_project(context, read_project, (OSError,))


@op
def check_stations_all(context: OpExecutionContext) -> dict:
    """The hub's stations (JSW-45): each one's handshake, health, token expiry and live runs, recorded on its row."""
    django_env.setup()
    from core.stations import check_all

    results = check_all(by="schedule")
    context.log.info(str(results))
    return results


@op
def sweep_liveness_all(context: OpExecutionContext) -> dict:
    django_env.setup()
    from core.agents import expire_away
    from core.liveness import sweep
    from core.login_requests import end_due

    expire_away()  # an away mode past its end is switched off, with its event (JSW-55)
    end_due()  # a sign-in request nobody answered in time is recorded as ended (backlog item 49)
    return _each_project(context, sweep, (OSError,))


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
    read_stories_all(sync_instances_all())
    check_stations_all()


@job(tags={"jsw/kind": "liveness"})
def liveness():
    sweep_liveness_all()


# A sweep Dagster holds and hasn't finished: the next tick is skipped rather than queued behind it.
SWEEP_IN_PROGRESS = [DagsterRunStatus.NOT_STARTED, DagsterRunStatus.QUEUED, DagsterRunStatus.STARTING,
                     DagsterRunStatus.STARTED, DagsterRunStatus.CANCELING]


@schedule(job=liveness, cron_schedule="* * * * *", default_status=DefaultScheduleStatus.RUNNING)
def liveness_every_minute(context: ScheduleEvaluationContext):
    if context.instance.get_runs(filters=RunsFilter(job_name="liveness", statuses=SWEEP_IN_PROGRESS), limit=1):
        return SkipReason("a liveness sweep is still in progress")
    return RunRequest()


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
    liveness_every_minute,
]
