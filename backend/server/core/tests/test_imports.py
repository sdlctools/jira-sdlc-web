"""Every ``core`` module imports as a fresh process's first app import (JSW-125).

A Dagster op runs ``django_env.setup()`` and then imports the one ``core`` module it needs, in a process of its own.
An import cycle that a test run or the API never meets (something else imported the cycle's other end first) fails
there: ``core.stories`` -> ``liveness`` -> ``asks`` -> ``jobs`` -> ``epics`` -> ``core.stories`` failed every story
action for days. Each module here is imported alone, in a fresh interpreter after ``django.setup()``, so the next
cycle fails in CI. Dagster's own op is ``pipeline/tests/test_fresh_ops.py``.
"""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SERVER = Path(__file__).resolve().parents[2]  # backend/server: what Django's processes put on sys.path
MODULES = sorted(f"core.{p.stem}" for p in (SERVER / "core").glob("*.py") if p.stem != "__init__")


def fresh(code: str) -> subprocess.CompletedProcess:
    """``code`` in a new interpreter, after ``django.setup()``, with this run's settings."""
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": os.environ.get("DJANGO_SETTINGS_MODULE", "server.settings_pytest")}
    return subprocess.run([sys.executable, "-c", f"import django; django.setup(); {code}"], cwd=SERVER, env=env,
                          capture_output=True, text=True, timeout=120)


def test_core_stories_imports_first_in_a_fresh_interpreter():
    done = fresh("import core.stories; assert callable(core.stories.run_action)")
    assert done.returncode == 0, done.stderr


def test_every_core_module_imports_first_in_a_fresh_interpreter():
    assert {"core.stories", "core.epics", "core.jobs", "core.liveness", "core.machine"} <= set(MODULES)
    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
        runs = dict(zip(MODULES, pool.map(lambda m: fresh(f"import {m}"), MODULES)))
    failed = {m: (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1] for m, r in runs.items() if r.returncode}
    assert not failed, "\n".join(f"{m}: {last}" for m, last in sorted(failed.items()))


def test_the_cycles_base_loads_no_app_module_that_could_lead_back():
    """``core.story_reads`` is where the cycle was broken: importing it loads no ``core`` module but ``machine``
    (whose own app imports are all inside functions), so nothing it loads can import ``core.stories`` again."""
    done = fresh("import sys; before = set(sys.modules); import core.story_reads; "
                 "print(' '.join(m for m in set(sys.modules) - before if m.startswith('core.')))")
    assert done.returncode == 0, done.stderr
    assert set(done.stdout.split()) <= {"core.story_reads", "core.machine"}
