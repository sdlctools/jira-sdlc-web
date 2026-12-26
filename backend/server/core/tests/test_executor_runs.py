"""Slice 6a (JSW-10): the executor run headless in an issue's worktree, on the run engine of slice 4."""

import json

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core import setup_runs
from core.models import Event, Instance, Run
from core.setup_runs import REVISION_ENDING, REVISION_PROMPT, RunRefused, queue_executor, queue_revision, queue_run, run_setup
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures
from core.context_limit import at_start


@pytest.fixture
def instance(project, tmp_path):  # noqa: F811
    wt = tmp_path / "worktree-APP-7"
    wt.mkdir()
    return Instance.objects.create(project=project, worktree_path=str(wt), branch="feature/APP-7-a", issue_key="APP-7",
                                   n=12, state="absent", checked_at=timezone.now())


@pytest.fixture
def synced(monkeypatch):
    """What a finished executor run reads back, recorded instead of done."""
    calls = []
    for module, name in (("core.jira_sync", "sync_project_jira"), ("core.git_sync", "sync_project_git"),
                         ("core.instances", "sync_project_instances")):
        monkeypatch.setattr(f"{module}.{name}", lambda _project, _n=name: calls.append(_n))
    return calls


@pytest.mark.django_db
def test_the_executor_runs_in_the_issues_worktree_and_reads_back_what_it_did(
        project, instance, fake_claude, monkeypatch, synced, world):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "executor")
    world.prs = [{"url": "https://github.com/o/r/pull/9", "slug": "o/r", "number": 9}]  # its issue's, on GitHub
    monkeypatch.setenv("POSTGRES_PASSWORD", "must-not-leak")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    run = queue_executor(instance, by="s", note="keep the old API")
    assert (run.kind, run.issue_key, run.checkout_path, run.instance_id) == ("executor", "APP-7", instance.worktree_path, instance.pk)
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    assert run.pr_url == "https://github.com/o/r/pull/9"  # its issue's PR on GitHub (JSW-128)
    assert (run.marker, run.outcome) == ("", "")
    # Its end keeps the report (JSW-42) and its PRs, GitHub's by the issue's branch, for GET runs/<id>/: the PR its
    # report only mentions ("Builds on …/pull/3") is no PR of the run's (JSW-128).
    assert run.report.endswith("Builds on https://github.com/o/r/pull/3.\nPR: https://github.com/o/r/pull/9 (In Review)")
    assert [(pr["slug"], pr["number"]) for pr in run.prs] == [("o/r", 9)]
    assert APIClient().get(f"/api/v1/runs/{run.pk}/").json()["prs"] == run.prs
    called = json.loads(fake_claude.read_text())
    assert called["cwd"] == instance.worktree_path
    assert called["stdin"] == "/jira-sdlc:jira-task-executor keep the old API\n"
    # The run's environment is an allow-list: the app's secrets stay out; git over SSH gets through.
    assert "POSTGRES_PASSWORD" not in called["env"] and "SSH_AUTH_SOCK" in called["env"]
    assert synced == ["sync_project_jira", "sync_project_git", "sync_project_instances"]
    assert list(Event.objects.filter(type__startswith="run.").values_list("type", flat=True)) == [
        "run.queued", "run.started", "run.finished"]


RUN_258_REPORT = ("JSW-60: the run report\n"
                  "PRs: https://github.com/sdlctools/plugins/pull/319 (merges first), "
                  "https://github.com/sdlctools/jira-sdlc-web/pull/66\n"
                  "Status: In Review\n"
                  "QA: none, because nothing a browser shows changed\n"
                  "Found outside this issue: None")
# The reply names one of the PRs (review run 582): a PR link alone must not make it the report.
RUN_258_REPLY = ("The CI watcher hit its time limit; CI is still running on "
                 "https://github.com/sdlctools/jira-sdlc-web/pull/66. Nothing else to do here.")


@pytest.mark.django_db
def test_a_notice_after_the_report_keeps_the_report_its_prs_and_its_qa_line(
        project, instance, fake_claude, monkeypatch, synced, world):  # noqa: F811
    """JSW-116, run 258's shape: the executor wrote its report, then a background CI watcher it had started hit its
    time limit; Claude Code delivered the notice as a new turn, and the stream's last result is the two-line reply. The
    run keeps the report, its PRs and its QA line; its status and cost are the last result's."""
    monkeypatch.setenv("FAKE_CLAUDE", "executor")
    monkeypatch.setenv("FAKE_RESULT", RUN_258_REPORT)
    monkeypatch.setenv("FAKE_NOTICE", RUN_258_REPLY)
    world.prs = [{"url": f"https://github.com/{slug}/pull/{n}", "slug": slug, "number": n}
                 for slug, n in (("sdlctools/plugins", 319), ("sdlctools/jira-sdlc-web", 66))]
    run = queue_executor(instance, by="s")
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    assert run.report.endswith(RUN_258_REPORT) and RUN_258_REPLY not in run.report
    assert [(pr["slug"], pr["number"]) for pr in run.prs] == [("sdlctools/plugins", 319),
                                                              ("sdlctools/jira-sdlc-web", 66)]
    assert run.pr_url == "https://github.com/sdlctools/jira-sdlc-web/pull/66"
    assert run.qa["state"] == "none"  # its QA line, read by qa.executor_ended from the report
    assert run.cost_usd == 0.47  # the stream's last result: the run's whole cost


@pytest.mark.django_db
def test_a_late_result_without_a_report_never_replaces_one_and_a_later_report_wins():
    """JSW-116: ``report_result`` per kind: the last result that carries what the app reads off it; with none, the
    last result, as before."""
    from core.setup_runs import report_result

    def results(*texts):
        return [{"type": "result", "result": t} for t in texts]

    def picked(kind, *texts, note=""):
        return report_result(Run(kind=kind, note=note), results(*texts))["result"]

    reply = "The watcher ended. Nothing else to do."
    assert picked("executor", "PR: https://github.com/o/r/pull/9", reply) == "PR: https://github.com/o/r/pull/9"
    assert picked("executor", "done\nQA: owed, because out of time", reply).startswith("done")
    # A second report after the first (a revision in the same stream): the later one.
    assert picked("executor", "PR: https://github.com/o/r/pull/9", "PR: https://github.com/o/r/pull/10", reply) \
        == "PR: https://github.com/o/r/pull/10"
    assert picked("executor", "nothing yet", reply) == reply  # none carries one: the last, as before
    # A late reply that names a PR (review run 582) never replaces a report with its own line; with none, it's a PR
    # link against a PR link, and the later wins.
    report = "PRs: https://github.com/o/r/pull/9, https://github.com/o/s/pull/4\nQA: none, because backend only"
    late = "CI is still running on https://github.com/o/r/pull/9."
    assert picked("executor", report, late) == report
    assert picked("executor", report, late, "nothing else") == report
    assert picked("executor", "PR: https://github.com/o/r/pull/9", late) == late
    # A reviewer's report's own line is its Review Status heading since JSW-93 (contracts/reviewer-report.txt; its verdict
    # is its jsw/review record): a later result naming a PR never replaces it; without the heading, PR links rank it.
    review = "## Review Status: changes requested\nhttps://github.com/o/r/pull/9 and https://github.com/o/s/pull/4"
    assert picked("reviewer", review, reply) == review
    assert picked("reviewer", review, late) == review
    assert picked("reviewer", "Reviewed https://github.com/o/r/pull/9", late) == late
    assert picked("reviewer", "Reviewed https://github.com/o/r/pull/9", reply) == "Reviewed https://github.com/o/r/pull/9"
    assert picked("reviewer", "APPROVED — every dimension passes", reply) == reply  # the old line is no mark now
    assert picked("qa", "QA PASSED 3/3", reply) == "QA PASSED 3/3"
    assert picked("assigner", "Assignment report\nIssue: APP-12", reply).startswith("Assignment report")
    assert picked("survey", "SURVEY WRITTEN stack/survey", reply).startswith("SURVEY WRITTEN")
    from core.resolutions import MODE_LINE

    assert picked("executor", "CONFLICT NOT RESOLVED: the schema moved", reply, note=f"{MODE_LINE}\nresolve") \
        == "CONFLICT NOT RESOLVED: the schema moved"
    # A handover's brief has no mark of its own: its last result, as before.
    assert picked("handover", "the brief", reply) == reply
    assert report_result(Run(kind="executor"), []) is None


@pytest.mark.django_db
def test_one_executor_run_per_worktree_beside_the_setup_steps(project, instance, tmp_path):  # noqa: F811
    first = queue_executor(instance, by="s")
    with pytest.raises(RunRefused, match="for this worktree"):
        queue_executor(instance, by="s")
    other_wt = tmp_path / "worktree-APP-8"
    other_wt.mkdir()
    other = Instance.objects.create(project=project, worktree_path=str(other_wt), branch="feature/APP-8-b",
                                    issue_key="APP-8", n=13, state="absent", checked_at=timezone.now())
    assert queue_executor(other, by="s").checkout_path == str(other_wt)  # another worktree: beside it
    assert queue_run(project, "survey", by="s").kind == "survey"  # a Setup step isn't blocked by them
    assert first.status == "queued"
    instance.state = "stale"
    with pytest.raises(RunRefused, match="worktree is gone"):
        queue_executor(instance, by="s")


@pytest.mark.django_db
def test_ask_for_changes_resumes_the_executors_session_in_its_worktree(
        project, instance, fake_claude, monkeypatch, synced):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "executor")
    first = queue_executor(instance, by="s")
    run_setup(first.pk)
    first.refresh_from_db()
    revision = queue_revision(first, by="s", note="Rename the flag.")
    assert (revision.checkout_path, revision.instance_id, revision.issue_key) == (instance.worktree_path, instance.pk, "APP-7")
    run_setup(revision.pk)
    called = json.loads(fake_claude.read_text())
    revision.refresh_from_db()
    assert called["stdin"] == f"{at_start(revision)}\n\n" + REVISION_PROMPT.format(note="Rename the flag.", ending=REVISION_ENDING["executor"])
    assert called["argv"][called["argv"].index("--resume") + 1] == first.session_id


@pytest.mark.django_db
def test_the_setup_tab_shows_only_its_own_steps(project, instance):  # noqa: F811
    queue_executor(instance, by="s")
    latest = setup_runs.latest_runs(project)
    assert latest["survey"] is None and latest["stack"] is None and latest["history"] == []


@pytest.mark.django_db
def test_the_api_runs_the_executor_for_staff_and_follows_it(project, instance, staff, fake_claude, monkeypatch, synced,  # noqa: F811
                                                            world):
    world.prs = [{"url": "https://github.com/o/r/pull/9", "slug": "o/r", "number": 9}]
    url = f"/api/v1/projects/app/instances/{instance.pk}/runs/"
    assert APIClient().post(url, {"note": "x"}, format="json").status_code == 403
    r = staff.post(url, {"note": "x"}, format="json")
    assert r.status_code == 201 and r.json()["kind"] == "executor" and r.json()["issue_key"] == "APP-7"
    again = staff.post(url, {}, format="json")
    assert again.status_code == 400 and "for this worktree" in again.json()["error"]
    monkeypatch.setenv("FAKE_CLAUDE", "executor")
    run_setup(r.json()["id"])
    body = APIClient().get(url).json()
    assert body["latest"]["status"] == "done" and body["latest"]["pr_url"] == "https://github.com/o/r/pull/9"
    follow = APIClient().get(f"/api/v1/projects/app/runs/{r.json()['id']}/stream/?offset=0").json()
    assert [e["kind"] for e in follow["entries"]][-1] == "result" and follow["run"]["kind"] == "executor"
    row = next(i for i in APIClient().get("/api/v1/projects/app/instances/").json()["instances"] if i["issue_key"] == "APP-7")
    assert row["last_run"]["id"] == r.json()["id"]
    assert Run.objects.filter(kind="executor").count() == 1


@pytest.mark.django_db
def test_the_instances_urls_come_from_the_hooks_last_line_in_the_transcript(project, instance, synced, settings,  # noqa: F811
                                                                           tmp_path):  # noqa: F811
    settings.JSW_DATA_ROOT = tmp_path / "data"
    run = queue_executor(instance, by="s")
    folder = setup_runs.run_dir(run)
    folder.mkdir(parents=True)
    hook = 'bootstrap: ready\n{"urls": {"web app": "http://127.0.0.1:20120/", "bad": "javascript:x"}}\nbootstrap exit: 0'
    (folder / "stream.jsonl").write_text("\n".join(json.dumps(e) for e in [
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "bash .jst/bootstrap.sh"}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": hook}]}},
    ]) + "\n")
    assert setup_runs.hook_urls(run) == {"web app": "http://127.0.0.1:20120/"}
    Instance.objects.filter(pk=instance.pk).update(state="running")
    setup_runs.after_run(run)
    instance.refresh_from_db()
    assert instance.urls == {"web app": "http://127.0.0.1:20120/"}
    Instance.objects.filter(pk=instance.pk).update(state="absent", urls={})
    setup_runs.after_run(run)  # not running: no URLs to show
    instance.refresh_from_db()
    assert instance.urls == {}
