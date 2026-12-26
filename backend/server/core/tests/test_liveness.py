"""JSW-19: one rule for lost work (``core.liveness``), for the four lifecycles Dagster runs.

A dead Dagster run is simulated as it happens: the row says ``running`` and its heartbeat stops,
while a skill run's process, started in its own session as ``worker_proc.run_in_group`` starts it,
lives on.
"""

import subprocess
import sys
import threading
import time
from datetime import timedelta
from io import StringIO

import pytest
from django.db import connection
from django.utils import timezone

from core import instance_ops, liveness, setup_actions, setup_runs, statuscheck, worker_proc
from core.instances import _run
from core.models import Event, Instance, InstanceOp, Project, Run, RunAsk, SetupAction, StatusCheck
from core.tests.test_setup_runs import fake_claude  # noqa: F401 - fixture

ago = lambda **kw: timezone.now() - timedelta(**kw)  # noqa: E731


@pytest.fixture
def project(tmp_path, settings):
    settings.JSW_DATA_ROOT = tmp_path / "data"
    repo = tmp_path / "app"
    repo.mkdir()
    return Project.objects.create(slug="app", name="App", repo_path=str(repo), jira_key="APP")


@pytest.fixture
def box(project, tmp_path):
    return Instance.objects.create(project=project, worktree_path=str(tmp_path / "wt"), issue_key="APP-1", n=1,
                                   state="stopped", checked_at=timezone.now())


@pytest.fixture
def orphan():
    """Start a process in its own session (a skill run's ``claude -p`` outliving its worker)."""
    procs = []

    def start(*marker: str) -> subprocess.Popen:
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", *marker], start_new_session=True)
        procs.append(proc)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not worker_proc.is_alive(proc.pid, "sleep"):
            time.sleep(0.02)
        return proc

    yield start
    for proc in procs:
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def _events(kind: str, pk: int) -> list[Event]:
    return list(Event.objects.filter(type=kind, subject_id=pk))


def _running_run(project, **fields) -> Run:
    run = Run.objects.create(project=project, kind="survey", status="running", started=ago(minutes=5), **fields)
    setup_runs.run_dir(run).mkdir(parents=True, exist_ok=True)
    return run


# --- the rule ------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_bounds_fail_a_dead_run_within_two_minutes_and_spare_a_live_one():
    # A run beats every 10 s; the sweep runs every minute: lost + one tick stays under two minutes.
    assert liveness.RUNNING_LOST_AFTER + timedelta(minutes=1) < timedelta(minutes=2)
    assert liveness.RUNNING_LOST_AFTER >= 4 * timedelta(seconds=liveness.HEARTBEAT_S)
    assert setup_runs.HEARTBEAT_S == instance_ops.HEARTBEAT_S == liveness.HEARTBEAT_S == worker_proc.BEAT_S


@pytest.mark.django_db
def test_one_rule_for_every_lifecycle(project, box):
    now = timezone.now()
    rows = [Run(project=project, kind="survey"), InstanceOp(instance=box, action="start"),
            StatusCheck(project=project), SetupAction(project=project, kind="base_branch")]
    for row in rows:
        row.created, row.status = now - timedelta(minutes=11), "queued"
        assert "never started within 10 min" in liveness.lost(row, now)
        row.dagster_seen_at = now - timedelta(minutes=1)  # Dagster holds it: it waits, however long
        assert liveness.lost(row, now) == ""
        row.dagster_seen_at = now - timedelta(minutes=11)
        assert "Dagster hasn't held it for 10 min" in liveness.lost(row, now)
        row.status, row.heartbeat_at = "running", now - timedelta(seconds=20)
        assert liveness.lost(row, now) == ""
        row.heartbeat_at = now - timedelta(seconds=46)
        assert liveness.lost(row, now) == "lost: no heartbeat for 45 s (its Dagster run died?)"
        row.status = "done"
        assert liveness.lost(row, now) == ""


@pytest.mark.django_db
def test_a_run_whose_process_is_gone_is_lost_sooner_and_one_still_running_is_not(project, orphan):
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    run = _running_run(project, heartbeat_at=ago(seconds=35), pid=gone.pid)
    assert liveness.lost(run) == "lost: its process is gone and its Dagster run stopped answering"
    run.heartbeat_at = ago(seconds=20)  # still beating: its worker is about to finish it
    assert liveness.lost(run) == ""
    alive = orphan(liveness.run_marker(run))
    run.pid, run.heartbeat_at = alive.pid, ago(seconds=35)
    assert liveness.lost(run) == ""


REAL_DATABASE_SINCE = liveness.database_since  # conftest's an_old_database stubs it


@pytest.mark.django_db
def test_silence_counts_only_while_the_database_was_up(project, monkeypatch):
    """An hour with Postgres down: nobody could beat, and Dagster could note nothing it holds."""
    working = _running_run(project, heartbeat_at=ago(hours=1))
    waiting = Run.objects.create(project=project, kind="survey", dagster_seen_at=ago(hours=1))
    stopping = Run.objects.create(project=project, kind="survey", status="cancelled", heartbeat_at=ago(hours=1))
    monkeypatch.setattr(liveness, "database_since", lambda: ago(seconds=20))
    assert (liveness.lost(working), liveness.lost(waiting), liveness.unfinished_cancel(stopping)) == ("", "", False)
    monkeypatch.setattr(liveness, "database_since", lambda: ago(seconds=50))
    assert liveness.lost(working) and not liveness.lost(waiting) and liveness.unfinished_cancel(stopping)
    monkeypatch.setattr(liveness, "database_since", lambda: ago(minutes=11))
    assert liveness.lost(waiting)


@pytest.mark.django_db
def test_when_the_database_started():
    since = REAL_DATABASE_SINCE()
    assert since is None if connection.vendor == "sqlite" else since < timezone.now()


# --- runs ---------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_lost_run_is_killed_its_asks_expire_and_it_fails_with_an_event(project, orphan):
    run = _running_run(project, heartbeat_at=ago(minutes=1), session_id="s-1")
    claude = orphan("--mcp-config", liveness.run_marker(run))
    run.pid = claude.pid
    run.save(update_fields=["pid"])
    (setup_runs.run_dir(run) / "mcp.json").write_text("{}")
    ask = RunAsk.objects.create(setup_run=run, kind="question", tool_use_id="t1", tool_name="AskUserQuestion",
                                expires_at=timezone.now() + timedelta(hours=1))

    assert liveness.sweep(project) == {"runs": [run.pk]}
    run.refresh_from_db(), ask.refresh_from_db()
    assert (run.status, run.error) == ("failed", "lost: no heartbeat for 45 s (its Dagster run died?)")
    assert run.finished is not None
    assert claude.wait(timeout=10) is not None  # its process group is gone
    assert ask.status == "expired" and not (setup_runs.run_dir(run) / "mcp.json").exists()
    [event] = _events("setup_run.finished", run.pk)
    assert event.payload == {"status": "failed", "error": run.error, "lost": True, "killed": True}
    assert liveness.sweep(project) == {}  # once


@pytest.mark.django_db
def test_a_pid_that_does_not_name_the_run_is_never_killed(project, orphan):
    stranger = orphan("--mcp-config", "/elsewhere/mcp.json")  # the pid reused by someone else
    run = _running_run(project, heartbeat_at=ago(minutes=1), pid=stranger.pid)
    liveness.sweep(project)
    run.refresh_from_db()
    assert run.status == "failed" and stranger.poll() is None
    assert _events("setup_run.finished", run.pk)[0].payload["killed"] is False


@pytest.mark.django_db
def test_cancelling_a_dead_run_kills_it_and_finishes_it(project, orphan):
    run = _running_run(project, heartbeat_at=ago(minutes=1))
    claude = orphan("--mcp-config", liveness.run_marker(run))
    Run.objects.filter(pk=run.pk).update(pid=claude.pid)
    (setup_runs.run_dir(run) / "mcp.json").write_text("{}")
    run = setup_runs.cancel_run(Run.objects.get(pk=run.pk), by="s")
    assert (run.status, run.error) == ("cancelled", "cancelled by s") and run.finished is not None  # R-M2
    assert claude.wait(timeout=10) is not None
    assert not (setup_runs.run_dir(run) / "mcp.json").exists()  # its token's file goes too (JSW-22)
    assert _events("setup_run.cancelled", run.pk)[0].payload["lost"] is True


@pytest.mark.django_db
def test_a_cancelled_run_its_worker_never_stopped_is_killed_and_finished(project, orphan):
    run = _running_run(project, heartbeat_at=ago(seconds=10))
    setup_runs.cancel_run(run, by="s")  # alive: its worker stops it on its next beat
    run.refresh_from_db()
    assert run.status == "cancelled" and run.finished is None
    assert liveness.sweep(project) == {}  # its worker still has time
    claude = orphan("--mcp-config", liveness.run_marker(run))
    Run.objects.filter(pk=run.pk).update(pid=claude.pid, heartbeat_at=ago(minutes=1))  # …and died
    assert liveness.sweep(project) == {"runs": [run.pk]}
    run.refresh_from_db()
    assert (run.status, run.error) == ("cancelled", "cancelled by s") and run.finished is not None
    assert claude.wait(timeout=10) is not None


@pytest.mark.django_db
def test_a_lost_run_no_longer_blocks_its_project(project):
    run = _running_run(project, heartbeat_at=ago(minutes=1))
    second = setup_runs.queue_run(project, "stack", by="s")
    run.refresh_from_db()
    assert run.status == "failed" and second.status == "queued"
    assert len(_events("setup_run.finished", run.pk)) == 1


@pytest.mark.django_db(transaction=True)
def test_a_worker_that_outlives_its_lost_row_leaves_it_as_found(project, fake_claude, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "hang")
    monkeypatch.setattr(setup_runs, "HEARTBEAT_S", 0.2)
    run = setup_runs.queue_run(project, "survey", by="s")
    worker = threading.Thread(target=setup_runs.run_setup, args=(run.pk,))
    worker.start()
    deadline = time.monotonic() + 10
    while Run.objects.get(pk=run.pk).pid is None and time.monotonic() < deadline:
        time.sleep(0.05)
    Run.objects.filter(pk=run.pk).update(status="failed", error="lost: found by the sweep", finished=timezone.now())
    worker.join(timeout=30)  # its next beat stops the process
    run.refresh_from_db()
    assert not worker.is_alive() and (run.status, run.error) == ("failed", "lost: found by the sweep")
    assert _events("setup_run.finished", run.pk) == []


@pytest.mark.django_db
def test_an_exception_after_the_claim_fails_the_run(project, fake_claude, monkeypatch):  # noqa: F811
    def broken(run, mcp_config):
        raise RuntimeError("no such plugin dir")

    monkeypatch.setattr(setup_runs, "command", broken)
    run = setup_runs.queue_run(project, "survey", by="s")
    assert setup_runs.run_setup(run.pk)["status"] == "failed"  # R-H4
    run.refresh_from_db()
    assert (run.status, run.error) == ("failed", "RuntimeError: no such plugin dir") and run.finished is not None
    assert not (setup_runs.run_dir(run) / "mcp.json").exists()
    assert _events("setup_run.finished", run.pk)[0].payload["status"] == "failed"


# --- instance ops ----------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_lost_op_gives_its_instance_back_with_an_event_and_a_refresh(project, box):
    op = InstanceOp.objects.create(instance=box, action="start", status="running", started=ago(minutes=3),
                                   heartbeat_at=ago(seconds=50))
    assert liveness.sweep(project) == {"ops": [op.pk]}
    op.refresh_from_db(), project.refresh_from_db()
    assert op.status == "failed" and "no heartbeat" in op.error
    assert instance_ops.live_op(box) is None  # its buttons are back
    assert _events("instance_op.finished", op.pk)[0].payload["lost"] is True
    assert project.instances_requested_at is not None  # what the lost start left is read again


@pytest.mark.django_db
def test_an_ops_steps_beat_while_they_wait(monkeypatch, tmp_path):
    monkeypatch.setattr(worker_proc, "BEAT_S", 0.05)
    beats = []
    with worker_proc.beating(lambda: beats.append(1)):
        code, out, _ = _run(["bash", "-c", "sleep 0.4; echo done"], str(tmp_path), 10)  # git, ./stack status
    assert (code, out) == (0, "done\n") and len(beats) >= 3
    code, _, _ = _run(["bash", "-c", "sleep 0.4"], str(tmp_path), 10)
    assert code == 0 and len(beats) < 10  # outside an op: no beat
    code, _, _ = _run(["sleep", "5"], str(tmp_path), 1)
    assert code is None  # a timeout still kills it


# --- checks and actions ------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_lost_check_is_replaced_with_an_event_and_a_live_one_is_not(project):
    live = StatusCheck.objects.create(project=project, status="running", started=ago(minutes=20),
                                      heartbeat_at=ago(seconds=5))
    assert statuscheck.queue_check(project, by="s") == (live, False)  # 20 min, still beating
    StatusCheck.objects.filter(pk=live.pk).update(heartbeat_at=ago(minutes=1))
    fresh, created = statuscheck.queue_check(project, by="s")
    live.refresh_from_db()
    assert created and live.status == "failed" and "no heartbeat" in live.error
    assert _events("statuscheck.finished", live.pk)[0].payload["status"] == "failed"  # R-M1
    StatusCheck.objects.filter(pk=fresh.pk).update(created=ago(minutes=30), dagster_seen_at=ago(seconds=5))
    assert statuscheck.queue_check(project, by="s") == (fresh, False)  # waiting in Dagster's queue


@pytest.mark.django_db
def test_an_exception_after_the_claim_fails_the_check(project, monkeypatch):
    def broken():
        raise RuntimeError("the plugin moved")

    monkeypatch.setattr(statuscheck, "plugin_problem", broken)
    check, _ = statuscheck.queue_check(project, by="s")
    assert statuscheck.run_check(check.pk)["status"] == "failed"  # R-H4
    check.refresh_from_db()
    assert (check.status, check.error) == ("failed", "RuntimeError: the plugin moved") and check.finished is not None


@pytest.mark.django_db
def test_a_check_beats_while_a_role_runs(project, tmp_path, settings, monkeypatch):
    plugin = tmp_path / "plugin"
    plugin.mkdir()
    (plugin / "gh.sh").write_text("")
    script = plugin / "statuscheck.sh"
    script.write_text("#!/usr/bin/env bash\nsleep 0.3\necho '| jst_dir | OK | here |'\n")
    settings.JSW_STATUSCHECK_SH = script
    monkeypatch.setattr(statuscheck, "fetch_base", lambda project: None)
    monkeypatch.setattr(worker_proc, "BEAT_S", 0.05)
    check, _ = statuscheck.queue_check(project, by="s")
    seen = []
    real = liveness.beat

    def counting(model, pk):
        beat = real(model, pk)
        return lambda: seen.append(beat())

    monkeypatch.setattr(liveness, "beat", counting)
    assert statuscheck.run_check(check.pk)["status"] == "done"
    assert len(seen) >= 3 and all(seen)


@pytest.mark.django_db
def test_a_lost_action_is_replaced_with_an_event(project, monkeypatch):
    monkeypatch.setattr(setup_actions, "_params", lambda project, kind: {"base": "development"})
    stuck = SetupAction.objects.create(project=project, kind="base_branch", status="running", started=ago(minutes=2),
                                       heartbeat_at=ago(minutes=1))
    other = SetupAction.objects.create(project=project, kind="workflow_trial", status="running",
                                       heartbeat_at=ago(minutes=1))
    action, created = setup_actions.queue_action(project, "base_branch", by="s")
    stuck.refresh_from_db(), other.refresh_from_db()
    assert created and stuck.status == "failed" and "no heartbeat" in stuck.error
    assert other.status == "running"  # another kind's, left to the sweep
    assert _events("setup_action.finished", stuck.pk)[0].payload == {
        "kind": "base_branch", "status": "failed", "error": stuck.error, "lost": True}
    assert liveness.sweep(project) == {"actions": [other.pk]}


@pytest.mark.django_db
def test_an_action_found_lost_meanwhile_is_left_as_found(project, monkeypatch):
    action = SetupAction.objects.create(project=project, kind="base_branch", params={})

    def dies_midway(row):
        SetupAction.objects.filter(pk=row.pk).update(status="failed", error="lost: found by the sweep")

    monkeypatch.setitem(setup_actions.RUNNERS, "base_branch", dies_midway)
    assert setup_actions.run_action(action.pk) == {"kind": "base_branch", "skipped": True}
    action.refresh_from_db()
    assert (action.status, action.error) == ("failed", "lost: found by the sweep")


# --- an instance's copied database (JSW-27) --------------------------------------------------------


@pytest.mark.django_db
def test_the_copied_live_work_fails_as_copied_and_the_main_apps_process_runs_on(project, box, orphan):
    from django.core.management import CommandError, call_command

    from core.models import Landing

    live_run = _running_run(project, heartbeat_at=timezone.now(), session_id="s-1")
    main_process = orphan("--mcp-config", liveness.run_marker(live_run))  # the main app's claude -p, same pid
    live_run.pid = main_process.pid
    live_run.save(update_fields=["pid"])
    ask = RunAsk.objects.create(setup_run=live_run, kind="question", tool_use_id="t1", tool_name="AskUserQuestion")
    queued_run = Run.objects.create(project=project, kind="executor", issue_key="APP-1", status="queued")
    cancelled = Run.objects.create(project=project, kind="executor", issue_key="APP-1", status="cancelled",
                                   error="cancelled by s")
    done = Run.objects.create(project=project, kind="survey", status="done", finished=ago(hours=1))
    op = InstanceOp.objects.create(instance=box, action="start", status="running", heartbeat_at=timezone.now())
    check = StatusCheck.objects.create(project=project, status="queued")
    action = SetupAction.objects.create(project=project, kind="base_branch", status="running")
    landing = Landing.objects.create(project=project, instance=box, issue_key="APP-1", worktree_path=box.worktree_path,
                                     branch="feature/APP-1-x", status="running")
    landed = Landing.objects.create(project=project, instance=box, issue_key="APP-1", worktree_path=box.worktree_path,
                                    branch="feature/APP-1-x", status="done")

    # No marker (the main database, or an instance's after its first start): it refuses, and changes nothing.
    with pytest.raises(CommandError, match="isn't an instance's fresh copy") as refused:
        call_command("fail_copied_live")
    assert "--" not in str(refused.value)  # it says no way around it
    for row in (live_run, queued_run, op, check, action, landing):
        assert type(row).objects.get(pk=row.pk).status == row.status
    assert RunAsk.objects.get(pk=ask.pk).status == ask.status
    assert not Event.objects.filter(type__endswith="finished").exists()

    _mark_copied()
    out = StringIO()
    call_command("fail_copied_live", stdout=out)
    assert "7 live row(s)" in out.getvalue() and "3 Run" in out.getvalue()
    assert liveness.COPIED_MARKER not in connection.introspection.table_names()  # dropped with the updates
    for row in (live_run, queued_run, op, check, action, landing):
        row.refresh_from_db()
        assert (row.status, row.error) == ("failed", liveness.COPIED_LIVE) and row.finished is not None
    cancelled.refresh_from_db(), done.refresh_from_db(), landed.refresh_from_db(), ask.refresh_from_db()
    assert (cancelled.status, cancelled.error, cancelled.finished is not None) == ("cancelled", "cancelled by s", True)
    assert (done.status, done.error, landed.status) == ("done", "", "done")
    assert ask.status == "expired"
    assert main_process.poll() is None  # nothing killed: the pid is the main app's process
    assert [e.payload for e in _events("landing.finished", landing.pk)] == [
        {"status": "failed", "error": liveness.COPIED_LIVE, "copied": True}]
    assert len(_events("run.finished", queued_run.pk)) == 1 and len(_events("setup_run.finished", live_run.pk)) == 1
    # Nothing left for the sweep to call lost. A second run is a no-op: even live work made since is left alone.
    assert liveness.sweep(project) == {}
    later = _running_run(project, heartbeat_at=timezone.now(), session_id="s-2")
    with pytest.raises(liveness.NotACopy):
        liveness.fail_copied_live()
    with pytest.raises(CommandError):
        call_command("fail_copied_live")
    assert Run.objects.get(pk=later.pk).status == "running"


@pytest.mark.django_db
def test_the_copied_live_work_and_its_marker_go_together(project, monkeypatch):
    """The marker is dropped in the updates' transaction: a failure in them keeps both, and the next start retries."""
    live_run = _running_run(project, heartbeat_at=timezone.now(), session_id="s-1")
    _mark_copied()

    def broken(*a, **kw):
        raise RuntimeError("the write failed")

    monkeypatch.setattr(liveness, "emit", broken)
    with pytest.raises(RuntimeError):
        liveness.fail_copied_live()
    assert Run.objects.get(pk=live_run.pk).status == "running"
    assert liveness.COPIED_MARKER in connection.introspection.table_names()

    monkeypatch.undo()
    assert liveness.fail_copied_live()["Run"] == 1
    assert Run.objects.get(pk=live_run.pk).status == "failed"


def _mark_copied():
    """What ./stack's copy_main_db leaves in an instance's fresh copy."""
    with connection.cursor() as cursor:
        cursor.execute(f'CREATE TABLE "{liveness.COPIED_MARKER}" (id integer)')


@pytest.mark.django_db
def test_live_work_is_every_row_a_dagster_restart_would_lose_and_nothing_else(project, box):
    """JSW-97: what ``python -m pipeline.busy`` names of the app's rows; a check is a safe kind, so it isn't one."""
    from core.models import Landing, StoryAction

    queued = Run.objects.create(project=project, kind="executor", issue_key="APP-1", status="queued")
    running = _running_run(project, heartbeat_at=timezone.now())
    _running_run(project)  # lost already: no worker holds it, so a restart loses nothing
    stopping = Run.objects.create(project=project, kind="reviewer", status="cancelled")
    Run.objects.create(project=project, kind="reviewer", status="cancelled", finished=timezone.now())
    Run.objects.create(project=project, kind="reviewer", status="cancelled", started=ago(minutes=5))  # its worker gone
    Run.objects.create(project=project, kind="survey", status="done", finished=ago(hours=1))
    op = InstanceOp.objects.create(instance=box, action="start", status="queued")
    StatusCheck.objects.create(project=project, status="running")
    action = SetupAction.objects.create(project=project, kind="base_branch", status="running")
    SetupAction.objects.create(project=project, kind="base_branch", status="failed")
    landing = Landing.objects.create(project=project, instance=box, issue_key="APP-1", worktree_path=box.worktree_path,
                                     branch="feature/APP-1-x", status="queued")
    story = StoryAction.objects.create(project=project, issue_key="APP-9", kind="start", target="APP-10",
                                       status="running")
    assert liveness.live_work() == [
        ("Run", queued.pk, f"run {queued.pk} (executor APP-1, queued)"),
        ("Run", running.pk, f"run {running.pk} (survey, running)"),
        ("Run", stopping.pk, f"run {stopping.pk} (reviewer, cancelled, stopping)"),
        ("InstanceOp", op.pk, f"instance op {op.pk} (start, queued)"),
        ("SetupAction", action.pk, f"setup action {action.pk} (base_branch, running)"),
        ("Landing", landing.pk, f"landing {landing.pk} (APP-1, queued)"),
        ("StoryAction", story.pk, f"story action {story.pk} (start APP-10, running)"),
    ]
