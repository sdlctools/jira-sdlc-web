"""JSW-70 (review 02 #4): a skill run's end survives a database error in its callbacks (R-1), a read back that raises
something other than its own error type (FU-2), and an end phase slower than ``PROCESS_GONE_AFTER`` (R-6)."""

import subprocess
import sys
from datetime import timedelta

import pytest
from django.db import OperationalError, connections
from django.utils import timezone

from core import liveness, setup_runs, worker_proc
from core.models import Run
from core.setup_runs import queue_executor, queue_run, run_setup
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project  # noqa: F401 - fixtures

CARRIES_ON = "raised; the process carries on"


# --- R-1: a callback that raises neither kills the group nor fails the run --------------------------------------------


def _raising(calls: list, name: str, then=None):
    def callback(*args):
        calls.append(name)
        if calls.count(name) <= 2:  # the first two calls: the database restarting
            raise OperationalError("server closed the connection unexpectedly")
        return then
    callback.__name__ = name
    return callback


def test_run_in_group_carries_on_when_a_callback_raises(caplog):
    calls: list = []
    result = worker_proc.run_in_group(
        [sys.executable, "-c", "import time; time.sleep(0.6)"], timeout_s=30, heartbeat_s=0.05,
        heartbeat=_raising(calls, "heartbeat", then=True), on_start=_raising(calls, "on_start"),
        paused=_raising(calls, "paused", then=False), stdout=subprocess.DEVNULL)
    assert (result.exit_code, result.timed_out, result.stopped) == (0, False, False)  # it ran to its end
    assert calls.count("on_start") == 1 and calls.count("heartbeat") > 2 and calls.count("paused") > 2
    assert caplog.text.count(CARRIES_ON) == 5  # each raise logged: on_start once, the other two twice each


def test_run_in_group_still_stops_on_a_falsy_heartbeat_after_one_that_raised():
    calls: list = []
    result = worker_proc.run_in_group(
        [sys.executable, "-c", "import time; time.sleep(30)"], timeout_s=30, heartbeat_s=0.05,
        heartbeat=_raising(calls, "heartbeat", then=False), stdout=subprocess.DEVNULL)
    assert (result.exit_code, result.stopped) == (None, True)  # the row no longer runs: only that stops it
    assert calls == ["heartbeat"] * 3


@pytest.mark.django_db
def test_a_database_error_in_a_runs_heartbeat_or_pause_keeps_it_going(project, fake_claude, monkeypatch, caplog):  # noqa: F811
    monkeypatch.setenv("FAKE_SLEEP", "0.8")
    monkeypatch.setattr(setup_runs, "HEARTBEAT_S", 0.05)
    calls: list = []
    real_beat = setup_runs._heartbeat

    def beat(run_id):
        calls.append("heartbeat")
        if calls.count("heartbeat") <= 2:
            raise OperationalError("server closed the connection unexpectedly")
        return real_beat(run_id)

    monkeypatch.setattr(setup_runs, "_heartbeat", beat)
    monkeypatch.setattr("core.asks.paused", _raising(calls, "paused", then=False))
    run = queue_run(project, "survey", by="s")
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    assert (run.status, run.exit_code, run.error) == ("done", 0, "")  # neither killed nor failed
    assert calls.count("heartbeat") > 2 and calls.count("paused") > 2
    assert caplog.text.count(CARRIES_ON) == 4


@pytest.mark.django_db(transaction=True)
def test_a_beat_closes_a_connection_a_database_error_broke(monkeypatch):
    """Outside a request nothing else would: every later beat would fail, and liveness finish the run as lost."""
    conn, closed = connections["default"], []
    monkeypatch.setattr(conn, "close", lambda: closed.append(True))
    monkeypatch.setattr(conn, "errors_occurred", True)
    monkeypatch.setattr(conn, "is_usable", lambda: False)
    liveness.reconnect_if_broken()
    assert closed == [True]  # the next query connects again
    monkeypatch.setattr(conn, "is_usable", lambda: True)
    liveness.reconnect_if_broken()
    assert closed == [True] and conn.errors_occurred is False  # still usable: kept, the error forgotten
    liveness.reconnect_if_broken()
    assert closed == [True]  # no error: nothing to do


# --- FU-2: after_run reaches its hooks whatever a read back raises -----------------------------------------------------


@pytest.fixture
def ended(monkeypatch):
    """The hooks after_run reaches, recorded instead of run."""
    reached = []
    for target in ("core.qa.executor_ended", "core.resolutions.run_ended", "core.backlog.run_ended"):
        monkeypatch.setattr(target, lambda run, _t=target: reached.append(_t))
    return reached


@pytest.mark.django_db
def test_a_git_timeout_in_the_read_back_still_queues_qa_and_moves_the_run_on(
        project, instance, fake_claude, monkeypatch, synced, ended, caplog):  # noqa: F811
    def git_hangs(_project):
        raise subprocess.TimeoutExpired(["git", "fetch"], 120)

    monkeypatch.setattr("core.git_sync.sync_project_git", git_hangs)
    monkeypatch.setenv("FAKE_CLAUDE", "executor")
    run = queue_executor(instance, by="s")
    assert run_setup(run.pk)["status"] == "done"  # not _fail's "ended elsewhere"
    assert ended == ["core.qa.executor_ended", "core.resolutions.run_ended"]
    assert synced == ["sync_project_jira", "sync_project_instances"]  # the syncs after the one that raised ran too
    assert "git_hangs failed" in caplog.text and "TimeoutExpired" in caplog.text


@pytest.mark.django_db
def test_an_assigner_runs_end_reaches_its_backlog_hook_whatever_a_step_raises(project, monkeypatch, ended):  # noqa: F811
    def broken(_x):
        raise RuntimeError("the database went away")

    for target in ("core.jira_sync.sync_project_jira", "core.git_sync.sync_project_git",
                   "core.instances.sync_project_instances"):
        monkeypatch.setattr(target, broken)
    monkeypatch.setattr(setup_runs, "keep_made", broken)
    run = Run.objects.create(project=project, kind="assigner", status="done", requested_by="s")
    setup_runs.after_run(run)
    assert ended == ["core.backlog.run_ended"]


# --- R-6: the end phase beats --------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_an_end_phase_slower_than_process_gone_after_isnt_finished_as_lost(project, fake_claude, monkeypatch):  # noqa: F811
    seen = {}
    real_read = setup_runs.run_costs.read_usage
    real_uses = setup_runs.tool_rules.rule_uses

    def slow_read(stream, ended_at):
        # As if this read took 40 s: the process is long gone, and its last beat that old.
        Run.objects.filter(pk=run.pk).update(heartbeat_at=timezone.now() - timedelta(seconds=40))
        return real_read(stream, ended_at)

    def next_read(r, stream):
        row = Run.objects.get(pk=r.pk)
        seen["quiet"], seen["lost"] = timezone.now() - row.heartbeat_at, liveness.lost(row)
        return real_uses(r, stream)

    monkeypatch.setattr(setup_runs.run_costs, "read_usage", slow_read)
    monkeypatch.setattr(setup_runs.tool_rules, "rule_uses", next_read)
    run = queue_run(project, "survey", by="s")
    assert run_setup(run.pk)["status"] == "done"
    assert liveness.process_alive(Run.objects.get(pk=run.pk)) is False  # the rule would apply: its process is gone
    assert seen["quiet"] < liveness.PROCESS_GONE_AFTER and seen["lost"] == ""  # but it beat after the slow read
