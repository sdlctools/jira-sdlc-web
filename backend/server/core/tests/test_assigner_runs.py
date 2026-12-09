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
    reads = []  # the machine's read of each key it made (JSW-117), recorded instead of run
    monkeypatch.setattr("core.machine.read_next", lambda _p, key, by="": reads.append(key))
    run = queue_assigner(project, by="s", request="Add a filter for blunders\nto the analysis board.")
    assert (run.kind, run.checkout_path, run.instance_id) == ("assigner", "", None)
    assert run_setup(run.pk)["status"] == "done"
    assert reads == ["APP-12", "APP-13", "APP-14"]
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
    with pytest.raises(RunRefused, match=f"longer than {setup_runs.REQUEST_MAX}"):
        queue_assigner(project, by="s", request="x" * (setup_runs.REQUEST_MAX + 1))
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


@pytest.mark.django_db
def test_an_assigner_run_keeps_only_the_issues_it_created(project, fake_claude, monkeypatch, synced):  # noqa: F811
    """JSW-25: its report names APP-12 to APP-14, but APP-13 was there before the run (it was only read)."""
    from datetime import timedelta

    from django.utils import timezone

    from core.models import JiraIssue

    before = (timezone.now() - timedelta(days=1)).isoformat(timespec="milliseconds")
    JiraIssue.objects.create(project=project, key="APP-13", created=before)
    # Made in the run, as Jira writes the time: kept. APP-14 the sync hasn't seen: kept.
    monkeypatch.setattr("core.jira_sync.sync_project_jira", lambda _p: JiraIssue.objects.create(
        project=project, key="APP-12", created=timezone.localtime().strftime("%Y-%m-%dT%H:%M:%S.000%z")))
    monkeypatch.setenv("FAKE_CLAUDE", "assigner")
    run = queue_assigner(project, by="s", request="Add a filter for blunders.")
    run_setup(run.pk)
    run.refresh_from_db()
    assert run.issue_keys == ["APP-12", "APP-14"]


@pytest.mark.django_db
def test_the_data_fix_drops_the_keys_an_old_run_only_named(project):  # noqa: F811
    """JSW-25's migration: run 53 filed JSW-24 and named JSW-23, which run 46 had filed."""
    import importlib
    from datetime import datetime, timezone as tz

    from django.apps import apps

    from core.models import JiraIssue

    fix = importlib.import_module("core.migrations.0022_assigner_runs_keep_what_they_created")
    at = lambda h, m: datetime(2026, 11, 27, h, m, tzinfo=tz.utc)  # noqa: E731
    JiraIssue.objects.create(project=project, key="APP-23", created="2026-11-27T15:43:30.000+0200")
    JiraIssue.objects.create(project=project, key="APP-24", created="2026-11-27T17:16:46.996+0200")
    filed = Run.objects.create(project=project, kind="assigner", status="done", started=at(13, 42), finished=at(13, 44),
                               issue_keys=["APP-23"])
    named = Run.objects.create(project=project, kind="assigner", status="done", started=at(15, 15), finished=at(15, 17),
                               issue_keys=["APP-24", "APP-23", "APP-99"])
    fix.keep_what_they_created(apps, None)
    filed.refresh_from_db()
    named.refresh_from_db()
    assert (filed.issue_keys, named.issue_keys) == (["APP-23"], ["APP-24", "APP-99"])
