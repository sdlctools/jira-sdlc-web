"""Slice 6a (JSW-10): the executor run headless in an issue's worktree, on the run engine of slice 4."""

import json

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core import setup_runs
from core.models import Event, Instance, Run
from core.setup_runs import REVISION_ENDING, REVISION_PROMPT, RunRefused, queue_executor, queue_revision, queue_run, run_setup
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures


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
        project, instance, fake_claude, monkeypatch, synced):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "executor")
    monkeypatch.setenv("POSTGRES_PASSWORD", "must-not-leak")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    run = queue_executor(instance, by="s", note="keep the old API")
    assert (run.kind, run.issue_key, run.checkout_path, run.instance_id) == ("executor", "APP-7", instance.worktree_path, instance.pk)
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    assert run.pr_url == "https://github.com/o/r/pull/9"  # the last PR its report links
    assert (run.marker, run.outcome) == ("", "")
    # Its end keeps the report and the PRs it lists (JSW-42), for GET runs/<id>/.
    assert run.report.endswith("Builds on https://github.com/o/r/pull/3.\nPR: https://github.com/o/r/pull/9 (In Review)")
    assert [pr["number"] for pr in run.prs] == [3, 9] and run.prs[1]["slug"] == "o/r"
    assert APIClient().get(f"/api/v1/runs/{run.pk}/").json()["prs"] == run.prs
    called = json.loads(fake_claude.read_text())
    assert called["cwd"] == instance.worktree_path
    assert called["stdin"] == "/jira-sdlc:jira-task-executor keep the old API\n"
    # The run's environment is an allow-list: the app's secrets stay out; git over SSH gets through.
    assert "POSTGRES_PASSWORD" not in called["env"] and "SSH_AUTH_SOCK" in called["env"]
    assert synced == ["sync_project_jira", "sync_project_git", "sync_project_instances"]
    assert list(Event.objects.filter(type__startswith="run.").values_list("type", flat=True)) == [
        "run.queued", "run.started", "run.finished"]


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
    assert called["stdin"] == REVISION_PROMPT.format(note="Rename the flag.", ending=REVISION_ENDING["executor"])
    assert called["argv"][called["argv"].index("--resume") + 1] == first.session_id


@pytest.mark.django_db
def test_the_setup_tab_shows_only_its_own_steps(project, instance):  # noqa: F811
    queue_executor(instance, by="s")
    latest = setup_runs.latest_runs(project)
    assert latest["survey"] is None and latest["stack"] is None and latest["history"] == []


@pytest.mark.django_db
def test_the_api_runs_the_executor_for_staff_and_follows_it(project, instance, staff, fake_claude, monkeypatch, synced):  # noqa: F811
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
