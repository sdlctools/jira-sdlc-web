"""A project's two limits per run kind (``core.run_limits``): the minutes after which one notice is given, never a stop,
and the tokens a conversation may hold; and the notice itself (``core.run_watch``). What a run does at its context limit is
``test_context_limit``'s."""

import inspect
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core import jobs, run_activity, run_limits, run_watch, setup_runs, worker_proc
from core.models import Event, Run, RunAsk, RunLimit
from core.run_limits import CONTEXT, TIME, LimitRefused
from core.setup_runs import payload, queue_run, run_setup
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

TODAY = {"survey": 45, "stack": 90, "release": 30, "executor": 120, "assigner": 60, "reviewer": 60, "qa": 45,
         "handover": 20, "manager": 90, "agent": 60, "convert": 45, "playground": 60,  # playground: a chat turn (JSW-124)
         "task": 60}  # an agent of a job of version 2
BASE = "/api/v1/projects/app/run-limits/"


def _running(project, *, minutes_ago, kind="survey", quiet_for=0, **fields):  # noqa: F811
    now = timezone.now()
    return Run.objects.create(project=project, kind=kind, status="running", started=now - timedelta(minutes=minutes_ago),
                              heartbeat_at=now, last_line_at=now - timedelta(minutes=quiet_for),
                              activity={"tool": "Bash: Run the suite"}, **fields)


def _watch(run, tmp_path):
    return run_watch.Watch(run, run_activity.Tail(tmp_path / "stream.jsonl"), tmp_path)


def _notices(run):
    return list(Event.objects.filter(type__endswith="run.over_time", subject_id=run.pk).order_by("id")
                .values_list("payload", flat=True))


# --- the table ---------------------------------------------------------------------------------------------------


def test_the_defaults_have_one_source():
    assert run_limits.DEFAULTS == TODAY and run_limits.DEFAULT_TOKENS == 900_000
    assert set(run_limits.DEFAULTS) == {kind for kind, _ in Run.KINDS}  # every kind has one
    assert not hasattr(jobs, "TIMEOUTS") and not hasattr(setup_runs, "TIMEOUTS")


@pytest.mark.django_db
def test_a_kind_with_no_row_uses_its_default_and_a_row_overrides_it_until_cleared(project):  # noqa: F811
    assert {kind: run_limits.minutes_for(project, kind) for kind in TODAY} == TODAY
    assert {run_limits.tokens_for(project, kind) for kind in TODAY if kind != "handover"} == {900_000}
    assert run_limits.tokens_for(project, "handover") is None  # it writes the brief of a conversation that may be full
    run_limits.set_limit(project, kind="executor", value=180, by="s")
    run_limits.set_limit(project, kind="executor", what=CONTEXT, value=500_000, by="s")
    assert (run_limits.minutes_for(project, "executor"), run_limits.tokens_for(project, "executor")) == (180, 500_000)
    assert (run_limits.minutes_for(project, "reviewer"), run_limits.tokens_for(project, "reviewer")) == (60, 900_000)
    run_limits.set_limit(project, kind="executor", value=None, by="ada")  # no notice: a choice, not the default
    assert run_limits.minutes_for(project, "executor") is None
    assert RunLimit.objects.filter(project=project, kind="executor").count() == 3  # each kept for the record
    run_limits.clear_limit(project, kind="executor", by="s")
    assert (run_limits.minutes_for(project, "executor"), run_limits.tokens_for(project, "executor")) == (120, 500_000)
    events = list(Event.objects.filter(type__startswith="run_limit.").order_by("id").values_list("type", "payload"))
    assert [t for t, _ in events] == ["run_limit.set", "run_limit.set", "run_limit.cleared", "run_limit.set",
                                      "run_limit.cleared"]
    assert events[0][1] == {"kind": "executor", "what": "time", "minutes": 180, "default": 120, "by": "s"}
    assert events[1][1] == {"kind": "executor", "what": "context", "tokens": 500_000, "default": 900_000, "by": "s"}
    assert events[2][1]["replaced_by"] is not None and events[3][1]["minutes"] is None


@pytest.mark.django_db
@pytest.mark.parametrize("kind, what, value, says", [
    ("deploy", TIME, 60, "kind must be one of"),
    ("executor", TIME, 4, "between 5 and 1,440"),
    ("executor", TIME, 1441, "between 5 and 1,440"),
    ("executor", TIME, 60.5, "whole number"),
    ("executor", TIME, "60", "whole number"),
    ("executor", TIME, True, "whole number"),
    ("executor", CONTEXT, None, "whole number"),  # a conversation always has a limit
    ("executor", CONTEXT, 99_999, "between 100,000 and 5,000,000"),
    ("executor", CONTEXT, 5_000_001, "between 100,000 and 5,000,000"),
    ("handover", CONTEXT, 500_000, "has no context limit"),
    ("executor", "money", 5, "what must be one of"),
    ([], TIME, 60, "kind must be one of"),  # a JSON list, an object, a number: refused, never a 500
    ({"kind": "executor"}, TIME, 60, "kind must be one of"),
    (7, TIME, 60, "kind must be one of"),
])
def test_a_limit_out_of_range_or_of_the_wrong_shape_is_refused(project, kind, what, value, says):  # noqa: F811
    with pytest.raises(LimitRefused, match=says):
        run_limits.set_limit(project, kind=kind, what=what, value=value, by="s")
    assert not RunLimit.objects.exists()


@pytest.mark.django_db
def test_clearing_a_kind_that_has_no_row_is_refused(project):  # noqa: F811
    run_limits.set_limit(project, kind="qa", value=50, by="s")
    with pytest.raises(LimitRefused, match="uses its default \\(900,000 tokens\\) already"):  # its time is another limit
        run_limits.clear_limit(project, kind="qa", what=CONTEXT, by="s")


@pytest.mark.django_db
def test_staff_set_and_clear_both_limits_and_a_bad_one_is_refused_with_its_reason(project, staff):  # noqa: F811
    def row(answer, kind="executor"):
        return next(x for x in answer.json()["kinds"] if x["kind"] == kind)

    assert APIClient().post(BASE, {"kind": "executor", "minutes": 180}, format="json").status_code == 403
    shown = APIClient().get(BASE)  # reading needs no session
    assert (shown.json()["minutes"], shown.json()["tokens"]) == ({"min": 5, "max": 1440}, {"min": 100_000, "max": 5_000_000})
    assert [(r["kind"], r["time"]["value"], r["time"]["set"]) for r in shown.json()["kinds"]] == [
        (kind, minutes, False) for kind, minutes in TODAY.items()]
    assert row(shown)["context"]["value"] == 900_000 and row(shown, "handover")["context"] is None
    for body, says in [({"kind": "executor", "minutes": 2000}, "between 5 and 1,440"),
                       ({"kind": "executor", "tokens": 5}, "between 100,000"),
                       ({"kind": "executor"}, "say minutes"),  # a missing value is never "no notice"
                       ({"kind": "executor", "minutes": 60, "tokens": 500_000}, "say minutes"),
                       *(({"kind": kind, "minutes": 60}, "kind must be one of") for kind in ([], {"a": 1}, 7))]:
        bad = staff.post(BASE, body, format="json")
        assert bad.status_code == 400 and says in bad.json()["error"], body
    r = staff.post(BASE, {"kind": "executor", "minutes": None}, format="json")
    assert r.status_code == 201
    assert (row(r)["time"]["value"], row(r)["time"]["set"], row(r)["time"]["set_by"]) == (None, True, "s")
    r = staff.post(BASE, {"kind": "executor", "tokens": 700_000}, format="json")
    assert (row(r)["context"]["value"], row(r)["context"]["default"], row(r)["time"]["value"]) == (700_000, 900_000, None)
    assert (r.json()["history"][0]["what"], r.json()["history"][0]["tokens"]) == ("context", 700_000)
    cleared = staff.post(f"{BASE}executor/clear/", {"what": "context"}, format="json")
    assert cleared.status_code == 200 and (row(cleared)["context"]["value"], row(cleared)["time"]["set"]) == (900_000, True)
    assert staff.post(f"{BASE}executor/clear/", {"what": "context"}, format="json").status_code == 409
    assert row(staff.post(f"{BASE}executor/clear/", {}, format="json"))["time"]["value"] == 120
    assert staff.post(f"{BASE}executor/clear/", {"what": ["time"]}, format="json").status_code == 400
    assert staff.post(f"{BASE}deploy/clear/", {}, format="json").status_code == 400


def test_the_lines_a_conversation_meets_and_none_past_its_window():
    assert run_limits.effective(900_000, 1_000_000) == 900_000 and run_limits.effective(900_000, 200_000) == 180_000
    assert run_limits.effective(900_000, None) == 900_000 and run_limits.effective(None, 1_000_000) is None
    assert run_limits.end_at(900_000, 1_000_000) == 970_000 and run_limits.end_at(500_000, 1_000_000) == 570_000
    assert run_limits.end_at(180_000, 200_000) == 194_000  # a small window: 97% of it
    assert run_limits.end_at(199_000, 200_000) == 194_000  # told late: still before the window is full


# --- no run is stopped by time ---------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_no_run_gets_a_timeout_nor_is_told_a_time_whatever_its_kind_or_its_minutes(project, fake_claude, monkeypatch):  # noqa: F811
    seen, real = [], worker_proc.run_in_group
    monkeypatch.setattr(setup_runs.worker_proc, "run_in_group",
                        lambda command, *, timeout_s, **kw: (seen.append(timeout_s), real(command, timeout_s=timeout_s, **kw))[1])
    run_limits.set_limit(project, kind="stack", value=5, by="s")
    run_limits.set_limit(project, kind="release", value=None, by="s")
    for kind, minutes in (("survey", 45), ("stack", 5), ("release", None)):
        run = queue_run(project, kind, by="s")
        assert run.time_limit_min is None and run.context_limit is None  # queued: read as it starts
        run_setup(run.pk)
        run.refresh_from_db()
        assert (run.time_limit_min, run.context_limit) == (minutes, 900_000)
        assert not {"JSW_RUN_LIMIT_MIN", "JSW_RUN_DEADLINE"} & set(json.loads(fake_claude.read_text())["env"])
        started = Event.objects.get(type="setup_run.started", subject_id=run.pk).payload
        assert (started["time_limit_min"], started["context_limit"]) == (minutes, 900_000) and "deadline" not in started
    assert seen == [None, None, None]


def test_no_path_is_left_that_ends_a_run_for_time():
    """The one worker of every run (every kind goes through ``_run_claimed``) is started with no timeout, nothing there reads
    ``timed_out``, and nothing in the app names a deadline of a run."""
    source = inspect.getsource(setup_runs)
    calls = re.findall(r"timeout_s=(\w+)", inspect.getsource(setup_runs._run_claimed))
    assert calls == ["None"] and "timed_out" not in source
    core = Path(setup_runs.__file__).parent
    for path in core.glob("*.py"):
        assert not re.search(r"deadline_at|JSW_RUN_DEADLINE|JSW_RUN_LIMIT_MIN|DeadlineClock", path.read_text()), path.name


def test_a_process_with_no_timeout_runs_to_its_end_and_a_cards_wait_is_told():
    import subprocess
    import sys

    told, held = [], [0]

    def paused():
        held[0] += 1
        return held[0] <= 3  # three steps a card held, then none

    result = worker_proc.run_in_group([sys.executable, "-c", "import time; time.sleep(0.6)"], timeout_s=None,
                                      heartbeat_s=0.05, paused=paused, moved=told.append, stdout=subprocess.DEVNULL)
    assert (result.exit_code, result.timed_out, result.stopped) == (0, False, False)
    assert len(told) == 3 and all(s > 0 for s in told)


# --- the notice --------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_run_past_its_minutes_is_said_once_with_what_it_does_and_works_on(project, tmp_path):  # noqa: F811
    run = _running(project, minutes_ago=44, issue_key="APP-1")
    watch = _watch(run, tmp_path)
    assert watch.beat() and _notices(run) == [] and payload(run)["over_time"] is None
    Run.objects.filter(pk=run.pk).update(started=run.started - timedelta(minutes=8))
    run.refresh_from_db()
    for _ in range(3):
        assert watch.beat()  # never ended for it
    assert _notices(run) == [{"key": "APP-1", "limit_min": 45, "worked_min": 52, "doing": "Bash: Run the suite",
                              "waiting": False, "quiet_min": None, "again": False}]
    assert _watch(Run.objects.get(pk=run.pk), tmp_path).beat() and len(_notices(run)) == 1  # a restarted heartbeat
    run.refresh_from_db()
    shown = payload(run)
    assert shown["over_time"] == {"limit_min": 45, "worked_min": 52} and shown["status"] == "running"
    assert shown["notice_at"] == run.started + timedelta(minutes=45)
    run.status, run.finished = "done", timezone.now()
    assert payload(run)["over_time"] is None  # a live run's only


@pytest.mark.django_db
def test_a_second_notice_only_when_it_went_quiet_since_and_never_a_third(project, tmp_path, settings):  # noqa: F811
    settings.JSW_RUN_QUIET_MIN = 10
    run = _running(project, minutes_ago=50)
    watch = _watch(run, tmp_path)
    watch.beat()
    Run.objects.filter(pk=run.pk).update(last_line_at=timezone.now() - timedelta(minutes=14))
    watch.beat()
    watch.beat()
    Run.objects.filter(pk=run.pk).update(last_line_at=timezone.now())
    watch.beat()
    Run.objects.filter(pk=run.pk).update(last_line_at=timezone.now() - timedelta(minutes=30))
    watch.beat()
    assert [(n["again"], n["quiet_min"]) for n in _notices(run)] == [(False, None), (True, 14)]
    still = _running(project, minutes_ago=50, quiet_for=20)  # quiet as it is first said: that one says all
    for _ in range(2):
        _watch(Run.objects.get(pk=still.pk), tmp_path).beat()
    assert [(n["again"], n["quiet_min"]) for n in _notices(still)] == [(False, 20)]


@pytest.mark.django_db
def test_a_cards_wait_is_no_part_of_its_time_and_the_notice_says_it_waits(project, tmp_path):  # noqa: F811
    run = _running(project, minutes_ago=60, quiet_for=20)
    watch = _watch(run, tmp_path)
    watch.moved(10 * 60)
    watch.moved(10 * 60)
    assert watch.beat() and _notices(run) == []
    run.refresh_from_db()
    assert run.held_s == 1200 and payload(run)["notice_at"] == run.started + timedelta(minutes=65)
    RunAsk.objects.create(setup_run=run, kind="question", tool_name="AskUserQuestion", input={}, tool_use_id="q1")
    Run.objects.filter(pk=run.pk).update(started=run.started - timedelta(minutes=10))
    run.refresh_from_db()
    watch.beat()
    assert [(n["worked_min"], n["waiting"], n["quiet_min"]) for n in _notices(run)] == [(50, True, None)]


@pytest.mark.django_db
def test_the_minutes_changed_while_it_runs_count_at_once_and_none_means_no_notice(project, tmp_path):  # noqa: F811
    run_limits.set_limit(project, kind="survey", value=None, by="s")
    run = _running(project, minutes_ago=300)
    watch = _watch(run, tmp_path)
    watch.beat()
    assert _notices(run) == [] and payload(run)["notice_at"] is None
    run_limits.set_limit(project, kind="survey", value=30, by="s")
    watch.beat()
    run.refresh_from_db()
    assert run.time_limit_min == 30 and [n["limit_min"] for n in _notices(run)] == [30]
    run_limits.set_limit(project, kind="survey", value=600, by="s")
    watch.beat()
    run.refresh_from_db()
    assert run.time_limit_min == 600 and payload(run)["over_time"] is None


@pytest.mark.django_db
def test_the_timeline_and_the_active_page_say_it_as_the_run_does(project):  # noqa: F811
    from core import issue_work, timeline

    run = _running(project, minutes_ago=70, kind="reviewer", issue_key="APP-7", time_limit_min=60, held_s=60,
                   context_limit=900_000)
    detail = next(e for e in timeline.entries(project, "APP-7") if e["kind"] == "run")["detail"]
    brief = issue_work._latest_brief(run, asking=False, levels={})
    for shown in (detail, brief, payload(run)):
        assert (shown["over_time"], shown["context_limit"]) == ({"limit_min": 60, "worked_min": 69}, 900_000)
    assert detail["notice_at"] == run.started + timedelta(minutes=61)
