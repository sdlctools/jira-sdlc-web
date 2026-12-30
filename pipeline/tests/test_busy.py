"""JSW-97: the one busy check behind ./stack restart dagster|all and ./stack update (``pipeline/busy.py``)."""

import subprocess
import sys
from pathlib import Path

import pytest
from dagster import DagsterInstance, DagsterRunStatus
from dagster._core.events import EngineEventData

from pipeline import busy
from pipeline.definitions import defs
from pipeline.setup import RUN_KEY_TAG, setup_run, setup_run_request
from pipeline.stations import station_sync, station_sync_request
from pipeline.sync import sync_git

ROOT = Path(__file__).resolve().parents[2]


def test_every_jobs_kind_is_classified_and_the_safe_ones_are_the_agreed_list():
    kinds = {job.tags.get(busy.KIND_TAG) for job in defs.resolve_all_job_defs() if not job.name.startswith("__")}
    assert None not in kinds
    assert not busy.SAFE_KINDS & busy.BUSY_KINDS
    assert kinds <= busy.SAFE_KINDS | busy.BUSY_KINDS, "a new jsw/kind: classify it in pipeline/busy.py"
    assert busy.SAFE_KINDS == {"sync-git", "sync-jira", "sync-conversations", "sync-instances", "sync-project",
                               "liveness", "statuscheck", "station-sync"}


def test_only_safe_kinds_running_is_idle():
    runs = [("station-sync", "station-sync-3-1000", "a" * 32, "STARTED"),
            ("station-sync", "station-sync-4-1000", "b" * 32, "QUEUED"), ("sync-git", None, "c" * 32, "STARTED")]
    assert busy.verdict(runs, []) == (busy.IDLE, "idle: nothing a restart would kill "
                                                 "(only safe kinds run: station-sync ×2, sync-git ×1)")
    assert busy.verdict([], []) == (busy.IDLE, "idle: nothing a restart would kill")


def test_any_other_kind_a_kind_added_later_or_none_is_busy_and_named():
    runs = [("station-sync", None, "a" * 32, "STARTED"), ("landing", "landing-5", "1234abcd" + "0" * 24, "STARTING"),
            ("brand-new", None, "feedbeef" + "0" * 24, "QUEUED"), (None, None, "0badf00d" + "0" * 24, "NOT_STARTED")]
    code, said = busy.verdict(runs, [])
    assert code == busy.BUSY
    assert said == ("busy: 3 would be killed: landing-5 in Dagster run 1234abcd (STARTING); "
                    "brand-new in Dagster run feedbeef (QUEUED); a run with no jsw/kind in Dagster run 0badf00d "
                    "(NOT_STARTED)")


def test_an_app_row_is_named_once_with_its_dagster_run_and_one_without_a_run_still_counts():
    """Run 286 as lead-11 met it: the sensor had asked for it, and its process hadn't claimed it yet."""
    work = [("Run", 286, "run 286 (planner, queued)"), ("InstanceOp", 12, "instance op 12 (start, running)")]
    runs = [("setup-run", "setup-run-286", "5eed" * 8, "QUEUED")]
    code, said = busy.verdict(runs, work)
    assert code == busy.BUSY
    assert said == ("busy: 2 would be killed: run 286 (planner, queued) in Dagster run 5eed5eed (QUEUED); "
                    "instance op 12 (start, running)")
    assert busy.verdict([], work[1:])[0] == busy.BUSY  # a row alone (its run not in Dagster yet) is busy
    # Asked for again (JSW-177): still that row's, named once.
    assert busy.verdict([("setup-run", "setup-run-286-2", "5eed" * 8, "QUEUED")], work[:1])[1] == (
        "busy: 1 would be killed: run 286 (planner, queued) in Dagster run 5eed5eed (QUEUED)")


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A Dagster home with its dagster.yaml (SQLite storage), as DAGSTER_HOME."""
    (tmp_path / "dagster.yaml").write_text("telemetry:\n  enabled: false\n")
    monkeypatch.setenv("DAGSTER_HOME", str(tmp_path))
    return tmp_path


def _run(job, status, config=None, **tags):
    """A run as Dagster holds it: the job's tags, the request's on top."""
    with DagsterInstance.get() as instance:
        return instance.create_run_for_job(job_def=job, status=status, run_config=config,
                                           tags={**job.tags, **tags}).run_id


def test_every_unfinished_state_counts_from_the_queue_on_and_finished_runs_dont(home):
    config = setup_run_request(1, "/w/APP-1").run_config
    for status in (DagsterRunStatus.SUCCESS, DagsterRunStatus.FAILURE, DagsterRunStatus.CANCELED):
        _run(setup_run, status, config)
    _run(station_sync, DagsterRunStatus.STARTED, station_sync_request(3, 1.0).run_config)
    assert busy.read(lambda: []) == (busy.IDLE, "idle: nothing a restart would kill (only safe kinds run: "
                                                "station-sync ×1)")
    assert set(busy.COUNTED) == {DagsterRunStatus.QUEUED, DagsterRunStatus.NOT_STARTED, DagsterRunStatus.STARTING,
                                 DagsterRunStatus.STARTED, DagsterRunStatus.CANCELING}
    # (A QUEUED run needs a code location's origin to be stored: the same filter reads it.)
    for status in set(busy.COUNTED) - {DagsterRunStatus.QUEUED}:
        ids = {_run(setup_run, status, config, **{RUN_KEY_TAG: f"setup-run-{status.value}"})}
        code, said = busy.read(lambda: [])
        assert code == busy.BUSY and f"setup-run-{status.value} in Dagster run" in said and f"({status.value})" in said
        with DagsterInstance.get() as instance:
            for run_id in ids:
                instance.report_run_failed(instance.get_run_by_id(run_id))


def test_a_run_whose_worker_is_gone_has_nothing_left_to_kill(home):
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    done.wait()
    run_id = _run(setup_run, DagsterRunStatus.STARTED, setup_run_request(1, "/w/APP-1").run_config)
    assert busy.read(lambda: [])[0] == busy.BUSY  # its worker isn't known yet: on the safe side
    with DagsterInstance.get() as instance:
        instance.report_engine_event(f"Started process for run (pid: {done.pid}).", instance.get_run_by_id(run_id),
                                     EngineEventData.in_process(done.pid))
    assert busy.read(lambda: []) == (busy.IDLE, "idle: nothing a restart would kill")


def test_a_queued_app_row_is_busy_with_nothing_in_dagster(home):
    _run(sync_git, DagsterRunStatus.STARTED)
    assert busy.read(lambda: [("Run", 7, "run 7 (executor APP-1, queued)")]) == (
        busy.BUSY, "busy: 1 would be killed: run 7 (executor APP-1, queued)")


def test_unreadable_state_is_unknown_never_idle(home, monkeypatch, tmp_path):
    def down():
        raise RuntimeError("connection to server at 127.0.0.1, port 53190 failed: Connection refused\nmore")

    code, said = busy.read(down)
    assert code == busy.UNKNOWN
    assert said == "unknown: can't read what runs (RuntimeError: connection to server at 127.0.0.1, port 53190 failed: " \
                   "Connection refused)"
    (home / "dagster.yaml").unlink()  # DagsterInstance.get() would read an empty store: idle, wrongly
    assert busy.read(lambda: []) == (busy.UNKNOWN, f"unknown: no dagster.yaml in the Dagster home ({home})")
    monkeypatch.delenv("DAGSTER_HOME")
    assert busy.read(lambda: [])[0] == busy.UNKNOWN


def test_the_module_prints_its_line_and_exits_by_it(tmp_path):
    out = subprocess.run([sys.executable, "-m", "pipeline.busy"], cwd=ROOT, capture_output=True, text=True,
                         timeout=120, env={"PATH": "/usr/bin:/bin", "DAGSTER_HOME": str(tmp_path)})
    assert (out.returncode, out.stdout) == (busy.UNKNOWN, f"unknown: no dagster.yaml in the Dagster home ({tmp_path})\n")
