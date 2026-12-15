"""The ``setup_queue`` sensor (``pipeline/setup.py``) on this database, with an ephemeral Dagster
instance: each request's concurrency tag, and the rows Dagster holds noted so they don't expire
(JSW-18). The limits those tags meet are tested in ``pipeline/tests/test_definitions.py``."""

import sys
from pathlib import Path

import pytest
from dagster import DagsterInstance, build_sensor_context
from django.utils import timezone

from core.models import Instance, InstanceOp, Project, Run, SetupAction, StatusCheck

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))  # the repository root, where pipeline/ is

from pipeline.setup import (  # noqa: E402
    INSTANCE_OP_KEY, SETUP_ACTION_KEY, SETUP_RUN_KEY, STATUSCHECK_KEY, instance_op, setup_action, setup_queue, setup_run,
    statuscheck,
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
