"""Slice 6b (JSW-11): the assigner run headless in the main checkout, on the run engine."""

import json

import pytest
from rest_framework.test import APIClient

from core import setup_runs
from core.models import Event, Run
from core.setup_runs import REPLY_PROMPT, RunRefused, queue_assigner, queue_revision, queue_run, run_setup
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures


@pytest.mark.django_db
def test_the_assigner_plans_a_request_in_the_main_checkout_and_reads_back_its_issues(
        project, fake_claude, monkeypatch, synced):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "assigner")
    run = queue_assigner(project, by="s", request="Add a filter for blunders\nto the analysis board.")
    assert (run.kind, run.checkout_path, run.instance_id) == ("assigner", "", None)
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    assert (run.marker, run.issue_keys, run.pr_url) == ("Assignment report", ["APP-12", "APP-13", "APP-14"], "")
    called = json.loads(fake_claude.read_text())
    assert called["cwd"] == project.repo_path  # the main checkout
    assert called["stdin"] == "/jira-sdlc:jira-task-assigner Add a filter for blunders\nto the analysis board.\n"
    # Its issues, branches and worktrees are read back.
    assert synced == ["sync_project_jira", "sync_project_git", "sync_project_instances"]
    assert list(Event.objects.values_list("type", flat=True)) == ["run.queued", "run.started", "run.finished"]


@pytest.mark.django_db
def test_a_question_in_prose_ends_the_run_and_the_reply_resumes_it(project, fake_claude, monkeypatch, synced):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "assigner_asks")
    first = queue_assigner(project, by="s", request="Add a blunder filter.")
    run_setup(first.pk)
    first.refresh_from_db()
    assert (first.status, first.marker, first.issue_keys) == ("done", "", [])  # it asked: nothing made yet
    assert setup_runs.payload(first)["revisable"] is True
    monkeypatch.setenv("FAKE_CLAUDE", "assigner")
    reply = queue_revision(first, by="s", note="The analysis board.")
    run_setup(reply.pk)
    called = json.loads(fake_claude.read_text())
    assert called["stdin"] == REPLY_PROMPT.format(note="The analysis board.")
    assert called["argv"][called["argv"].index("--resume") + 1] == first.session_id
    reply.refresh_from_db()
    assert reply.issue_keys == ["APP-12", "APP-13", "APP-14"]


@pytest.mark.django_db
def test_the_assigner_shares_the_main_checkout_with_the_setup_steps(project, instance):  # noqa: F811
    with pytest.raises(RunRefused, match="say what to plan"):
        queue_assigner(project, by="s", request="  ")
    with pytest.raises(RunRefused, match="longer than 8000"):
        queue_assigner(project, by="s", request="x" * 8001)
    queue_run(project, "survey", by="s")
    with pytest.raises(RunRefused, match="for this project"):
        queue_assigner(project, by="s", request="Plan it.")
    Run.objects.update(status="done")
    queue_assigner(project, by="s", request="Plan it.")
    with pytest.raises(RunRefused, match="for this project"):
        queue_run(project, "stack", by="s")
    setup_runs.queue_executor(instance, by="s")  # an issue's worktree: beside it
    assert setup_runs.latest_runs(project)["history"][0]["kind"] == "survey"  # the Setup tab keeps its own


@pytest.mark.django_db
def test_the_api_plans_for_staff(project, staff):  # noqa: F811
    url = "/api/v1/projects/app/assigner/"
    assert APIClient().post(url, {"request": "x"}, format="json").status_code == 403
    assert staff.post(url, {"request": ""}, format="json").json()["error"] == "say what to plan"
    r = staff.post(url, {"request": "Add a blunder filter."}, format="json")
    assert r.status_code == 201 and r.json()["kind"] == "assigner" and r.json()["note"] == "Add a blunder filter."
    body = APIClient().get(url).json()
    assert body["latest"]["id"] == r.json()["id"] and body["latest"]["issue_keys"] == []
