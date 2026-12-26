"""./stack restart dagster|all's guard (JSW-97): refused while the busy check (pipeline/busy.py) reads busy or unknown,
naming what runs, nothing stopped; --force goes ahead; a Dagster that isn't running, or another service, isn't checked."""

import subprocess
from pathlib import Path

import pytest

STACK = Path(__file__).resolve().parents[4] / "stack"

BUSY = "busy: 1 would be killed: run 286 (planner, queued) in Dagster run 5eed5eed (QUEUED)"


def _restart(*args: str, check: str = "", alive: bool = True) -> subprocess.CompletedProcess:
    """Source ./stack (functions only), the services and the check stubbed, then run ``main restart <args>``."""
    script = f"""
        . {STACK}
        docker() {{ :; }}  # never this PC's: a restart sets its containers' policy (keep_postgres)
        load_env() {{ :; }}
        main_checkout_only() {{ :; }}
        alive() {{ {'true' if alive else 'false'}; }}
        dagster_busy() {{ {check or 'echo "idle: nothing a restart would kill"'}; }}
        stop_service() {{ echo "stop $1"; }}
        start_svc() {{ echo "start $1"; }}
        wait_svc() {{ :; }}
        main restart {' '.join(args)}
    """
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30,
                          env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"})


def _stopped(out) -> list[str]:
    return [line for line in out.stdout.splitlines() if line.startswith("stop ")]


@pytest.mark.parametrize("which", ["dagster", "all"])
def test_busy_refuses_names_what_runs_and_stops_nothing(which):
    out = _restart(which, check=f'echo "{BUSY}"; return 3')
    assert out.returncode == 3, out.stderr
    assert f"  dagster: {BUSY}" in out.stderr.splitlines()
    assert "refused: restarting Dagster would kill what runs" in out.stderr and "--force" in out.stderr
    assert "::step-failed::Check what Dagster runs (exit 3)" in out.stderr
    assert _stopped(out) == []


def test_unknown_refuses_too():
    out = _restart("dagster", check='echo "unknown: can\'t read what runs (OperationalError: refused)"; return 4')
    assert out.returncode == 4 and _stopped(out) == []
    assert "  dagster: unknown: can't read what runs" in out.stderr and "can't be read" in out.stderr


@pytest.mark.parametrize("rc", [3, 4])
def test_force_restarts_anyway(rc):
    out = _restart("dagster", "--force", check=f'echo "{BUSY}"; return {rc}')
    assert out.returncode == 0, out.stderr
    assert "restarted anyway" in out.stderr and _stopped(out) == ["stop dagster"]
    assert "start dagster" in out.stdout


def test_idle_restarts_and_says_so():
    out = _restart("all", check='echo "idle: nothing a restart would kill (only safe kinds run: station-sync ×1)"')
    assert out.returncode == 0, out.stderr
    assert "  dagster: idle: nothing a restart would kill (only safe kinds run: station-sync ×1)" in out.stderr
    assert _stopped(out) == ["stop api", "stop dagster", "stop frontend"]


def test_other_services_and_a_stopped_dagster_are_not_checked():
    never = 'echo "the check ran" >&2; return 3'
    for args, alive in ((("api",), True), (("frontend",), True), (("dagster",), False)):
        out = _restart(*args, check=never, alive=alive)
        assert out.returncode == 0 and "the check ran" not in out.stderr, (args, out.stderr)


@pytest.mark.parametrize(("exits", "line", "rc"), [
    ("echo 'idle: nothing a restart would kill'; exit 0", "idle: nothing a restart would kill", 0),
    ("echo 'busy: 1 would be killed: landing 5 (APP-1, queued)'; exit 3", "busy: 1 would be killed: landing 5", 3),
    ("echo 'unknown: no dagster.yaml'; exit 4", "unknown: no dagster.yaml", 4),
    ("echo Traceback >&2; exit 1", "unknown: the check exited 1 (see ", 4),  # a crash is unknown, never idle
])
def test_the_checks_exit_is_its_verdict_and_anything_else_is_unknown(tmp_path, exits, line, rc):
    py = tmp_path / "python"
    py.write_text(f"#!/bin/bash\n[ \"$*\" = '-m pipeline.busy' ] || exit 9\n{exits}\n")
    py.chmod(0o755)
    env = tmp_path / "env"
    env.write_text("POSTGRES_DB=jsw\n")
    script = f"""
        . {STACK}
        PY={py} ENV_FILE={env} LOGS={tmp_path}/logs DAGSTER_HOME_DIR={tmp_path}/home
        rc=0; dagster_busy || rc=$?; echo "rc=$rc"
    """
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30,
                         env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"})
    first, last = out.stdout.splitlines()[0], out.stdout.splitlines()[-1]
    assert first.startswith(line) and last == f"rc={rc}", out
