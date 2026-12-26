"""The runs whose worker is gone are failed, when Dagster starts (JSW-27: a stop left them) and while it runs (the
``dead_workers`` sensor); one whose worker is alive is left alone."""

import multiprocessing
import subprocess
import sys
import time

import pytest
from dagster import DagsterEvent, DagsterEventType, DagsterRunStatus, EventLogEntry, SkipReason, build_sensor_context, instance_for_test
from dagster._core.events import EngineEventData

from pipeline import dead_runs
from pipeline.sync import liveness


@pytest.fixture
def instance():
    with instance_for_test() as instance:
        yield instance


@pytest.fixture
def worker():
    """A live process shaped like a run worker: a ``spawn`` child, as the code server starts one."""
    proc = multiprocessing.get_context("spawn").Process(target=time.sleep, args=(60,))
    proc.start()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not dead_runs.worker_alive(proc.pid):
        time.sleep(0.05)
    yield proc.pid
    proc.kill()
    proc.join()


def _gone_pid() -> int:
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    done.wait()
    return done.pid


def _run(instance, status: DagsterRunStatus, pid: int | None = None):
    run = instance.create_run_for_job(job_def=liveness, status=status)
    if pid is not None:
        instance.report_engine_event(f"Started process for run (pid: {pid}).", run, EngineEventData.in_process(pid))
    return run


def _status(instance, run) -> DagsterRunStatus:
    return instance.get_run_by_id(run.run_id).status


def test_a_dead_run_is_failed_and_one_whose_worker_lives_is_kept(instance, worker):
    dead = _run(instance, DagsterRunStatus.STARTED, _gone_pid())
    live = _run(instance, DagsterRunStatus.STARTED, worker)
    failed, kept = dead_runs.fail_dead_runs(instance)
    assert (failed, kept) == ([dead.run_id], [live.run_id])
    assert _status(instance, dead) == DagsterRunStatus.FAILURE and _status(instance, live) == DagsterRunStatus.STARTED
    said = [e.message for e in instance.all_logs(dead.run_id) if "Marked failed when Dagster started" in (e.message or "")]
    assert len(said) == 1 and "is gone" in said[0]
    # The liveness sweep's schedule no longer skips behind it.
    from dagster import RunRequest, build_schedule_context

    from pipeline.sync import liveness_every_minute

    instance.report_run_failed(instance.get_run_by_id(live.run_id))  # (the live one ends on its own, later)
    assert isinstance(liveness_every_minute(build_schedule_context(instance=instance)), RunRequest)


def test_starting_and_canceling_runs_without_a_worker_are_failed_and_the_rest_untouched(instance):
    starting = _run(instance, DagsterRunStatus.STARTING)  # no worker was ever started
    canceling = _run(instance, DagsterRunStatus.CANCELING, _gone_pid())
    not_started = _run(instance, DagsterRunStatus.NOT_STARTED)  # (a queued run needs an origin; the same filter)
    done = _run(instance, DagsterRunStatus.SUCCESS)
    failed, kept = dead_runs.fail_dead_runs(instance)
    assert sorted(failed) == sorted([starting.run_id, canceling.run_id]) and kept == []
    assert [_status(instance, r) for r in (starting, canceling, not_started, done)] == [
        DagsterRunStatus.FAILURE, DagsterRunStatus.FAILURE, DagsterRunStatus.NOT_STARTED, DagsterRunStatus.SUCCESS]


def test_no_stuck_runs_is_nothing_to_do(instance, monkeypatch, capsys):
    _run(instance, DagsterRunStatus.SUCCESS)
    assert dead_runs.fail_dead_runs(instance) == ([], [])

    class Get:  # main() on this instance
        def __enter__(self):
            return instance

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(dead_runs.DagsterInstance, "get", staticmethod(lambda: Get()))
    assert dead_runs.main() == 0
    assert capsys.readouterr().out == "0 run(s) left started with no worker marked failed\n"


def test_a_pid_is_a_live_worker_only_by_its_command_line(tmp_path, worker):
    assert dead_runs.worker_alive(worker)
    assert not dead_runs.worker_alive(_gone_pid())
    assert not dead_runs.worker_alive(0) and not dead_runs.worker_alive(-1)
    stranger = subprocess.Popen(["sleep", "30"])  # the pid reused by another program
    try:
        assert not dead_runs.worker_alive(stranger.pid)
    finally:
        stranger.kill()
        stranger.wait()
    zombie = tmp_path / "77"
    zombie.mkdir()
    (zombie / "stat").write_text("77 (python) Z 1 77")
    (zombie / "cmdline").write_bytes(b"python\0-m\0dagster\0")
    assert not dead_runs.worker_alive(77, proc=str(tmp_path))


# --- while Dagster runs (the dead_workers sensor) ---------------------------------------------------------------------


def test_the_sensor_ends_a_run_whose_worker_is_gone_and_no_other(instance, worker):
    """A worker that died with the database down: Dagster itself never notices."""
    dead = [_run(instance, status, _gone_pid()) for status in (DagsterRunStatus.STARTED, DagsterRunStatus.CANCELING)]
    kept = [_run(instance, DagsterRunStatus.STARTED, worker), _run(instance, DagsterRunStatus.STARTING),  # being started
            _run(instance, DagsterRunStatus.SUCCESS, _gone_pid())]
    before = [_status(instance, r) for r in kept]
    said = dead_runs.dead_workers(build_sensor_context(instance=instance))
    assert isinstance(said, SkipReason) and "2 run(s)" in said.skip_message
    assert [_status(instance, r) for r in dead] == [DagsterRunStatus.FAILURE] * 2
    assert [_status(instance, r) for r in kept] == before
    assert dead_runs.fail_gone(instance) == []


def test_a_run_that_ended_while_the_sensor_looked_keeps_its_end(instance, monkeypatch):
    run = _run(instance, DagsterRunStatus.STARTED, _gone_pid())

    def alive(pid):  # it wrote its end, then went
        instance.handle_new_event(_success(run))
        return False

    monkeypatch.setattr(dead_runs, "worker_alive", alive)
    assert dead_runs.fail_gone(instance) == [] and _status(instance, run) == DagsterRunStatus.SUCCESS


def _success(run) -> EventLogEntry:
    return EventLogEntry(error_info=None, level="debug", user_message="", run_id=run.run_id, timestamp=time.time(),
                         job_name=run.job_name, dagster_event=DagsterEvent(DagsterEventType.PIPELINE_SUCCESS.value, run.job_name))
