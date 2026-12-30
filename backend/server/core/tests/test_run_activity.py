"""JSW-47: a run's activity, live; a usage-limit stop as its own outcome; the resume after the reset.

The limit stop's fixture is synthetic, built from the fields a real stop's stream showed (run 154, 2026-11-28): the
last ``rate_limit_event`` ``rejected`` for ``five_hour`` with its ``resetsAt``, then a result with ``is_error``,
``api_error_status`` 429 and exit 1. No transcript is copied into the repo.
"""

import json
import sys
from datetime import datetime, timedelta, timezone as dt_timezone

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core import backlog, events, liveness, run_activity, setup_runs
from core.models import Event, ModelPrice, Run, RunAsk
from core.run_again import BACKGROUND
from core.run_activity import Tail, limit_stop, quiet_min, tool_line
from core.setup_runs import RESUME_NOTE, RunRefused, cancel_run, payload, queue_resume, queue_run, run_setup
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures
from core.context_limit import at_start

RESETS = 1795896600  # 2026-11-28 20:10 UTC

FAKE = r'''#!PYTHON
import json, os, sys, time
mode = os.environ.get("FAKE_CLAUDE", "limit")
open(os.environ["FAKE_ARGS"], "w").write(json.dumps({"argv": sys.argv[1:], "stdin": sys.stdin.read()}))
def say(event):
    print(json.dumps(event), flush=True)
flag = "--resume" if "--resume" in sys.argv else "--session-id"
say({"type": "system", "subtype": "init", "session_id": sys.argv[sys.argv.index(flag) + 1], "model": "fake"})
usage = {"input_tokens": 10, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 200, "output_tokens": 50}
say({"type": "assistant", "message": {"id": "m1", "model": "claude-test", "usage": usage, "content": [
     {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "pytest -q", "description": "Run the suite"}}]}})
if mode == "slow":
    time.sleep(1.2)
    say({"type": "assistant", "message": {"id": "m2", "model": "claude-test", "usage": usage, "content": [
         {"type": "tool_use", "id": "t2", "name": "Read", "input": {"file_path": "/secret/text.py"}}]}})
    time.sleep(1.2)
    say({"type": "result", "subtype": "success", "is_error": False, "result": "Done.", "total_cost_usd": 0.1})
    sys.exit(0)
info = {"status": "allowed_warning", "rateLimitType": "five_hour", "utilization": 0.99, "resetsAt": RESETS}
say({"type": "rate_limit_event", "rate_limit_info": info})
if mode == "limit":
    say({"type": "rate_limit_event", "rate_limit_info": {**info, "status": "rejected", "overageStatus": "rejected",
         "overageDisabledReason": "org_level_disabled",
         "unifiedWindows": {"five_hour": {"utilization": 1, "status": "rejected"}}}})
    say({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429,
         "api_error_type": "rate_limit_error", "api_error": "usage_limit_reached", "terminal_reason": "api_error",
         "result": "You've hit your 5-hour limit · resets 8:10pm (UTC)", "total_cost_usd": 3.5})
    sys.exit(1)
if mode == "notice":  # JSW-65: the 429, then a background task's notice as the stream's last result
    say({"type": "rate_limit_event", "rate_limit_info": {**info, "status": "rejected"}})
    say({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429,
         "api_error_type": "rate_limit_error", "result": "You've hit your 5-hour limit · resets 8:10pm (UTC)"})
    say({"type": "system", "subtype": "task_notification", "status": "failed"})
    say({"type": "result", "subtype": "success", "is_error": False, "result": "", "num_turns": 0,
         "origin": {"kind": "task-notification"}})
    sys.exit(1)
if mode == "warning":  # a 429 after only a warning: not a limit stop
    say({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429, "result": "rate limited"})
    sys.exit(1)
say({"type": "result", "subtype": "success", "is_error": False, "result": "SURVEY NOT WRITTEN: a fake run",
     "total_cost_usd": 0.2})
'''.replace("RESETS", str(RESETS))


@pytest.fixture
def fake(tmp_path, settings, monkeypatch, fake_claude):  # noqa: F811
    script = tmp_path / "claude"
    script.write_text(FAKE.replace("#!PYTHON", "#!" + sys.executable))
    script.chmod(0o755)
    return fake_claude


def _stopped(project, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "limit")
    run = queue_run(project, "survey", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    return run


# --- the limit stop ----------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_429_after_a_rejected_rate_limit_event_is_a_limit_stop_never_a_crash(project, fake, monkeypatch):  # noqa: F811
    run = _stopped(project, monkeypatch)
    assert (run.status, run.outcome, run.limit_window) == ("failed", "limit_stopped", "five_hour")
    assert run.limit_resets_at == datetime(2026, 11, 28, 20, 10, tzinfo=dt_timezone.utc)
    assert "exit 1" not in run.error and run.error.startswith("stopped on the usage limit (five_hour), resets 2026-11-28T20:10")
    assert run.cost_usd == 3.5  # the result line's, as for any run
    types = list(Event.objects.filter(subject_id=run.pk).values_list("type", flat=True))
    assert types[-2:] == ["setup_run.finished", "setup_run.limit_stopped"]
    stopped = Event.objects.get(type="setup_run.limit_stopped")
    assert stopped.payload == {"key": "", "window": "five_hour", "resets_at": "2026-11-28T20:10:00+00:00"}
    finished = Event.objects.get(type="setup_run.finished", subject_id=run.pk)
    assert finished.payload["outcome"] == "limit_stopped" and finished.payload["status"] == "failed"
    shown = payload(run)
    assert shown["limit"] == {"window": "five_hour", "resets_at": run.limit_resets_at}
    assert shown["resumable"] and shown["revisable"]


@pytest.mark.django_db
def test_a_429_after_only_a_warning_is_a_failure_as_before(project, fake, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "warning")
    run = queue_run(project, "survey", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.outcome, run.limit_window) == ("failed", "", "")
    assert run.error.startswith("exit 1") and payload(run)["limit"] is None and not payload(run)["resumable"]
    assert not Event.objects.filter(type__endswith="limit_stopped").exists()


def _stream(path, *events):
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    return path


REJECTED = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "rateLimitType": "seven_day",
                                                            "resetsAt": RESETS}}
FOUR29 = {"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429,
          "api_error_type": "rate_limit_error", "result": "You've hit your weekly limit · resets 8:10pm (UTC)"}
# A background task's notice, after the refusal (run 322, 2026-12-01: its Explore sub-agent's): a turn of its own.
NOTICE = {"type": "result", "subtype": "success", "is_error": False, "result": "", "num_turns": 0,
          "origin": {"kind": "task-notification", "producer": "session-task"}}


def test_the_limit_reads_the_last_rate_limit_event_and_needs_the_429(tmp_path):
    stream = tmp_path / "stream.jsonl"
    allowed = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed"}}
    assert limit_stop(_stream(stream, REJECTED, FOUR29))["window"] == "seven_day"
    assert limit_stop(_stream(stream, REJECTED, {"type": "result", "is_error": True, "api_error_status": 500})) is None
    assert limit_stop(_stream(stream, REJECTED, {"type": "result", "is_error": False, "result": "Done."})) is None
    assert limit_stop(_stream(stream, FOUR29)) is None  # no rejected event: not a limit stop
    assert limit_stop(_stream(stream, REJECTED, allowed, FOUR29)) is None  # it got past that rejection
    # The words alone are no refusal (JSW-177), an error's own neither: Claude Code's fields say it.
    said = {"type": "result", "is_error": True, "result": "You've hit your 5-hour limit · resets 12:50am (UTC)"}
    assert limit_stop(_stream(stream, REJECTED, said)) is None
    typed = {"type": "result", "is_error": True, "api_error_type": "rate_limit_error", "result": ""}
    assert limit_stop(_stream(stream, REJECTED, typed)) == {
        "window": "seven_day", "resets_at": datetime.fromtimestamp(RESETS, tz=dt_timezone.utc)}


def test_a_429_hidden_behind_a_task_notice_is_still_a_limit_stop(tmp_path):
    """JSW-65 (backlog 126): the refusal counts wherever it is in the last turn, whatever the last result says."""
    stream = tmp_path / "stream.jsonl"
    found = limit_stop(_stream(stream, REJECTED, FOUR29, NOTICE))
    assert found == {"window": "seven_day", "resets_at": datetime.fromtimestamp(RESETS, tz=dt_timezone.utc)}
    # A tool's result and a task notification as a user line don't start a turn; the user's (or the app's) text does.
    tool = {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]}}
    note = {"type": "user", "message": {"role": "user", "content": "<task-notification>done</task-notification>"}}
    assert limit_stop(_stream(stream, REJECTED, FOUR29, tool, note, NOTICE)) is not None
    asked = {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "Go on."}]}}
    assert limit_stop(_stream(stream, REJECTED, FOUR29, asked, NOTICE)) is None  # an earlier turn's refusal


TOLD = {"type": "system", "subtype": "task_notification"}
ALLOWED = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "rateLimitType": "five_hour", "resetsAt": RESETS}}
NOTICE_429 = {**FOUR29, "origin": {"kind": "task-notification"}}
SAYS = "You've hit your 5-hour limit · resets 3:10pm (UTC)"
# The forms of the streams this app has kept (December 2026), made up again from their fields alone: {what: (events, a stop)}.
FORMS = {
    "refused, the process alive (run 816)": ([REJECTED, FOUR29, {**TOLD, "status": "stopped"}], True),
    "refused, then a background command's notice, refused too (538)": (
        [REJECTED, FOUR29, {**TOLD, "status": "completed"}, REJECTED, NOTICE_429, {**TOLD, "status": "completed"}, REJECTED], True),
    "refused, then a notice that ends well (322)": ([REJECTED, {**TOLD, "status": "failed"}, FOUR29, NOTICE], True),
    "refused in the turn of a notice (835)": ([REJECTED, NOTICE_429], True),
    "its subagents refused before it was itself (1043)": (
        [REJECTED, *[{**TOLD, "status": "failed"}] * 3, REJECTED, {**TOLD, "status": "failed"}, FOUR29, NOTICE_429], True),
    "a subagent refused, the session went on and finished (1046)": (
        [REJECTED, {**TOLD, "status": "failed"}, *[ALLOWED] * 3, {"type": "result", "is_error": False, "result": "Done."}], False),
    "a subagent refused, the session still at work": ([REJECTED, {**TOLD, "status": "failed"}], False),
    "refused, past it, and then a subagent refused": ([REJECTED, FOUR29, ALLOWED, REJECTED], False),
    "a report that quotes the words": ([REJECTED, {"type": "result", "is_error": False, "result": SAYS}], False),
    "a tool's output that quotes them": (
        [REJECTED, {"type": "user", "message": {"content": [{"type": "tool_result", "content": SAYS}]}}], False),
    "a subagent's text that quotes them": (
        [REJECTED, {"type": "assistant", "parent_tool_use_id": "t1", "message": {"content": [{"type": "text", "text": SAYS}]}}], False),
}


@pytest.mark.parametrize("form", FORMS)
def test_the_kept_streams_forms_are_judged_right(tmp_path, form):
    events, stop = FORMS[form]
    assert (limit_stop(_stream(tmp_path / "stream.jsonl", *events)) is not None) is stop
    # And by a heartbeat, which reads them a few at a time: the same, once it has read them all.
    path, tail = tmp_path / "live.jsonl", Tail(tmp_path / "live.jsonl")
    for event in events:
        with open(path, "a") as f:
            f.write(json.dumps(event) + "\n")
        assert tail.read()
    assert (tail.limit.stopped() is not None) is stop


@pytest.mark.django_db
def test_a_run_whose_last_result_is_a_task_notice_after_the_429_is_limit_stopped(project, fake, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "notice")
    run = queue_run(project, "survey", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.outcome, run.limit_window) == ("failed", "limit_stopped", "five_hour")
    assert run.limit_resets_at == datetime.fromtimestamp(RESETS, tz=dt_timezone.utc)
    assert Event.objects.filter(type="setup_run.limit_stopped", subject_id=run.pk).exists()


# --- the activity ------------------------------------------------------------------------------------------------------


def _line(f, event):
    f.write(json.dumps(event) + "\n")
    f.flush()


def test_the_tail_reads_the_main_sessions_requests_and_last_tool_a_beat_at_a_time(tmp_path):
    path = tmp_path / "stream.jsonl"
    usage = {"input_tokens": 5, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 20, "output_tokens": 7}
    tail = Tail(path)
    assert not tail.read()  # no file yet
    with open(path, "w") as f:
        _line(f, {"type": "system", "subtype": "init"})
        assert tail.read() and tail.activity({}, {}) == {"at": tail.activity({}, {})["at"], "tool": "", "turns": 0,
                                                         "context": None, "model": "", "window": None, "share": None,
                                                         "limit": None, "cost_usd": None}
        _line(f, {"type": "assistant", "message": {"id": "a", "model": "m", "usage": usage, "content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": "rm -rf secret", "description": "Run   the suite"}}]}})
        _line(f, {"type": "assistant", "message": {"id": "a", "model": "m", "usage": usage, "content": []}})  # same request
        # A sub-agent's request and tool are not the run's.
        _line(f, {"type": "assistant", "parent_tool_use_id": "x", "message": {"id": "b", "model": "m", "usage": usage,
                  "content": [{"type": "tool_use", "name": "Grep", "input": {"description": "sub"}}]}})
        f.write('{"type": "assistant", "message": {"id": "c"')  # half written: waits for the next beat
        f.flush()
        assert tail.read()
        shown = tail.activity({}, {})
        assert (shown["tool"], shown["turns"], shown["context"], shown["cost_usd"]) == ("Bash: Run the suite", 1, 125, None)
        f.write(', "model": "m", "usage": {"output_tokens": 1}, "content": [{"type": "tool_use", "name": "Monitor", '
                '"input": {"description": "waiting on the CI run"}}]}}\n')
        f.flush()
        assert tail.read()
        assert tail.activity({}, {})["tool"] == "Monitor: waiting on the CI run" and tail.activity({}, {})["turns"] == 2
        assert not tail.read()  # nothing new
    prices = {"m": {"input": 1.0, "cache_read": 1.0, "cache_write_5m": 1.0, "cache_write_1h": 1.0, "output": 1.0}}
    assert tail.activity(prices, {})["cost_usd"] == pytest.approx((5 + 100 + 20 + 7 + 1) / 1e6)
    assert tool_line({"name": "Edit", "input": {}}) == "Edit"
    assert len(tool_line({"name": "Bash", "input": {"description": "x" * 500}})) == run_activity.TOOL_MAX


@pytest.mark.django_db
def test_a_live_run_keeps_its_activity_on_its_row_and_emits_it_on_its_beats(project, fake, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "slow")
    monkeypatch.setattr(setup_runs, "HEARTBEAT_S", 0.3)
    ModelPrice.objects.create(model="claude-test", input=1, cache_read=1, cache_write_5m=1, cache_write_1h=1, output=1)
    run = queue_run(project, "stack", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    beats = list(Event.objects.filter(type="setup_run.activity", subject_id=run.pk).order_by("id"))
    assert beats, "no activity event"
    tools = [e.payload["tool"] for e in beats]
    assert tools[0] == "Bash: Run the suite" and tools[-1] == "Read"  # a tool without a description: its name only
    for e in beats:  # the tool's name and description, and numbers: no transcript text
        assert set(e.payload) == {"at", "tool", "turns", "context", "model", "window", "share", "limit", "cost_usd"}
        assert "/secret/text.py" not in json.dumps(e.payload) and "pytest -q" not in json.dumps(e.payload)
    assert len({json.dumps(e.payload) for e in beats}) == len(beats)  # only when something changed
    assert run.activity["turns"] == 2 and run.activity["context"] == 1210
    assert run.activity["cost_usd"] == pytest.approx(2 * 1260 / 1e6)
    assert run.last_line_at is not None and payload(run)["activity"] == run.activity


@pytest.mark.django_db
def test_activity_is_hidden_from_readers_unless_they_ask(project, staff):  # noqa: F811
    from django.db import transaction

    run = Run.objects.create(project=project, kind="executor", status="running")
    with transaction.atomic():
        events.emit("run.started", run, {"session_id": "s"})
        events.emit("run.activity", run, {"tool": "Bash"})
    assert list(events.filtered({}).values_list("type", flat=True)) == ["run.started"]
    assert list(events.filtered({"types": "run.*"}).values_list("type", flat=True)) == ["run.started"]  # jsw wait's
    assert list(events.filtered({"include": "activity"}).values_list("type", flat=True)) == ["run.started", "run.activity"]
    assert events.filtered({"include": "sync,activity"}).count() == 2
    with pytest.raises(events.BadFilter, match="sync and activity"):
        events.filtered({"include": "everything"})
    got = staff.get("/api/v1/events/?include=activity&types=run.activity")
    assert [e["type"] for e in got.json()["results"]] == ["run.activity"]


@pytest.mark.django_db
def test_quiet_reads_the_last_line_not_the_beat_and_waiting_on_a_card_is_not_quiet(project, settings):  # noqa: F811
    settings.JSW_RUN_QUIET_MIN = 10
    now = timezone.now()
    run = Run.objects.create(project=project, kind="executor", status="running", started=now - timedelta(hours=1),
                             heartbeat_at=now, last_line_at=now - timedelta(minutes=4))
    assert quiet_min(run, now=now) is None
    run.last_line_at = now - timedelta(minutes=12)
    run.save()
    assert quiet_min(run, now=now) == 12 and payload(run)["quiet_min"] >= 12
    RunAsk.objects.create(setup_run=run, kind="question", tool_name="AskUserQuestion", status="pending",
                          expires_at=now + timedelta(hours=1))
    assert quiet_min(run, now=now) is None and payload(run)["quiet_min"] is None and payload(run)["waiting"] == 1
    run.status = "done"
    assert quiet_min(run, now=now) is None


# --- the resume --------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_resume_after_the_reset_resumes_the_same_session_with_the_standard_note(project, fake, monkeypatch):  # noqa: F811
    stopped = _stopped(project, monkeypatch)  # its reset (2026-11-28 20:10) has passed
    resumed = queue_resume(stopped, by="s")
    assert resumed.not_before is None and resumed.limit_resume and resumed.revises_id == stopped.pk
    at = stopped.finished.astimezone(dt_timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    assert resumed.note == f"{RESUME_NOTE.format(at=at)} {BACKGROUND}"
    queued = Event.objects.get(type="setup_run.queued", subject_id=resumed.pk)
    assert queued.payload["resume"] is True and "not_before" not in queued.payload
    monkeypatch.setenv("FAKE_CLAUDE", "ok")
    run_setup(resumed.pk)
    resumed.refresh_from_db()
    called = json.loads(fake.read_text())
    assert called["argv"][called["argv"].index("--resume") + 1] == stopped.session_id == resumed.session_id
    assert called["stdin"].startswith(f"{at_start(resumed)}\n\n{resumed.note}") and "Carry on with what this session was asked to do" in called["stdin"]
    assert resumed.status == "done"


@pytest.mark.django_db
def test_before_the_reset_it_waits_not_started_early_nor_expired_and_can_be_cancelled(project, fake, monkeypatch):  # noqa: F811
    stopped = _stopped(project, monkeypatch)
    now = timezone.now()
    stopped.limit_resets_at = now + timedelta(hours=3)  # a reset still ahead
    stopped.save()
    resumed = queue_resume(stopped, by="s")
    assert resumed.not_before == stopped.limit_resets_at and resumed.status == "queued"
    assert Event.objects.get(type="setup_run.queued", subject_id=resumed.pk).payload["not_before"] == \
        stopped.limit_resets_at.isoformat()
    # Liveness counts its queued time from the reset: hours before it, and minutes after, it isn't lost.
    assert liveness.lost(resumed, now) == ""
    assert liveness.lost(resumed, stopped.limit_resets_at + timedelta(minutes=5)) == ""
    assert "never started" in liveness.lost(resumed, stopped.limit_resets_at + timedelta(minutes=11))
    # It holds the project's checkout while it waits: another run is refused, naming it.
    with pytest.raises(RunRefused, match=f"run {resumed.pk}"):
        queue_run(project, "stack", by="s")
    assert payload(resumed)["not_before"] == stopped.limit_resets_at
    cancel_run(resumed, by="s")
    resumed.refresh_from_db()
    assert resumed.status == "cancelled" and resumed.finished is not None


@pytest.mark.django_db
def test_the_sensor_doesnt_request_a_resume_before_its_reset(project, monkeypatch, tmp_path):  # noqa: F811
    from dagster import DagsterInstance

    from core.tests.test_setup_queue import _requests
    from pipeline.setup import SETUP_RUN_KEY

    monkeypatch.setattr("django.db.close_old_connections", lambda: None)
    later = Run.objects.create(project=project, kind="survey", not_before=timezone.now() + timedelta(hours=2))
    due = Run.objects.create(project=project, kind="stack", not_before=timezone.now() - timedelta(minutes=1))
    now = Run.objects.create(project=project, kind="executor", checkout_path=str(tmp_path))
    keys = set(_requests(DagsterInstance.ephemeral()))
    assert f"{SETUP_RUN_KEY}{later.pk}" not in keys
    assert {f"{SETUP_RUN_KEY}{due.pk}", f"{SETUP_RUN_KEY}{now.pk}"} <= keys


@pytest.mark.django_db
def test_only_a_limit_stop_is_resumed_and_the_api_says_why(project, fake, monkeypatch, staff):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "ok")
    done = queue_run(project, "survey", by="s")
    run_setup(done.pk)
    done.refresh_from_db()
    with pytest.raises(RunRefused, match="finished its work: say what to change"):
        queue_resume(done, by="s")
    r = staff.post(f"/api/v1/projects/app/runs/{done.pk}/resume/", {}, format="json")
    assert r.status_code == 400 and "finished its work" in r.json()["error"]
    assert APIClient().post(f"/api/v1/projects/app/runs/{done.pk}/resume/", {}, format="json").status_code in (401, 403)
    stopped = _stopped(project, monkeypatch)
    r = staff.post(f"/api/v1/projects/app/runs/{stopped.pk}/resume/", {}, format="json")
    assert r.status_code == 201 and r.json()["revises"] == stopped.pk and r.json()["limit_resume"] is True


# --- what follows a run's end ------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_limit_stopped_assigner_keeps_its_backlog_request_planning(project):  # noqa: F811
    run = Run.objects.create(project=project, kind="assigner", status="failed", outcome="limit_stopped",
                             finished=timezone.now(), session_id="s")
    assert backlog._outcome([run]) is None
    run.outcome, run.keys_kept_at = "", timezone.now()
    assert backlog._outcome([run])[0] == "failed"

