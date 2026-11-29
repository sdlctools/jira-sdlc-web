"""Slice 6c (JSW-12): the reviewer run headless in an issue's worktree, on the run engine."""

import json

import pytest
from rest_framework.test import APIClient

from core import setup_runs
from core.setup_runs import REVIEW_PROMPT, RunRefused, queue_executor, queue_revision, review_verdict, run_setup
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures


@pytest.mark.django_db
def test_the_reviewer_reviews_in_the_worktree_and_its_verdict_is_read_from_the_whole_run(
        project, instance, fake_claude, monkeypatch, synced):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "reviewer")
    run = queue_executor(instance, by="s", kind="reviewer", note="focus on the headers")
    assert (run.kind, run.checkout_path, run.issue_key) == ("reviewer", instance.worktree_path, "APP-7")
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    # Its final message came after the verdict (the Done question): the verdict is the run's last one.
    assert (run.outcome, run.marker, run.pr_url) == (
        "changes_requested", "CHANGES REQUESTED — the header still claims parity", "https://github.com/o/r/pull/12")
    called = json.loads(fake_claude.read_text())
    assert called["cwd"] == instance.worktree_path
    assert called["stdin"] == "/jira-sdlc:jira-task-reviewer focus on the headers\n"
    assert synced == ["sync_project_jira", "sync_project_git", "sync_project_instances"]


def test_a_verdict_line_is_found_with_markdown_around_it_and_an_approval_reads_as_one(tmp_path, settings):
    settings.JSW_DATA_ROOT = tmp_path
    run = setup_runs.Run(pk=999, kind="reviewer")
    text = "Done.\n\n**APPROVED — headers say POSIX only**\n\n- CTA-274 PR #281: ✅ approved https://github.com/p/c/pull/281"
    assert review_verdict(run, text) == ("APPROVED — headers say POSIX only", "approved", "https://github.com/p/c/pull/281")
    assert review_verdict(run, "No PR yet: CTA-274 has no PR — the reviewer runs once the executor opens one.") == ("", "", "")


@pytest.mark.django_db
def test_the_reviewer_shares_the_worktree_with_the_executor_and_its_follow_up_is_a_question(
        project, instance, fake_claude, monkeypatch, synced):  # noqa: F811
    queue_executor(instance, by="s")
    with pytest.raises(RunRefused, match="for this worktree"):
        queue_executor(instance, by="s", kind="reviewer")
    with pytest.raises(RunRefused, match="kind must be one of executor, reviewer, qa"):
        queue_executor(instance, by="s", kind="assigner")
    setup_runs.Run.objects.update(status="done")
    monkeypatch.setenv("FAKE_CLAUDE", "reviewer")
    first = queue_executor(instance, by="s", kind="reviewer")
    run_setup(first.pk)
    first.refresh_from_db()
    follow = queue_revision(first, by="s", note="Is the teardown header fine too?")
    run_setup(follow.pk)
    called = json.loads(fake_claude.read_text())
    assert called["stdin"] == REVIEW_PROMPT.format(note="Is the teardown header fine too?")


@pytest.mark.django_db
def test_the_api_runs_the_reviewer_for_staff_and_lists_it_apart(project, instance, staff, fake_claude, monkeypatch, synced):  # noqa: F811
    url = f"/api/v1/projects/app/instances/{instance.pk}/runs/"
    r = staff.post(url, {"kind": "reviewer"}, format="json")
    assert r.status_code == 201 and r.json()["kind"] == "reviewer"
    monkeypatch.setenv("FAKE_CLAUDE", "reviewer")
    run_setup(r.json()["id"])
    assert APIClient().get(url).json()["latest"] is None  # the executor's runs: none
    assert APIClient().get(f"{url}?kind=reviewer").json()["latest"]["outcome"] == "changes_requested"
    row = next(i for i in APIClient().get("/api/v1/projects/app/instances/").json()["instances"] if i["issue_key"] == "APP-7")
    assert row["last_run"] is None and row["last_review"]["id"] == r.json()["id"]
