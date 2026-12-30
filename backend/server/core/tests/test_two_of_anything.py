"""**Two of anything** (JSW-177): one run has one process, one conversation has one run going on with it, a request's item is
one request's, and an end is recorded once, whoever acts in the same second.

Each case meets on purpose: two threads at a barrier, or the second act put exactly where it hurts (between a run's claim and
its process, between a process's end and its record). The threads need real locks, which CI's Postgres has; on SQLite the
one writer stands in for them. The fake CLI writes a line for each process it starts, so a second one can't hide."""

import json
import os
import subprocess
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from core import (backlog, convert, instance_ops, instances, jobs, landing, liveness, merge_screen, resolutions, run_again, run_watch,
                  setup_runs, usage_limit, worker_proc)
from core.instances import Seen, sync_project_instances
from core.models import BacklogItem, Event, Instance, InstanceOp, Landing, Resolution, Run
from core.setup_runs import RunRefused, cancel_run, queue_assigner, queue_executor, queue_resume, run_setup
from core.tests.test_backlog_tags import on_postgres
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_jobs import GONE, agent, end, proposed_and_run
from core.tests.test_setup_runs import project, staff  # noqa: F401 - fixtures

RESETS = 1795896600  # 2026-11-28 20:10 UTC: past
FAKE = r'''#!PYTHON
import json, os, signal, subprocess, sys, time
mode = os.environ.get("FAKE_CLAUDE", "ok")
sys.stdin.read()
with open(os.environ["FAKE_ARGS"] + ".started", "a") as f:
    f.write(json.dumps({"pid": os.getpid(), "argv": sys.argv[1:]}) + "\n")
def say(event):
    print(json.dumps(event), flush=True)
flag = "--resume" if "--resume" in sys.argv else "--session-id"
say({"type": "system", "subtype": "init", "session_id": sys.argv[sys.argv.index(flag) + 1]})
say({"type": "assistant", "message": {"id": "m1", "model": "fake", "content": [{"type": "text", "text": "Working."}]}})
if mode == "hang":
    time.sleep(40)
if mode in ("limit", "limit_alive"):
    say({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "rateLimitType": "five_hour", "resetsAt": RESETS}})
    say({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429,
         "api_error_type": "rate_limit_error", "result": "You've hit your 5-hour limit · resets 8:10pm (UTC)"})
if mode == "limit_alive":  # a command it had started in the background is still running, so it stays
    child = subprocess.Popen(["sleep", "40"])
    open(os.environ["FAKE_ARGS"] + ".child", "w").write(str(child.pid))
    child.wait()
if mode == "limit":
    sys.exit(1)
say({"type": "result", "subtype": "success", "is_error": False, "result": "Done.", "total_cost_usd": 0.1})
'''.replace("RESETS", str(RESETS))


@pytest.fixture
def fake(tmp_path, settings, monkeypatch, synced):  # noqa: F811
    script, log = tmp_path / "claude", tmp_path / "args.json"
    script.write_text(FAKE.replace("#!PYTHON", "#!" + sys.executable))
    script.chmod(0o755)
    settings.JSW_CLAUDE_BIN = str(script)
    settings.JSW_PLUGIN_ROOT = tmp_path / "plugin"
    monkeypatch.setenv("FAKE_ARGS", str(log))
    monkeypatch.setattr(setup_runs, "HEARTBEAT_S", 0.2)
    monkeypatch.setattr(setup_runs, "reviewed_heads", lambda run: {})

    class Fake:
        child = Path(f"{log}.child")

        @staticmethod
        def mode(name: str) -> None:
            monkeypatch.setenv("FAKE_CLAUDE", name)

        @staticmethod
        def started() -> list[dict]:
            path = Path(f"{log}.started")
            return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    return Fake


def in_the_background(run: Run) -> threading.Thread:
    """``run``'s worker, until its process has said something."""
    def work():
        try:
            run_setup(run.pk)
        finally:
            connection.close()

    thread = threading.Thread(target=work)
    thread.start()
    stream, until = setup_runs.run_dir(run) / "stream.jsonl", time.monotonic() + 20
    while time.monotonic() < until and not (stream.exists() and "assistant" in stream.read_text()):
        time.sleep(0.02)
    return thread


def at_once(*acts) -> list:
    """What each act answered, all begun together: a run, or a refusal's words."""
    barrier, said = threading.Barrier(len(acts)), [None] * len(acts)

    def act(i, call):
        try:
            barrier.wait(20)
            said[i] = call()
        except (RunRefused, jobs.JobRefused, backlog.BacklogRefused) as exc:
            said[i] = str(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=act, args=(i, call)) for i, call in enumerate(acts)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not any(thread.is_alive() for thread in threads)
    return said


def ended(instance, fake, mode="ok", **fields) -> Run:  # noqa: F811
    fake.mode(mode)
    run = queue_executor(instance, by="s")
    run_setup(run.pk)
    if fields:
        Run.objects.filter(pk=run.pk).update(**fields)
    run.refresh_from_db()
    return run


def stopped(instance, fake) -> Run:  # noqa: F811
    """A run that was cancelled in the middle of its work, its process gone."""
    return ended(instance, fake, status="cancelled", error="cancelled by ada")


def finishes(run: Run) -> list[dict]:
    return [e.payload for e in Event.objects.filter(subject_type="Run", subject_id=run.pk, type__endswith="run.finished")]


# --- two that go on ------------------------------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("mode", ["cancelled", "limit"])
def test_continue_pressed_twice_in_the_same_second_queues_one_run(project, instance, fake, mode):  # noqa: F811
    """On two pages, or on the page and in jsw: the other caller is told which run it was."""
    run = stopped(instance, fake) if mode == "cancelled" else ended(instance, fake, "limit")
    said = at_once(*[lambda who=who: queue_resume(Run.objects.get(pk=run.pk), by=who) for who in ("ada", "ben", "lead-1")])
    [queued] = [one for one in said if isinstance(one, Run)]
    assert list(run.revisions.all()) == [queued]
    others = [one for one in said if one is not queued]
    assert len(others) == 2 and all(f"run {queued.pk}" in one for one in others), said


@pytest.mark.django_db(transaction=True)
def test_a_job_resumes_a_run_and_the_user_presses_resume_now_in_the_same_second(project, monkeypatch):  # noqa: F811
    job = proposed_and_run(project, [{"op": "drop", "node": "plugin"}])
    jobs.start_agent(job, "backend", by="m")
    with monkeypatch.context() as patch:  # it ended, and nothing has moved the job on yet
        patch.setattr(jobs, "run_ended", lambda run: None)
        run = end(agent(job, "backend"), status="failed", outcome="limit_stopped", session_id="sess-a", pid=GONE,
                  limit_window="five_hour", limit_resets_at=timezone.now() + timedelta(hours=2))
    at_once(lambda: jobs.advance(jobs.Job.objects.get(pk=job.pk)),
            lambda: jobs.resume_run(jobs.Job.objects.get(pk=job.pk), Run.objects.get(pk=run.pk), by="s", now=True))
    [resumed] = run.revisions.all()
    assert resumed.status == "queued"


@pytest.mark.django_db
@pytest.mark.parametrize("press", ["run", "job"])
def test_the_jobs_own_resume_started_just_before_the_press(project, monkeypatch, press):  # noqa: F811
    """The press read the run as stopped; by the time it holds the job, the job's own resume runs already."""
    job = proposed_and_run(project, [{"op": "drop", "node": "plugin"}])
    jobs.start_agent(job, "backend", by="m")
    with monkeypatch.context() as patch:
        patch.setattr(jobs, "run_ended", lambda run: None)
        run = end(agent(job, "backend"), status="failed", outcome="limit_stopped", session_id="sess-a", pid=GONE,
                  limit_window="five_hour", limit_resets_at=timezone.now() + timedelta(hours=2))
    first = []

    def meanwhile(name):  # the last thing a press does before it takes the job's lock
        real = getattr(jobs, name)

        def act(*args, **kwargs):
            if not first:
                first.append(True)
                jobs.advance(jobs.Job.objects.get(pk=job.pk))
                assert run.revisions.filter(status="queued").update(status="running", started=timezone.now()) == 1
            return real(*args, **kwargs)
        monkeypatch.setattr(jobs, name, act)

    meanwhile("resume_note" if press == "run" else "window_open")
    if press == "run":
        with pytest.raises(jobs.JobRefused, match="latest run: run [0-9]+ is"):
            jobs.resume_run(job, run, by="s", now=True)
    else:
        jobs.resume_job(job, by="s")
    assert run.revisions.count() == 1


@pytest.mark.django_db(transaction=True)
def test_the_limits_release_and_resume_now_in_the_same_second(project, instance, fake):  # noqa: F811
    run = ended(instance, fake, "limit", limit_resets_at=timezone.now() + timedelta(hours=2))
    held = queue_resume(run, by="s")
    assert held.not_before is not None
    said = at_once(lambda: usage_limit.release_window_waits(project),
                   lambda: queue_resume(Run.objects.get(pk=run.pk), by="s", resume_now=True))
    assert said[1] == held and [r.pk for r in run.revisions.all()] == [held.pk]
    held.refresh_from_db()
    assert held.not_before <= timezone.now()


@pytest.mark.django_db
@pytest.mark.parametrize("by", ["run", "wipe", "landing", "screen"])
def test_nothing_goes_on_beside_what_holds_its_worktree(project, instance, fake, by):  # noqa: F811
    run, now = stopped(instance, fake), timezone.now()
    if by == "run":
        other = Run.objects.create(project=project, kind="reviewer", instance=instance, issue_key="APP-7",
                                   checkout_path=instance.worktree_path)
        why = f"run {other.pk}"
    elif by == "wipe":
        InstanceOp.objects.create(instance=instance, action="wipe")
        why = "a wipe of this worktree is under way"
    elif by == "landing":
        row = Landing.objects.create(project=project, instance=instance, issue_key="APP-7", status="running", started=now,
                                     heartbeat_at=now, worktree_path=instance.worktree_path)
        why = f"landing {row.pk}"
    else:
        Resolution.objects.create(project=project, instance=instance, issue_key="APP-7", status="resolving", by="hand",
                                  worktree_path=instance.worktree_path, started_by="ada")
        why = "on the merge screen"
    with pytest.raises(RunRefused, match=why):
        queue_resume(run, by="s")
    assert not run.revisions.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("act", ["wipe", "landing", "screen"])
@pytest.mark.parametrize("new", [False, True])
def test_what_takes_the_worktree_in_the_same_second_sees_the_run(project, instance, fake, monkeypatch, act, new):  # noqa: F811
    """The run has looked, and its row isn't there yet: a wipe, a landing or the merge screen asked for right then waits for it."""
    run, said, owner = stopped(instance, fake), [], setup_runs._owner

    def screen():  # as merge_screen.start does once it has read git
        with transaction.atomic():
            locked = Instance.objects.select_for_update().get(pk=instance.pk)
            if why := merge_screen.refusal(locked):
                raise merge_screen.MergeRefused(why)
            return Resolution.objects.create(project=project, instance=locked, issue_key="APP-7", status="resolving", by="hand",
                                             worktree_path=locked.worktree_path, started_by="ada")

    monkeypatch.setattr(merge_screen, "machine_conflict", lambda instance: "conflict in a.py")

    def ask():
        try:
            said.append({"wipe": lambda: instance_ops.queue_op(instance, "wipe", by="ada"),
                         "landing": lambda: landing.queue_landing(instance, by="ada"), "screen": screen}[act]())
        except (instance_ops.OpRefused, landing.LandingRefused, merge_screen.MergeRefused) as exc:
            said.append(str(exc))
        finally:
            connection.close()

    thread = threading.Thread(target=ask)

    def between(*args):
        thread.start()
        thread.join(1)
        return owner(*args)

    monkeypatch.setattr(setup_runs, "_owner", between)
    on = queue_executor(instance, by="s") if new else queue_resume(run, by="s")
    thread.join(30)
    assert said == [f"a {on.get_kind_display()} run is queued in this worktree (run {on.pk})"]


@pytest.mark.django_db
@pytest.mark.parametrize("what", ["goes on", "new", "chat"])
def test_a_worktree_that_changes_after_the_look_is_looked_at_again(project, instance, fake, monkeypatch, what):  # noqa: F811
    """Wiped, or converted to an issue, between the run's first look at it and the lock."""
    if what == "chat":
        instance.kind, instance.branch, instance.issue_key = "playground", "playground/colours", ""
        instance.save()
        change, why = {"kind": "issue", "issue_key": "APP-9"}, "a chat"
    else:
        change, why = {"state": "wiped", "retired_at": timezone.now(), "retired_by": "ada"}, "wiped"
        run = stopped(instance, fake)
    runs, resolve = Run.objects.count(), setup_runs.profiles.resolve

    def meanwhile(*args, **more):
        Instance.objects.filter(pk=instance.pk).update(**change)
        return resolve(*args, **more)

    monkeypatch.setattr(setup_runs.profiles, "resolve", meanwhile)
    with pytest.raises(RunRefused, match=why):
        if what == "goes on":
            queue_resume(run, by="s")
        elif what == "new":
            queue_executor(instance, by="s")
        else:
            setup_runs.queue_run(project, "playground", by="s", note="Hello.", instance=instance)
    assert Run.objects.count() == runs


# --- while the old process still ends ------------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_continue_right_after_a_cancel_waits_for_the_old_process(project, instance, fake):  # noqa: F811
    """A cancelled run holds its worktree until its process is gone: nothing goes on, wipes, lands or merges there."""
    fake.mode("hang")
    run = queue_executor(instance, by="s")
    worker = in_the_background(run)
    cancel_run(Run.objects.get(pk=run.pk), by="ada")
    run.refresh_from_db()
    if run.finished is None:  # its worker needs a beat to see it
        with pytest.raises(RunRefused, match=f"run {run.pk} is still stopping: try again in a few seconds"):
            queue_resume(run, by="s")
        with pytest.raises(RunRefused, match=f"still stopping.*run {run.pk}"):
            queue_executor(instance, by="s")
        for refusal in (landing.refusal, merge_screen.refusal, instance_ops.wipe_refusal):
            assert f"still stopping in this worktree (run {run.pk})" in refusal(instance), refusal
    worker.join(30)
    run.refresh_from_db()
    assert run.finished is not None and not worker_proc._is_gone(os.getpid())
    [process] = fake.started()
    assert worker_proc._is_gone(process["pid"])
    fake.mode("ok")
    on = queue_resume(run, by="s")
    run_setup(on.pk)
    on.refresh_from_db()
    assert (on.status, on.session_id, on.revises_id) == ("done", run.session_id, run.pk)


@pytest.fixture
def outlives():
    """A process as a run's, living on without its worker; ``marker`` is what its command line carries."""
    procs = []

    def start(marker: str) -> subprocess.Popen:
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(40)", "--mcp-config", marker],
                                start_new_session=True)
        procs.append(proc)
        until = time.monotonic() + 5
        while time.monotonic() < until and not worker_proc.is_alive(proc.pid, "sleep"):
            time.sleep(0.02)
        return proc

    yield start
    for proc in procs:
        if proc.poll() is None:
            proc.kill()
        proc.wait()


@pytest.mark.django_db
def test_a_lost_runs_process_that_lives_on_is_ended_before_the_conversation_goes_on(project, instance, fake, outlives):  # noqa: F811
    run = ended(instance, fake, status="failed", error="lost: no heartbeat for 45 s (its Dagster run died?)")
    process = outlives(liveness.run_marker(run))
    Run.objects.filter(pk=run.pk).update(pid=process.pid)
    on = queue_resume(Run.objects.get(pk=run.pk), by="s")
    assert process.wait(timeout=10) is not None and on.revises_id == run.pk


@pytest.mark.django_db
def test_and_again_when_it_starts(project, instance, fake, outlives):  # noqa: F811
    run = ended(instance, fake, status="failed", error="lost: no heartbeat for 45 s (its Dagster run died?)")
    on = queue_resume(run, by="s")
    process = outlives(liveness.run_marker(run))
    Run.objects.filter(pk=run.pk).update(pid=process.pid)
    run_setup(on.pk)
    on.refresh_from_db()
    assert process.poll() is not None and on.status == "done"


@pytest.mark.django_db
def test_one_that_cant_be_ended_holds_the_conversation(project, instance, fake, outlives, monkeypatch):  # noqa: F811
    run = ended(instance, fake, status="failed", error="lost: no heartbeat for 45 s (its Dagster run died?)")
    process = outlives(liveness.run_marker(run))
    Run.objects.filter(pk=run.pk).update(pid=process.pid)
    run.refresh_from_db()
    monkeypatch.setattr(liveness, "kill", lambda run: False)
    with pytest.raises(RunRefused, match=f"run {run.pk}'s process still runs"):
        queue_resume(run, by="s")
    before = len(fake.started())
    on = Run.objects.create(project=project, kind="executor", instance=instance, checkout_path=instance.worktree_path,
                            issue_key="APP-7", revises=run)
    run_setup(on.pk)
    on.refresh_from_db()
    assert on.status == "failed" and f"run {run.pk}'s process still runs" in on.error
    assert len(fake.started()) == before and process.poll() is None


@pytest.mark.django_db
def test_a_number_given_to_another_process_is_never_hit(project, instance, fake, outlives):  # noqa: F811
    run = ended(instance, fake, status="failed", error="lost: no heartbeat for 45 s (its Dagster run died?)")
    stranger = outlives("/elsewhere/mcp.json")
    Run.objects.filter(pk=run.pk).update(pid=stranger.pid)
    queue_resume(Run.objects.get(pk=run.pk), by="s")
    assert stranger.poll() is None


# --- a cancel meets an end ------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_run_that_ended_first_isnt_cancelled_and_the_caller_is_told(project, instance, fake):  # noqa: F811
    fake.mode("ok")
    run = queue_executor(instance, by="s")
    before = Run.objects.get(pk=run.pk)  # as the caller's page still shows it
    run_setup(run.pk)
    with pytest.raises(RunRefused, match=f"run {run.pk} is done"):
        cancel_run(before, by="ada")
    run.refresh_from_db()
    assert (run.status, run.report) == ("done", "Done.") and len(finishes(run)) == 1


@pytest.mark.django_db
def test_a_cancel_between_the_processes_end_and_its_record_keeps_what_it_did(project, instance, fake, world):  # noqa: F811
    """The cancel came first, so it holds; the report and the issues are the run's all the same, and it can go on."""
    def cancelled_meanwhile(what):
        def read(run):
            if Run.objects.get(pk=run.pk).status == "running":
                cancel_run(run, by="ada")
            return what
        return read

    fake.mode("ok")
    world.prs = cancelled_meanwhile([{"url": "https://github.com/o/r/pull/9", "slug": "o/r", "number": 9}])
    run = queue_executor(instance, by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.error, run.report, [p["number"] for p in run.prs]) == ("cancelled", "cancelled by ada", "Done.", [9])
    assert len(finishes(run)) == 1
    assert queue_resume(run, by="s").revises_id == run.pk

    world.keys = cancelled_meanwhile(["APP-12"])
    planned = queue_assigner(project, by="s", request="Plan it.")
    run_setup(planned.pk)
    planned.refresh_from_db()
    assert (planned.status, planned.issue_keys) == ("cancelled", ["APP-12"])
    assert queue_resume(planned, by="s").revises_id == planned.pk


@pytest.mark.django_db
def test_a_slow_end_after_a_cancel_isnt_taken_for_a_dead_one(project, instance, fake, world):  # noqa: F811
    """Reading GitHub can take minutes: the sweep must not finish the row under the end that still has its report."""
    def slow(run):
        cancel_run(run, by="ada")
        Run.objects.filter(pk=run.pk).update(heartbeat_at=timezone.now() - timedelta(minutes=5))
        setup_runs.worker_proc._BEAT.get()()  # its read beats while it waits
        assert liveness.sweep(project).get("runs") is None
        return []

    fake.mode("ok")
    world.prs = slow
    run = queue_executor(instance, by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.report) == ("cancelled", "Done.") and len(finishes(run)) == 1


@pytest.mark.django_db
def test_a_cancel_between_the_claim_and_the_process_starts_no_process(project, instance, fake, monkeypatch):  # noqa: F811
    real = setup_runs.write_mcp_config

    def cancelled_meanwhile(path, run, token):
        real(path, run, token)
        cancel_run(run, by="ada")

    monkeypatch.setattr(setup_runs, "write_mcp_config", cancelled_meanwhile)
    run = queue_executor(instance, by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert fake.started() == []
    assert (run.status, run.error, run.pid) == ("cancelled", "cancelled by ada", None) and run.finished is not None
    assert len(finishes(run)) == 1 and not (setup_runs.run_dir(run) / "mcp.json").exists()


@pytest.mark.django_db(transaction=True)
def test_a_cancel_while_the_process_starts_finds_it(project, instance, fake, monkeypatch):  # noqa: F811
    """It waits for the start, so it never answers "cancelled" about a run whose process nobody would end."""
    fake.mode("hang")
    real, seen, cancels = subprocess.Popen, {}, []
    run = queue_executor(instance, by="s")

    def cancel():
        try:
            cancel_run(Run.objects.get(pk=run.pk), by="ada")
            seen["pid"] = Run.objects.get(pk=run.pk).pid
        finally:
            connection.close()

    def popen(*args, **kwargs):
        if not cancels and "start_new_session" in kwargs:
            cancels.append(threading.Thread(target=cancel))
            cancels[0].start()
            time.sleep(0.5)
            seen["before"] = Run.objects.get(pk=run.pk).status
        return real(*args, **kwargs)

    monkeypatch.setattr(worker_proc.subprocess, "Popen", popen)
    run_setup(run.pk)
    cancels[0].join(30)
    run.refresh_from_db()
    assert seen["before"] == "running" and seen["pid"] is not None
    assert run.status == "cancelled" and worker_proc._is_gone(run.pid) and len(finishes(run)) == 1


# --- the limit -----------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_process_that_outlives_the_limit_is_ended_and_resume_now_makes_one_run(project, instance, fake, monkeypatch):  # noqa: F811
    """Backlog 602 (run 816): a command it had started in the background kept it alive, so the app showed it as running and
    refused to resume it. Now it is free within three beats, its whole group gone."""
    beats, real = [], run_watch.Watch.beat
    monkeypatch.setattr(run_watch.Watch, "beat", lambda self: (beats.append(1), real(self))[1])
    fake.mode("limit_alive")
    run = queue_executor(instance, by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.outcome, run.limit_window, run.exit_code) == ("failed", "limit_stopped", "five_hour", None)
    assert run.limit_resets_at.timestamp() == RESETS and run.error.startswith("stopped on the usage limit (five_hour)")
    assert len(beats) <= 3
    [process] = fake.started()
    assert worker_proc._is_gone(process["pid"]) and worker_proc._is_gone(int(fake.child.read_text()))
    fake.mode("ok")
    on = queue_resume(run, by="s", resume_now=True)
    assert run_again.BACKGROUND in on.note
    run_setup(on.pk)
    on.refresh_from_db()
    argv = fake.started()[-1]["argv"]
    assert on.status == "done" and argv[argv.index("--resume") + 1] == run.session_id
    assert len(fake.started()) == 2


@pytest.mark.django_db
def test_one_beat_alone_ends_nothing(project, instance, fake):  # noqa: F811
    """The second leaves time for a process that is just ending by itself, and for a session that gets past it."""
    folder = setup_runs.run_dir(run := queue_executor(instance, by="s"))
    folder.mkdir(parents=True)
    Run.objects.filter(pk=run.pk).update(status="running")
    stream = folder / "stream.jsonl"
    watch = run_watch.Watch(run, run_watch.run_activity.Tail(stream), folder)

    def says(*events) -> bool:
        with open(stream, "a") as f:
            f.writelines(json.dumps(e) + "\n" for e in events)
        return watch.beat()

    rejected, allowed = ({"type": "rate_limit_event", "rate_limit_info": {"status": s}} for s in ("rejected", "allowed"))
    refusal = {"type": "result", "is_error": True, "api_error_status": 429}
    assert says(rejected, refusal) and not watch.limited
    assert says(allowed) and not watch.limited  # it went on: counted from nothing again
    assert says(rejected, refusal) and not says() and watch.limited


@pytest.mark.django_db
def test_a_limit_stop_nobody_was_there_to_see_ends_the_same_way(project, instance, fake, outlives, monkeypatch):  # noqa: F811
    """Its worker died with the database down (JSW-174); its process lives on, and has said something since."""
    fake.mode("limit")
    run = queue_executor(instance, by="s")
    with monkeypatch.context() as patch:
        patch.setattr(setup_runs, "_end", lambda *a, **kw: {})
        run_setup(run.pk)
    with open(setup_runs.run_dir(run) / "stream.jsonl", "a") as f:
        f.write(json.dumps({"type": "user", "message": {"content": "<task-notification>done</task-notification>"}}) + "\n")
    process = outlives(liveness.run_marker(run))
    Run.objects.filter(pk=run.pk).update(pid=process.pid, heartbeat_at=timezone.now() - timedelta(minutes=1))
    assert liveness.sweep(project)["ended"] == [run.pk]
    run.refresh_from_db()
    assert (run.status, run.outcome) == ("failed", "limit_stopped") and process.wait(timeout=10) is not None
    assert len(finishes(run)) == 1


@pytest.mark.django_db
def test_a_cancel_just_as_the_limit_is_seen_wins_once(project, instance, fake, monkeypatch):  # noqa: F811
    real = run_watch.Watch.beat

    def beat(self):
        goes_on = real(self)
        if not goes_on:
            cancel_run(self.run, by="ada")
        return goes_on

    monkeypatch.setattr(run_watch.Watch, "beat", beat)
    fake.mode("limit_alive")
    run = queue_executor(instance, by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.outcome, run.error) == ("cancelled", "", "cancelled by ada")
    assert [p["status"] for p in finishes(run)] == ["cancelled"]
    assert not Event.objects.filter(type="run.limit_stopped").exists()
    shown = setup_runs.payload(run)["go_on"]
    assert shown == {"from": run.pk, "how": "continue", "refused": ""}


@pytest.mark.django_db
def test_a_process_that_ends_by_itself_as_the_app_ends_it_has_one_end(project, instance, fake, monkeypatch):  # noqa: F811
    real = run_watch.Watch.beat

    def beat(self):
        goes_on = real(self)
        if not goes_on:  # gone by itself before the app gets to it
            pid = Run.objects.get(pk=self.run.pk).pid
            os.killpg(pid, 9)
            while not worker_proc._is_gone(pid):
                time.sleep(0.01)
        return goes_on

    monkeypatch.setattr(run_watch.Watch, "beat", beat)
    fake.mode("limit_alive")
    run = queue_executor(instance, by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.outcome) == ("failed", "limit_stopped")
    assert len(finishes(run)) == 1 and Event.objects.filter(type="run.limit_stopped").count() == 1


# --- two starts of one run --------------------------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_two_starts_of_one_run_make_one_process(project, instance, fake):  # noqa: F811
    fake.mode("ok")
    run = queue_executor(instance, by="s")
    answers = at_once(lambda: run_setup(run.pk), lambda: run_setup(run.pk))
    assert sorted("skipped" in a for a in answers) == [False, True]
    late = run_setup(run.pk)  # and one that comes when all is over
    assert late == {"run": run.pk, "skipped": "not queued"}
    run.refresh_from_db()
    assert run.status == "done" and len(fake.started()) == 1 and len(finishes(run)) == 1


# --- a request's items --------------------------------------------------------------------------------------------------------


def _request(project, *titles):  # noqa: F811
    items = [backlog.triage(backlog.add(project, {"title": title}, by="s"), by="s") for title in titles]
    return backlog.make_request(project, [i.pk for i in items], title="R", by="s"), items


@pytest.mark.django_db(transaction=True)
def test_a_plan_goes_on_while_its_end_is_failing_its_request(project, fake, monkeypatch):  # noqa: F811
    """The cancelled run's own end has decided that the request failed, and nobody can read it yet: the run that goes on
    waits for that, and brings the request back; it never goes on beside a request that has let go of its items."""
    req, items = _request(project, "A", "B")
    fake.mode("ok")
    req = backlog.plan(req, by="s")
    run_setup(req.run_id)
    Run.objects.filter(pk=req.run_id).update(status="cancelled", error="cancelled by ada", issue_keys=[])
    backlog.BacklogRequest.objects.filter(pk=req.pk).update(status="planning", error="")
    BacklogItem.objects.filter(pk__in=[i.pk for i in items]).update(status="in_request", request=req)
    decided, emit = threading.Event(), backlog.emit

    def slowly(kind, *args, **more):
        emit(kind, *args, **more)
        if kind == "backlog_request.failed":
            decided.set()
            time.sleep(0.6)

    monkeypatch.setattr(backlog, "emit", slowly)

    def its_end():
        try:
            backlog.run_ended(Run.objects.get(pk=req.run_id))
        finally:
            connection.close()

    thread = threading.Thread(target=its_end)
    thread.start()
    assert decided.wait(20)
    on = queue_resume(Run.objects.get(pk=req.run_id), by="s")
    thread.join(30)
    req.refresh_from_db()
    assert req.status == "planning" and backlog.go_on.plan(req.run)[-1] == on
    assert {(i.status, i.request_id) for i in BacklogItem.objects.filter(pk__in=[i.pk for i in items])} == {("in_request", req.pk)}


@pytest.mark.django_db(transaction=True)
def test_a_request_goes_on_while_another_takes_its_item(project, fake, monkeypatch):  # noqa: F811
    """One of the two gets it, never both, and the other is told who has it."""
    for _ in range(4):  # whichever comes first
        req, items = _failed_plan(project, fake, "A", "B")
        said = at_once(lambda: queue_resume(Run.objects.get(pk=req.run_id), by="s"),
                       lambda: backlog.make_request(project, [items[1].pk], title="Other", by="s"))
        req.refresh_from_db()
        held = BacklogItem.objects.get(pk=items[1].pk)
        if isinstance(said[0], Run):
            assert req.status == "planning" and held.request_id == req.pk and f"request {req.pk}" in str(said[1])
            cancel_run(said[0], by="s")
        else:
            other = said[1]
            assert req.status == "failed" and held.request_id == other.pk
            assert f"item {held.pk}" in said[0] and f"request {other.pk}" in said[0]
            assert BacklogItem.objects.get(pk=items[0].pk).status == "triaged"  # nothing half taken
            backlog.discard_request(other, by="s")


# --- two acts of one project, each on rows of its own ---------------------------------------------------------------------------
#
# Neither may take the project's row on the way: the models are ordered by it, so a lock that doesn't say ``of`` takes it too.


def beside(first, table: str, second) -> list:
    """What each answered: ``first``, held where it has just locked rows of ``table``, and ``second``, begun there: ``first`` goes
    on once it has ended or waits for a lock. A refusal is its words; a deadlock, which a caller gets as a 500, the error."""
    said, begun = {}, []

    def act(who, call):
        try:
            said[who] = call()
        except (RunRefused, backlog.BacklogRefused, instance_ops.OpRefused, resolutions.ResolutionRefused) as exc:
            said[who] = str(exc)
        except DatabaseError as exc:
            said[who] = exc

    def in_its_own():
        try:
            act("second", second)
        finally:
            connection.close()

    thread = threading.Thread(target=in_its_own)

    def waits() -> bool:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_stat_clear_snapshot()")  # else a transaction reads one picture of it again and again
            cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                           "AND wait_event_type = 'Lock'")
            return cursor.fetchone()[0] > 0

    def hold(execute, sql, *rest):
        answer = execute(sql, *rest)
        if not begun and " FOR " in sql and f'FROM "{table}"' in sql:
            begun.append(True)
            thread.start()
            until = time.monotonic() + 30
            while thread.is_alive() and not waits():
                assert time.monotonic() < until
                time.sleep(0.01)
        return answer

    with connection.execute_wrapper(hold):
        act("first", first)
    assert begun, f"it never locked a row of {table}"
    thread.join(60)
    assert not thread.is_alive()
    return [said["first"], said["second"]]


def at_work(row, **fields) -> Run:
    """A run in ``row``'s worktree, in the middle of its work."""
    now = timezone.now()
    return Run.objects.create(**{"project": row.project, "kind": "executor", "instance": row, "issue_key": row.issue_key,
                                 "checkout_path": row.worktree_path, "status": "running", "started": now, "heartbeat_at": now,
                                 **fields})


@pytest.fixture
def others(project, tmp_path):  # noqa: F811
    """Two more issues of the project, each with its worktree."""
    rows = []
    for n in (8, 9):
        path = tmp_path / f"worktree-APP-{n}"
        path.mkdir()
        rows.append(Instance.objects.create(project=project, worktree_path=str(path), branch=f"feature/APP-{n}-a", issue_key=f"APP-{n}",
                                            n=n + 5, state="absent", checked_at=timezone.now()))
    return rows


@on_postgres
@pytest.mark.django_db(transaction=True)
def test_a_run_starts_while_another_of_the_project_is_being_queued(project, instance, others, fake):  # noqa: F811
    """The one being queued looks at every run at work, and the one that starts holds its row: it was lost by that, with
    Claude never started and nothing said until the sweep missed its heartbeat."""
    run = queue_executor(others[0], by="s")
    said = beside(lambda: queue_executor(instance, by="s"), "core_project", lambda: run_setup(run.pk)["status"])
    assert isinstance(said[0], Run) and said[1] == "done", said
    run.refresh_from_db()
    assert run.status == "done" and len(fake.started()) == 1 and len(finishes(run)) == 1


@on_postgres
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("act", ["wipe", "merge", "op"])
def test_a_run_on_one_issue_beside_a_wipe_or_a_merge_on_another(project, instance, others, fake, monkeypatch, act):  # noqa: F811
    """With a third at work, which the run being queued looks at, holding the project meanwhile: both are done."""
    other, third = others
    at_work(third)
    monkeypatch.setattr(landing, "refusal", lambda instance: "")
    monkeypatch.setattr(instance_ops, "execute", lambda op: {})
    op = InstanceOp.objects.create(instance=other, action="stop") if act == "op" else None
    said = beside(lambda: queue_executor(instance, by="s"), "core_run", {
        "wipe": lambda: instance_ops.queue_op(other, "wipe", by="ada"), "merge": lambda: landing.queue_landing(other, by="ada"),
        "op": lambda: instance_ops.run_op(op.pk)}[act])
    assert isinstance(said[0], Run) and isinstance(said[1], {"wipe": InstanceOp, "merge": Landing, "op": dict}[act]), said


@on_postgres
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("act", ["an op ends", "a stop beside a start", "a merge", "the resolver", "the limit's release"])
def test_a_run_is_queued_while_another_act_holds_what_it_looks_at(project, instance, others, fake, monkeypatch, act):  # noqa: F811
    """The same worktree's row, or a run's that waits for its reset: whoever has it wants nothing the queue holds."""
    monkeypatch.setattr(instance_ops, "execute", lambda op: {})
    monkeypatch.setattr(instance_ops, "checkout_for", lambda instance: instance.worktree_path)
    monkeypatch.setattr(landing, "refusal", lambda instance: "")
    monkeypatch.setattr(resolutions, "_conflict", lambda instance: "conflict in a.py")
    op = InstanceOp.objects.create(instance=instance, action="stop") if act == "an op ends" else None
    if act == "a stop beside a start":
        now = timezone.now()
        InstanceOp.objects.create(instance=instance, action="start", status="running", started=now, heartbeat_at=now)
    waiting = at_work(others[0], status="queued", started=None, heartbeat_at=None, not_before=timezone.now() + timedelta(hours=2)) \
        if act == "the limit's release" else None
    said = beside(lambda: queue_executor(instance, by="s"), "core_project", {
        "an op ends": lambda: instance_ops.run_op(op.pk)["status"],
        "a stop beside a start": lambda: instance_ops.queue_op(instance, "stop", by="ada"),
        "a merge": lambda: landing.queue_landing(instance, by="ada").status,
        "the resolver": lambda: resolutions.start(instance, by="ada"),
        "the limit's release": lambda: usage_limit.release_window_waits(project)}[act])
    assert isinstance(said[0], Run), said
    assert said[1] == {"an op ends": "done", "a stop beside a start": "a start is already running", "a merge": "queued",
                       "the resolver": f"a {said[0].get_kind_display()} run is queued for this worktree (run {said[0].pk})",
                       "the limit's release": [waiting.pk] if waiting else None}[act]


@on_postgres
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("act", ["the instances' sync", "a conversion", "merged outside", "a conflict lifted", "a resolution's second review"])
def test_what_writes_the_projects_worktrees_lets_an_event_of_the_project_through(project, instance, fake, monkeypatch, act):  # noqa: F811
    """An event points at its project, which its commit checks while it holds the events' lock: these want that one next."""
    acts = {"the instances' sync": (lambda: sync_project_instances(project), "instance.state"),
            "a conversion": (lambda: convert.adopt(run), "instance.converted"),
            "merged outside": (lambda: landing.merged_outside(instance.pk, "by hand"), "instance.merged_outside"),
            "a conflict lifted": (lambda: resolutions.lifted(instance.pk, "conflict in a.py"), "resolution.started"),
            "a resolution's second review": (lambda: resolutions.review_again(instance, by="ada"), "resolution.started")}
    does, says = acts[act]
    monkeypatch.setattr(instances, "read_project_instances", lambda project: [
        Seen(worktree_path=instance.worktree_path, branch=instance.branch, issue_key="APP-7", state="stale")])
    run = at_work(instance, kind="convert", status="done", outcome="converted", finished=timezone.now())
    if act == "a conversion":
        Instance.objects.filter(pk=instance.pk).update(kind="playground", issue_key="")
    if act == "a resolution's second review":
        Resolution.objects.create(project=project, instance=instance, issue_key="APP-7", status="failed", by="hand",
                                  worktree_path=instance.worktree_path)
    said = beside(does, "core_instance", lambda: backlog.add(project, {"title": "A"}, by="s"))
    assert not any(isinstance(one, DatabaseError) for one in said) and isinstance(said[1], BacklogItem), said
    assert Event.objects.filter(type=says).count() == 1


def _failed_plan(project, fake, *titles):  # noqa: F811
    """A request whose planning run was cancelled: it failed, and its items are triaged again."""
    req, items = _request(project, *titles)
    fake.mode("ok")
    req = backlog.plan(req, by="s")
    run_setup(req.run_id)
    Run.objects.filter(pk=req.run_id).update(status="cancelled", error="cancelled by ada", issue_keys=[])
    backlog.BacklogRequest.objects.filter(pk=req.pk).update(status="failed", error="cancelled by ada")
    BacklogItem.objects.filter(pk__in=[i.pk for i in items]).update(status="triaged", request=None)
    return req, items


@on_postgres
@pytest.mark.django_db(transaction=True)
def test_a_request_goes_on_while_one_of_its_items_is_merged_into_another(project, fake):  # noqa: F811
    """The newer into the older, both the request's: the merge takes the two in the order the request does."""
    req, (older, newer) = _failed_plan(project, fake, "A", "B")
    said = beside(lambda: backlog.merge(newer, older, by="ada"), "core_backlogitem",
                  lambda: queue_resume(Run.objects.get(pk=req.run_id), by="s"))
    assert isinstance(said[0], BacklogItem) and f"item {newer.pk} (B)" in said[1] and "is merged by now" in said[1], said
    req.refresh_from_db()
    assert req.status == "failed" and BacklogItem.objects.get(pk=older.pk).status == "triaged"


@on_postgres
@pytest.mark.django_db(transaction=True)
def test_a_request_goes_on_while_a_new_one_wants_its_item_beside_a_newer(project, fake):  # noqa: F811
    req, (one, _) = _failed_plan(project, fake, "A", "B")
    newer = backlog.triage(backlog.add(project, {"title": "C"}, by="s"), by="s")
    said = beside(lambda: queue_resume(Run.objects.get(pk=req.run_id), by="s"), "core_backlogitem",
                  lambda: backlog.make_request(project, [newer.pk, one.pk], title="Other", by="ada"))
    assert isinstance(said[0], Run) and said[1] == f"item {one.pk} is in request: a request takes triaged items", said
    assert BacklogItem.objects.get(pk=newer.pk).status == "triaged"


# --- the database, between the process and its row ----------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_a_database_that_goes_as_the_process_starts_leaves_no_process(project, instance, fake, monkeypatch):  # noqa: F811
    """Its pid can't be kept, so nobody could find the process before the conversation goes on: it is ended at once."""
    fake.mode("hang")
    run, made, popen = queue_executor(instance, by="s"), [], subprocess.Popen

    def and_the_database_goes(command, *args, **more):
        process = popen(command, *args, **more)
        if "--session-id" in command:
            made.append(process.pid)
            connection.connection.close()
        return process

    monkeypatch.setattr(subprocess, "Popen", and_the_database_goes)
    try:
        run_setup(run.pk)
    except setup_runs.DATABASE_GONE:
        pass  # Postgres's word for it: its row waits for the sweep, which finds it lost
    finally:
        connection.close()  # the next query opens another
    assert len(made) == 1 and worker_proc._is_gone(made[0])
    row = Run.objects.get(pk=run.pk)
    assert row.status in ("running", "failed") and row.pid is None


# --- the rule is asked again at the start -------------------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("changed", ["retired", "limit", "gone"])
def test_a_resume_that_waited_for_hours_is_asked_about_again_when_it_starts(
        project, instance, fake, monkeypatch, changed, tmp_path):  # noqa: F811 - fixtures
    run = ended(instance, fake, "limit", limit_resets_at=timezone.now() + timedelta(hours=2))
    on = queue_resume(run, by="s")
    if changed == "retired":
        type(instance).objects.filter(pk=instance.pk).update(state="wiped")
        why = "this instance was wiped"
    elif changed == "limit":
        Run.objects.filter(pk=run.pk).update(outcome="limit_stopped", activity={"context": 999, "window": 1000}, usage={"context": 999})
        monkeypatch.setattr(setup_runs.run_limits, "tokens_for", lambda project, kind: 500)
        why = "is at its context limit"
    else:
        projects = Path(os.environ["JSW_CLAUDE_PROJECTS_DIR"])
        (projects / "-elsewhere").mkdir(parents=True)
        why = "Claude Code has deleted the conversation"
    before = len(fake.started())
    run_setup(on.pk)
    on.refresh_from_db()
    assert on.status == "failed" and why in on.error, on.error
    assert len(fake.started()) == before and len(finishes(on)) == 1
