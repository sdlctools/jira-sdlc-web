"""Slice 6c (JSW-12): the reviewer run headless in an issue's worktree, on the run engine."""

import json

import pytest
from rest_framework.test import APIClient

from core import records, setup_runs
from core.models import Run
from core.setup_runs import REVIEW_PROMPT, RunRefused, queue_executor, queue_revision, run_setup
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures
from core.context_limit import at_start


SHA = "0123456789abcdef0123456789abcdef01234567"


def recorded(monkeypatch, verdict: str = "", *, creator: str = "acme-bot", named=None, heads=None):
    """The heads a reviewer run ends on (``{".": SHA}``) and the jsw/review GitHub shows on them: ``verdict``
    (``approved`` / ``changes requested``) naming ``named`` (default: the run being read), or none."""
    monkeypatch.setattr(setup_runs, "reviewed_heads", lambda run: dict(heads or {".": SHA}))
    monkeypatch.setattr(records, "repo_slug", lambda worktree, repo: "o/r" if repo == "." else f"o/{repo}")
    reads = []

    def read_status(project, slug, sha):  # noqa: F811
        reads.append((slug, sha))
        if not verdict:
            return "acme-bot", None
        run = named if named is not None else Run.objects.filter(kind="reviewer").order_by("-pk").first().pk
        return "acme-bot", {"context": "jsw/review", "state": "success" if verdict == "approved" else "failure",
                            "description": f"v1 {verdict} · reviewer · run app:{run}", "created": "", "creator": creator}

    monkeypatch.setattr(records, "read_status", read_status)
    monkeypatch.setattr(records, "STALE_WAIT_S", 0)
    return reads


@pytest.mark.django_db
def test_the_reviewer_reviews_in_the_worktree_and_its_verdict_is_its_record_not_its_text(
        project, instance, fake_claude, monkeypatch, synced):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "reviewer")
    run = queue_executor(instance, by="s", kind="reviewer", note="focus on the headers")
    assert (run.kind, run.checkout_path, run.issue_key) == ("reviewer", instance.worktree_path, "APP-7")
    recorded(monkeypatch, "changes requested")
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    # JSW-87: the jsw/review status on its heads, naming it, is the verdict; its text's CHANGES REQUESTED line isn't read.
    assert (run.outcome, run.marker, run.heads) == (
        "changes_requested", f"v1 changes requested · reviewer · run app:{run.pk}", {".": SHA})
    called = json.loads(fake_claude.read_text())
    assert called["cwd"] == instance.worktree_path and "JSW_RUN" in called["env"]  # the run its record names
    assert called["stdin"] == "/jira-sdlc:jira-task-reviewer focus on the headers\n"
    assert synced == ["sync_project_jira", "sync_project_git", "sync_project_instances"]


@pytest.mark.django_db
def test_a_late_reply_that_names_a_pr_keeps_the_reviewers_report_and_its_prs(
        project, instance, fake_claude, monkeypatch, synced, world):  # noqa: F811
    """JSW-116, review run 582: a reviewer that wrote its report (its Review Status heading, two PRs), then answered a background
    task's notice naming one PR, keeps the report and both PRs; the PR link alone doesn't make the reply its report."""
    report = ("## Review Status: Changes requested — the parser keeps the late reply\n"
              "- https://github.com/o/r/pull/9: approved\n"
              "- https://github.com/o/web/pull/4: changes requested")
    reply = "CI is still running on https://github.com/o/r/pull/9. Nothing else to do."
    monkeypatch.setenv("FAKE_CLAUDE", "reviewer")
    monkeypatch.setenv("FAKE_RESULT", report)
    monkeypatch.setenv("FAKE_NOTICE", reply)
    world.prs = [{"url": f"https://github.com/{slug}/pull/{n}", "slug": slug, "number": n}
                 for slug, n in (("o/r", 9), ("o/web", 4))]  # GitHub's, by the issue's branch (JSW-128)
    run = queue_executor(instance, by="s", kind="reviewer")
    recorded(monkeypatch, "changes requested")
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    assert run.report.endswith(report) and reply not in run.report
    assert [(pr["slug"], pr["number"]) for pr in run.prs] == [("o/r", 9), ("o/web", 4)]
    assert run.pr_url == "https://github.com/o/web/pull/4"


@pytest.mark.django_db
def test_a_reviewer_run_that_recorded_nothing_has_no_verdict_whatever_its_text_says(
        project, instance, fake_claude, monkeypatch, synced):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "reviewer")
    run = queue_executor(instance, by="s", kind="reviewer")
    reads = recorded(monkeypatch)
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.outcome, run.marker) == ("done", "", "")
    assert len(reads) == records.STALE_READS  # read again, in case GitHub hadn't caught up with its write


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
    follow.refresh_from_db()
    assert called["stdin"] == f"{at_start(follow)}\n\n" + REVIEW_PROMPT.format(note="Is the teardown header fine too?")


@pytest.mark.django_db
def test_the_api_runs_the_reviewer_for_staff_and_lists_it_apart(project, instance, staff, fake_claude, monkeypatch, synced):  # noqa: F811
    url = f"/api/v1/projects/app/instances/{instance.pk}/runs/"
    r = staff.post(url, {"kind": "reviewer"}, format="json")
    assert r.status_code == 201 and r.json()["kind"] == "reviewer"
    monkeypatch.setenv("FAKE_CLAUDE", "reviewer")
    recorded(monkeypatch, "changes requested")
    run_setup(r.json()["id"])
    assert APIClient().get(url).json()["latest"] is None  # the executor's runs: none
    assert APIClient().get(f"{url}?kind=reviewer").json()["latest"]["outcome"] == "changes_requested"
    row = next(i for i in APIClient().get("/api/v1/projects/app/instances/").json()["instances"] if i["issue_key"] == "APP-7")
    assert row["last_run"] is None and row["last_review"]["id"] == r.json()["id"]
