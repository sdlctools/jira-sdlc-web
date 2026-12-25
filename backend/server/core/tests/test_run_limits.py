"""Run time limits per project and run kind (JSW-114, ``core.run_limits``): a project's table over today's defaults,
the limit fixed at a run's claim and saved on it, told to the run (``JSW_RUN_LIMIT_MIN``, ``JSW_RUN_DEADLINE``), and
its deadline moved later only by card waits."""

import json
from datetime import datetime, timedelta

import pytest
from rest_framework.test import APIClient

from core import jobs, run_limits, setup_runs, worker_proc
from core.models import Event, Run, RunLimit
from core.run_limits import LimitRefused
from core.setup_runs import queue_revision, queue_run, run_setup
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

TODAY = {"survey": 45, "stack": 90, "release": 30, "executor": 120, "assigner": 60, "reviewer": 60, "qa": 45,
         "handover": 20, "manager": 90, "agent": 60, "convert": 45, "playground": 60,  # playground: a chat turn (JSW-124)
         "task": 60}  # an agent of a job of version 2
BASE = "/api/v1/projects/app/run-limits/"


def _spy(monkeypatch, *, before=None, result=None):
    """``worker_proc.run_in_group`` as the run calls it: its ``timeout_s`` kept, ``before`` called first (a change made
    while it runs), and ``result`` returned instead of running the fake CLI when given (a timeout)."""
    seen: dict = {}
    real = worker_proc.run_in_group

    def spy(command, *, timeout_s, **kwargs):
        seen["timeout_s"] = timeout_s
        if before is not None:
            before()
        if result is not None:
            return result
        return real(command, timeout_s=timeout_s, **kwargs)

    monkeypatch.setattr(setup_runs.worker_proc, "run_in_group", spy)
    return seen


# --- the table ---------------------------------------------------------------------------------------------------


def test_the_defaults_are_todays_and_they_have_one_source():
    assert run_limits.DEFAULTS == TODAY
    assert set(run_limits.DEFAULTS) == {kind for kind, _ in Run.KINDS}  # every kind has one
    assert not hasattr(jobs, "TIMEOUTS")  # the second copy is gone
    assert not hasattr(setup_runs, "TIMEOUTS")


@pytest.mark.django_db
def test_a_kind_with_no_row_uses_its_default_and_a_row_overrides_it_until_cleared(project):  # noqa: F811
    assert {kind: run_limits.limit_for(project, kind) for kind in TODAY} == TODAY
    run_limits.set_limit(project, kind="executor", minutes=180, by="s")
    assert run_limits.limit_for(project, "executor") == 180
    assert run_limits.limit_for(project, "reviewer") == 60  # the rest keep theirs
    run_limits.set_limit(project, kind="executor", minutes=150, by="ada")  # replaces it, kept for the record
    assert run_limits.limit_for(project, "executor") == 150
    assert RunLimit.objects.filter(project=project, kind="executor").count() == 2
    run_limits.clear_limit(project, kind="executor", by="s")
    assert run_limits.limit_for(project, "executor") == 120  # back to the default
    events = list(Event.objects.filter(type__startswith="run_limit.").values_list("type", "payload"))
    assert [t for t, _ in events] == ["run_limit.set", "run_limit.cleared", "run_limit.set", "run_limit.cleared"]
    assert events[0][1] == {"kind": "executor", "minutes": 180, "default": 120, "by": "s"}
    assert events[1][1]["replaced_by"] is not None and events[3][1]["by"] == "s"


@pytest.mark.django_db
@pytest.mark.parametrize("kind, minutes, says", [
    ("deploy", 60, "kind must be one of"),
    ("executor", 4, "between 5 and 480"),
    ("executor", 481, "between 5 and 480"),
    ("executor", 60.5, "whole number"),
    ("executor", "60", "whole number"),
    ("executor", True, "whole number"),
    ("executor", None, "whole number"),
    ([], 60, "kind must be one of"),  # a JSON list, an object, a number: refused, never a 500
    ({"kind": "executor"}, 60, "kind must be one of"),
    (7, 60, "kind must be one of"),
])
def test_a_limit_out_of_range_or_not_minutes_is_refused(project, kind, minutes, says):  # noqa: F811
    with pytest.raises(LimitRefused, match=says):
        run_limits.set_limit(project, kind=kind, minutes=minutes, by="s")
    assert not RunLimit.objects.exists()


@pytest.mark.django_db
def test_clearing_a_kind_that_has_no_row_is_refused(project):  # noqa: F811
    with pytest.raises(LimitRefused, match="uses its default"):
        run_limits.clear_limit(project, kind="qa", by="s")


@pytest.mark.django_db
def test_staff_set_and_clear_a_limit_and_a_bad_one_is_refused_with_its_reason(project, staff):  # noqa: F811
    assert APIClient().post(BASE, {"kind": "executor", "minutes": 180}, format="json").status_code == 403
    shown = APIClient().get(BASE).json()  # reading needs no session
    assert (shown["min"], shown["max"]) == (5, 480)
    assert [(r["kind"], r["default_min"], r["minutes"], r["effective_min"]) for r in shown["kinds"]] == [
        (kind, minutes, None, minutes) for kind, minutes in TODAY.items()]
    bad = staff.post(BASE, {"kind": "executor", "minutes": 1000}, format="json")
    assert bad.status_code == 400 and "between 5 and 480" in bad.json()["error"]
    for kind in ([], {"a": 1}, 7):  # a body of the wrong shape is a 400 with its reason, never a 500
        bad = staff.post(BASE, {"kind": kind, "minutes": 60}, format="json")
        assert bad.status_code == 400 and "kind must be one of" in bad.json()["error"]
    r = staff.post(BASE, {"kind": "executor", "minutes": 180}, format="json")
    assert r.status_code == 201
    row = next(x for x in r.json()["kinds"] if x["kind"] == "executor")
    assert (row["minutes"], row["effective_min"], row["set_by"]) == (180, 180, "s")
    assert r.json()["history"][0]["kind"] == "executor"
    cleared = staff.post(f"{BASE}executor/clear/", {}, format="json")
    assert cleared.status_code == 200
    assert next(x for x in cleared.json()["kinds"] if x["kind"] == "executor")["effective_min"] == 120
    assert staff.post(f"{BASE}executor/clear/", {}, format="json").status_code == 409
    assert staff.post(f"{BASE}deploy/clear/", {}, format="json").status_code == 400


# --- a run's limit -----------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_run_with_no_setting_takes_todays_default_and_is_told_it(project, fake_claude, monkeypatch):  # noqa: F811
    seen = _spy(monkeypatch)
    run = queue_run(project, "survey", by="s")
    assert run.time_limit_min is None  # queued: fixed only when it starts
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    assert run.time_limit_min == 45 and seen["timeout_s"] == 45 * 60
    told = json.loads(fake_claude.read_text())["run_env"]
    assert told["JSW_RUN_LIMIT_MIN"] == "45"
    deadline = datetime.fromisoformat(told["JSW_RUN_DEADLINE"].replace("Z", "+00:00"))
    assert told["JSW_RUN_DEADLINE"].endswith("Z")  # UTC
    assert deadline == (run.started + timedelta(minutes=45)).replace(microsecond=0)
    started = Event.objects.get(type="setup_run.started").payload
    assert started["time_limit_min"] == 45 and started["deadline"] == told["JSW_RUN_DEADLINE"]


@pytest.mark.django_db
def test_a_run_takes_its_projects_limit_at_its_claim_and_a_change_while_it_runs_moves_nothing(
        project, fake_claude, monkeypatch):  # noqa: F811
    run_limits.set_limit(project, kind="survey", minutes=30, by="s")
    seen = _spy(monkeypatch, before=lambda: run_limits.set_limit(project, kind="survey", minutes=300, by="ada"))
    run = queue_run(project, "survey", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert run.time_limit_min == 30 and seen["timeout_s"] == 30 * 60
    assert json.loads(fake_claude.read_text())["run_env"]["JSW_RUN_LIMIT_MIN"] == "30"
    assert setup_runs.payload(run)["time_limit_min"] == 30


@pytest.mark.django_db
def test_a_revision_takes_the_limit_current_when_it_starts(project, fake_claude, monkeypatch):  # noqa: F811
    run_limits.set_limit(project, kind="survey", minutes=30, by="s")
    first = queue_run(project, "survey", by="s")
    run_setup(first.pk)
    run_limits.set_limit(project, kind="survey", minutes=75, by="s")
    first.refresh_from_db()
    revision = queue_revision(first, by="s", note="Look again.")
    run_setup(revision.pk)
    revision.refresh_from_db()
    first.refresh_from_db()
    assert (first.time_limit_min, revision.time_limit_min) == (30, 75)


@pytest.mark.django_db
def test_a_run_that_timed_out_says_which_limit_it_hit(project, fake_claude, monkeypatch):  # noqa: F811
    _spy(monkeypatch, result=worker_proc.ProcResult(exit_code=None, timed_out=True))
    run_limits.set_limit(project, kind="stack", minutes=40, by="s")
    run = queue_run(project, "stack", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.error) == ("failed", "timed out at its 40 min stack limit")


@pytest.mark.django_db
def test_the_payload_shows_the_limit_and_the_live_deadline(project, fake_claude):  # noqa: F811
    run = queue_run(project, "survey", by="s")
    shown = setup_runs.payload(run)
    assert (shown["time_limit_min"], shown["deadline"]) == (None, None)  # queued: not fixed yet; never a guess
    run_setup(run.pk)
    run.refresh_from_db()
    shown = setup_runs.payload(run)
    assert shown["time_limit_min"] == 45 and shown["deadline"] == run.deadline_at
    assert run.deadline_at == run.started + timedelta(minutes=45)  # no card waited: as at its start
    assert "limit" in shown and shown["limit"] is None  # the usage limit's key is unchanged


# --- card waits move the deadline later ----------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_card_wait_moves_the_saved_deadline_later_by_the_time_it_held_the_run(project):  # noqa: F811
    run = queue_run(project, "survey", by="s")
    start = run.created
    Run.objects.filter(pk=run.pk).update(status="running", started=start, time_limit_min=45,
                                          deadline_at=start + timedelta(minutes=45))
    run.refresh_from_db()
    clock = setup_runs.DeadlineClock(run)
    clock.beat()  # a beat with no card: nothing moved, nothing saved
    run.refresh_from_db()
    assert run.deadline_at == start + timedelta(minutes=45)
    clock.moved(60)
    clock.moved(30)  # a card held two steps: the worker says by how much it moved its deadline
    clock.beat()
    run.refresh_from_db()
    assert run.deadline_at == start + timedelta(minutes=45, seconds=90)
    clock.beat()
    assert run.deadline_at == start + timedelta(minutes=45, seconds=90)  # never earlier, never moved without a card


@pytest.mark.django_db
def test_after_a_failed_heartbeat_the_saved_deadline_is_never_later_than_the_workers(
        project, fake_claude, monkeypatch):  # noqa: F811
    """A card holds the whole run, and three beats in four can't be written (the database restarting): the deadline
    the panel shows moves by what the worker moved its own by, never more (that would read later than the real one)."""
    monkeypatch.setenv("FAKE_SLEEP", "0.8")
    monkeypatch.setattr(setup_runs, "HEARTBEAT_S", 0.05)
    monkeypatch.setattr("core.asks.paused", lambda run_id: True)  # a card waits all along
    moved: list[float] = []
    real_group = worker_proc.run_in_group

    def spy(command, **kwargs):
        told = kwargs.get("moved")
        if told is not None:
            kwargs["moved"] = lambda seconds: (moved.append(seconds), told(seconds))
        return real_group(command, **kwargs)

    monkeypatch.setattr(setup_runs.worker_proc, "run_in_group", spy)
    real_beat, beats = setup_runs._heartbeat, [0]

    def beat(run_id):
        beats[0] += 1
        if beats[0] % 4:
            raise RuntimeError("the database is restarting")
        return real_beat(run_id)

    monkeypatch.setattr(setup_runs, "_heartbeat", beat)
    run = queue_run(project, "survey", by="s")
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    shown = run.deadline_at - (run.started + timedelta(minutes=45))
    assert beats[0] >= 8 and shown > timedelta(0)  # it moved, on the beats that were written
    assert shown <= run.finished - run.started  # never more than the run lived
    assert moved and shown <= timedelta(seconds=sum(moved))  # never more than the worker moved its own


@pytest.mark.django_db
def test_the_timelines_live_line_has_the_limit_as_the_run_panel_does(project):  # noqa: F811
    from core import timeline

    run = queue_run(project, "survey", by="s")
    start = run.created
    Run.objects.filter(pk=run.pk).update(kind="reviewer", issue_key="APP-7", status="running", started=start,
                                          time_limit_min=60, deadline_at=start + timedelta(minutes=61))
    detail = next(e for e in timeline.entries(project, "APP-7") if e["kind"] == "run")["detail"]
    assert (detail["time_limit_min"], detail["deadline"]) == (60, start + timedelta(minutes=61))


def test_the_worker_says_by_how_much_it_moved_its_deadline_and_a_raise_there_carries_on():
    """``run_in_group``'s ``moved``: the seconds each held step added, so its deadline is start + timeout + their sum,
    and the process was killed no earlier than that."""
    import subprocess
    import sys
    import time

    told: list[float] = []
    held = [0]

    def paused():
        held[0] += 1
        return held[0] <= 6  # six steps a card held, then none

    def moved(seconds):
        told.append(seconds)
        if len(told) == 2:
            raise RuntimeError("the clock broke")  # never stops the group

    began = time.monotonic()
    result = worker_proc.run_in_group([sys.executable, "-c", "import time; time.sleep(30)"], timeout_s=0.3,
                                      heartbeat_s=0.05, paused=paused, moved=moved, stdout=subprocess.DEVNULL)
    ended = time.monotonic()
    assert result.timed_out and len(told) == 6 and all(s > 0 for s in told)
    assert began + 0.3 + sum(told) <= ended  # the real deadline passed: what it told is what it added
