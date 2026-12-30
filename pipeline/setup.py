"""Onboarding's runs: a queued statuscheck, and a newly registered project's first syncs.

The app queues rows (``StatusCheck``, a ``Project`` never synced); two sensors launch one run per row, its ``run_key``
making each launch happen once: ``sync_queue`` the read-only syncs (``sync_project``, ``sync_instances_project``),
``setup_queue`` every other job below, the acting ones (``ACTING_JOBS``). An instance's Dagster defines only the first
(JSW-126: it never writes to the real world). Each op only calls a ``core`` function.

| job | launched by | what |
| -- | -- | -- |
| ``statuscheck`` | a queued ``StatusCheck`` | ``statuscheck.sh`` per role in the project's checkout (``core.statuscheck.run_check``) |
| ``sync_project`` | a registered project with no sync yet | git, then Jira (with a key), then its Claude Code conversations |
| ``setup_action`` | a queued ``SetupAction`` | a step a human confirmed: the base branch, the workflow trial (``core.setup_actions.run_action``) |
| ``instance_op`` | a queued ``InstanceOp`` | start, stop, tear down or wipe an instance (``core.instance_ops.run_op``): ``./stack <action> --instance N`` |
| ``sync_instances_project`` | a refresh asked from the Instances tab (``Project.instances_requested_at``) | git, then the project's instances (``core.instances``) |
| ``landing`` | a queued ``Landing`` | merge an approved issue's PR(s), then (member repos) the reviewer's landing PR (``core.landing.run_landing``): one per project at a time, in queue order |
| ``story_action`` | a queued ``StoryAction`` (JSW-73) | a step on a story (``core.stories.run_action``): read its plan again, start a ready feature (``repos.sh cut``, its executor run), or cut the story's own worktree and queue its QA; one at a time on the station |
| ``setup_run`` | a queued ``Run`` | a plugin skill run headless: the stack plugin's ``/stack:survey`` or ``/stack:build`` in the main checkout (their branch delivered at its end, JSW-132), ``jira-task-executor`` in an issue's worktree (``core.setup_runs.run_setup``): minutes to hours, and an ask holds it while the human answers (up to ``JSW_ASK_TIMEOUT_S``, an hour) |

**Side by side** (``dagster.yaml``, JSW-18): skill runs and instance ops don't queue behind one
another. Each skill run's request carries ``jsw/checkout`` (its worktree, or for a main-checkout
kind the project's ``repo_path``): one per checkout, 10 on the machine (a job's runs, JSW-62, take no checkout, only
the 10, but one given a writing tool takes its dedicated environment's, JSW-101; a handover run and a version 2 job's agent take none); a QA run's
also ``jsw/browser`` (JSW-51): one
QA run at a time on the station, which has one browser. Each op's carries
``jsw/instance`` (the ``Instance`` id): one per instance. Each landing's carries ``jsw/project`` (the
``Project`` id): one per project, so a project's landings run one after another (JSW-21). The other jobs
run one of a kind at a time.

**Waiting in Dagster's queue**: each tick the sensor looks its in-progress runs up by run key and
records, on the rows still queued, that Dagster holds them (``note_held``): a row's queued clock
restarts then, so a run waiting behind others isn't expired, while one Dagster never received (or
dropped before it started) still is. The same for the four lifecycles, checks and actions too
(``core.liveness``, JSW-19, whose sweep runs every minute: ``pipeline/sync.py``).

**A skill run whose start failed is asked for again** (JSW-177, ``next_start``). Dagster makes one run per run key, so a start
that ended before it took the run (its worker couldn't be made, its imports broke) was the only one, and the run waited for
nothing until it was lost. Now, when Dagster's own record says that the last start has ended and the run is still queued, it is
asked for under the next key (``setup-run-7``, ``setup-run-7-2``, ``setup-run-7-3``: ``STARTS`` in all, counted from Dagster's
runs). After the last one the run fails at once, with Dagster's own words (``core.setup_runs.never_started``). Never two
processes for one run: the next start is asked for only once the one before has ended, and whichever comes takes the run under
its lock, once, from queued to running (``setup_runs._claim``); one that comes late finds it taken and does nothing.
"""

import re

from dagster import (
    DagsterEventType,
    DagsterInstance,
    DagsterRunStatus,
    DefaultSensorStatus,
    Failure,
    OpExecutionContext,
    RunRequest,
    RunsFilter,
    SensorEvaluationContext,
    job,
    op,
    sensor,
)

from . import django_env

CHECKOUT_TAG = "jsw/checkout"
INSTANCE_TAG = "jsw/instance"
PROJECT_TAG = "jsw/project"
BROWSER_TAG = "jsw/browser"  # a QA run's (JSW-51): the station's one browser, one QA run at a time
RUN_KEY_TAG = "dagster/run_key"  # set by Dagster on a run a sensor's RunRequest made
SETUP_RUN_KEY = "setup-run-"
STARTS = 3  # how often a skill run is asked for before it is given up
INSTANCE_OP_KEY = "instance-op-"
STATUSCHECK_KEY = "statuscheck-"
SETUP_ACTION_KEY = "setup-action-"
LANDING_KEY = "landing-"
STORY_ACTION_KEY = "story-action-"
# A run Dagster holds whose op may not have claimed its row yet.
HELD = [DagsterRunStatus.NOT_STARTED, DagsterRunStatus.QUEUED, DagsterRunStatus.STARTING, DagsterRunStatus.STARTED]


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


@op(config_schema={"action_id": int})
def run_story_action(context: OpExecutionContext) -> dict:
    django_env.setup()
    from core.stories import run_action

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


@op(config_schema={"landing_id": int})
def run_landing(context: OpExecutionContext) -> dict:
    django_env.setup()
    from core.landing import run_landing as land

    result = land(context.op_config["landing_id"])
    context.log.info(str(result))
    return result


def landing_request(landing_id: int, project_id: int) -> RunRequest:
    """A landing's request: one per project (``PROJECT_TAG``), so they land one after another."""
    return RunRequest(
        run_key=f"{LANDING_KEY}{landing_id}", job_name="landing", tags={PROJECT_TAG: str(project_id)},
        run_config={"ops": {"run_landing": {"config": {"landing_id": landing_id}}}},
    )


JOB_KINDS = ("manager", "agent")  # a job's runs (JSW-62)
TASK = "task"  # an agent of a job of version 2 (core.job_runs): it only reads, beside any other
HANDOVER = "handover"  # a lead's handover run (JSW-56): a fork that reads, holding no checkout (R-17)
WRITE_TOOLS = ("Write", "Edit", "Bash")  # core.jobs.WRITE_TOOLS: a job's run given one writes in its environment


def setup_run_key(run_id: int, start: int = 1) -> str:
    return f"{SETUP_RUN_KEY}{run_id}" + (f"-{start}" if start > 1 else "")


def row_of(key: str, prefix: str) -> tuple[int, int] | None:
    """``(the row, which start of it)`` a run key names; None when it isn't one of ``prefix``'s."""
    found = re.fullmatch(rf"{re.escape(prefix)}(\d+)(?:-(\d+))?", key or "")
    return (int(found[1]), int(found[2] or 1)) if found else None


def start_error(instance: DagsterInstance, run_id: str) -> str:
    """Why a Dagster run ended, in its own words: the cause under the last error it recorded, else its last failure's line."""
    said = line = ""
    for entry in instance.all_logs(run_id):
        event = entry.dagster_event
        if event is None:
            continue
        error = getattr(event.event_specific_data, "error", None)
        while error is not None:
            said, error = error.message.strip() or said, error.cause
        if event.is_failure or event.event_type == DagsterEventType.RUN_CANCELED:
            line = (event.message or "").strip() or line
    return (said or line or "Dagster recorded no reason").split("\n", 1)[0]


def next_start(instance: DagsterInstance, run_id: int) -> tuple[int | None, str]:
    """Which start of a skill run that is queued to ask Dagster for: the first; the one it has, while that hasn't ended (it is
    made once: asking again changes nothing); the next. ``(None, why)`` once ``STARTS`` of them ended without taking it."""
    keys = [setup_run_key(run_id, start) for start in range(1, STARTS + 1)]
    runs = {row_of(run.tags[RUN_KEY_TAG], SETUP_RUN_KEY)[1]: run for run in
            instance.get_runs(filters=RunsFilter(job_name="setup_run", tags={RUN_KEY_TAG: keys}))}
    if not runs:
        return 1, ""
    last = max(runs)
    if not runs[last].is_finished:
        return last, ""
    return (last + 1, "") if last < STARTS else (None, start_error(instance, runs[last].run_id))


def setup_run_request(run_id: int, checkout: str, kind: str = "", allowed: list | None = None, start: int = 1) -> RunRequest:
    """A skill run's request: one per checkout (``CHECKOUT_TAG``); a QA run's also takes the browser (``BROWSER_TAG``).
    A handover run takes none: it reads a lead's forked conversation and writes nothing (JSW-101, R-17); nor does a
    version 2 job's agent (``TASK``), which only reads. A job's run (JSW-62) takes none either, its agents reading side by side in the skill runs' slots only, unless it was given a
    writing tool (``allowed``, its recorded ``allowed_tools``: only in a dedicated environment, JSW-101): then its
    environment's checkout (``checkout``, the job's worktree), so two of the job's runs never write there at once."""
    writes = any(isinstance(e, dict) and e.get("rule") in WRITE_TOOLS for e in allowed or [])
    if kind in (HANDOVER, TASK) or (kind in JOB_KINDS and not writes):
        tags = {}
    else:
        tags = {CHECKOUT_TAG: checkout, **({BROWSER_TAG: "chrome"} if kind == "qa" else {})}
    return RunRequest(
        run_key=setup_run_key(run_id, start), job_name="setup_run", tags=tags,
        run_config={"ops": {"run_setup_run": {"config": {"run_id": run_id}}}},
    )


def instance_op_request(op_id: int, instance_id: int) -> RunRequest:
    """An instance op's request: one per instance (``INSTANCE_TAG``)."""
    return RunRequest(
        run_key=f"{INSTANCE_OP_KEY}{op_id}", job_name="instance_op", tags={INSTANCE_TAG: str(instance_id)},
        run_config={"ops": {"run_instance_op": {"config": {"op_id": op_id}}}},
    )


def held_ids(instance: DagsterInstance, job_name: str, key_prefix: str) -> list[int]:
    """The rows whose run Dagster holds, not finished: the ids in the run keys of ``job_name``'s runs."""
    ids = []
    for run in instance.get_runs(filters=RunsFilter(job_name=job_name, statuses=HELD)):
        if (row := row_of(run.tags.get(RUN_KEY_TAG, ""), key_prefix)) is not None:
            ids.append(row[0])
    return ids


@job(tags={"jsw/kind": "landing"})
def landing():
    run_landing()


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


@job(tags={"jsw/kind": "story-action"})
def story_action():
    run_story_action()


@job(tags={"jsw/kind": "statuscheck"})
def statuscheck():
    run_statuscheck()


@job(tags={"jsw/kind": "sync-project"})
def sync_project():
    sync_one_project()


ACTING_JOBS = [statuscheck, setup_action, setup_run, instance_op, landing, story_action]
SYNC_JOBS = [sync_project, sync_instances_project]


@sensor(jobs=SYNC_JOBS, minimum_interval_seconds=5, default_status=DefaultSensorStatus.RUNNING)
def sync_queue(context: SensorEvaluationContext):
    """The read-only syncs asked for (JSW-126: apart from ``setup_queue``, so an instance, which defines only this
    one, still has them): a refresh of a project's instances from the Instances tab, and a project's first sync."""
    django_env.setup()
    from django.db import close_old_connections
    from django.db.models import F, Q

    from core.models import Project

    close_old_connections()
    try:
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


@sensor(jobs=ACTING_JOBS, minimum_interval_seconds=5, default_status=DefaultSensorStatus.RUNNING)
def setup_queue(context: SensorEvaluationContext):
    """The acting runs the app queued: checks, setup steps, story steps, skill runs, instance ops, landings. The main
    app's only: an instance's Dagster defines neither this sensor nor its jobs (JSW-126, ``pipeline/definitions.py``)."""
    django_env.setup()
    from django.db import close_old_connections
    from django.db.models import Q

    from core import instance_ops, landing as landings, liveness, setup_runs, stories
    from core.models import InstanceOp, Landing, SetupAction, Run, StatusCheck, StoryAction

    close_old_connections()
    try:
        # Before the requests: a row Dagster already holds is never expired while it waits.
        setup_runs.note_held(held_ids(context.instance, "setup_run", SETUP_RUN_KEY))
        instance_ops.note_held(held_ids(context.instance, "instance_op", INSTANCE_OP_KEY))
        liveness.note_held(StatusCheck, held_ids(context.instance, "statuscheck", STATUSCHECK_KEY))
        liveness.note_held(SetupAction, held_ids(context.instance, "setup_action", SETUP_ACTION_KEY))
        landings.note_held(held_ids(context.instance, "landing", LANDING_KEY))
        stories.note_held(held_ids(context.instance, "story_action", STORY_ACTION_KEY))
        for check_id in StatusCheck.objects.filter(status="queued").order_by("id").values_list("id", flat=True):
            yield RunRequest(
                run_key=f"{STATUSCHECK_KEY}{check_id}", job_name="statuscheck",
                run_config={"ops": {"run_statuscheck": {"config": {"check_id": check_id}}}},
            )
        for action_id in SetupAction.objects.filter(status="queued").order_by("id").values_list("id", flat=True):
            yield RunRequest(
                run_key=f"{SETUP_ACTION_KEY}{action_id}", job_name="setup_action",
                run_config={"ops": {"run_setup_action": {"config": {"action_id": action_id}}}},
            )
        for action_id in StoryAction.objects.filter(status="queued").order_by("id").values_list("id", flat=True):
            yield RunRequest(
                run_key=f"{STORY_ACTION_KEY}{action_id}", job_name="story_action",
                run_config={"ops": {"run_story_action": {"config": {"action_id": action_id}}}},
            )
        # A resume after the usage limit's reset waits for it (JSW-47): never requested before its not-before time.
        from django.utils import timezone

        queued = (Run.objects.filter(status="queued")
                  .filter(Q(not_before__isnull=True) | Q(not_before__lte=timezone.now())).order_by("id"))
        for run_id, checkout, repo, kind, allowed in queued.values_list(
                "id", "checkout_path", "project__repo_path", "kind", "allowed_tools"):
            start, why = next_start(context.instance, run_id)
            if start is None:
                setup_runs.never_started(run_id, starts=STARTS, why=why)
            # Read again: a start may have taken it, and ended, between the list above and Dagster's answer.
            elif start == 1 or Run.objects.filter(pk=run_id, status="queued").exists():
                yield setup_run_request(run_id, checkout or repo, kind, allowed, start)
        for op_id, instance_id in InstanceOp.objects.filter(status="queued").order_by("id").values_list("id", "instance_id"):
            yield instance_op_request(op_id, instance_id)
        # In id order: Dagster's queue keeps it, so a project's landings land in the order they were asked for.
        for landing_id, project_id in Landing.objects.filter(status="queued").order_by("id").values_list("id", "project_id"):
            yield landing_request(landing_id, project_id)
    finally:
        close_old_connections()
