"""Which processes the app ends (``core.worker_proc``, JSW-177): a run's own group, known by its number and its start."""

import signal
import subprocess
import sys
import time
from contextlib import contextmanager

import pytest

from core import worker_proc

# A leader with a child in its group; both ignore SIGTERM when told to. It says its child's pid once both are ready.
GROUP = """
import signal, subprocess, sys, time
if sys.argv[1] == "deaf":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
child = subprocess.Popen([sys.executable, "-c", "import time; print(1, flush=True); time.sleep(60)"], stdout=subprocess.PIPE)
child.stdout.readline()
print(child.pid, flush=True)
time.sleep(60)
"""


@pytest.fixture
def group():
    procs = []

    def start(how: str = "hears") -> tuple[subprocess.Popen, int]:
        proc = subprocess.Popen([sys.executable, "-c", GROUP, how], stdout=subprocess.PIPE, text=True, start_new_session=True)
        procs.append(proc)
        return proc, int(proc.stdout.readline())

    yield start
    for proc in procs:
        worker_proc.kill_group(proc.pid, grace_s=0)
        proc.wait()


@pytest.mark.parametrize("how", ["hears", "deaf"])
def test_the_whole_group_is_ended_and_nobody_elses(group, how):
    (mine, child), (other, others) = group(how), group()
    assert worker_proc.kill_group(mine.pid, start=worker_proc.started(mine.pid), grace_s=0.3)
    assert mine.wait(5) is not None and worker_proc._is_gone(child)
    assert other.poll() is None and not worker_proc._is_gone(others)
    assert not worker_proc.kill_group(mine.pid)  # nothing there any more


def test_a_number_given_out_again_is_somebody_elses(group):
    """The same number with another start: a process that got it after the run's own was gone."""
    other, child = group()
    before = worker_proc.started(other.pid) - 1
    assert not worker_proc.kill_group(other.pid, start=before, grace_s=0)
    assert worker_proc._signal_group(other.pid, before, signal.SIGKILL) == 0
    assert worker_proc._is_gone(other.pid, before)  # the run's own is gone, so nobody waits for this one to end
    assert other.poll() is None and not worker_proc._is_gone(child)


def test_the_number_changes_hands_between_the_two_signals(group, monkeypatch):
    """After SIGTERM the run's process is gone and its number is a stranger's: SIGKILL doesn't follow."""
    other, child = group("deaf")
    mine = worker_proc.started(other.pid)
    real, sent = worker_proc._signal_group, []

    def signalled(pgid, start, sig):
        sent.append(sig)
        return real(pgid, start if len(sent) == 1 else start - 1, sig)

    with monkeypatch.context() as patch:
        patch.setattr(worker_proc, "_signal_group", signalled)
        patch.setattr(worker_proc, "KILL_WAIT_S", 0.2)
        worker_proc.kill_group(other.pid, start=mine, grace_s=0.2)
    assert sent == [signal.SIGTERM, signal.SIGKILL]
    assert other.poll() is None


def test_a_member_of_another_group_isnt_ended_through_its_leader(group):
    other, child = group()
    assert not worker_proc.kill_group(child, start=worker_proc.started(child))
    assert not worker_proc._is_gone(child)


def test_whose_process_a_number_names(group):
    other, _ = group()
    assert worker_proc.own_start(other.pid, "sys.argv[1]") == worker_proc.started(other.pid)
    assert worker_proc.own_start(other.pid, "/runs/setup-7/mcp.json") is None
    other.kill()
    deadline = time.monotonic() + 5
    while not worker_proc._is_gone(other.pid) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert worker_proc.own_start(other.pid, "sys.argv[1]") is None  # a zombie: dead, not reaped yet
    for wrong in (0, -1, True, None, "5"):
        assert worker_proc.own_start(wrong, "x") is None and not worker_proc.is_alive(wrong, "x")


def _held(may, *, fails=False):
    left = []

    @contextmanager
    def starting():
        yield may
        left.append(True)
        if fails:
            raise RuntimeError("the database went away")
    return starting, left


def test_a_start_that_may_not_be_starts_nothing(tmp_path):
    starting, left = _held(False)
    made = worker_proc.run_in_group(["touch", str(tmp_path / "ran")], timeout_s=None, starting=starting)
    assert (made.stopped, made.exit_code, left) == (True, None, [True]) and not (tmp_path / "ran").exists()


def test_a_pid_nobody_could_keep_leaves_no_process():
    """The database went away just as the process started: its row says no pid, so nobody would find the process later."""
    starting, _ = _held(True)
    pids = []

    def on_start(pid):
        pids.append(pid)
        raise RuntimeError("the database went away")

    with pytest.raises(RuntimeError, match="the database went away"):
        worker_proc.run_in_group(["sleep", "60"], timeout_s=None, starting=starting, on_start=on_start)
    assert len(pids) == 1 and worker_proc._is_gone(pids[0])


def test_a_start_nobody_could_record_leaves_no_process():
    starting, _ = _held(True, fails=True)
    pids = []
    with pytest.raises(RuntimeError, match="the database went away"):
        worker_proc.run_in_group(["sleep", "60"], timeout_s=None, starting=starting, on_start=pids.append)
    assert len(pids) == 1 and worker_proc._is_gone(pids[0])
