"""Dagster's ``story_action`` op, the way Dagster runs it: in a fresh process (JSW-125).

Each op runs ``django_env.setup()`` and then imports its ``core`` function, as the process's first app import. An
import cycle the API and the backend tests never meet (they import the cycle's other end first) fails only there:
``core.stories`` -> ``liveness`` -> ``asks`` -> ``jobs`` -> ``epics`` -> ``core.stories`` failed every story action
from 2026-12-09 until JSW-125. The backend's ``core/tests/test_imports.py`` imports every ``core`` module that way;
this runs the op's own body.

The child has no database (this job's CI has none), so once the op's own ``from core.stories import run_action`` has
loaded the module, ``run_action`` is swapped for a stub that answers the action's id: the op getting that answer
back is the op having reached a callable ``run_action``.
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

WEB = Path(__file__).resolve().parents[2]  # jira-sdlc-web: where Dagster's code location runs from

CHILD = textwrap.dedent("""
    import importlib.abc, importlib.machinery, sys

    class StubRunAction(importlib.abc.MetaPathFinder):
        # core.stories loads as it would (the op's import), then its run_action answers without a database
        def find_spec(self, name, path, target=None):
            if name != "core.stories":
                return None
            spec = importlib.machinery.PathFinder.find_spec(name, path)
            load = spec.loader.exec_module

            def exec_module(module):
                load(module)
                module.run_action = lambda action_id: {"action": action_id, "stub": True}

            spec.loader.exec_module = exec_module
            return spec

    sys.meta_path.insert(0, StubRunAction())

    from dagster import build_op_context
    from pipeline.setup import run_story_action

    early = sorted(m for m in sys.modules if m == "core" or m.startswith("core."))
    assert not early, f"loaded before the op ran: {early}"
    result = run_story_action(build_op_context(op_config={"action_id": 7}))
    assert result == {"action": 7, "stub": True}, result
    print("ran")
""")


def test_the_story_action_op_reaches_run_action_in_a_fresh_process():
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "server.settings_pytest"}
    done = subprocess.run([sys.executable, "-c", CHILD], cwd=WEB, env=env, capture_output=True, text=True,
                          timeout=180)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().splitlines()[-1] == "ran"
