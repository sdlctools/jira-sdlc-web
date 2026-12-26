from pathlib import Path
from types import SimpleNamespace

import yaml
from dagster import DagsterInstance, RunRequest, SkipReason, build_schedule_context, instance_for_test
from dagster._utils.tags import TagConcurrencyLimitsCounter

from pipeline.definitions import defs
from pipeline.sync import liveness, liveness_every_minute
from pipeline.stations import STATION_TAG, held_stations, station_sync, station_sync_request
from pipeline.setup import (
    BROWSER_TAG,
    CHECKOUT_TAG,
    INSTANCE_OP_KEY,
    INSTANCE_TAG,
    LANDING_KEY,
    PROJECT_TAG,
    SETUP_RUN_KEY,
    held_ids,
    instance_op,
    instance_op_request,
    landing,
    landing_request,
    setup_run,
    setup_run_request,
)

COORDINATOR = yaml.safe_load((Path(__file__).resolve().parents[1] / "dagster.yaml").read_text())["run_coordinator"]
LIMITS = COORDINATOR["config"]["tag_concurrency_limits"]
JOBS = {j.name: j for j in defs.resolve_all_job_defs()}
OWN_SLOTS = ("setup-run", "instance-op", "landing", "station-sync")  # jsw/checkout, jsw/instance, jsw/project, jsw/station


def test_every_sync_job_and_the_liveness_sweep_are_scheduled_and_running_by_default():
    syncs = {"sync_git", "sync_jira", "sync_jira_full", "sync_conversations", "sync_instances"}
    assert syncs | {"sync_instances_project", "instance_op", "landing", "liveness"} <= set(JOBS)
    schedules = {s.job_name: s for s in defs.schedules}
    assert set(schedules) == syncs | {"liveness"}
    assert all(s.default_status.value == "RUNNING" for s in schedules.values())
    assert schedules["liveness"].cron_schedule == "* * * * *"  # JSW-19: every minute


def test_the_liveness_sweep_never_piles_up_and_stays_outside_the_skill_runs_cap():
    with instance_for_test() as instance:  # a schedule's context needs an instance with a ref
        assert isinstance(liveness_every_minute(build_schedule_context(instance=instance)), RunRequest)
        in_progress = instance.create_run_for_job(job_def=liveness)  # not started yet: still Dagster's
        assert isinstance(liveness_every_minute(build_schedule_context(instance=instance)), SkipReason)
        instance.report_run_failed(in_progress)
        assert isinstance(liveness_every_minute(build_schedule_context(instance=instance)), RunRequest)
    # One of a kind, beside a machine's worth of skill runs.
    ten = [_run(setup_run, setup_run_request(i, f"/w/{i}")) for i in range(10)]
    sweep = SimpleNamespace(tags=dict(JOBS["liveness"].tags))
    assert not _blocked(ten, sweep) and _blocked([*ten, sweep], sweep)


def test_every_other_kind_runs_one_at_a_time_and_skill_runs_have_a_machine_cap():
    one_each = {lim["value"]: lim["limit"] for lim in LIMITS
                if lim["key"] == "jsw/kind" and lim["value"] not in ("setup-run", "station-sync")}
    kinds = {job.tags["jsw/kind"] for name, job in JOBS.items() if not name.startswith("__")}
    assert kinds - set(OWN_SLOTS) == set(one_each) and set(one_each.values()) == {1}
    # No per-value limit on jsw/kind: it would hold the skill runs and the ops to one too.
    assert not any(lim["key"] == "jsw/kind" and isinstance(lim.get("value"), dict) for lim in LIMITS)
    assert {"key": "jsw/kind", "value": "setup-run", "limit": 10} in LIMITS
    per_value = {lim["key"]: lim["limit"] for lim in LIMITS if isinstance(lim.get("value"), dict)}
    assert {"key": BROWSER_TAG, "limit": 1} in LIMITS  # JSW-51: one browser, every QA run on the station
    assert per_value == {CHECKOUT_TAG: 1, INSTANCE_TAG: 1, PROJECT_TAG: 1, STATION_TAG: 1}
    assert {"key": "jsw/kind", "value": "station-sync", "limit": 5} in LIMITS
    assert COORDINATOR["config"]["max_concurrent_runs"] >= 10 + len(one_each) + 5


def test_the_sensor_tags_a_run_with_its_checkout_and_an_op_with_its_instance():
    run = setup_run_request(7, "/w/worktree-APP-1")
    assert (run.run_key, run.job_name, run.tags) == ("setup-run-7", "setup_run", {CHECKOUT_TAG: "/w/worktree-APP-1"})
    assert run.run_config == {"ops": {"run_setup_run": {"config": {"run_id": 7}}}}
    op = instance_op_request(3, 41)
    assert (op.run_key, op.job_name, op.tags) == ("instance-op-3", "instance_op", {INSTANCE_TAG: "41"})
    land = landing_request(5, 2)
    assert (land.run_key, land.job_name, land.tags) == ("landing-5", "landing", {PROJECT_TAG: "2"})
    assert land.run_config == {"ops": {"run_landing": {"config": {"landing_id": 5}}}}


def test_a_version_2_jobs_agent_holds_no_checkout():
    """It only reads (core.job_runs), so three researchers work side by side, and beside a run in the same checkout."""
    assert setup_run_request(8, "/src/app", "task", [{"rule": "Read"}]).tags == {}


def _run(job, request):
    return SimpleNamespace(tags={**job.tags, **request.tags})


def _blocked(in_progress, candidate) -> bool:
    """What Dagster's queued-run coordinator decides, from the limits in dagster.yaml."""
    return TagConcurrencyLimitsCounter(LIMITS, in_progress).is_blocked(candidate)


def test_runs_in_other_checkouts_run_side_by_side_and_one_in_a_busy_checkout_waits():
    a, b = _run(setup_run, setup_run_request(1, "/w/APP-1")), _run(setup_run, setup_run_request(2, "/w/APP-2"))
    assert not _blocked([], a) and not _blocked([a], b)  # two worktrees of one project
    other = _run(setup_run, setup_run_request(3, "/src/other-project"))  # another project's main checkout
    assert not _blocked([a, b], other)
    assert _blocked([a, b, other], _run(setup_run, setup_run_request(4, "/w/APP-1")))  # a third in a busy worktree
    ten = [_run(setup_run, setup_run_request(i, f"/w/{i}")) for i in range(10)]
    assert _blocked(ten, _run(setup_run, setup_run_request(11, "/w/11")))  # the machine's cap
    sync = SimpleNamespace(tags=dict(JOBS["sync_git"].tags))
    assert not _blocked(ten, sync) and _blocked([*ten, sync], sync)  # syncs: one of a kind, beside the runs


def test_two_qa_runs_never_run_at_once_on_the_station_and_other_runs_go_beside_them():
    """JSW-51: a QA run's request takes the station's one browser (``jsw/browser``)."""
    qa = setup_run_request(1, "/w/APP-1", "qa")
    assert qa.tags == {CHECKOUT_TAG: "/w/APP-1", BROWSER_TAG: "chrome"}
    assert setup_run_request(2, "/w/APP-2", "reviewer").tags == {CHECKOUT_TAG: "/w/APP-2"}
    running = _run(setup_run, qa)
    assert _blocked([running], _run(setup_run, setup_run_request(3, "/w/APP-3", "qa")))  # another worktree's QA waits
    assert not _blocked([running], _run(setup_run, setup_run_request(4, "/w/APP-3", "executor")))


def test_ops_on_other_instances_run_side_by_side():
    one = _run(instance_op, instance_op_request(1, 41))
    assert not _blocked([one], _run(instance_op, instance_op_request(2, 42)))
    assert _blocked([one], _run(instance_op, instance_op_request(3, 41)))


def test_a_projects_landings_run_one_at_a_time_and_other_projects_beside_them():
    first = _run(landing, landing_request(1, 7))
    assert not _blocked([], first)
    assert _blocked([first], _run(landing, landing_request(2, 7)))  # the same project's second waits
    assert not _blocked([first], _run(landing, landing_request(3, 8)))  # another project's lands beside it
    # Beside the skill runs it waits for (its reviewer run) and the machine's cap on them.
    ten = [_run(setup_run, setup_run_request(i, f"/w/{i}")) for i in range(10)]
    assert not _blocked(ten, first)


def test_held_ids_are_the_rows_whose_run_dagster_holds_unfinished():
    instance = DagsterInstance.ephemeral()

    def make(job, key, config):
        return instance.create_run_for_job(job_def=job, run_config=config, tags={"dagster/run_key": key})

    make(setup_run, f"{SETUP_RUN_KEY}5", {"ops": {"run_setup_run": {"config": {"run_id": 5}}}})
    ended = make(setup_run, f"{SETUP_RUN_KEY}6", {"ops": {"run_setup_run": {"config": {"run_id": 6}}}})
    instance.report_run_failed(ended)
    make(instance_op, f"{INSTANCE_OP_KEY}9", {"ops": {"run_instance_op": {"config": {"op_id": 9}}}})
    make(landing, f"{LANDING_KEY}4", {"ops": {"run_landing": {"config": {"landing_id": 4}}}})
    assert held_ids(instance, "setup_run", SETUP_RUN_KEY) == [5]
    assert held_ids(instance, "instance_op", INSTANCE_OP_KEY) == [9]
    assert held_ids(instance, "landing", LANDING_KEY) == [4]


def test_a_stations_pull_runs_one_at_a_time_beside_the_other_stations_and_the_skill_runs():
    """JSW-46: one pull per station (jsw/station), 5 at most, never in a skill run's slot; each launch its own key."""
    first = _run(station_sync, station_sync_request(3, 1000.0))
    assert station_sync_request(3, 1000.0).run_key == "station-sync-3-1000000"
    assert station_sync_request(3, 1001.0).run_key != station_sync_request(3, 1000.0).run_key
    assert station_sync_request(3, 1000.0).run_config == {"ops": {"pull_station": {"config": {"station_id": 3}}}}
    assert _blocked([first], _run(station_sync, station_sync_request(3, 1002.0)))
    assert not _blocked([first], _run(station_sync, station_sync_request(4, 1002.0)))
    five = [_run(station_sync, station_sync_request(i, 1.0)) for i in range(5)]
    assert _blocked(five, _run(station_sync, station_sync_request(9, 1.0)))
    ten = [_run(setup_run, setup_run_request(i, f"/w/{i}")) for i in range(10)]
    assert not _blocked(ten, first)


def test_held_stations_are_the_ones_whose_pull_dagster_holds_unfinished():
    instance = DagsterInstance.ephemeral()
    for station_id in (1, 2):
        request = station_sync_request(station_id, 1.0)
        run = instance.create_run_for_job(job_def=station_sync, run_config=request.run_config,
                                          tags={**request.tags, "dagster/run_key": request.run_key})
        if station_id == 2:
            instance.report_run_failed(run)
    assert held_stations(instance) == {1}


def test_a_jobs_runs_take_no_checkout_slot_only_the_skill_runs_cap():
    """JSW-62: a job's agents read the project's main checkout side by side; a job's manager holds no checkout either."""
    main = _run(setup_run, setup_run_request(1, "/src/app"))  # the project's main checkout: an assigner, say
    agents = [_run(setup_run, setup_run_request(i, "/src/app", "agent")) for i in range(2, 5)]
    assert all(a.tags.get(CHECKOUT_TAG) is None for a in agents)
    assert not _blocked([main, *agents[:2]], agents[2])
    assert not _blocked([main], _run(setup_run, setup_run_request(5, "/src/app", "manager")))
    ten = [_run(setup_run, setup_run_request(i, f"/w/{i}")) for i in range(10)]
    assert _blocked(ten, agents[0])  # the machine's cap still holds them


def test_an_instances_dagster_only_syncs():
    """JSW-126: an instance's Definitions hold the read-only syncs and their sensor, and no acting job or sensor: never
    defined, so nothing its copied database holds is ever launched."""
    from pipeline.definitions import build, is_instance
    from pipeline.setup import ACTING_JOBS

    acting = {j.name for j in ACTING_JOBS}
    assert acting == {"statuscheck", "setup_action", "setup_run", "instance_op", "landing", "story_action"}
    instance = build(instance=True)
    jobs = {j.name for j in instance.resolve_all_job_defs() if not j.name.startswith("__")}
    assert not jobs & acting
    assert {"sync_git", "sync_jira", "sync_jira_full", "sync_conversations", "sync_instances", "sync_project",
            "sync_instances_project", "liveness", "station_sync"} == jobs
    assert {s.name for s in instance.sensors} == {"sync_queue", "station_pulls", "dead_workers"}
    assert {s.job_name for s in instance.schedules} == {s.job_name for s in defs.schedules}  # the syncs' schedules
    # The main app's: every job, both queues.
    assert acting <= set(JOBS) and {s.name for s in defs.sensors} == {"sync_queue", "setup_queue", "station_pulls",
                                                                          "dead_workers"}
    # Read as settings.JSW_INSTANCE is: the process's environment, blank is none.
    assert is_instance({"JSW_INSTANCE": "71"}) and not is_instance({"JSW_INSTANCE": " "}) and not is_instance({})


def test_an_instances_definitions_load_in_a_fresh_process():
    """The code location Dagster loads, with the marker an instance's env file sets."""
    import os
    import subprocess
    import sys

    web = Path(__file__).resolve().parents[2]
    read = ("from pipeline.definitions import defs; "
            "print(sorted(j.name for j in defs.resolve_all_job_defs() if not j.name.startswith('__')))")
    env = {**os.environ, "JSW_INSTANCE": "71", "DJANGO_SETTINGS_MODULE": "server.settings_pytest"}
    done = subprocess.run([sys.executable, "-c", read], cwd=web, env=env, capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stderr
    assert "setup_run" not in done.stdout and "landing" not in done.stdout and "sync_git" in done.stdout
