"""JSW-23: an issue's work in one read (runs by key, with or without an instance) and the Active page."""

from datetime import datetime, timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core import go_on, landing
from core.models import ClaudeConversation, Instance, InstanceOp, JiraIssue, Landing, MachineAnswer, Project, Run, RunAsk


@pytest.fixture
def project(tmp_path):
    return Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), jira_key="APP", jira_url="x.atlassian.net")


@pytest.fixture
def git_calls(monkeypatch):
    """The serializer's git-reading fields, counted per instance instead of run."""
    calls = []
    monkeypatch.setattr(landing, "latest_tips", lambda project: calls.append(("tips", project.pk)) or {".": {}})
    monkeypatch.setattr(landing, "behind", lambda instance, tips, landed: calls.append(("behind", instance.pk)) or [])
    monkeypatch.setattr(landing, "refusal", lambda instance: calls.append(("refusal", instance.pk)) or "")
    return calls


def _instance(project, key, path, **over):
    return Instance.objects.create(project=project, worktree_path=path, branch=f"feature/{key}-x", issue_key=key, n=7,
                                   state=over.pop("state", "running"), checked_at=timezone.now(), **over)


def _run(project, kind, key="", **over):
    return Run.objects.create(project=project, kind=kind, issue_key=key, status=over.pop("status", "done"), **over)


def _get(path):
    return APIClient().get(path)


@pytest.mark.django_db
def test_a_wiped_issues_runs_are_found_by_key_and_the_assigner_run_by_its_issue_keys(project):
    JiraIssue.objects.create(project=project, key="APP-18", summary="Wiped", status="Done", type="Story")
    JiraIssue.objects.create(project=project, key="APP-30", summary="Its sub-task", status="To Do", parent_key="APP-18")
    planned = _run(project, "assigner", issue_keys=["APP-17", "APP-18"], note="plan it", cost_usd=3.0)
    _run(project, "assigner", issue_keys=["APP-99"])
    # Its worktree was wiped: the runs kept their key and lost their instance.
    first = _run(project, "executor", "APP-18", checkout_path="/w/worktree-APP-18", cost_usd=1.5,
                 pr_url="https://github.com/o/app/pull/4")
    review = _run(project, "reviewer", "APP-18", checkout_path="/w/worktree-APP-18", cost_usd=0.5, outcome="approved",
                  pr_url="https://github.com/o/app/pull/4")
    _run(project, "executor", "APP-180")  # a key that only starts the same
    Landing.objects.create(project=project, issue_key="APP-18", worktree_path="/w/worktree-APP-18",
                           branch="feature/APP-18-x", status="done", merged=["https://github.com/o/app/pull/4"])
    ClaudeConversation.objects.create(project=project, provider="claude-code", session_id="s1", skill="jira-task-executor",
                                      issue_key="APP-18")

    body = _get("/api/v1/issues/APP-18/work/").json()

    assert body["project"]["slug"] == "app" and body["issue"]["summary"] == "Wiped"
    assert (body["instances"], body["shown"]) == ([], None)
    assert [r["id"] for r in body["runs"]["executor"]] == [first.pk]
    assert [r["id"] for r in body["runs"]["reviewer"]] == [review.pk]
    assert [r["id"] for r in body["runs"]["assigner"]] == [planned.pk]
    assert body["runs"]["executor"][0]["instance"] is None
    assert [ln["status"] for ln in body["landings"]] == ["done"]
    assert [c["session_id"] for c in body["conversations"]] == ["s1"]
    assert body["subtasks"] == [{"key": "APP-30", "summary": "Its sub-task", "status": "To Do"}]
    assert body["where"] == {"branch": "feature/APP-18-x", "worktree": "/w/worktree-APP-18"}
    assert body["prs"] == ["https://github.com/o/app/pull/4"]
    # The assigner's cost isn't the issue's: it planned two.
    assert body["cost"] == {"usd": 2.0, "measured": 2, "runs": 2}
    assert (body["done"], body["live"]) == (True, "")


@pytest.mark.django_db
def test_an_issue_the_sync_hasnt_seen_is_read_from_its_rows_and_an_unknown_one_is_404(project):
    _run(project, "executor", "APP-5", status="running")
    body = _get("/api/v1/issues/APP-5/work/").json()
    assert (body["issue"], body["project"]["slug"], body["live"]) == (None, "app", "running")
    assert _get("/api/v1/issues/APP-6/work/").status_code == 404
    assert _get("/api/v1/issues/NOPE-1/work/").status_code == 404
    assert _get("/api/v1/issues/APP-5/work/?instance=x").status_code == 400


@pytest.mark.django_db
def test_only_the_instance_shown_reads_git(project, git_calls):
    JiraIssue.objects.create(project=project, key="APP-20", status="In Progress")
    old = _instance(project, "APP-20", "/w/old-APP-20", state="stopped")
    new = _instance(project, "APP-20", "/w/worktree-APP-20")
    Instance.objects.filter(pk=old.pk).update(created=timezone.now() - timedelta(days=2))

    body = _get("/api/v1/issues/APP-20/work/").json()
    assert body["shown"] == new.pk and [i["id"] for i in body["instances"]] == [new.pk, old.pk]
    rows = {i["id"]: i for i in body["instances"]}
    assert (rows[new.pk]["behind"], rows[new.pk]["landing_refusal"]) == ([], "")
    assert (rows[old.pk]["behind"], rows[old.pk]["landing_refusal"]) == (None, None)
    assert {pk for what, pk in git_calls if what != "tips"} == {new.pk}

    git_calls.clear()
    body = _get(f"/api/v1/issues/APP-20/work/?instance={old.pk}").json()
    assert body["shown"] == old.pk and body["where"]["worktree"] == "/w/old-APP-20"
    assert {pk for what, pk in git_calls if what != "tips"} == {old.pk}


@pytest.mark.django_db
def test_the_active_page_groups_what_waits_on_you_first_then_what_runs(project, git_calls):
    for key, status in (("APP-1", "In Progress"), ("APP-2", "In Review"), ("APP-3", "In Progress"), ("APP-4", "Done"),
                        ("APP-5", "In Review"), ("APP-6", "Done")):
        JiraIssue.objects.create(project=project, key=key, summary=f"{key} summary", status=status)
    # APP-1: an executor run asking a question.
    one = _instance(project, "APP-1", "/w/worktree-APP-1")
    asking = _run(project, "executor", "APP-1", status="running", instance=one)
    RunAsk.objects.create(setup_run=asking, kind="question", status="pending")
    # APP-2: approved by the reviewer, not merged yet.
    _instance(project, "APP-2", "/w/worktree-APP-2", state="stopped")
    _run(project, "reviewer", "APP-2", outcome="approved")
    machine_says(project, "APP-2", "approved", "merge", "user")  # the machine's answer: the user merges
    # APP-3: an op running; APP-5: an instance and nothing going.
    three = _instance(project, "APP-3", "/w/worktree-APP-3")
    InstanceOp.objects.create(instance=three, action="start", status="running")
    _instance(project, "APP-5", "/w/worktree-APP-5", state="absent")
    # APP-4: Done, with its instance left: not in flight. APP-6: Done, but its landing still runs.
    _instance(project, "APP-4", "/w/worktree-APP-4")
    Landing.objects.create(project=project, issue_key="APP-6", worktree_path="/w/x", branch="b", status="running")

    body = _get("/api/v1/active/").json()

    rows = {r["key"]: r for r in body["rows"]}
    # Each group by its latest run, newest first (APP-2's review came after APP-1's run), then by key.
    assert [r["key"] for r in body["rows"]] == ["APP-2", "APP-1", "APP-3", "APP-6", "APP-5"]
    assert (rows["APP-1"]["group"], rows["APP-1"]["waiting_on"]) == ("waiting", "ask")
    assert (rows["APP-2"]["group"], rows["APP-2"]["waiting_on"]) == ("waiting", "approved")
    assert (rows["APP-3"]["group"], rows["APP-6"]["group"], rows["APP-5"]["group"]) == ("running", "running", "rest")
    assert rows["APP-1"]["latest_run"]["kind"] == "executor" and rows["APP-5"]["latest_run"] is None
    # Its start (null while queued) and the context levels, for the row's time and context columns.
    assert (rows["APP-1"]["latest_run"]["started"], rows["APP-1"]["latest_run"]["context_levels"]) == (None, {"warn": 90, "high": 97})
    asking.started = timezone.now()
    asking.save(update_fields=["started"])
    again = {r["key"]: r for r in _get("/api/v1/active/").json()["rows"]}["APP-1"]["latest_run"]
    assert datetime.fromisoformat(again["started"]) == asking.started
    assert rows["APP-2"]["stack"] == {"n": 7, "state": "stopped"} and rows["APP-6"]["stack"] is None
    assert rows["APP-1"]["project"] == {"slug": "app", "name": "App", "jira_key": "APP"}
    assert body["live"] is True
    # JSW-96: each row's kind, the page its link opens; APP-3 is a story once the machine reads it one (JSW-92).
    assert {r["kind"] for r in body["rows"]} == {"issue"}
    JiraIssue.objects.filter(key="APP-3").update(type="Story")
    JiraIssue.objects.create(project=project, key="APP-30", type="Subtask", parent_key="APP-3")
    assert {r["key"]: r["kind"] for r in _get("/api/v1/active/").json()["rows"]}["APP-3"] == "issue"  # not read yet
    MachineAnswer.objects.create(project=project, issue_key="APP-3", kind="story")
    assert {r["key"]: r["kind"] for r in _get("/api/v1/active/").json()["rows"]}["APP-3"] == "story"
    assert git_calls == []  # the list reads no git

    # Merged since the approval (the machine reads it merged): no longer waiting.
    Landing.objects.create(project=project, issue_key="APP-2", worktree_path="/w/worktree-APP-2", branch="b", status="done")
    machine_says(project, "APP-2", "merged", "-", "-")
    rows = {r["key"]: r for r in _get("/api/v1/active/").json()["rows"]}
    assert rows["APP-2"]["group"] == "rest"


def machine_says(project, key, state, action, who):
    """The machine's kept ``repos.sh next`` answer for ``key`` (JSW-92: what waits on the user is its ``who=user``)."""
    MachineAnswer.objects.update_or_create(project=project, issue_key=key, defaults={
        "kind": "single", "state": state, "known": state, "answer": {"state": state, "action": action, "who": who}})


@pytest.mark.django_db
def test_waiting_on_you_approved_is_the_machines_merge_by_the_user_never_the_run_history(project):
    """Review run 571, finding 6: "Waiting on you: approved" reads the machine's answer (``action=merge``,
    ``who=user``: approved, or merging the landing PR), never the app's own rule from its runs and landings. An app
    approval the machine doesn't read approved (an old one with no record) waits on nobody; an approval recorded
    outside the app does."""
    JiraIssue.objects.create(project=project, key="APP-24", status="In Review")
    _instance(project, "APP-24", "/w/worktree-APP-24", state="stopped")
    _run(project, "reviewer", "APP-24", outcome="approved")
    machine_says(project, "APP-24", "in-review", "review", "model")  # no jsw/review record on its head
    assert _get("/api/v1/issues/APP-24/work/").json()["waiting_on"] == ""
    Run.objects.filter(issue_key="APP-24").delete()
    machine_says(project, "APP-24", "approved", "merge", "user")  # a session's recorded approval
    body = _get("/api/v1/issues/APP-24/work/").json()
    assert (body["live"], body["waiting_on"]) == ("waiting", "approved")
    machine_says(project, "APP-24", "merging", "merge", "user")
    assert _get("/api/v1/issues/APP-24/work/").json()["waiting_on"] == "approved"
    machine_says(project, "APP-24", "unknown", "retry", "-")
    assert _get("/api/v1/issues/APP-24/work/").json()["waiting_on"] == ""


@pytest.mark.django_db
def test_a_landing_whose_own_review_comes_after_it_ends_the_wait_for_a_merge(project):
    """JSW-25: with member repos a landing queued the reviewer for its landing PR after the landing row existed (until
    JSW-87), so that review is the issue's latest run, created after the landing: the landing still counts as the merge.
    The run names its landing (``requested_by`` "landing <pk>", JSW-88: no landing row keeps it)."""
    JiraIssue.objects.create(project=project, key="APP-23", status="In Review")
    _instance(project, "APP-23", "/w/worktree-APP-23", state="stopped")
    _run(project, "reviewer", "APP-23", outcome="approved")
    landed = Landing.objects.create(project=project, issue_key="APP-23", worktree_path="/w/worktree-APP-23", branch="b",
                                    status="running")
    own = _run(project, "reviewer", "APP-23", outcome="approved")
    assert own.created > landed.created
    Run.objects.filter(pk=own.pk).update(requested_by=f"landing {landed.pk}")  # the run names its landing
    Landing.objects.filter(pk=landed.pk).update(status="done", finished=timezone.now())
    machine_says(project, "APP-23", "merged", "-", "-")  # what waits is the machine's answer (JSW-92)

    body = _get("/api/v1/issues/APP-23/work/").json()
    assert (body["live"], body["waiting_on"]) == ("", "")
    assert [r["landing_review"] for r in body["runs"]["reviewer"]] == [landed.pk, None]
    assert {r["key"]: r["group"] for r in _get("/api/v1/active/").json()["rows"]}["APP-23"] == "rest"

    # Another approval after that landing (a new review of new work) waits for a merge again.
    _run(project, "reviewer", "APP-23", outcome="approved")
    machine_says(project, "APP-23", "approved", "merge", "user")
    assert _get("/api/v1/issues/APP-23/work/").json()["waiting_on"] == "approved"


@pytest.mark.django_db
def test_issues_with_no_stack_and_no_run_are_quiet(project):
    """JSW-25: an old worktree with no ./stack and no run is no work in flight; the page folds those away."""
    for key in ("APP-1", "APP-2", "APP-3"):
        JiraIssue.objects.create(project=project, key=key, status="In Review")
    _instance(project, "APP-1", "/w/worktree-APP-1", state="no_stack")
    _instance(project, "APP-2", "/w/worktree-APP-2", state="no_stack")
    _run(project, "executor", "APP-2")
    _instance(project, "APP-3", "/w/worktree-APP-3", state="absent")  # planned, not run yet: work to come

    rows = {r["key"]: r["group"] for r in _get("/api/v1/active/").json()["rows"]}
    assert rows == {"APP-2": "rest", "APP-3": "rest", "APP-1": "quiet"}
    assert [r["key"] for r in _get("/api/v1/active/").json()["rows"]][-1] == "APP-1"


@pytest.mark.django_db
def test_an_issue_with_many_runs_reads_how_they_go_on_once(project, tmp_path, monkeypatch):
    """JSW-177: the runs of one kind in one worktree are one line, however many are shown."""
    instance = Instance.objects.create(project=project, worktree_path=str(tmp_path), branch="feature/APP-9-x", issue_key="APP-9",
                                       n=9, state="stopped", checked_at=timezone.now())
    asked, read = [], go_on.read_line
    monkeypatch.setattr(go_on, "read_line", lambda run, *a: asked.append(run.pk) or read(run, *a))
    for i in range(8):
        Run.objects.create(project=project, kind="executor", instance=instance, issue_key="APP-9", checkout_path=str(tmp_path),
                           status="done", session_id=f"s{i}", pid=4_194_304, finished=timezone.now())
    work = APIClient().get("/api/v1/issues/APP-9/work/").json()
    assert len(asked) <= 2 and len(work["runs"]["executor"]) == 8  # the list's, and the worktree's own latest run
    latest, *before = work["runs"]["executor"]
    assert latest["go_on"] == {"from": latest["id"], "how": "changes", "refused": ""}
    assert all(run["go_on"]["refused"] == f"run {latest['id']} came after run {run['id']}: go on from that one" for run in before)
