"""**The tests write in the temporary folder and nowhere else** (JSW-175). A pytest plugin (``backend/server/conftest.py``).

Without it a test that forgets a scratch folder writes into the app's real one: ``data/`` of the checkout it runs in,
which in the main checkout holds the reports and logs nothing else keeps. ``conftest.py``'s ``scratch_data_root`` gives
each test a folder of its own; this says so when something is written past it, or anywhere else outside.

Python announces each file operation before it does it (its audit events), in every thread. One that would write outside
the temporary folder (``tempfile.gettempdir()``: ``TMPDIR``, else ``/tmp``) is **refused** with a ``PermissionError``, as
a read-only disk would, **and the test fails** even when the code under test catches that. Writing is: opening a file to
write or make it, making, renaming, linking and deleting files and folders, and changing a file's length, times, mode,
owner or attributes. A path is judged where its symbolic links lead. Reading is free.

It watches from the collection of the tests to the end of the last one: what pytest writes for itself before and after
(its ``.pytest_cache``, a ``--log-file``, a ``--junitxml`` report) is its own. ``LET_THROUGH`` is the rest. Two things
that would make pytest itself write outside while the tests run are refused at the start, in words: a ``--basetemp`` and
a ``PYTHONPYCACHEPREFIX`` outside the temporary folder.

**What it doesn't see**, so a test must take care of it itself:

- **a program a test starts** (git, node, ``./stack``, another Python): it only gets the scratch folder through its
  environment, and only when the test passes that on;
- **files that C code opens by itself**: SQLite's (a database, its ``-wal`` and ``-shm``);
- a named pipe, a device file or a Unix socket (``os.mkfifo``, ``os.mknod``, ``socket.bind``), and a relative path given
  to ``os.open`` with ``dir_fd``, which is judged from the working folder: Python doesn't announce these, or not whole;
- a Python subinterpreter (``InterpreterPoolExecutor``): it has audit hooks of its own, and none of these;
- a file opened to write before the tests began, and a forked child's refusal: it is refused there, but only told to the
  child;
- **a thread that a test leaves running, once the last test is over**. The app's files it writes go to this run's scratch
  folder all the same (``JSW_DATA_ROOT`` in ``settings_pytest.py``); anything else it writes is neither refused nor told.
"""

from __future__ import annotations

import errno
import os
import sys
import tempfile
from pathlib import Path

import pytest

TMP = os.path.realpath(tempfile.gettempdir())
SERVER = Path(__file__).resolve().parents[2]  # backend/server
CHECKOUT = str(SERVER.parents[1])

# What is written outside the temporary folder all the same, and why: a path, or a folder's name with what is in it.
LET_THROUGH = {
    os.devnull: "it keeps nothing: every subprocess.DEVNULL opens it",
    "__pycache__": "Python's own compiled copies of what it imports, beside the source",
}

OPEN_TO_WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
# The other events, and where each path is in their arguments: (the path, the open folder it is relative to, or None).
# The first kind acts on the name itself, the second on what the name leads to.
ON_THE_NAME = {
    "os.mkdir": [(0, 2)],
    "os.remove": [(0, 1)],
    "os.rmdir": [(0, 1)],
    "os.rename": [(0, 2), (1, 3)],
    "os.link": [(0, 2), (1, 3)],  # both: writing to a hard link in the temporary folder changes the file outside
    "os.symlink": [(1, 2)],
}
ON_THE_FILE = {
    "os.truncate": [(0, None)],
    "os.utime": [(0, 3)],
    "os.chmod": [(0, 2)],
    "os.chown": [(0, 3)],
    "os.setxattr": [(0, None)],
    "os.removexattr": [(0, None)],
}

watching = False
refused: list[str] = []  # what was refused and not told yet


def _real(path, folder: int | None, follow: bool) -> str:
    """Where ``path`` leads. ``folder``: the file descriptor it is relative to (-1 or None: the working folder)."""
    if isinstance(path, int):
        return os.readlink(f"/proc/self/fd/{path}")
    path = os.fsdecode(path)
    if folder is not None and folder >= 0 and not os.path.isabs(path):
        path = os.path.join(os.readlink(f"/proc/self/fd/{folder}"), path)
    if follow:
        return os.path.realpath(path)
    path = os.path.abspath(path)
    return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))


def _under(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder + os.sep)


def _free(path: str) -> bool:
    folder, name = os.path.split(path)
    if not LET_THROUGH.keys().isdisjoint((path, name, os.path.basename(folder))):
        return True
    if _under(path, CHECKOUT) and not _under(TMP, CHECKOUT):  # a checkout made in /tmp has a data folder too
        return False
    return _under(path, TMP)


def _by() -> str:
    """The code that asked for it: the innermost frame of this app's, tests and all."""
    frame = sys._getframe(1)
    while frame := frame.f_back:
        file = frame.f_code.co_filename
        if file.startswith(f"{SERVER}{os.sep}") and file != __file__:
            return f"{os.path.relpath(file, SERVER)}:{frame.f_lineno} in {frame.f_code.co_name}"
    return "code outside this app"


def _hook(event: str, args: tuple) -> None:
    if not watching:
        return
    if event == "open":
        path, _, flags = args
        if isinstance(path, int) or not flags & OPEN_TO_WRITE:  # a file descriptor: it is open already
            return
        paths = [_real(path, None, True)]
    elif event in ON_THE_NAME:
        paths = [_real(args[p], args[d], False) for p, d in ON_THE_NAME[event]]
    elif event in ON_THE_FILE:
        paths = [_real(args[p], None if d is None else args[d], True) for p, d in ON_THE_FILE[event]]
    else:
        return
    for path in paths:
        if not _free(path):
            refused.append(f"{event} {path}, by {_by()}")
            raise PermissionError(errno.EACCES, "a test writes only in the temporary folder (core/tests/write_guard.py)",
                                  path)


def _told() -> str:
    """What was refused since the last time this was asked, to show. Empty: nothing."""
    said = [refused.pop(0) for _ in range(len(refused))]
    return "" if not said else "\n".join(
        [f"Written outside the temporary folder ({TMP}), and refused (core/tests/write_guard.py):", *said])


sys.addaudithook(_hook)  # for good: Python has no way to take one off, so ``watching`` turns it on and off


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session):
    """The tests begin. Not earlier: pytest has put its own files in order by now (``--cache-clear``)."""
    global watching
    for what, path in (("--basetemp", session.config.option.basetemp), ("PYTHONPYCACHEPREFIX", sys.pycache_prefix)):
        if path and not _free(os.path.realpath(path)):
            raise pytest.UsageError(f"{what} is {path}, outside the temporary folder ({TMP}), and the tests may write "
                                    "only there (core/tests/write_guard.py): leave it out, or move both with TMPDIR")
    watching = True


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """A test's setup, call or teardown in which a write was refused has failed, whatever became of the refusal."""
    report = yield
    if said := _told():
        if report.outcome == "failed":
            report.sections.append(("refused writes", said))
        else:
            report.outcome, report.longrepr = "failed", said
    return report


@pytest.hookimpl(tryfirst=True)
def pytest_sessionfinish(session):
    """The tests are over. A write refused after the last one's end (a thread it left) fails the run."""
    global watching
    watching = False
    if said := _told():
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        reporter.ensure_newline()
        reporter.write_line(said, red=True)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
