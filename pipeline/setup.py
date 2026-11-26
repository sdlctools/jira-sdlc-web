"""Onboarding's runs: a queued statuscheck, and a newly registered project's first syncs.

The app queues rows (``StatusCheck``, a ``Project`` never synced); the ``setup_queue`` sensor
launches one run per row, its ``run_key`` making each launch happen once. Each op only calls a
``core`` function.

| job | launched by | what |
| -- | -- | -- |
| ``statuscheck`` | a queued ``StatusCheck`` | ``statuscheck.sh`` per role in the project's checkout (``core.statuscheck.run_check``) |
| ``sync_project`` | a registered project with no sync yet | git, then Jira (with a key), then its Claude Code conversations |
| ``setup_action`` | a queued ``SetupAction`` | a step a human confirmed: the base branch, the workflow trial (``core.setup_actions.run_action``) |
| ``instance_op`` | a queued ``InstanceOp`` | start, stop, tear down or wipe an instance (``core.instance_ops.run_op``): ``./stack <action> --instance N`` |
| ``sync_instances_project`` | a refresh asked from the Instances tab (``Project.instances_requested_at``) | git, then the project's instances (``core.instances``) |
| ``setup_run`` | a queued ``Run`` | a plugin skill run headless: ``jst-survey`` or ``jst-stack`` in the main checkout, ``jira-task-executor`` in an issue's worktree (``core.setup_runs.run_setup``): minutes, not seconds, but no human waits inside it |
"""

from dagster import (
    DefaultSensorStatus,
    Failure,
    OpExecutionContext,
    RunRequest,
    SensorEvaluationContext,
    job,
    op,
    sensor,
)

from . import django_env


@op(config_schema={"check_id": int})
def run_statuscheck(context: OpExecutionContext) -> dict:
    django_env.setup()
    from core.statuscheck import run_check

    result = run_check(context.op_config["check_id"])
    context.log.info(str(result))
    return result


@op(config_schema={"slug": str})
def sync_one_project(context: OpExecutionContext) -> dict:
    django_env.setup()
    from core.conversation_sync import sync_project_conversations
    from core.git_sync import GitError, sync_project_git
    from core.jira_sync import JiraError, sync_project_jira
    from core.models import Project

    project = Project.objects.get(slug=context.op_config["slug"])
    steps = [("git", sync_project_git, GitError), ("conversations", sync_project_conversations, OSError)]
    if project.jira_key:
        steps.insert(1, ("jira", sync_project_jira, JiraError))
    results, failed = {}, []
    for name, sync, errors in steps:
        try:
            results[name] = sync(project)
        except errors as exc:
            context.log.warning(f"{project.slug} {name}: {exc}")
            results[name] = {"error": str(exc)}
            failed.append(name)
        project.refresh_from_db()
    context.log.info(str(results))
    if failed:
        raise Failure(f"{project.slug}: {', '.join(failed)} failed", metadata={"results": str(results)})
    return results


@op(config_schema={"action_id": int})
def run_setup_action(context: OpExecutionContext) -> dict:
    django_env.setup()
    from core.setup_actions import run_action

    result = run_action(context.op_config["action_id"])
    context.log.info(str(result))
    return result


@op(config_schema={"run_id": int})
def run_setup_run(context: OpExecutionContext) -> dict:
    django_env.setup()
    from core.setup_runs import run_setup

    result = run_setup(context.op_config["run_id"])
    context.log.info(str(result))
    return result


@op(config_schema={"slug": str})
def sync_one_project_instances(context: OpExecutionContext) -> dict:
    django_env.setup()
    from core.git_sync import sync_project_git
    from core.instances import sync_project_instances
    from core.models import Project

    project = Project.objects.get(slug=context.op_config["slug"])
    git = sync_project_git(project)
    result = {"git": git, "instances": sync_project_instances(project)}
    context.log.info(str(result))
    return result


@op(config_schema={"op_id": int})
def run_instance_op(context: OpExecutionContext) -> dict:
    django_env.setup()
    from core.instance_ops import run_op

    result = run_op(context.op_config["op_id"])
    context.log.info(str(result))
    return result


@job(tags={"jsw/kind": "instance-op"})
def instance_op():
    run_instance_op()


@job(tags={"jsw/kind": "sync-instances"})
def sync_instances_project():
    sync_one_project_instances()


@job(tags={"jsw/kind": "setup-run"})
def setup_run():
    run_setup_run()


@job(tags={"jsw/kind": "setup-action"})
def setup_action():
    run_setup_action()


@job(tags={"jsw/kind": "statuscheck"})
def statuscheck():
    run_statuscheck()


@job(tags={"jsw/kind": "sync-project"})
def sync_project():
    sync_one_project()


@sensor(jobs=[statuscheck, sync_project, setup_action, setup_run, sync_instances_project, instance_op], minimum_interval_seconds=5, default_status=DefaultSensorStatus.RUNNING)
def setup_queue(context: SensorEvaluationContext):
    django_env.setup()
    from django.db import close_old_connections
    from django.db.models import F, Q

    from core.models import InstanceOp, Project, SetupAction, Run, StatusCheck

    close_old_connections()
    try:
        for check_id in StatusCheck.objects.filter(status="queued").order_by("id").values_list("id", flat=True):
            yield RunRequest(
                run_key=f"statuscheck-{check_id}", job_name="statuscheck",
                run_config={"ops": {"run_statuscheck": {"config": {"check_id": check_id}}}},
            )
        for action_id in SetupAction.objects.filter(status="queued").order_by("id").values_list("id", flat=True):
            yield RunRequest(
                run_key=f"setup-action-{action_id}", job_name="setup_action",
                run_config={"ops": {"run_setup_action": {"config": {"action_id": action_id}}}},
            )
        for run_id in Run.objects.filter(status="queued").order_by("id").values_list("id", flat=True):
            yield RunRequest(
                run_key=f"setup-run-{run_id}", job_name="setup_run",
                run_config={"ops": {"run_setup_run": {"config": {"run_id": run_id}}}},
            )
        for op_id in InstanceOp.objects.filter(status="queued").order_by("id").values_list("id", flat=True):
            yield RunRequest(
                run_key=f"instance-op-{op_id}", job_name="instance_op",
                run_config={"ops": {"run_instance_op": {"config": {"op_id": op_id}}}},
            )
        # A refresh asked for and not done since: one launch per request (its time is in the key).
        asked = Project.objects.filter(instances_requested_at__isnull=False).filter(
            Q(instances_synced_at__isnull=True) | Q(instances_synced_at__lt=F("instances_requested_at")))
        for pk, slug, at in asked.values_list("pk", "slug", "instances_requested_at"):
            yield RunRequest(
                run_key=f"instances-{pk}-{int(at.timestamp() * 1000)}", job_name="sync_instances_project",
                run_config={"ops": {"sync_one_project_instances": {"config": {"slug": slug}}}},
            )
        # Registered here and never synced (an imported project has its history already).
        for pk, slug in Project.objects.filter(synced_at__isnull=True, imported_at__isnull=True).values_list("pk", "slug"):
            yield RunRequest(
                run_key=f"first-sync-{pk}", job_name="sync_project",
                run_config={"ops": {"sync_one_project": {"config": {"slug": slug}}}},
            )
    finally:
        close_old_connections()
