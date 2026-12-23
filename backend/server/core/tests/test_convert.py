"""Convert to issue (JSW-123, PG3b; ``core.convert``): a playground's Convert runs the assigner's playground mode in its
worktree; on its ``CONVERTED`` marker the playground's row becomes the issue's in one transaction, so no sync makes a
second row at its path; a run without the marker leaves the playground as it was, and says why."""

import json
import os

import pytest

from core import convert
from core.git_sync import sync_project_git
from core.instance_ops import queue_op, refusal
from core.instances import sync_project_instances
from core.issue_work import issue_work
from core.models import Event, Instance, Run
from core.setup_runs import RunRefused, queue_executor, queue_revision, run_setup
from core.tests.test_instances import GIT, _git, home, staff  # noqa: F401 - fixtures
from core.tests.test_playgrounds import _made, pg  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude  # noqa: F401 - fixture

PR1, PR2 = "https://github.com/acme/app/pull/31", "https://github.com/acme/jira/pull/12"
ISSUE_BRANCH = "feature/DEM-5-tab-layout"


@pytest.fixture(autouse=True)
def no_jira(monkeypatch):
    """The read back's Jira sync reaches no Jira here: the rows under test are git's and the app's."""
    monkeypatch.setattr("core.jira_sync.sync_project_jira", lambda project: None)


def _worked(row: Instance) -> None:
    """A playground with a commit of its own, as a live session leaves one."""
    with open(os.path.join(row.worktree_path, "tabs.txt"), "w") as f:
        f.write("t\n")
    _git(row.worktree_path, "add", "tabs.txt")
    _git(row.worktree_path, *GIT, "commit", "-q", "-m", "tab layout")


def _renamed(row: Instance) -> None:
    """What the run's ``repos.sh to-issue`` does to the worktree's root: its branch renamed in place."""
    _git(row.worktree_path, "branch", "-m", row.branch, ISSUE_BRANCH)


def _live_rows(project, path):
    return list(Instance.objects.filter(project=project).exclude(state__in=Instance.RETIRED)
                .filter(worktree_path=path))


@pytest.mark.django_db
def test_convert_runs_the_playground_mode_in_its_worktree_and_the_row_becomes_the_issues(
        pg, staff, fake_claude, monkeypatch):  # noqa: F811
    row = _made(pg)
    _worked(row)
    r = staff.post(f"/api/v1/projects/demo/instances/{row.pk}/convert/",
                   {"note": "asked: tabs on the issue page"}, format="json")
    assert r.status_code == 201, r.json()
    run = Run.objects.get(pk=r.json()["id"])
    assert (run.kind, run.checkout_path, run.instance_id, run.issue_key) == ("convert", row.worktree_path, row.pk, "")
    assert run.note == "mode=playground-to-issue\nasked: tabs on the issue page"
    assert (run.model, run.team) == ("opus", "built-in")  # the assigner's seat
    # While it runs it holds the worktree: no second convert, no Discard, and still no issue's skill.
    with pytest.raises(RunRefused, match="a playground to issue run is queued for this worktree"):
        convert.queue_convert(row, by="s")
    assert "run is queued in this worktree" in refusal(row, "wipe")
    with pytest.raises(RunRefused, match="playground"):
        queue_executor(row, by="s")

    _renamed(row)  # the run's to-issue, mid-run
    monkeypatch.setenv("FAKE_RESULT", f"Converted the playground tab-layout to DEM-5.\nCONVERTED DEM-5 {PR1} {PR2}")
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    assert (run.outcome, run.marker, run.issue_key, run.issue_keys) == (
        "converted", f"CONVERTED DEM-5 {PR1} {PR2}", "DEM-5", ["DEM-5"])
    assert [pr["url"] for pr in run.prs] == [PR1, PR2] and run.pr_url == PR2
    called = json.loads(fake_claude.read_text())
    assert called["stdin"] == "/jira-sdlc:jira-task-assigner mode=playground-to-issue\nasked: tabs on the issue page\n"
    assert called["cwd"] == row.worktree_path

    row.refresh_from_db()
    assert (row.kind, row.issue_key, row.branch, row.retired) == ("issue", "DEM-5", ISSUE_BRANCH, False)
    converted = Event.objects.get(type="instance.converted")
    assert converted.payload["key"] == "DEM-5" and converted.payload["prs"] == [PR1, PR2]
    # The next sync reads it as the issue's own row: no second one at its path.
    sync_project_git(pg)
    sync_project_instances(pg)
    assert [r.pk for r in _live_rows(pg, row.worktree_path)] == [row.pk]
    row.refresh_from_db()
    assert (row.kind, row.issue_key, row.branch) == ("issue", "DEM-5", ISSUE_BRANCH)
    # The issue view: its instance, the convert run as the run that made it, its PRs.
    work = issue_work("DEM-5")
    assert [i["id"] for i in work["instances"]] == [row.pk]
    assert [r["id"] for r in work["runs"]["assigner"]] == [run.pk]
    assert work["prs"] == [PR1, PR2]
    # Converted: a second Convert, or a reply to this one, is refused; the issue's skills run there now.
    with pytest.raises(RunRefused, match="converted to DEM-5 already"):
        convert.queue_convert(row, by="s")
    with pytest.raises(RunRefused, match="converted to DEM-5 already"):
        queue_revision(run, by="s", note="again")
    assert staff.get(f"/api/v1/projects/demo/instances/{row.pk}/convert/").json()["latest"]["id"] == run.pk


@pytest.mark.django_db
@pytest.mark.parametrize("ending", ["not_converted", "no_marker", "failed", "near_miss"])
def test_a_run_without_the_marker_leaves_the_playground_and_says_why(pg, fake_claude, monkeypatch, ending):  # noqa: F811
    row = _made(pg)
    _worked(row)
    run = convert.queue_convert(row, by="s")
    if ending == "not_converted":
        monkeypatch.setenv("FAKE_RESULT", "NOT CONVERTED: the playground has no changes against its base")
    elif ending == "no_marker":
        monkeypatch.setenv("FAKE_RESULT", "I looked at the diff.")
    elif ending == "near_miss":
        monkeypatch.setenv("FAKE_RESULT", "CONVERTED DEM-5")  # no PR: no marker
    else:
        monkeypatch.setenv("FAKE_CLAUDE", "fail")
    run_setup(run.pk)
    run.refresh_from_db()
    row.refresh_from_db()
    assert (row.kind, row.issue_key, row.branch) == ("playground", "", "playground/tab-layout")
    assert run.issue_key == "" and run.issue_keys == []
    assert not Event.objects.filter(type="instance.converted").exists()
    if ending == "not_converted":
        assert (run.status, run.outcome) == ("done", "not_converted")
        assert run.marker == "NOT CONVERTED: the playground has no changes against its base"
    elif ending == "failed":
        assert run.status == "failed" and run.error.startswith("exit 3")
    else:
        assert (run.status, run.outcome, run.marker) == ("done", "", "")
    # The playground is as it was: it converts again.
    assert convert.queue_convert(row, by="s").kind == "convert"


@pytest.mark.django_db
def test_the_conversion_against_a_sync(pg, fake_claude, monkeypatch):  # noqa: F811
    """The rename comes mid-run, the marker at its end: every sync in between, and after, keeps one row at the path."""
    row = _made(pg)
    _worked(row)
    run = convert.queue_convert(row, by="s")
    _renamed(row)
    # A sync while the run works: git sees an issue branch at the playground's path; the playground holds the path.
    sync_project_git(pg)
    sync_project_instances(pg)
    assert [(r.pk, r.kind) for r in _live_rows(pg, row.worktree_path)] == [(row.pk, "playground")]
    # Its end, its row moved before any read back of its own.
    run.outcome, run.issue_key, run.status = "converted", "DEM-5", "done"
    run.save()
    assert convert.adopt(run).pk == row.pk
    assert convert.adopt(run) is None  # once
    sync_project_instances(pg)
    assert [(r.pk, r.kind, r.issue_key) for r in _live_rows(pg, row.worktree_path)] == [(row.pk, "issue", "DEM-5")]


@pytest.mark.django_db
def test_a_sync_whose_git_read_predates_the_rename_keeps_the_converted_row(pg, fake_claude):  # noqa: F811
    row = _made(pg)
    _worked(row)
    sync_project_git(pg)  # git read before the rename: its worktree is on playground/tab-layout
    run = convert.queue_convert(row, by="s")
    _renamed(row)
    Run.objects.filter(pk=run.pk).update(status="done", outcome="converted", issue_key="DEM-5")
    run.refresh_from_db()
    convert.adopt(run)
    sync_project_instances(pg)  # no key read for its path yet: the same worktree, not gone
    row.refresh_from_db()
    assert (row.kind, row.state != "gone") == ("issue", True)
    sync_project_git(pg)
    sync_project_instances(pg)
    assert [(r.pk, r.branch) for r in _live_rows(pg, row.worktree_path)] == [(row.pk, ISSUE_BRANCH)]


@pytest.mark.django_db
def test_a_converted_row_is_kept_only_until_git_reads_its_rename(pg, fake_claude):  # noqa: F811
    """The stale-read exemption holds while git's last read still has the worktree on its playground branch; once git
    reads it on a branch that names no issue, the row is gone as any issue row's would be, never left running and
    unread (review run 646)."""
    row = _made(pg)
    _worked(row)
    run = convert.queue_convert(row, by="s")
    _renamed(row)
    Run.objects.filter(pk=run.pk).update(status="done", outcome="converted", issue_key="DEM-5")
    run.refresh_from_db()
    convert.adopt(run)
    sync_project_git(pg)
    sync_project_instances(pg)
    row.refresh_from_db()
    assert (row.kind, row.issue_key, row.retired) == ("issue", "DEM-5", False)
    _git(row.worktree_path, "checkout", "-q", "-b", "scratch")  # the worktree leaves its issue branch
    sync_project_git(pg)
    sync_project_instances(pg)
    row.refresh_from_db()
    assert row.state == "gone"


@pytest.mark.django_db
def test_a_conversion_whose_end_was_missed_moves_on_the_next_sync(pg, fake_claude):  # noqa: F811
    row = _made(pg)
    run = convert.queue_convert(row, by="s")
    _renamed(row)
    # The app went down between the run's end and its after_run: the marker is kept, the row never moved.
    Run.objects.filter(pk=run.pk).update(status="done", outcome="converted", issue_key="DEM-5", issue_keys=["DEM-5"])
    sync_project_git(pg)
    sync_project_instances(pg)
    row.refresh_from_db()
    assert (row.kind, row.issue_key, row.branch) == ("issue", "DEM-5", ISSUE_BRANCH)
    assert len(_live_rows(pg, row.worktree_path)) == 1


@pytest.mark.django_db
def test_a_symlinked_path_is_the_same_worktree(pg, fake_claude, tmp_path):  # noqa: F811
    """A converted row whose path names the worktree through a symlink: the sync reads git's real path as that row."""
    row = _made(pg)
    _renamed(row)
    link = tmp_path / "linked"
    os.symlink(row.worktree_path, link)
    Instance.objects.filter(pk=row.pk).update(worktree_path=str(link), kind="issue", issue_key="DEM-5",
                                              branch=ISSUE_BRANCH)
    sync_project_git(pg)
    sync_project_instances(pg)
    live = Instance.objects.filter(project=pg).exclude(state__in=Instance.RETIRED)
    assert [(r.pk, r.issue_key) for r in live] == [(row.pk, "DEM-5")]


@pytest.mark.django_db
def test_convert_is_refused_where_it_cant_run(pg, staff, settings, anon_api):  # noqa: F811
    row = _made(pg)
    issue = Instance.objects.create(project=pg, kind="issue", worktree_path=row.worktree_path + "-x", state="absent",
                                    issue_key="DEM-9", branch="feature/DEM-9-x", checked_at=row.checked_at)
    with pytest.raises(RunRefused, match="converted to DEM-9 already"):
        convert.queue_convert(issue, by="s")
    r = anon_api.post(f"/api/v1/projects/demo/instances/{row.pk}/convert/", {}, format="json")
    assert r.status_code in (401, 403)
    op = queue_op(row, "stop", by="s")  # an op under way
    with pytest.raises(RunRefused, match="its stop is queued"):
        convert.queue_convert(row, by="s")
    op.status = "done"
    op.save()
    settings.JSW_INSTANCE = "7"  # an instance never creates a Jira issue (JSW-126)
    r = staff.post(f"/api/v1/projects/demo/instances/{row.pk}/convert/", {}, format="json")
    assert r.status_code == 403 and "doesn't start a Convert to issue run" in r.json()["error"]
    assert not Run.objects.filter(kind="convert").exists()


@pytest.fixture
def anon_api():
    from rest_framework.test import APIClient

    return APIClient()


def test_the_marker_is_the_last_line_only():
    assert convert.convert_marker(f"CONVERTED DEM-5 {PR1}\nand then I said more")[1] == ""
    assert convert.convert_marker(f"Done.\n`CONVERTED DEM-5 {PR1}`\n")[1:3] == ("converted", "DEM-5")
    assert convert.note_for("") == "mode=playground-to-issue"


@pytest.mark.django_db
def test_the_lead_acts_on_a_convert_run_as_on_an_assigners(pg, staff, fake_claude):  # noqa: F811
    """A convert run is ``plan`` (``setup_views.RUN_SCOPE``), as the assigner's: the lead that may start one answers its
    cards, relays the user's answer, cancels it and replies to it; a manager without ``plan`` is refused each (review
    run 646: it fell back to ``settings``, the user's only)."""
    from core import asks
    from core.tests.test_agents import client, lead_for, token_for
    from core.tests.test_asks import QUESTION

    answers = [{"id": "q1", "pick": ["Keep the old bases"]}, {"id": "q2", "pick": ["Kafka"]}]
    row = _made(pg)
    lead, _ = lead_for(label="lead-1")
    free, _ = token_for(scopes=("read", "run", "answer"), label="m-free")
    runs = "/api/v1/projects/demo/setup/runs"

    queued = convert.queue_convert(row, by="s")
    r = client(free).post(f"{runs}/{queued.pk}/cancel/", {}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "m-free has no plan scope"})
    r = lead.post(f"{runs}/{queued.pk}/cancel/", {}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["status"] == "cancelled"

    run = convert.queue_convert(row, by="s")
    Run.objects.filter(pk=run.pk).update(status="running")
    run.refresh_from_db()
    cards = f"/api/v1/projects/demo/runs/{run.pk}/asks"
    asked = asks.file_ask(run, {"tool_name": "AskUserQuestion", "input": QUESTION})
    relayed = asks.file_ask(run, {"tool_name": "AskUserQuestion", "input": QUESTION})
    r = client(free).post(f"{cards}/{asked.pk}/answer/", {"answers": answers}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "m-free has no plan scope"})
    r = lead.post(f"{cards}/{asked.pk}/answer/", {"answers": answers}, format="json")
    assert r.status_code == 200, r.json()
    r = lead.post(f"{cards}/{relayed.pk}/answer/", {"answers": answers, "relayed": True}, format="json")
    assert r.status_code == 200, r.json()
    relayed.refresh_from_db()
    assert relayed.decided_by == "human:s (relayed by lead-1)"

    # It stopped short of its marker: the lead replies to the same conversion (a fresh Convert would make a 2nd issue).
    Run.objects.filter(pk=run.pk).update(status="done", session_id="sess-convert-1")
    r = client(free).post(f"{runs}/{run.pk}/revise/", {"note": "go on"}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "m-free has no plan scope"})
    r = lead.post(f"{runs}/{run.pk}/revise/", {"note": "go on"}, format="json")
    assert r.status_code == 201, r.json()
    assert (r.json()["kind"], r.json()["revises"]) == ("convert", run.pk)


@pytest.mark.django_db
def test_the_chat_beside_convert_to_issue(pg, staff, fake_claude, monkeypatch):  # noqa: F811
    """JSW-124 on JSW-123: a chat turn and a convert share the worktree one at a time; a turn's end never runs the
    issue's after_run; once converted the chat is read only, and a turn stopped on the usage limit is never resumed in
    the issue's worktree under the playground's rules."""
    from datetime import timedelta

    from django.utils import timezone

    from core import playground_chat, setup_runs

    row = _made(pg)
    ended = []
    real_after_run = setup_runs.after_run
    monkeypatch.setattr(setup_runs, "after_run", lambda run: (ended.append(run.kind), real_after_run(run))[1])
    turn = playground_chat.say(row, "Lay the tabs out on the left.", by="s")
    with pytest.raises(RunRefused, match="playground chat run is queued for this worktree"):
        convert.queue_convert(row, by="s")  # the turn holds the worktree
    assert run_setup(turn.pk)["status"] == "done" and ended == []  # a chat turn has no issue to move on
    _worked(row)
    # The usage limit stops the turn (as the run's end records it).
    Run.objects.filter(pk=turn.pk).update(status="failed", outcome="limit_stopped",
                                          limit_resets_at=timezone.now() + timedelta(hours=1))
    turn.refresh_from_db()

    run = convert.queue_convert(row, by="s")
    chat = playground_chat.read(row)
    assert chat["held_by"] == run.pk and f"(run {run.pk})" in chat["refusal"]
    with pytest.raises(playground_chat.ChatRefused, match=f"run {run.pk}"):
        playground_chat.say(row, "More.", by="s")
    _renamed(row)
    monkeypatch.setenv("FAKE_RESULT", f"CONVERTED DEM-5 {PR1}")
    assert run_setup(run.pk)["status"] == "done" and ended == ["convert"]
    row.refresh_from_db()
    assert (row.kind, row.issue_key) == ("issue", "DEM-5")

    # Converted: the chat is kept, read only, and its limit-stopped turn isn't resumed (API, and the function).
    chat = playground_chat.read(row)
    assert [t["id"] for t in chat["turns"]] == [turn.pk] and chat["refusal"] == playground_chat.CONVERTED
    assert chat["held_by"] is None
    r = staff.post(f"/api/v1/projects/demo/runs/{turn.pk}/resume/", {}, format="json")
    assert r.status_code in (400, 409) and "converted to an issue" in r.json()["error"], r.json()
    monkeypatch.setattr(setup_runs.usage_limit, "window_open", lambda **kw: pytest.fail("Resume now opened the window"))
    with pytest.raises(RunRefused, match="converted to an issue"):
        setup_runs.queue_resume(turn, by="s", resume_now=True)  # refused before it opens the usage window
    assert not Run.objects.filter(kind="playground", revises=turn).exists()
