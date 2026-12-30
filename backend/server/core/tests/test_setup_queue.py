"""The ``setup_queue`` sensor (``pipeline/setup.py``) on this database, with an ephemeral Dagster
instance: each request's concurrency tag, and the rows Dagster holds noted so they don't expire
(JSW-18). The limits those tags meet are tested in ``pipeline/tests/test_definitions.py``."""

import sys
from pathlib import Path

import pytest
from dagster import DagsterInstance, DagsterRunStatus, RunsFilter, build_sensor_context
from django.utils import timezone

from core import setup_runs
from core.models import Event, Instance, InstanceOp, Project, Run, SetupAction, StatusCheck

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))  # the repository root, where pipeline/ is

from pipeline import django_env  # noqa: E402
from pipeline.setup import (  # noqa: E402
    INSTANCE_OP_KEY, RUN_KEY_TAG, SETUP_ACTION_KEY, SETUP_RUN_KEY, STATUSCHECK_KEY, held_ids, instance_op, row_of, setup_action,
    setup_queue, setup_run, statuscheck,
)


@pytest.fixture(autouse=True)
def keep_connection(monkeypatch):
    """The sensor closes its connections around a tick; here that would be the test's own."""
    monkeypatch.setattr("django.db.close_old_connections", lambda: None)


def _requests(instance):
    return {r.run_key: r for r in setup_queue(build_sensor_context(instance=instance)) or []}


@pytest.mark.django_db
def test_each_run_is_tagged_with_its_checkout_and_each_op_with_its_instance(tmp_path):
    app = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path / "app"), jira_key="APP")
    other = Project.objects.create(slug="other", name="Other", repo_path=str(tmp_path / "other"), imported_at="2026-11-01T00:00Z")
    one = Run.objects.create(project=app, kind="executor", checkout_path="/w/worktree-APP-1", issue_key="APP-1")
    two = Run.objects.create(project=app, kind="executor", checkout_path="/w/worktree-APP-2", issue_key="APP-2")
    survey = Run.objects.create(project=other, kind="survey")  # the main checkout: the project's repo_path
    Run.objects.create(project=app, kind="executor", checkout_path="/w/worktree-APP-3", status="done")
    box = Instance.objects.create(project=app, worktree_path="/w/worktree-APP-1", issue_key="APP-1", state="stopped", checked_at=timezone.now())
    op = InstanceOp.objects.create(instance=box, action="start")

    made = _requests(DagsterInstance.ephemeral())
    tags = {key: r.tags for key, r in made.items() if key.startswith((SETUP_RUN_KEY, INSTANCE_OP_KEY))}
    assert tags == {
        f"{SETUP_RUN_KEY}{one.pk}": {"jsw/checkout": "/w/worktree-APP-1"},
        f"{SETUP_RUN_KEY}{two.pk}": {"jsw/checkout": "/w/worktree-APP-2"},
        f"{SETUP_RUN_KEY}{survey.pk}": {"jsw/checkout": other.repo_path},
        f"{INSTANCE_OP_KEY}{op.pk}": {"jsw/instance": str(box.pk)},
    }


@pytest.mark.django_db
def test_a_row_whose_run_dagster_holds_is_noted_and_one_it_never_received_is_not(tmp_path):
    app = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path / "app"), imported_at="2026-11-01T00:00Z")
    held, unseen = (Run.objects.create(project=app, kind="executor", checkout_path=f"/w/{i}") for i in (1, 2))
    box = Instance.objects.create(project=app, worktree_path="/w/1", issue_key="APP-1", state="stopped", checked_at=timezone.now())
    op = InstanceOp.objects.create(instance=box, action="start")
    dagster = DagsterInstance.ephemeral()
    dagster.create_run_for_job(job_def=setup_run, run_config={"ops": {"run_setup_run": {"config": {"run_id": held.pk}}}},
                               tags={"dagster/run_key": f"{SETUP_RUN_KEY}{held.pk}"})
    dagster.create_run_for_job(job_def=instance_op, run_config={"ops": {"run_instance_op": {"config": {"op_id": op.pk}}}},
                               tags={"dagster/run_key": f"{INSTANCE_OP_KEY}{op.pk}"})

    _requests(dagster)
    held.refresh_from_db(), unseen.refresh_from_db(), op.refresh_from_db()
    assert held.dagster_seen_at is not None and op.dagster_seen_at is not None
    assert unseen.dagster_seen_at is None


@pytest.mark.django_db
def test_checks_and_actions_dagster_holds_are_noted_too(tmp_path):
    app = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path / "app"), imported_at="2026-11-01T00:00Z")
    check, waiting = StatusCheck.objects.create(project=app), StatusCheck.objects.create(project=app)
    action = SetupAction.objects.create(project=app, kind="base_branch")
    dagster = DagsterInstance.ephemeral()
    dagster.create_run_for_job(job_def=statuscheck, tags={"dagster/run_key": f"{STATUSCHECK_KEY}{check.pk}"},
                               run_config={"ops": {"run_statuscheck": {"config": {"check_id": check.pk}}}})
    dagster.create_run_for_job(job_def=setup_action, tags={"dagster/run_key": f"{SETUP_ACTION_KEY}{action.pk}"},
                               run_config={"ops": {"run_setup_action": {"config": {"action_id": action.pk}}}})

    made = _requests(dagster)
    assert {f"{STATUSCHECK_KEY}{waiting.pk}", f"{SETUP_ACTION_KEY}{action.pk}"} <= set(made)
    check.refresh_from_db(), waiting.refresh_from_db(), action.refresh_from_db()
    assert check.dagster_seen_at is not None and action.dagster_seen_at is not None
    assert waiting.dagster_seen_at is None


# --- a start that failed (JSW-177, backlog 1155) -------------------------------------------------------------------------------


class Daemon:
    """Dagster's daemon, a tick at a time: each request of a key it has no run for becomes a run, which starts at once."""

    def __init__(self, monkeypatch, *, fails: int = 0):
        self.dagster, self.fails, self.tried = DagsterInstance.ephemeral(), fails, []
        monkeypatch.setattr(django_env, "setup", self.imports)
        self.starting = False

    def imports(self):  # what a start does first: here is where one breaks before it takes the run
        if self.starting and len(self.tried) <= self.fails:
            raise RuntimeError(f"no space left on device (try {len(self.tried)})\nmore")

    def tick(self) -> list[str]:
        requests = [r for r in setup_queue(build_sensor_context(instance=self.dagster)) or [] if r.job_name == "setup_run"]
        for request in requests:
            if self.dagster.get_runs_count(RunsFilter(tags={RUN_KEY_TAG: request.run_key})):
                continue
            self.tried.append(request.run_key)
            self.starting = True
            setup_run.execute_in_process(run_config=request.run_config, instance=self.dagster, raise_on_error=False,
                                         tags={**request.tags, RUN_KEY_TAG: request.run_key})
            self.starting = False
        return [r.run_key for r in requests]


@pytest.fixture
def queued(tmp_path, monkeypatch):
    """A queued run, and what its starts did: ``run_setup`` here only takes it, as the real one does first."""
    app = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), imported_at="2026-11-01T00:00Z")
    run, taken = Run.objects.create(project=app, kind="survey"), []

    def run_setup(run_id):
        claimed = setup_runs._claim(run_id)
        if claimed is None:
            return {"run": run_id, "skipped": "not queued"}
        taken.append(run_id)
        return {"run": run_id}

    monkeypatch.setattr(setup_runs, "run_setup", run_setup)
    return run, taken


@pytest.mark.django_db
def test_a_start_that_fails_twice_and_then_works_makes_one_run(queued, monkeypatch):
    run, taken = queued
    daemon = Daemon(monkeypatch, fails=2)
    for _ in range(6):
        daemon.tick()
    run.refresh_from_db()
    key = f"{SETUP_RUN_KEY}{run.pk}"
    assert daemon.tried == [key, f"{key}-2", f"{key}-3"]
    assert (run.status, taken) == ("running", [run.pk])
    # The first start, coming late after all: it finds the run taken and does nothing.
    assert setup_runs.run_setup(run.pk) == {"run": run.pk, "skipped": "not queued"} and taken == [run.pk]


@pytest.mark.django_db
def test_one_that_fails_three_times_fails_at_once_and_says_why(queued, monkeypatch):
    run, taken = queued
    daemon = Daemon(monkeypatch, fails=9)
    for _ in range(4):  # a tick each five seconds
        daemon.tick()
    run.refresh_from_db()
    assert len(daemon.tried) == 3 and taken == []
    assert (run.status, run.error) == ("failed", "Dagster couldn't start it: it tried 3 times, and the last try ended with: "
                                                 "RuntimeError: no space left on device (try 3)")
    assert run.finished is not None and daemon.tick() == []
    [event] = Event.objects.filter(type="setup_run.finished", subject_id=run.pk)
    assert event.payload == {"status": "failed", "error": run.error}
    assert setup_runs.payload(run)["go_on"] == {"from": None, "how": "start", "refused": ""}


@pytest.mark.django_db
@pytest.mark.parametrize("status", [DagsterRunStatus.NOT_STARTED, DagsterRunStatus.STARTING, DagsterRunStatus.STARTED, DagsterRunStatus.CANCELING])
def test_nothing_more_is_asked_for_while_a_start_is_under_way(queued, monkeypatch, status):
    run, _ = queued
    dagster, key = DagsterInstance.ephemeral(), f"{SETUP_RUN_KEY}{run.pk}"
    for tag, how in ((key, DagsterRunStatus.FAILURE), (f"{key}-2", status)):
        dagster.create_run_for_job(job_def=setup_run, run_config={"ops": {"run_setup_run": {"config": {"run_id": run.pk}}}},
                                   tags={RUN_KEY_TAG: tag}, status=how)
    assert [k for k in _requests(dagster) if k.startswith(key)] == [f"{key}-2"]
    if status != DagsterRunStatus.CANCELING:
        assert held_ids(dagster, "setup_run", SETUP_RUN_KEY) == [run.pk]  # by its second key too
        run.refresh_from_db()
        assert run.dagster_seen_at is not None


@pytest.mark.django_db
def test_a_run_taken_between_the_list_and_dagsters_answer_isnt_asked_for_again(queued, monkeypatch):
    run, _ = queued
    daemon = Daemon(monkeypatch, fails=1)
    daemon.tick()
    real = DagsterInstance.get_runs

    def meanwhile(self, *args, **kwargs):
        Run.objects.filter(pk=run.pk).update(status="done", finished=timezone.now())
        return real(self, *args, **kwargs)

    monkeypatch.setattr(DagsterInstance, "get_runs", meanwhile)
    asked = [r.run_key for r in setup_queue(build_sensor_context(instance=daemon.dagster)) or []]
    assert not [key for key in asked if key.startswith(SETUP_RUN_KEY)]


@pytest.mark.django_db
def test_giving_up_leaves_a_run_that_moved_on_as_it_is(queued):
    run, _ = queued
    Run.objects.filter(pk=run.pk).update(status="cancelled", error="cancelled by ada", finished=timezone.now())
    setup_runs.never_started(run.pk, starts=3, why="x")
    run.refresh_from_db()
    assert (run.status, run.error) == ("cancelled", "cancelled by ada")


def test_which_row_a_key_names():
    assert [row_of(key, SETUP_RUN_KEY) for key in ("setup-run-7", "setup-run-7-2", "setup-run-", "setup-run-7-", "setup-run-7-2-3", "landing-7", "", None)] == [
        (7, 1), (7, 2), None, None, None, None, None, None]
