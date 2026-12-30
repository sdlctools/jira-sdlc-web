"""Can a run's conversation go on, from which run, and how (``core.go_on``, JSW-177): the rule's table, each refusal in its words,
and what the session of a run that stopped is told. What happens when two act at once is ``test_two_of_anything.py``."""

import json
import os
from datetime import timedelta
from datetime import timezone as dt_timezone
from pathlib import Path

import pytest
from django.utils import timezone

from core import backlog, go_on, playground_chat, setup_runs
from core.convert import queue_convert
from core.models import BacklogItem, BacklogRequest, Event, Instance, JiraIssue, Job, Run, WindowWord
from core.run_again import BACKGROUND, REQUEST_DO, SAID
from core.setup_runs import RunRefused, cancel_run, prompt, queue_assigner, queue_executor, queue_resume, queue_revision, queue_run, run_setup
from core.tests import claude_files as cf
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_playground_chat import playground  # noqa: F401 - fixture
from core.tests.test_run_subagents import _agent, _at
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures


@pytest.fixture(autouse=True)
def quiet(monkeypatch, synced, fake_claude):  # noqa: F811
    monkeypatch.setattr(setup_runs, "reviewed_heads", lambda run: {})


def ran(run: Run, **how) -> Run:
    """``run``, its process gone after it said something; ``how`` it ended."""
    run_setup(run.pk)
    if how:
        Run.objects.filter(pk=run.pk).update(**how)
    return Run.objects.get(pk=run.pk)


CANCELLED = {"status": "cancelled", "error": "cancelled by ada"}
LIMIT = {"status": "failed", "outcome": "limit_stopped", "limit_window": "five_hour"}


def shown(run: Run) -> dict:
    return setup_runs.payload(Run.objects.get(pk=run.pk))["go_on"]


def at(run: Run) -> str:
    return run.finished.astimezone(dt_timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


# --- from where, and how ----------------------------------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(("how", "word", "revisable", "resumable"), [
    ({}, "changes", True, False),
    (CANCELLED, "continue", True, False),
    ({"status": "failed", "error": "exit 3: boom"}, "continue", True, False),
    ({"status": "failed", "error": "lost: no heartbeat for 45 s (its Dagster run died?)"}, "continue", True, False),
    (LIMIT, "resume", True, True),
])
def test_how_a_run_goes_on_is_how_it_ended(project, instance, how, word, revisable, resumable):  # noqa: F811
    run = ran(queue_executor(instance, by="s"), **how)
    body = setup_runs.payload(run)
    assert body["go_on"] == {"from": run.pk, "how": word, "refused": ""}
    assert (body["revisable"], body["resumable"]) == (revisable, resumable)


@pytest.mark.django_db
def test_a_run_under_way_has_nothing_to_go_on_with_yet(project, instance):  # noqa: F811
    run = queue_executor(instance, by="s")
    body = setup_runs.payload(run)
    assert (body["go_on"], body["revisable"], body["resumable"]) == (None, False, False)
    with pytest.raises(RunRefused, match=f"run {run.pk} is queued: nothing has stopped yet"):
        queue_resume(run, by="s")


@pytest.mark.django_db
@pytest.mark.parametrize("ended", ["cancelled while queued", "its start failed", "refused after its claim", "stopped before the first message"])
@pytest.mark.parametrize("first", [{}, CANCELLED, LIMIT])
def test_a_continuation_that_never_had_a_conversation_is_passed_over(project, instance, staff, first, ended, monkeypatch):  # noqa: F811
    """Backlog 1118: it locked the conversation. Its answer and that of the run before it are one."""
    before = ran(queue_executor(instance, by="s"), **first)
    after = queue_revision(before, by="s", note="Rename the flag.")
    if ended == "cancelled while queued":
        cancel_run(after, by="ada")
    elif ended == "its start failed":
        Run.objects.filter(pk=after.pk).update(status="failed", finished=timezone.now(), error="Dagster couldn't start it")
    elif ended == "refused after its claim":
        with monkeypatch.context() as patch:
            patch.setattr(go_on, "at_start", lambda run: "not now")
            run_setup(after.pk)
    else:
        folder = setup_runs.run_dir(after)
        folder.mkdir(parents=True)
        (folder / "stream.jsonl").write_text(json.dumps({"type": "system", "subtype": "init"}) + "\n")
        Run.objects.filter(pk=after.pk).update(session_id=before.session_id, finished=timezone.now(), pid=4_194_304, **CANCELLED)
    how = "resume" if first is LIMIT else "continue"
    assert shown(after) == shown(before) == {"from": before.pk, "how": how, "refused": ""}
    if first == {}:  # what was asked never reached it: so it is asked, not carried on
        with pytest.raises(RunRefused, match="what was asked after it never started: say it again in the message"):
            queue_resume(Run.objects.get(pk=after.pk), by="s")
    r = staff.post(f"/api/v1/projects/app/runs/{after.pk}/resume/", {"note": "Rename the flag."}, format="json")
    assert r.status_code == 201 and r.json()["revises"] == before.pk, r.json()
    again = ran(Run.objects.get(pk=r.json()["id"]))
    assert (again.status, again.session_id) == ("done", before.session_id)


@pytest.mark.django_db
def test_with_no_conversation_anywhere_it_is_started_again(project, instance):  # noqa: F811
    run = queue_executor(instance, by="s")
    cancel_run(run, by="s")
    assert shown(run) == {"from": None, "how": "start", "refused": ""}
    assert not setup_runs.payload(Run.objects.get(pk=run.pk))["revisable"]
    for act in (lambda: queue_resume(run, by="s"), lambda: queue_revision(run, by="s", note="x")):
        with pytest.raises(RunRefused, match=f"run {run.pk} is cancelled|ended before it had a conversation.*start a fresh run"):
            run.refresh_from_db()
            act()


@pytest.mark.django_db
def test_a_plan_goes_on_after_another_was_planned(project):  # noqa: F811
    """A project plans many requests: each plan is a line of its own, never the project's last one alone."""
    first = ran(queue_assigner(project, by="s", request="Plan A."), **LIMIT)
    second = ran(queue_assigner(project, by="s", request="Plan B."), **CANCELLED)
    assert shown(first) == {"from": first.pk, "how": "resume", "refused": ""}
    assert shown(second) == {"from": second.pk, "how": "continue", "refused": ""}
    resumed = queue_resume(first, by="s")
    assert resumed.revises_id == first.pk
    ran(resumed)
    assert shown(first)["refused"] == f"run {resumed.pk} came after run {first.pk}: go on from that one"
    assert queue_resume(second, by="s").revises_id == second.pk


@pytest.mark.django_db
def test_each_kind_goes_on_in_a_line_of_its_own(project, instance, playground):  # noqa: F811
    built = ran(queue_executor(instance, by="s"), **CANCELLED)
    reviewed = ran(queue_executor(instance, by="s", kind="reviewer"), **CANCELLED)
    survey, stack = (ran(queue_run(project, kind, by="s"), **CANCELLED) for kind in ("survey", "stack"))
    old, new = (ran(playground_chat.say(playground, "Go.", by="s", fresh=True), **LIMIT) for _ in range(2))
    for run in (built, reviewed, survey, stack, old, new):
        assert shown(run)["from"] == run.pk and shown(run)["refused"] == "", run.kind


@pytest.mark.django_db
def test_an_instances_copy_without_the_streams_shows_the_same_ways_on(project, instance):  # noqa: F811
    """The rule reads the disk; where there is nothing to read, it doesn't refuse for that."""
    run = ran(queue_executor(instance, by="s"), **CANCELLED)
    (setup_runs.run_dir(run) / "stream.jsonl").unlink()
    assert shown(run) == {"from": run.pk, "how": "continue", "refused": ""}
    never = queue_executor(instance, by="s")
    cancel_run(never, by="s")
    assert shown(never)["from"] == run.pk


# --- refused, and why ----------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_retired_instance_and_a_closed_reply(project, instance):  # noqa: F811
    run = ran(queue_executor(instance, by="s"), **CANCELLED)
    Run.objects.filter(pk=run.pk).update(reply_closed="backlog request 4 stopped waiting for this reply (s)")
    assert shown(run)["refused"] == "backlog request 4 stopped waiting for this reply (s)"
    Instance.objects.filter(pk=instance.pk).update(state="wiped")
    assert shown(run)["refused"] == "this instance was wiped: it is kept read-only"
    with pytest.raises(RunRefused, match="this instance was wiped"):
        queue_resume(Run.objects.get(pk=run.pk), by="s")


@pytest.mark.django_db
def test_a_newer_run_is_named(project, instance):  # noqa: F811
    first = ran(queue_executor(instance, by="s"), **CANCELLED)
    second = queue_executor(instance, by="s")  # started fresh
    assert shown(first)["refused"] == f"run {second.pk} goes on here already: it is queued"
    ran(second)
    assert shown(first) == {"from": second.pk, "how": "changes",
                            "refused": f"run {second.pk} came after run {first.pk}: go on from that one"}


@pytest.mark.django_db
def test_a_run_still_stopping(project, instance):  # noqa: F811
    run = ran(queue_executor(instance, by="s"), status="cancelled", error="cancelled by ada", finished=None,
              heartbeat_at=timezone.now())
    assert shown(run)["refused"] == f"run {run.pk} is still stopping: try again in a few seconds"


@pytest.mark.django_db
def test_a_jobs_run_a_version_2_jobs_agent_and_a_handover(project):  # noqa: F811
    job = Job.objects.create(project=project, skill="x")
    run = Run.objects.create(project=project, kind="agent", job=job, session_id="s", pid=4_194_304, finished=timezone.now(), **LIMIT)
    body = setup_runs.payload(run)
    assert body["go_on"] == {"from": run.pk, "how": "resume",
                             "refused": f"run {run.pk} is job {job.pk}'s, which goes on as one: its page has Retry and Resume"}
    assert (body["revisable"], body["resumable"]) == (False, True)
    late = Run.objects.create(project=project, kind="handover", session_id="s", status="failed", finished=timezone.now())
    assert shown(late) == {"from": None, "how": "start", "refused": "a handover run reads a lead's conversation once: ask for "
                                                                   "another one in Settings, Lead"}
    # A version 2 job's agent: test_job_runs.py test_a_jobs_run_is_the_jobs.


@pytest.mark.django_db
def test_a_chats_turn_names_its_chat_and_a_converted_playground_says_so(project, playground):  # noqa: F811
    turn = ran(playground_chat.say(playground, "Go.", by="s"), **CANCELLED)
    assert shown(turn)["refused"] == (f"run {turn.pk} is a playground's chat turn: send the next message in its chat "
                                      f"(jsw playground say {playground.pk})")
    stopped = ran(playground_chat.say(playground, "Go on.", by="s"), **LIMIT)
    assert shown(stopped) == {"from": stopped.pk, "how": "resume", "refused": ""}
    convert = ran(queue_convert(playground, by="s"), **CANCELLED)
    assert shown(convert) == {"from": convert.pk, "how": "continue", "refused": ""}
    Instance.objects.filter(pk=playground.pk).update(kind="issue", issue_key="APP-9")
    assert shown(convert)["refused"] == "this worktree was converted to APP-9 already"
    assert "this playground was converted to an issue" in shown(stopped)["refused"]


@pytest.mark.django_db
def test_at_its_context_limit(project, instance, monkeypatch):  # noqa: F811
    run = ran(queue_executor(instance, by="s"), usage={"context": 950}, activity={"context": 950, "window": 9000}, **CANCELLED)
    monkeypatch.setattr("core.run_limits.tokens_for", lambda project, kind: 900)
    said = shown(run)["refused"]
    assert said == (f"the conversation of run {run.pk} is at its context limit (950 of 900 tokens): start a fresh run, with its "
                    "report as the note, or raise the limit (Setup, Run limits)")
    monkeypatch.setattr("core.run_limits.tokens_for", lambda project, kind: 960)  # little is left: the asker may go on
    assert shown(run)["refused"] == ""
    with pytest.raises(RunRefused, match="another round has room for 10: start a fresh run.*or go on anyway"):
        queue_resume(run, by="s")
    assert queue_resume(run, by="s", little_room=True).revises_id == run.pk


@pytest.mark.django_db
@pytest.mark.parametrize(("kind", "afresh", "with_report"), [
    ("executor", "start a fresh run", "start a fresh run, with its report as the note"),
    ("survey", "start a fresh run", "start a fresh run, with its report as the note"),
    ("assigner", "plan a new request", "plan a new request with what its report says is left"),
    ("convert", "start it over", "start it over, with its report as the note"),
    ("chat", "start a new chat", "start a new chat"),
])
def test_each_kind_is_told_what_can_be_done_instead(project, instance, playground, monkeypatch, kind, afresh, with_report):  # noqa: F811
    """No refusal names a way that its reader doesn't have: a request has no "start again", nor has a chat."""
    run = ran({"executor": lambda: queue_executor(instance, by="s"), "survey": lambda: queue_run(project, "survey", by="s"),
               "assigner": lambda: queue_assigner(project, by="s", request="Plan it."), "convert": lambda: queue_convert(playground, by="s"),
               "chat": lambda: playground_chat.say(playground, "Go on.", by="s")}[kind](), **(LIMIT if kind == "chat" else CANCELLED))
    cf.conversation("/somewhere/else", "another")  # there are conversations on the disk, and this one's isn't among them
    assert shown(run)["refused"] == f"Claude Code has deleted the conversation of run {run.pk} from the disk: {afresh}"
    cf.conversation("/somewhere/else", run.session_id)
    Run.objects.filter(pk=run.pk).update(usage={"context": 950}, activity={"context": 950, "window": 9000})
    monkeypatch.setattr("core.run_limits.tokens_for", lambda project, kind: 900)
    assert shown(run)["refused"] == (f"the conversation of run {run.pk} is at its context limit (950 of 900 tokens): {with_report}, "
                                     "or raise the limit (Setup, Run limits)")


@pytest.mark.django_db
def test_a_conversation_claude_code_deleted(project, instance):  # noqa: F811
    run = ran(queue_executor(instance, by="s"), **CANCELLED)
    assert shown(run)["refused"] == ""  # no folder of conversations to read: nothing says that it was deleted
    cf.conversation(instance.worktree_path, "another")
    assert shown(run)["refused"] == f"Claude Code has deleted the conversation of run {run.pk} from the disk: start a fresh run"
    cf.conversation("/somewhere/else", run.session_id)  # kept under another folder's name: still there
    assert shown(run)["refused"] == ""
    projects = Path(os.environ["JSW_CLAUDE_PROJECTS_DIR"])
    for path in projects.rglob(f"{run.session_id}.jsonl"):
        path.unlink()
    projects.chmod(0)
    try:
        if not os.access(projects, os.R_OK):  # not as root
            assert shown(run)["refused"] == ""
    finally:
        projects.chmod(0o755)


# --- Continue ------------------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_cancelled_run_goes_on_in_the_same_session_worktree_and_branch(project, instance, fake_claude, staff):  # noqa: F811
    run = ran(queue_executor(instance, by="s", note="Keep the old API."), **CANCELLED)
    r = staff.post(f"/api/v1/projects/app/runs/{run.pk}/resume/", {}, format="json")
    assert r.status_code == 201, r.json()
    on = ran(Run.objects.get(pk=r.json()["id"]))
    called = json.loads(fake_claude.read_text())
    assert called["argv"][called["argv"].index("--resume") + 1] == run.session_id == on.session_id
    assert called["cwd"] == instance.worktree_path and on.instance_id == instance.pk
    assert (on.revises_id, on.note, on.limit_resume, on.not_before, on.status) == (run.pk, "", False, None, "done")
    text = prompt(on)
    assert f"Your run was stopped at {at(run)}: ada cancelled it. Continue where you stopped. {BACKGROUND}\n\nCarry on with what" in text
    assert SAID not in text and "asks for changes" not in text


@pytest.mark.django_db
def test_its_message_comes_after_the_truth_about_the_stop(project, instance, staff):  # noqa: F811
    run = ran(queue_executor(instance, by="s"), **CANCELLED)
    on = queue_resume(run, by="s", note="  The port is 5432 now. ")
    assert on.note == "The port is 5432 now."
    said, _, rest = prompt(on).partition(f"{SAID}\n\nThe port is 5432 now.\n\n")
    assert "ada cancelled it" in said and rest.startswith("Carry on with what this session was asked to do")


@pytest.mark.django_db
@pytest.mark.parametrize(("how", "words"), [
    ({"status": "failed", "error": "exit 3: boom"}, "before its work was done: exit 3: boom. Continue"),
    ({"status": "failed", "error": ""}, "before its work was done: no reason was recorded. Continue"),
    ({"status": "failed", "error": "lost: no heartbeat for 45 s (its Dagster run died?)"}, "stopped when the app lost it"),
    ({"status": "cancelled", "error": ""}, "someone cancelled it"),
    ({"status": "failed", "outcome": "context_limit", "context_stop": {"limit": 5}}, "at its context limit, which was raised since"),
])
def test_what_the_session_is_told_is_how_it_stopped(project, instance, how, words):  # noqa: F811
    run = ran(queue_executor(instance, by="s"), **how)
    assert words in prompt(queue_resume(run, by="s"))


@pytest.mark.django_db
def test_the_subagents_cut_off_with_a_cancelled_run_are_named(project, instance):  # noqa: F811
    run = ran(queue_executor(instance, by="s"), started=timezone.now() - timedelta(minutes=60), **CANCELLED)
    cf.conversation(instance.worktree_path, run.session_id)
    _agent(instance, "a1", _at(50), description="Read the parser", session=run.session_id, finished=False)
    _agent(instance, "a2", _at(50).says("Done."), description="Read the tests", session=run.session_id)
    text = prompt(queue_resume(run, by="s"))
    assert '1 of your subagents stopped before the work was done' in text and '- "Read the parser", agent id a1' in text
    assert "a2" not in text and REQUEST_DO in text


@pytest.mark.django_db
def test_a_resume_after_the_limit_names_its_commands_and_the_subagents_cut_off(project, instance):  # noqa: F811
    """Those the limit stopped, and those the end of the process cut off in the middle (JSW-177)."""
    run = ran(queue_executor(instance, by="s"), started=timezone.now() - timedelta(minutes=60), **LIMIT)
    cf.conversation(instance.worktree_path, run.session_id)
    _agent(instance, "a1", _at(50).limit(), description="Read the parser", session=run.session_id)
    _agent(instance, "a2", _at(50), description="Run the suite", session=run.session_id, finished=False)
    note = queue_resume(run, by="s").note
    assert note.startswith(f"You stopped on the usage limit at {at(run)}; continue where you stopped. {BACKGROUND}\n\n2 of your subagents")
    assert '- "Read the parser", agent id a1' in note and '- "Run the suite", agent id a2' in note


@pytest.mark.django_db
def test_a_planner_and_a_conversion_are_told_never_to_start_from_the_top(project, playground):  # noqa: F811
    for how in (CANCELLED, LIMIT):
        planned = ran(queue_assigner(project, by="s", request="Plan it."), **how)
        on = queue_resume(planned, by="s")
        assert "Never start again from the top" in prompt(on)
        cancel_run(on, by="s")
        converted = ran(queue_convert(playground, by="s"), **how)
        on = queue_resume(converted, by="s")
        assert "never start it again from the top: that would make a second issue" in prompt(on)
        cancel_run(on, by="s")


@pytest.mark.django_db
def test_resume_now_is_for_the_limit_alone(project, instance, staff):  # noqa: F811
    run = ran(queue_executor(instance, by="s"), **CANCELLED)
    r = staff.post(f"/api/v1/projects/app/runs/{run.pk}/resume/", {"now": True}, format="json")
    assert r.status_code == 400 and "didn't stop on the usage limit" in r.json()["error"]
    assert not WindowWord.objects.exists() and not Run.objects.filter(revises=run).exists()
    assert not Event.objects.filter(type="limit.window_open").exists()
    for body in ({"note": 5}, {"anyway": "yes"}, {"little_room": 1}, {"now": "x"}):
        assert staff.post(f"/api/v1/projects/app/runs/{run.pk}/resume/", body, format="json").status_code == 400, body


@pytest.mark.django_db
def test_a_limits_resume_takes_a_message_and_a_queued_one_doesnt(project, instance):  # noqa: F811
    run = ran(queue_executor(instance, by="s"), limit_resets_at=timezone.now() + timedelta(hours=2), **LIMIT)
    held = queue_resume(run, by="s", note="Skip the docs.")
    assert held.note.endswith(f"{SAID}\n\nSkip the docs.") and held.note.startswith("You stopped on the usage limit")
    with pytest.raises(RunRefused, match=f"run {run.pk}'s resume \\(run {held.pk}\\) is already queued for the reset: Resume now"):
        queue_resume(run, by="s")
    with pytest.raises(RunRefused, match="takes no message"):
        queue_resume(run, by="s", resume_now=True, note="And hurry.")
    assert queue_resume(held, by="s", resume_now=True) == held  # asked of the waiting one itself: the same
    assert WindowWord.objects.get().run_id == run.pk


@pytest.mark.django_db
def test_a_word_about_the_window_isnt_recorded_when_nothing_was_queued(project, instance):  # noqa: F811
    run = ran(queue_executor(instance, by="s"), **LIMIT)
    Run.objects.create(project=project, kind="reviewer", instance=instance, checkout_path=instance.worktree_path)
    with pytest.raises(RunRefused, match="run is queued for this worktree"):
        queue_resume(run, by="s", resume_now=True)
    assert not WindowWord.objects.exists()


@pytest.mark.django_db
def test_a_resolver_that_was_stopped_and_goes_on_is_still_one(project, instance):  # noqa: F811
    from core.resolutions import MODE_LINE, is_resolver

    run = ran(queue_executor(instance, by="s", note=f"{MODE_LINE}\nThe app paused APP-7."), **CANCELLED)
    on = queue_resume(run, by="s", note="Take theirs.")
    assert is_resolver(on)
    assert not is_resolver(queue_revision(ran(on), by="s", note="Now rename it."))  # it finished: what is asked now is new


# --- one that ended long ago ------------------------------------------------------------------------------------------------------


def long_ago(run: Run) -> dict | None:
    return setup_runs.payload(Run.objects.get(pk=run.pk))["ended_long_ago"]


@pytest.mark.django_db
def test_what_ended_more_than_a_day_ago_is_said_before_it_goes_on_and_refused_for_nothing(project, instance):  # noqa: F811
    run, now = ran(queue_executor(instance, by="s"), **CANCELLED), timezone.now()
    assert long_ago(run) is None  # just now
    Run.objects.filter(pk=run.pk).update(finished=now - timedelta(hours=23, minutes=50))
    assert long_ago(run) is None
    Run.objects.filter(pk=run.pk).update(finished=now - timedelta(days=1, minutes=1))  # the day is up
    assert long_ago(run)["days"] == 1
    ended = now - timedelta(days=40, hours=1)
    Run.objects.filter(pk=run.pk).update(finished=ended)
    assert long_ago(run) == {"ended": ended, "days": 40, "issue_done": "", "request_failed": None}
    issue = JiraIssue.objects.create(project=project, key="APP-7", summary="A", status="In Progress")
    assert long_ago(run)["issue_done"] == ""
    JiraIssue.objects.filter(pk=issue.pk).update(status="Done")
    assert long_ago(run)["issue_done"] == "APP-7"
    never = queue_resume(run, by="s")  # and it goes on: nothing is refused for its age
    assert long_ago(run) is None and never.revises_id == run.pk  # nor said while it does
    cancel_run(never, by="s")
    assert long_ago(never)["ended"] == ended  # one that never started: what goes on is the run from 40 days ago


@pytest.mark.django_db
def test_a_plan_from_long_ago_says_that_its_request_had_failed(project, monkeypatch):  # noqa: F811
    monkeypatch.setattr(setup_runs, "read_made", lambda run: ([], ""))
    item = backlog.triage(backlog.add(project, {"title": "A"}, by="s"), by="s")
    req = backlog.plan(backlog.make_request(project, [item.pk], title="R", by="s"), by="s")
    run = ran(req.run, finished=timezone.now() - timedelta(days=3), **CANCELLED)
    BacklogRequest.objects.filter(pk=req.pk).update(status="failed", error="cancelled by ada")
    BacklogItem.objects.filter(pk=item.pk).update(status="triaged", request=None)
    assert (long_ago(run)["days"], long_ago(run)["request_failed"]) == (3, req.pk)
    BacklogRequest.objects.filter(pk=req.pk).update(status="planning")
    assert long_ago(run)["request_failed"] is None


# --- who may --------------------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("act", ["cancel", "resume"])
def test_a_session_acts_on_the_runs_its_scopes_and_lane_give_it_and_no_others(project, instance, playground, act):  # noqa: F811
    """What ``jsw run cancel`` and ``run resume`` ask for is the run's kind's, as it was before them: nothing gets wider."""
    from core.setup_views import RUN_SCOPE
    from core.tests.test_agents import client, lead_for, token_for

    assert RUN_SCOPE == {"executor": "run", "reviewer": "run", "qa": "run", "assigner": "plan", "convert": "plan",
                         "manager": "run", "agent": "run", "task": "plan", "playground": "run"}
    status = "queued" if act == "cancel" else "failed"
    row = {"project": project, "status": status, "session_id": "s", "pid": 4_194_304,
           "finished": None if act == "cancel" else timezone.now()}
    mine = Run.objects.create(kind="executor", issue_key="APP-7", instance=instance, checkout_path=instance.worktree_path, **row)
    job = Job.objects.create(project=project, skill="x")
    others = {
        "another issue's": Run.objects.create(kind="executor", issue_key="APP-8", checkout_path="/w/8", **row),
        "an assigner's": Run.objects.create(kind="assigner", **row),
        "a conversion": Run.objects.create(kind="convert", instance=playground, checkout_path=playground.worktree_path, **row),
        "a Stack step": Run.objects.create(kind="survey", **row),
        "a handover": Run.objects.create(kind="handover", **row),
        "a job's": Run.objects.create(kind="agent", job=job, **row),
    }

    def press(api, run):
        return api.post(f"/api/v1/projects/app/runs/{run.pk}/{act}/", {}, format="json")

    token, session = token_for(scopes=["read", "run"], lane=["APP-7"])
    api = client(token)
    for what, run in others.items():
        refused = press(api, run)
        assert refused.status_code == 403 and refused.json()["error"], what
        assert Run.objects.get(pk=run.pk).status == status and not run.revisions.exists(), what
    done = press(api, mine)
    assert done.status_code in (200, 201), done.json()
    event = Event.objects.filter(type="run.cancelled" if act == "cancel" else "run.queued").get()
    assert event.payload["by"].startswith(f"{session.label} for ")
    # The lead plans, so an assigner's is its own too; the Stack tab's steps and a handover stay the user's.
    lead, _ = lead_for()
    assert press(lead, others["an assigner's"]).status_code in (200, 201)
    for what in ("a Stack step", "a handover"):
        assert press(lead, others[what]).status_code == 403, what
