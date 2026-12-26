# copied from controlfreak@7af306f: pipeline/worker_proc.py
"""Helpers for running a worker in its own process group.

Standard library only; no Django imports. The ``run_turn`` job uses these to
start the worker (``muse``) so a timeout, a stale Turn, or a lost run can kill
the whole worker tree, and to detect orphaned workers of dead runs.

Here (JSW-19): ``run_in_group`` runs a skill's ``claude -p`` and an instance op's
``./stack``; ``core.liveness`` kills a lost run's group with ``kill_group`` once
``is_alive`` has matched its pid against the run's marker; ``communicate`` and
``beating`` (added here) run a short step that heartbeats its row while it waits.

Every function that changes process state states its preconditions and
refuses everything else (see each docstring).
"""

import logging
import math
import os
import signal
import subprocess
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

PID_FILE = "worker.pid"
BEAT_S = 10.0  # communicate's heartbeat interval (core.liveness.HEARTBEAT_S)


@dataclass
class ProcResult:
    """How a :func:`run_in_group` call ended."""

    exit_code: int | None  # None when timed out or stopped
    timed_out: bool = False
    stopped: bool = False


def _is_gone(pid: int) -> bool:
    """Return True when ``pid`` no longer exists or is a zombie.

    A zombie is dead but unreaped; signals cannot touch it and it holds no
    resources, so for kill-waiting purposes it counts as gone.
    """
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
            stat = f.read()
    except OSError:
        return True
    rparen = stat.rfind(")")
    rest = stat[rparen + 2 :] if rparen >= 0 else stat
    fields = rest.split()
    return bool(fields) and fields[0] == "Z"


def kill_group(pid: int, *, grace_s: float = 10.0) -> bool:
    """SIGTERM a process group, then SIGKILL the whole group unconditionally.

    Preconditions: ``pid`` is a positive int naming a live process that is
    its own group leader (``os.getpgid(pid) == pid``, which
    ``start_new_session=True`` guarantees for a directly spawned child).
    Refuses everything else: returns ``False`` and signals nothing when the
    process does not exist or ``pid`` is not a group leader (a ``ProcessLookupError``
    also means ``False``).

    After the SIGTERM grace loop ends — whether the leader exited or not —
    SIGKILL is sent to the whole group (a member that ignores SIGTERM, or
    that outlives the leader, must not survive as an orphan), ignoring
    ``ProcessLookupError`` when the group is already empty. Then the leader
    is waited for briefly as before.

    Returns whether the process was alive when called: ``True`` means a
    signal was sent; ``False`` means there was nothing to kill.
    """
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    try:
        if os.getpgid(pid) != pid:
            return False
    except ProcessLookupError:
        return False
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return False
    deadline = time.monotonic() + max(grace_s, 0.0)
    while time.monotonic() < deadline:
        if _is_gone(pid):
            break
        time.sleep(0.05)
    # The leader may be gone while a SIGTERM-ignoring member survives, so
    # the group always gets SIGKILL here — never return on the leader alone.
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if _is_gone(pid):
            break
        time.sleep(0.05)
    return True


def _carrying_on(callback: Callable | None, answer):
    """``callback``, except that an ``Exception`` it raises is logged and ``answer`` returned instead
    (:func:`run_in_group`'s callbacks never stop the group by raising); ``None`` stays ``None``."""
    if callback is None:
        return None

    def call(*args):
        try:
            return callback(*args)
        except Exception:  # noqa: BLE001 - logged; the process carries on
            log.exception("run_in_group: %s raised; the process carries on",
                          getattr(callback, "__name__", "a callback"))
            return answer

    return call


def run_in_group(
    command,
    *,
    timeout_s: float | None,
    heartbeat: Callable[[], bool] | None = None,
    heartbeat_s: float = 30.0,
    on_start: Callable[[int], None] | None = None,
    paused: Callable[[], bool] | None = None,
    moved: Callable[[float], None] | None = None,
    **popen_kwargs,
) -> ProcResult:
    """Run ``command`` in its own process group; kill the group on timeout or stop.

    Preconditions: ``command`` is valid :class:`subprocess.Popen` input;
    ``timeout_s`` is positive or ``None``, no timeout at all (a skill run: time never
    stops one, ``core.run_limits``), and ``heartbeat_s`` positive; ``heartbeat``, when given,
    is a callable returning a truthy value to continue or a falsy value to
    stop; ``on_start``, when given, is called once with the child PID right
    after the process starts. Anything else raises (``ValueError`` for a bad
    timeout/heartbeat interval, ``TypeError`` propagated for the rest).

    The process is waited on in steps of ``heartbeat_s``; after each step in
    which it is still running, ``heartbeat()`` is called when given. When
    ``heartbeat()`` is falsy the group is killed (see :func:`kill_group`) and
    a ``stopped=True`` result with ``exit_code=None`` is returned. When
    ``timeout_s`` elapses first the group is killed and a ``timed_out=True``
    result with ``exit_code=None`` is returned. Killing never uses
    ``shell=True`` of its own (callers may pass ``shell=True`` in
    ``popen_kwargs`` for the child itself).

    ``paused``, when given, is called after each step in which the process
    still runs (before the timeout check); when truthy, the deadline moves later
    by that step's length, so time spent paused (a worker waiting on a
    permission answer) doesn't count toward ``timeout_s``. Heartbeats go on
    while paused. ``moved``, when given, is then called with that step's seconds,
    with a timeout or without one (a run's time leaves them out, ``Run.held_s``).

    **A callback that raises never stops the group** (JSW-70, R-1): the exception
    (an ``Exception``; a ``BaseException`` such as ``KeyboardInterrupt`` still kills
    the group and propagates) is logged and the process carries on, as if
    ``on_start`` had returned, ``paused()`` were falsy and ``heartbeat()`` truthy. A
    heartbeat that couldn't be written (the database restarting) is not a request
    to stop: whether the row is lost is ``core.liveness``'s decision, and only a
    falsy ``heartbeat()`` (the row no longer runs) stops the group.
    """
    if timeout_s is not None and (not isinstance(timeout_s, (int, float)) or timeout_s <= 0):
        raise ValueError(f"timeout_s must be a positive number or None, not {timeout_s!r}")
    if heartbeat_s is None or not isinstance(heartbeat_s, (int, float)) or heartbeat_s <= 0:
        raise ValueError(f"heartbeat_s must be a positive number, not {heartbeat_s!r}")
    proc = subprocess.Popen(command, start_new_session=True, **popen_kwargs)
    on_start = _carrying_on(on_start, None)
    paused = _carrying_on(paused, False)
    heartbeat = _carrying_on(heartbeat, True)
    moved = _carrying_on(moved, None)
    try:
        if on_start is not None:
            on_start(proc.pid)
        deadline = time.monotonic() + timeout_s if timeout_s is not None else math.inf
        while True:
            step_start = time.monotonic()
            remaining = deadline - step_start
            if remaining <= 0:
                kill_group(proc.pid)
                proc.wait()
                return ProcResult(exit_code=None, timed_out=True, stopped=False)
            try:
                returncode = proc.wait(timeout=min(heartbeat_s, remaining))
            except subprocess.TimeoutExpired:
                returncode = None
            if returncode is not None:
                return ProcResult(exit_code=returncode, timed_out=False, stopped=False)
            if paused is not None and paused():
                held = time.monotonic() - step_start
                deadline += held
                if moved is not None:
                    moved(held)
            if time.monotonic() >= deadline:
                kill_group(proc.pid)
                proc.wait()
                return ProcResult(exit_code=None, timed_out=True, stopped=False)
            if heartbeat is not None and not heartbeat():
                kill_group(proc.pid)
                proc.wait()
                return ProcResult(exit_code=None, timed_out=False, stopped=True)
    except BaseException:
        try:
            kill_group(proc.pid)
        except Exception:
            pass
        try:
            proc.wait()
        except Exception:
            pass
        raise


_BEAT: ContextVar[Callable[[], object] | None] = ContextVar("jsw_beat", default=None)


@contextmanager
def beating(beat: Callable[[], object] | None):
    """Within the block, every :func:`communicate` that isn't given a ``beat`` calls this one
    (JSW-19): a lifecycle's row heartbeats through whatever steps it runs, however deep."""
    token = _BEAT.set(beat)
    try:
        yield
    finally:
        _BEAT.reset(token)


def communicate(
    command,
    *,
    timeout_s: float,
    beat: Callable[[], object] | None = None,
    beat_s: float | None = None,
    **popen_kwargs,
) -> subprocess.CompletedProcess:
    """Run ``command`` to the end in its own session, its output captured; call ``beat`` (else
    the one :func:`beating` set, if any) every ``beat_s`` (``BEAT_S``) while it runs (added here, JSW-19: a
    short step that still heartbeats).

    ``stdout``/``stderr`` default to pipes; ``beat``'s answer is ignored (a step this short is
    never stopped halfway). When ``timeout_s`` elapses the whole group is killed and
    :class:`subprocess.TimeoutExpired` is raised, carrying what it printed so far. ``OSError``
    from starting it propagates.
    """
    if timeout_s is None or not isinstance(timeout_s, (int, float)) or timeout_s <= 0:
        raise ValueError(f"timeout_s must be a positive number, not {timeout_s!r}")
    beat = beat if beat is not None else _BEAT.get()
    beat_s = BEAT_S if beat_s is None else beat_s
    popen_kwargs.setdefault("stdout", subprocess.PIPE)
    popen_kwargs.setdefault("stderr", subprocess.PIPE)
    proc = subprocess.Popen(command, start_new_session=True, **popen_kwargs)
    deadline = time.monotonic() + timeout_s
    while True:
        remaining = deadline - time.monotonic()
        try:
            # Retrying after a TimeoutExpired loses no output (the documented contract).
            out, err = proc.communicate(timeout=max(min(beat_s, remaining), 0.01))
            return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)
        except subprocess.TimeoutExpired:
            if time.monotonic() < deadline:
                if beat is not None:
                    beat()
                continue
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            out, err = proc.communicate()
            raise subprocess.TimeoutExpired(proc.args, timeout_s, output=out, stderr=err) from None


def write_pid_file(run_dir, pid: int, marker: str) -> None:
    """Write ``"<pid>\\n<marker>\\n"`` to ``run_dir/worker.pid``.

    Preconditions: ``pid`` is a positive int; ``marker`` is a non-empty
    string with no newline (it must match verbatim against
    ``/proc/<pid>/cmdline`` in :func:`is_alive`). Anything else raises
    ``ValueError``. The directory is created when missing.
    """
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        raise ValueError(f"pid must be a positive int, not {pid!r}")
    if not isinstance(marker, str) or not marker or "\n" in marker or "\r" in marker:
        raise ValueError(f"marker must be a non-empty single-line string, not {marker!r}")
    Path(run_dir).mkdir(parents=True, exist_ok=True)
    (Path(run_dir) / PID_FILE).write_text(f"{pid}\n{marker}\n", encoding="utf-8")


def read_pid_file(run_dir) -> tuple[int, str] | None:
    """Read ``run_dir/worker.pid`` as ``(pid, marker)``.

    Returns ``None`` when the file is missing or malformed (wrong line
    count, non-integer or non-positive pid, empty marker). Never raises for
    file-content problems.
    """
    try:
        text = (Path(run_dir) / PID_FILE).read_text(encoding="utf-8")
    except OSError:
        return None
    lines = text.splitlines()
    if len(lines) != 2:
        return None
    try:
        pid = int(lines[0])
    except ValueError:
        return None
    marker = lines[1]
    if pid <= 0 or not marker:
        return None
    return (pid, marker)


def is_alive(pid: int, marker: str) -> bool:
    """Return True when ``pid`` names a live process running ``marker``.

    The process must exist in ``/proc``, must not be a zombie
    (``/proc/<pid>/stat`` state ``Z``), and ``marker`` must occur in
    ``/proc/<pid>/cmdline`` (guards against PID reuse). Refuses everything
    else: a non-positive or non-int ``pid``, an empty/non-string
    ``marker``, a missing or zombie process, or a marker mismatch all return
    ``False``.
    """
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    if not isinstance(marker, str) or not marker:
        return False
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
            stat = f.read()
    except OSError:
        return False
    rparen = stat.rfind(")")
    rest = stat[rparen + 2 :] if rparen >= 0 else stat
    fields = rest.split()
    if not fields or fields[0] == "Z":
        return False
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            cmdline = f.read()
    except OSError:
        return False
    return marker in cmdline.decode("utf-8", errors="replace")
