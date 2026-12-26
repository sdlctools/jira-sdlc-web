"""A run that finished with nobody to record it (backlog item 1147: the database was down just then, so its worker died with
its report the last line of its stream) is ended by the liveness sweep as its worker would have ended it, never as lost."""

import json
import subprocess
import sys
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

import pytest
from django.db import InterfaceError, OperationalError
from django.utils import timezone

from core import asks, liveness, run_activity, setup_runs
from core.models import Event, Run
from core.setup_runs import RunRefused, queue_run, run_setup
from core.tests.test_setup_runs import fake_claude, project  # noqa: F401 - fixtures

KEPT = ("status", "outcome", "marker", "report", "cost_usd", "error", "prs", "pr_url", "session_id", "activity", "usage")


@pytest.fixture
def down(monkeypatch):
    """The database goes away as the process ends: the end's first write fails, and so would every other."""
    real = asks.expire_for_run

    def gone(*args):
        raise OperationalError("connection refused")

    monkeypatch.setattr(asks, "expire_for_run", gone)
    return lambda: monkeypatch.setattr(asks, "expire_for_run", real)


def _silent(run: Run) -> None:
    Run.objects.filter(pk=run.pk).update(heartbeat_at=timezone.now() - timedelta(minutes=1))


def _died(project, back, kind="survey") -> Run:  # noqa: F811
    """A run whose worker died at its end, silent since; the database is back."""
    run = queue_run(project, kind, by="s")
    with pytest.raises(OperationalError):
        run_setup(run.pk)  # its Dagster run fails; nothing is written that isn't known
    run.refresh_from_db()
    assert (run.status, run.error, run.finished) == ("running", "", None)
    back()
    assert liveness.sweep(project) == {}  # its worker may still beat
    _silent(run)
    return run


def _figures(run: Run) -> dict:
    run.refresh_from_db()
    found = {name: getattr(run, name) for name in KEPT}
    # Its time is its own; its limit is read on a beat, which so short a run has none of.
    found["activity"] = {k: v for k, v in found["activity"].items() if k not in ("at", "limit")}
    found.pop("session_id")
    return found


@pytest.mark.django_db
@pytest.mark.parametrize("mode", ["ok", "not_written"])
def test_it_ends_as_its_worker_would_have_ended_it(project, fake_claude, down, monkeypatch, mode):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", mode)
    run = _died(project, down)
    stream = setup_runs.run_dir(run) / "stream.jsonl"
    assert liveness.sweep(project) == {"ended": [run.pk]}
    unseen = _figures(run)
    assert unseen["status"] == "done" and unseen["report"].startswith("Done.") and str(unseen["cost_usd"]).startswith("0.42")
    # When it ended, not when the database came back; and nobody saw its exit code.
    assert run.finished == datetime.fromtimestamp(stream.stat().st_mtime, tz=dt_timezone.utc) and run.exit_code is None
    [event] = Event.objects.filter(type="setup_run.finished", subject_id=run.pk)
    assert event.payload == {"status": "done", "outcome": run.outcome, "pr_url": ""}
    assert not (setup_runs.run_dir(run) / "mcp.json").exists()
    assert liveness.sweep(project) == {}  # once
    watched = queue_run(project, "survey", by="s")  # and its checkout is free
    run_setup(watched.pk)
    assert _figures(watched) == unseen


@pytest.mark.django_db
def test_one_cut_short_is_lost_as_before(project, fake_claude, down):  # noqa: F811
    run = _died(project, down)
    stream = setup_runs.run_dir(run) / "stream.jsonl"
    stream.write_text("".join(stream.read_text().splitlines(keepends=True)[:-1]))
    assert liveness.sweep(project) == {"runs": [run.pk]}
    run.refresh_from_db()
    assert run.status == "failed" and liveness.was_lost(run)


@pytest.mark.django_db
def test_an_end_that_isnt_a_success_is_that_end(project, fake_claude, down):  # noqa: F811
    run = _died(project, down)
    stream = setup_runs.run_dir(run) / "stream.jsonl"
    lines = stream.read_text().splitlines()[:-1]
    refused = {"type": "result", "is_error": True, "api_error_status": 429, "result": "You've hit your session limit"}
    window = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "rateLimitType": "five_hour",
                                                              "resetsAt": 1900000000}}
    stream.write_text("\n".join([*lines, json.dumps(window), json.dumps(refused)]) + "\n")
    assert liveness.sweep(project) == {"ended": [run.pk]}
    run.refresh_from_db()
    assert (run.status, run.outcome, run.limit_window) == ("failed", "limit_stopped", "five_hour")

    broken = Run.objects.create(project=project, kind="survey", status="running", started=timezone.now() - timedelta(minutes=5))
    setup_runs.run_dir(broken).mkdir(parents=True)
    (setup_runs.run_dir(broken) / "stream.jsonl").write_text(json.dumps({"type": "result", "is_error": True, "result": "x"}) + "\n")
    assert liveness.sweep(project) == {"ended": [broken.pk]}
    broken.refresh_from_db()
    assert (broken.status, broken.error) == ("failed", "its last result is an error")


@pytest.mark.django_db
def test_one_told_of_its_context_limit_ends_at_it(project, fake_claude, down):  # noqa: F811
    run = _died(project, down)
    Run.objects.filter(pk=run.pk).update(context_stop={"at": "2026-12-26T12:00:00+00:00", "context": 9, "limit": 8})
    stream = setup_runs.run_dir(run) / "stream.jsonl"
    left = {"type": "result", "is_error": False, "result": "Half of it.\n\nCONTEXT LIMIT REACHED"}
    stream.write_text(stream.read_text() + json.dumps(left) + "\n")
    liveness.sweep(project)
    run.refresh_from_db()
    assert (run.status, run.outcome, run.report) == ("failed", "context_limit", "Half of it.")


@pytest.mark.django_db
@pytest.mark.parametrize("error", [OperationalError, InterfaceError])
def test_the_database_gone_again_leaves_it_for_the_next_sweep(project, fake_claude, down, monkeypatch, error):  # noqa: F811
    run = _died(project, down)
    real = setup_runs.run_costs.read_usage

    def gone(*args):
        raise error("the connection is closed")

    monkeypatch.setattr(setup_runs.run_costs, "read_usage", gone)
    assert liveness.sweep(project) == {}
    run.refresh_from_db()
    assert run.status == "running"
    monkeypatch.setattr(setup_runs.run_costs, "read_usage", real)
    _silent(run)
    assert liveness.sweep(project) == {"ended": [run.pk]}


@pytest.mark.django_db
def test_an_end_that_breaks_still_finishes_the_row(project, fake_claude, down, monkeypatch):  # noqa: F811
    run = _died(project, down)
    monkeypatch.setattr(setup_runs.run_costs, "read_usage", lambda *a: 1 / 0)
    assert liveness.sweep(project) == {"ended": [run.pk]}
    run.refresh_from_db()
    assert run.status == "failed" and run.error.startswith("ZeroDivisionError")


@pytest.mark.django_db
def test_a_queue_function_leaves_it_to_the_sweep(project, fake_claude, down):  # noqa: F811
    """Its end reads GitHub: not in a request, and never marked lost there."""
    run = _died(project, down)
    with pytest.raises(RunRefused):
        queue_run(project, "survey", by="s")
    run.refresh_from_db()
    assert run.status == "running"


@pytest.mark.django_db
def test_a_process_that_lingers_after_its_result_is_ended_first(project, fake_claude, down):  # noqa: F811
    run = _died(project, down)
    lingers = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", liveness.run_marker(run)],
                               start_new_session=True)
    Run.objects.filter(pk=run.pk).update(pid=lingers.pid)
    try:
        assert liveness.sweep(project) == {"ended": [run.pk]}
        assert lingers.wait(timeout=10) is not None
    finally:
        lingers.kill()
    run.refresh_from_db()
    assert run.status == "done"


def test_a_streams_end_is_a_result_with_no_turn_after_it(tmp_path):
    stream = tmp_path / "stream.jsonl"
    says, result, system = ('{"type": "assistant", "message": {"content": "the \\"result\\""}}', '{"type": "result"}',
                            '{"type": "system", "subtype": "hook"}')
    for lines, ended in (([], False), ([says], False), ([says, result], True), ([says, result, system], True),
                         ([result, says], False), ([says, result, says, result], True), ([says, '{"type": "resu'], False)):
        stream.write_text("\n".join(lines))
        assert run_activity.ended(stream) is ended, lines
    assert run_activity.ended(tmp_path / "none") is False
