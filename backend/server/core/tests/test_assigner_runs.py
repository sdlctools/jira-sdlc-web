"""Slice 6b (JSW-11): the assigner run headless in the main checkout, on the run engine."""

import json

import pytest
from rest_framework.test import APIClient

from core import setup_runs
from core.models import Event, Run
from core.setup_runs import REPLY_PROMPT, RunRefused, queue_assigner, queue_revision, queue_run, run_setup
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

REAL_WORLD_KEYS = setup_runs.world_keys  # the real read, before the world fixture stands in for it


@pytest.mark.django_db
def test_the_assigner_plans_a_request_in_the_main_checkout_and_reads_back_its_issues(
        project, fake_claude, monkeypatch, synced, world):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "assigner")
    world.keys = ["APP-12", "APP-13", "APP-14"]  # what its account created in Jira (JSW-128)
    reads = []  # the machine's read of each key it made (JSW-117), recorded instead of run
    monkeypatch.setattr("core.machine.read_next", lambda _p, key, by="": reads.append(key))
    run = queue_assigner(project, by="s", request="Add a filter for blunders\nto the analysis board.")
    assert (run.kind, run.checkout_path, run.instance_id) == ("assigner", "", None)
    assert run_setup(run.pk)["status"] == "done"
    assert reads == ["APP-12", "APP-13", "APP-14"]
    run.refresh_from_db()
    assert (run.marker, run.issue_keys, run.pr_url, run.outcome) == (
        "Assignment report", ["APP-12", "APP-13", "APP-14"], "", "planned")
    called = json.loads(fake_claude.read_text())
    assert called["cwd"] == project.repo_path  # the main checkout
    assert called["stdin"] == "/jira-sdlc:jira-task-assigner Add a filter for blunders\nto the analysis board.\n"
    # Its issues, branches and worktrees are read back.
    assert synced == ["sync_project_jira", "sync_project_git", "sync_project_instances"]
    assert list(Event.objects.values_list("type", flat=True)) == ["run.queued", "run.started", "run.finished"]


@pytest.mark.django_db
def test_a_question_in_prose_ends_the_run_and_the_reply_resumes_it(project, fake_claude, monkeypatch, synced, world):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "assigner_asks")
    first = queue_assigner(project, by="s", request="Add a blunder filter.")
    run_setup(first.pk)
    first.refresh_from_db()
    assert (first.status, first.marker, first.issue_keys, first.outcome) == ("done", "", [], "asked")  # nothing made
    assert setup_runs.payload(first)["revisable"] is True
    monkeypatch.setenv("FAKE_CLAUDE", "assigner")
    world.keys = ["APP-12", "APP-13", "APP-14"]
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
def test_an_assigner_runs_issues_are_the_ones_its_account_created_in_its_window(project, monkeypatch):  # noqa: F811
    """JSW-128 (JSW-25 before it): never the keys its report names. Jira is asked for the issues the assigner role's own
    account created over whole days around the run; the run keeps those created inside its window (2 min of slack),
    less one another run kept already."""
    from datetime import datetime, timedelta, timezone as tz

    from core.models import JiraIssue

    real = REAL_WORLD_KEYS
    start = datetime(2026, 12, 12, 13, 26, 54, tzinfo=tz.utc)
    run = Run.objects.create(project=project, kind="assigner", status="done", started=start,
                             finished=start + timedelta(minutes=3))
    Run.objects.create(project=project, kind="assigner", status="done", started=start - timedelta(minutes=9),
                       finished=start - timedelta(minutes=1), issue_keys=["APP-11"])  # back to back: its own
    asked = []

    def created_by_role(_project, role, since, before):
        asked.append((role, since.isoformat(), before.isoformat()))
        jira = lambda when: (when.astimezone(tz(timedelta(hours=2)))).strftime("%Y-%m-%dT%H:%M:%S.000%z")  # noqa: E731
        return [JiraIssue.objects.create(project=project, key=key, created=jira(when)) for key, when in (
            ("APP-10", start - timedelta(hours=3)),     # that morning: another run's
            ("APP-11", start - timedelta(seconds=30)),  # in the slack, but the run before kept it
            ("APP-12", start + timedelta(minutes=1)),   # made in the run
            ("APP-13", start + timedelta(minutes=4)))]  # just after its end, in the slack
    monkeypatch.setattr("core.jira_sync.created_by_role", created_by_role)
    assert real(run) == ["APP-12", "APP-13"]
    assert asked == [("assigner", "2026-12-11", "2026-12-14")]


@pytest.mark.django_db
def test_a_report_without_its_line_still_plans_and_says_so_on_the_run(project, fake_claude, monkeypatch, synced,  # noqa: F811
                                                                     world):
    """JSW-128, run 665: it created its issue and ended without the Assignment report line: its keys are Jira's, and
    the run's outcome says the line was missing."""
    monkeypatch.setenv("FAKE_CLAUDE", "assigner_asks")  # a final message with no line
    world.keys = ["APP-126"]
    run = queue_assigner(project, by="s", request="Plan it.")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.marker, run.issue_keys, run.outcome) == ("", ["APP-126"], "unmarked")
    assert run.keys_kept_at is not None


@pytest.mark.django_db
def test_the_keys_are_kept_once_whichever_comes_second(project, world):  # noqa: F811
    """JSW-128, F5: after_run and the backlog's catch-up both keep a run's keys; the second leaves them as they are."""
    from django.utils import timezone

    run = Run.objects.create(project=project, kind="assigner", status="done", marker="Assignment report",
                             started=timezone.now(), finished=timezone.now())
    world.keys = ["APP-1"]
    assert setup_runs.keep_made(run) == ["APP-1"]
    world.keys = ["APP-1", "APP-2"]  # Jira moved on: a second keep reads it, and keeps what the first kept
    assert setup_runs.keep_made(Run.objects.get(pk=run.pk)) == ["APP-1"]
    assert Run.objects.get(pk=run.pk).issue_keys == ["APP-1"]
    assert setup_runs.keep_made(Run.objects.get(pk=run.pk), force=True) == ["APP-1", "APP-2"]  # relink's


@pytest.mark.django_db
def test_jira_unreadable_keeps_nothing_and_says_so_until_it_answers(project, world):  # noqa: F811
    from django.utils import timezone

    run = Run.objects.create(project=project, kind="assigner", status="done", started=timezone.now(),
                             finished=timezone.now())

    def down(_run):
        raise RuntimeError("jira.sh exited 3: 401")
    world.keys = down
    assert setup_runs.keep_made(run) is None
    run.refresh_from_db()
    assert run.keys_kept_at is None and run.error == "its issues couldn't be read from Jira: jira.sh exited 3: 401"
    world.keys = []
    assert setup_runs.keep_made(run) == []
    run.refresh_from_db()
    assert (run.error, run.outcome) == ("", "asked")


@pytest.mark.django_db
def test_a_backlog_requests_run_is_told_which_request_it_plans(project, fake_claude, monkeypatch):  # noqa: F811
    """JSW-128 (F2, item 104): its note's first line names the request (contract: assigner-report's note)."""
    from core.models import BacklogRequest

    req = BacklogRequest.objects.create(project=project, title="R", text="Plan it.", by="s")
    run = queue_assigner(project, by="s", request="Plan it.", backlog_request=req)
    assert run.note == f"backlog-request={req.pk}\nPlan it."
    assert setup_runs.prompt(run) == f"/jira-sdlc:jira-task-assigner backlog-request={req.pk}\nPlan it.\n"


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
