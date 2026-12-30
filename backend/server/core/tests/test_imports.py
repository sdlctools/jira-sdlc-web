"""Every ``core`` module imports as a fresh process's first app import (JSW-125).

A Dagster op runs ``django_env.setup()`` and then imports the one ``core`` module it needs, in a process of its own.
An import cycle that a test run or the API never meets (something else imported the cycle's other end first) fails
there: ``core.stories`` -> ``liveness`` -> ``asks`` -> ``jobs`` -> ``epics`` -> ``core.stories`` failed every story
action for days. Each module here is imported alone, in a process of its own after ``django.setup()``, so the next
cycle fails in CI. Dagster's own op is ``pipeline/tests/test_fresh_ops.py``.

A new interpreter for each of the hundred-odd modules spent its time on starting Python and Django (JSW-175), so
``EACH`` does that once and forks: every child is a copy of that one process as it was after ``django.setup()``, with no
app module loaded by any other child.
"""

import os
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parents[2]  # backend/server: what Django's processes put on sys.path
MODULES = sorted(f"core.{p.stem}" for p in (SERVER / "core").glob("*.py") if p.stem != "__init__")

# Each module of the arguments imported in a fork of its own; a line for each: its name and the fork's exit status.
EACH = """
import os, sys, traceback
for module in sys.argv[1:]:
    child = os.fork()
    if not child:
        try:
            __import__(module)
        except BaseException:
            traceback.print_exc()
            os._exit(1)
        os._exit(0)
    print(module, os.waitpid(child, 0)[1], flush=True)
"""


def fresh(code: str, *args: str) -> subprocess.CompletedProcess:
    """``code`` in a new interpreter, after ``django.setup()``, with this run's settings."""
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": os.environ.get("DJANGO_SETTINGS_MODULE", "server.settings_pytest")}
    return subprocess.run([sys.executable, "-c", f"import django; django.setup(); {code}", *args], cwd=SERVER, env=env,
                          capture_output=True, text=True, timeout=120)


def test_core_stories_imports_first_in_a_fresh_interpreter():
    done = fresh("import core.stories; assert callable(core.stories.run_action)")
    assert done.returncode == 0, done.stderr


def test_every_core_module_imports_first_in_a_fresh_process():
    assert {"core.stories", "core.epics", "core.jobs", "core.liveness", "core.machine"} <= set(MODULES)
    done = fresh(EACH, *MODULES)
    assert done.returncode == 0, done.stderr
    ends = dict(line.split() for line in done.stdout.splitlines())
    assert sorted(ends) == MODULES
    failed = [module for module, status in ends.items() if status != "0"]
    assert not failed, f"{', '.join(failed)}\n{done.stderr}"


def test_the_cycles_base_loads_no_app_module_that_could_lead_back():
    """``core.story_reads`` is where the cycle was broken: importing it loads no ``core`` module but ``machine``
    (whose own app imports are all inside functions), so nothing it loads can import ``core.stories`` again."""
    done = fresh("import sys; before = set(sys.modules); import core.story_reads; "
                 "print(' '.join(m for m in set(sys.modules) - before if m.startswith('core.')))")
    assert done.returncode == 0, done.stderr
    assert set(done.stdout.split()) <= {"core.story_reads", "core.machine"}
