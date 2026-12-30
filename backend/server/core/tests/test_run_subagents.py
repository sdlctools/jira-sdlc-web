"""How a run's subagents stand (``core.run_subagents``): which its end names, what a resume tells its session of them, and
the one press on a run that went on without them. The transcripts are of the shape Claude Code 2.1.358 writes."""

from datetime import timedelta

import pytest
from django.utils import timezone

from core import liveness, run_subagents
from core.models import Job, Run
from core.run_again import BACKGROUND, LOST_NOTE, NAMED_MAX, REQUEST_DO, again, subagents_request
from core.setup_runs import NOTE_MAX, RESUME_NOTE, queue_resume, run_dir
from core.tests import claude_files as cf
from core.tests.test_playground_chat import playground  # noqa: F401 - fixture
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

NOW = timezone.now()


@pytest.fixture(autouse=True)
def scratch(settings, tmp_path, db):
    settings.JSW_DATA_ROOT = tmp_path / "data"


def _ago(minutes):
    return NOW - timedelta(minutes=minutes)


def _run(row, start=60, *, session="s1", minutes=30, status="done", **more) -> Run:
    run = Run.objects.create(**{
        "project": row.project, "kind": "playground", "instance": row, "note": "Go.", "session_id": session,
        "checkout_path": row.worktree_path, "status": status, "started": _ago(start),
        "finished": None if status in ("queued", "running") else _ago(start - minutes), **more})
    Run.objects.filter(pk=run.pk).update(created=_ago(start))
    # claude answered in it: its session can be resumed
    stream = run_dir(run) / "stream.jsonl"
    stream.parent.mkdir(parents=True, exist_ok=True)
    stream.write_text('{"type":"assistant","message":{"content":[]}}\n')
    if session:
        cf.conversation(row.worktree_path, session)
    return Run.objects.get(pk=run.pk)


def _agent(row, one, script, *, description=None, session="s1", finished=True, **meta):
    cf.subagent(row.worktree_path, session, one, script, finished=finished,
                meta={"description": description or f"Do {one}", **meta})


def _at(minutes_ago) -> cf.Script:
    return cf.Script(_ago(minutes_ago)).user("Go.").says(call=("c", "Bash", {"command": "make"})).result("c")


def _named(run) -> list[tuple]:
    return [(one["id"], one["state"]) for one in run_subagents.of_run(run)]


def _stopped_at(run) -> str:
    return run.finished.strftime("%Y-%m-%d %H:%M UTC")


# --- which its end names -----------------------------------------------------------------------------------------------


def test_a_runs_end_names_those_that_stopped_or_failed_and_never_finished(playground):  # noqa: F811
    run = _run(playground)
    _agent(playground, "a1", _at(58).limit(), description="Reader 1: the\nbackend")
    _agent(playground, "a2", _at(57).says("API Error: 529 Overloaded", isApiErrorMessage=True))
    _agent(playground, "a3", _at(56).user("[Request interrupted by user for tool use]"), finished=False)
    _agent(playground, "a4", _at(55), finished=False)  # cut off in the middle: its process died
    _agent(playground, "a5", _at(54).says("Done."))
    assert _named(run) == [("a1", "limit"), ("a2", "failed"), ("a3", "stopped"), ("a4", "lost")]
    assert run_subagents.of_run(run)[0] == {"id": "a1", "description": "Reader 1: the backend", "state": "limit", "parent": ""}


def test_one_that_was_resumed_and_finished_is_named_no_more(playground):  # noqa: F811
    first = _run(playground, 100)
    _agent(playground, "a1", _at(98).limit())
    assert _named(first) == [("a1", "limit")]
    second = _run(playground, 50, revises=first)
    script = _at(98).limit()
    script.at = _ago(49)
    _agent(playground, "a1", script.woken().says("Done."))
    assert (_named(first), _named(second)) == ([], [])


def test_one_that_was_resumed_and_stopped_again_is_named_by_the_run_it_last_worked_in(playground):  # noqa: F811
    first = _run(playground, 100)
    second = _run(playground, 50, revises=first)
    script = _at(98).limit()
    script.at = _ago(49)
    _agent(playground, "a1", script.woken().says(call=("d", "Bash", {})).result("d").limit())
    _agent(playground, "a2", _at(97).limit())  # nobody resumed this one
    assert (_named(first), _named(second)) == ([("a2", "limit")], [("a1", "limit")])


def test_one_whose_work_was_started_anew_under_another_id_stays_named(playground):  # noqa: F811
    """The app can't know the second did the first's work: the session judges."""
    run = _run(playground)
    _agent(playground, "a1", _at(58).limit(), description="Reader 1")
    _agent(playground, "a2", _at(50).says("Done."), description="Reader 1")
    assert _named(run) == [("a1", "limit")]


def test_a_subagents_own_subagent_is_named_with_the_one_that_started_it(playground):  # noqa: F811
    run = _run(playground)
    _agent(playground, "mid", _at(58).says("Done without it."), description="Middle")
    _agent(playground, "leaf", _at(57).limit(), description="Leaf", parentAgentId="mid", spawnDepth=2)
    assert [(one["id"], one["parent"]) for one in run_subagents.of_run(run)] == [("leaf", "mid")]
    assert '- "Leaf", agent id leaf (started by your subagent "Middle")' in subagents_request(run_subagents.to_resume(run))


def test_nothing_is_named_while_a_run_is_under_way_nor_for_one_at_work(playground):  # noqa: F811
    first = _run(playground, 100)
    live = _run(playground, 5, status="running", revises=first)
    _agent(playground, "a1", _at(98).limit())
    script = _at(97).limit()
    script.at = _ago(4)
    _agent(playground, "a2", script.woken().says(call=("d", "Bash", {})), finished=False)
    assert (_named(first), _named(live)) == ([("a1", "limit")], [])
    assert {one.agent.id: one.state for one in run_subagents.of_session([first, live])} == {"a1": "limit", "a2": "working"}


def test_a_run_with_no_session_or_no_subagents_names_none(playground):  # noqa: F811
    assert _named(_run(playground, session="")) == [] and _named(_run(playground)) == []


# --- where it is read --------------------------------------------------------------------------------------------------


def test_the_chat_the_run_and_its_follow_say_the_same(playground, staff):  # noqa: F811
    first = _run(playground, 100)
    second = _run(playground, 50, revises=first)
    _run(playground, 20, session="s2")
    _agent(playground, "a1", _at(98).limit(), description="Reader 1")
    named = [{"id": "a1", "description": "Reader 1", "state": "limit", "parent": ""}]
    turns = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()["turns"]
    assert [t["unfinished_subagents"] for t in turns] == [named, [], []]
    assert staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/?chat={first.pk}").json()["turns"][0]["unfinished_subagents"] == named
    assert staff.get(f"/api/v1/runs/{first.pk}/").json()["unfinished_subagents"] == named
    assert staff.get(f"/api/v1/projects/app/runs/{first.pk}/stream/").json()["run"]["unfinished_subagents"] == named
    assert staff.get(f"/api/v1/runs/{second.pk}/").json()["unfinished_subagents"] == []


def test_an_issues_run_reads_the_same(playground, staff):  # noqa: F811
    run = _run(playground, kind="executor", instance=None)
    _agent(playground, "a1", _at(58).limit())
    assert [one["id"] for one in staff.get(f"/api/v1/runs/{run.pk}/").json()["unfinished_subagents"]] == ["a1"]


# --- what a resume tells the session -----------------------------------------------------------------------------------


def test_a_resume_after_the_limit_names_each_that_stopped_on_it(playground):  # noqa: F811
    earlier = _run(playground, 100)
    run = _run(playground, 50, revises=earlier, status="failed", outcome="limit_stopped")
    _agent(playground, "a0", _at(98).limit(), description="From an earlier turn")
    _agent(playground, "a1", _at(48).limit(), description="Reader 1: the backend")
    _agent(playground, "a2", _at(47).says("Done."), description="Reader 2")
    _agent(playground, "a3", _at(46).says("API Error: 529 Overloaded", isApiErrorMessage=True), description="Reader 3")
    resumed = queue_resume(run, by="s")
    assert resumed.note == "\n".join([
        f"{RESUME_NOTE.format(at=_stopped_at(run))} {BACKGROUND}", "",
        "2 of your subagents stopped on the usage limit and haven't finished since:",
        '- "From an earlier turn", agent id a0',
        '- "Reader 1: the backend", agent id a1', "", REQUEST_DO])
    assert "SendMessage" in REQUEST_DO and "start it again with the same task" in REQUEST_DO


def test_with_none_stopped_the_resumes_note_is_as_it_was(playground):  # noqa: F811
    run = _run(playground, status="failed", outcome="limit_stopped")
    _agent(playground, "a1", _at(58).says("Done."))
    assert queue_resume(run, by="s").note == f"{RESUME_NOTE.format(at=_stopped_at(run))} {BACKGROUND}"


def test_a_nested_one_whose_starter_stopped_too_is_its_starters_to_resume(playground):  # noqa: F811
    run = _run(playground, status="failed", outcome="limit_stopped")
    _agent(playground, "mid", _at(58).limit(), description="Middle")
    _agent(playground, "leaf", _at(57).limit(), description="Leaf", parentAgentId="mid", spawnDepth=2)
    lines = queue_resume(run, by="s").note.splitlines()
    assert '- "Middle", agent id mid' in lines
    assert '- "Leaf", agent id leaf: started by "Middle", in this list too, so have that one resume it' in lines


def test_one_alone_is_said_as_one(playground):  # noqa: F811
    run = _run(playground)
    _agent(playground, "a1", _at(58).limit())
    assert subagents_request(run_subagents.to_resume(run)).startswith(
        "1 of your subagents stopped on the usage limit and hasn't finished since:")
    assert subagents_request([]) == ""


def test_a_long_list_still_fits_a_note(playground):  # noqa: F811
    run = _run(playground, status="failed", outcome="limit_stopped")
    for n in range(300):
        _agent(playground, f"a{n:016d}", _at(58).limit(), description="Read this part of the diff " * 20)
    note = queue_resume(run, by="s").note  # queue_run refuses a longer one
    assert len(note) <= NOTE_MAX and note.startswith("You stopped") and note.endswith(REQUEST_DO)
    assert note.count('- "Read this part') == NAMED_MAX and "agent id alone: " in note and ", and 60 more" in note


def test_a_lost_run_names_those_cut_off_with_it_never_those_a_stop_had_cut_off(playground):  # noqa: F811
    stopped = _run(playground, 200, status="cancelled")
    lost = _run(playground, 50, revises=stopped, status="failed", error=liveness.LOST_RUNNING + "no heartbeat for 45 s")
    _agent(playground, "a0", _at(198), description="The person stopped its run", finished=False)
    _agent(playground, "a1", _at(48), description="Cut off", finished=False)
    _agent(playground, "a2", _at(47).limit(), description="On the limit")
    then = again(lost, NOW)
    assert then.lost_resume and then.note.startswith(f"{LOST_NOTE.format(at=_stopped_at(lost))} {BACKGROUND}\n\n2 of your subagents stopped before")
    assert [line for line in then.note.splitlines() if line.startswith("- ")] == [
        '- "Cut off", agent id a1', '- "On the limit", agent id a2']


def test_a_jobs_resume_is_told_the_same(playground):  # noqa: F811
    job = Job.objects.create(project=playground.project)
    run = _run(playground, kind="agent", job=job, instance=None, status="failed", outcome="limit_stopped")
    _agent(playground, "a1", _at(58).limit(), description="Reader 1")
    assert '- "Reader 1", agent id a1' in again(run, NOW).note


# --- the one press -----------------------------------------------------------------------------------------------------


def _press(api, run):
    return api.post(f"/api/v1/projects/app/runs/{run.pk}/subagents/resume/", {}, format="json")


def test_one_press_sends_the_chat_the_same_request_as_its_next_message(playground, staff):  # noqa: F811
    first = _run(playground, 100, requested_by="s")
    _run(playground, 50, session="s2")  # another chat, the newest
    _agent(playground, "a1", _at(98).limit(), description="Reader 1")
    r = _press(staff, first)
    assert r.status_code == 201, r.json()
    turn = Run.objects.get(pk=r.json()["id"])
    assert (turn.kind, turn.revises_id, turn.status, turn.limit_resume, turn.requested_by) == ("playground", first.pk, "queued", False, "s")
    assert turn.note == subagents_request(run_subagents.to_resume(first)) and '- "Reader 1", agent id a1' in turn.note
    again_ = _press(staff, first)  # its next turn is under way
    assert again_.status_code == 400 and f"turn {turn.pk} is queued" in again_.json()["error"]


def test_on_an_issues_run_the_press_is_a_revision(playground, staff):  # noqa: F811
    run = _run(playground, kind="survey", instance=None)
    _agent(playground, "a1", _at(58).limit(), description="Reader 1")
    r = _press(staff, run)
    assert r.status_code == 201, r.json()
    asked = Run.objects.get(pk=r.json()["id"])
    assert (asked.kind, asked.revises_id) == ("survey", run.pk) and '- "Reader 1", agent id a1' in asked.note


@pytest.mark.parametrize("kind", ["playground", "survey"])
def test_with_little_room_the_press_goes_on_once_it_was_said(playground, staff, monkeypatch, kind):  # noqa: F811
    """Backlog 1148: it was refused with "or go on anyway", which the button couldn't do."""
    run = _run(playground, kind=kind, **({} if kind == "playground" else {"instance": None}), usage={"context": 850},
               activity={"context": 850, "window": 9000})
    monkeypatch.setattr("core.run_limits.tokens_for", lambda project, kind: 900)
    _agent(playground, "a1", _at(58).limit(), description="Reader 1")
    r = _press(staff, run)
    assert r.status_code == 400 and "or go on anyway" in r.json()["error"]
    r = staff.post(f"/api/v1/projects/app/runs/{run.pk}/subagents/resume/", {"little_room": True}, format="json")
    assert r.status_code == 201 and Run.objects.get(pk=r.json()["id"]).revises_id == run.pk, r.json()


def test_the_press_is_refused_when_nothing_waits_for_it(playground, staff, client):  # noqa: F811
    run = _run(playground)
    _agent(playground, "a1", _at(58).says("API Error: 529 Overloaded", isApiErrorMessage=True))
    r = _press(staff, run)
    assert r.status_code == 400 and "none of" in r.json()["error"]
    limited = _run(playground, 20, session="s2", status="failed", outcome="limit_stopped")
    _agent(playground, "b1", _at(18).limit(), session="s2")
    r = _press(staff, limited)
    assert r.status_code == 400 and "resume it" in r.json()["error"]
    live = _run(playground, 5, session="s3", status="running")
    assert "wait for it to end" in _press(staff, live).json()["error"]
    assert Run.objects.count() == 3
    assert client.post(f"/api/v1/projects/app/runs/{run.pk}/subagents/resume/", {}).status_code in (401, 403)
