"""The guard against writes outside the temporary folder (``write_guard.py``, JSW-175), on a pytest run of its own.

That run's temporary folder is ``<tmp_path>/tmp``, so its "outside" is ``<tmp_path>/real``: a guard that didn't work
would write there, and harm nothing."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.conf import settings as django_settings

from core.tests import write_guard

SERVER = Path(__file__).resolve().parents[2]

HEAD = """
import os, shutil, subprocess, tempfile, threading
from pathlib import Path
import pytest

REAL = Path(os.environ["REAL"])
"""

# What each test does, in a function of its own. ``tmp_path`` is in the temporary folder, REAL is not.
REFUSED = {
    "a_plain_write": "(REAL / 'new').write_text('x')",
    "adding_to_a_file": "open(REAL / 'kept', 'a')",
    "opening_to_read_and_write": "open(REAL / 'kept', 'r+')",
    "os_open": "os.open(REAL / 'new', os.O_WRONLY | os.O_CREAT)",
    "a_folder": "(REAL / 'a' / 'b').mkdir(parents=True)",
    "a_file_moved_out": "(tmp_path / 'f').write_text('x'); shutil.move(tmp_path / 'f', REAL / 'f')",
    "a_file_moved_in": "os.replace(REAL / 'kept', tmp_path / 'kept')",
    "a_hard_link_to_a_file_outside": "os.link(REAL / 'kept', tmp_path / 'kept')",
    "a_symbolic_link": "(REAL / 'link').symlink_to(tmp_path)",
    "through_a_symbolic_link": "(tmp_path / 'to').symlink_to(REAL); (tmp_path / 'to' / 'new').write_text('x')",
    "a_relative_path": "os.chdir(REAL); open('new', 'w')",
    "a_deleted_file": "(REAL / 'kept').unlink()",
    "a_deleted_folder": "shutil.rmtree(REAL / 'folder')",
    "a_file_cut": "os.truncate(REAL / 'kept', 0)",
    "its_mode": "(REAL / 'kept').chmod(0o777)",
    "its_times": "(REAL / 'kept').touch()",
    "one_whose_refusal_is_caught": "try:\n        (REAL / 'new').write_text('x')\n    except OSError:\n        pass",
    "one_from_a_thread": "at = threading.Thread(target=(REAL / 'new').write_text, args=('x',)); at.start(); at.join()",
}
ALLOWED = {
    "reading": "assert (REAL / 'kept').read_text() == 'as it was'; assert os.listdir(REAL / 'folder') == ['in it']",
    "the_temporary_folder": "(tmp_path / 'a').mkdir(); (tmp_path / 'a' / 'f').write_text('x'); tempfile.mkstemp(); "
                            "shutil.rmtree(tmp_path / 'a')",
    "a_link_in_it_to_a_file_outside": "(tmp_path / 'to').symlink_to(REAL / 'kept'); (tmp_path / 'to').unlink()",
    "dev_null": "subprocess.run(['true'], stdout=subprocess.DEVNULL, check=True)",
    "importing": "import beside",
}


@pytest.fixture
def run_of(tmp_path, monkeypatch):
    """``run_of(source)``: pytest with the guard on a test file, its result, and ``real``, the folder outside."""
    suite, real = tmp_path / "suite", tmp_path / "real"
    for folder in (suite, tmp_path / "tmp", real / "folder"):
        folder.mkdir(parents=True)
    (real / "kept").write_text("as it was")
    (real / "folder" / "in it").write_text("")
    (suite / "beside.py").write_text("")
    (suite / "pytest.ini").write_text("[pytest]\n")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
    env |= {"TMPDIR": str(tmp_path / "tmp"), "REAL": str(real), "PYTHONPATH": str(SERVER)}

    def run(source: str) -> subprocess.CompletedProcess:
        (suite / "test_it.py").write_text(HEAD + source)
        return subprocess.run([sys.executable, "-m", "pytest", "-p", "no:django", "-p", "core.tests.write_guard", "-rA"],
                              cwd=suite, env=env, capture_output=True, text=True, timeout=120)

    run.real, run.suite = real, suite
    return run


def outside(real: Path) -> list:
    return sorted((str(p.relative_to(real)), p.lstat().st_mode, p.lstat().st_mtime_ns, p.is_file() and p.read_text())
                  for p in [real, *real.rglob("*")])


def test_a_write_outside_the_temporary_folder_is_refused_and_fails_its_test_and_reading_is_free(run_of):
    before = outside(run_of.real)
    done = run_of("\n".join(f"def test_{name}(tmp_path):\n    {code}\n" for name, code in {**REFUSED, **ALLOWED}.items()))
    said = {line.split("::")[1].split(" ")[0]: line.split(" ")[0] for line in done.stdout.splitlines()
            if line.startswith(("FAILED ", "PASSED "))}
    assert said == {**{f"test_{n}": "FAILED" for n in REFUSED}, **{f"test_{n}": "PASSED" for n in ALLOWED}}, done.stdout
    assert done.returncode == pytest.ExitCode.TESTS_FAILED
    assert outside(run_of.real) == before
    # What is let through: Python's compiled copies, and pytest's own cache once the tests are over.
    assert list((run_of.suite / "__pycache__").glob("beside.*.pyc")) and (run_of.suite / ".pytest_cache").is_dir()


def test_a_refusal_while_a_test_is_put_away_or_after_the_last_one_fails_too(run_of):
    done = run_of("""
@pytest.fixture
def left():
    yield
    try:
        (REAL / 'new').write_text('x')
    except OSError:
        pass

def test_put_away(left):
    pass
""")
    assert "ERROR test_it.py::test_put_away" in done.stdout and "Written outside the temporary folder" in done.stdout
    assert done.returncode == pytest.ExitCode.TESTS_FAILED
    (run_of.suite / "conftest.py").write_text(HEAD + """
@pytest.hookimpl(wrapper=True)
def pytest_runtestloop(session):  # as a thread that the last test left would
    ended = yield
    try:
        (REAL / 'new').write_text('x')
    except OSError:
        pass
    return ended
""")
    done = run_of("def test_fine():\n    pass\n")
    assert "1 passed" in done.stdout and "conftest.py" not in done.stderr
    assert f"open {run_of.real / 'new'}, by" in done.stdout
    assert done.returncode == pytest.ExitCode.TESTS_FAILED
    assert not (run_of.real / "new").exists()


def test_this_run_is_watched_and_each_test_has_a_data_folder_of_its_own(tmp_path, pytestconfig):
    assert pytestconfig.pluginmanager.has_plugin("core.tests.write_guard") and write_guard.watching
    assert write_guard.LET_THROUGH.keys() == {os.devnull, "__pycache__"}
    assert Path(django_settings.JSW_DATA_ROOT) == Path(os.environ["JSW_DATA_ROOT"]) == tmp_path / "app-data"
    assert Path(write_guard.CHECKOUT) == django_settings.REPO_DIR


def test_a_checkout_in_the_temporary_folder_is_outside_it_too(monkeypatch):
    monkeypatch.setattr(write_guard, "TMP", "/t")
    monkeypatch.setattr(write_guard, "CHECKOUT", "/t/app")
    assert write_guard._free("/t/pytest/f") and write_guard._free("/t/app2/f")
    assert not write_guard._free("/t/app/data/jobs/1/report.md") and not write_guard._free("/home/me/f")
    monkeypatch.setattr(write_guard, "TMP", "/t/app/tmp")  # a TMPDIR in the checkout stays the temporary folder
    assert write_guard._free("/t/app/tmp/f") and not write_guard._free("/t/app/data/f")
