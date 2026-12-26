"""Postgres comes back when Docker restarts, unless it was stopped on purpose: ``./stack start`` and ``restart`` (which an
update runs) set the running container's restart policy. The real functions, sourced; Docker is a fake that records."""

import subprocess
from pathlib import Path

import pytest

STACK = Path(__file__).resolve().parents[4] / "stack"
RUNNING = "jsw-postgres jsw-i9-postgres jsw-i12-postgres other-postgres jsw-i9-postgres-old"
SET = "docker update --restart unless-stopped"


def _bash(tmp_path, body: str, running: str = RUNNING) -> tuple[subprocess.CompletedProcess, list[str]]:
    calls = tmp_path / "calls"
    script = f"""
        . {STACK}
        docker() {{
          echo "docker $*" >>{calls}
          case $1 in ps) [ -z "{running}" ] || printf '%s\\n' {running} ;; update) return "${{UPDATE_RC:-0}}" ;; esac
        }}
        {body}
    """
    done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30,
                          env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"})
    return done, calls.read_text().splitlines() if calls.exists() else []


@pytest.mark.parametrize(("mode", "wanted"), [
    ("MODE=main", "jsw-postgres jsw-i9-postgres jsw-i12-postgres"),  # the running instances' too, never another app's
    ("MODE=instance NAME=jsw-i9", "jsw-i9-postgres"),
])
def test_the_running_containers_get_the_policy(tmp_path, mode, wanted):
    done, calls = _bash(tmp_path, f"{mode}; compose() {{ echo \"compose $*\" >>{tmp_path}/calls; }}; start_postgres")
    assert done.returncode == 0, done.stderr
    assert calls == ["compose up -d --wait --wait-timeout 60", "docker ps --format {{.Names}}", f"{SET} {wanted}"]


@pytest.mark.parametrize("mode", ["MODE=main", "MODE=instance NAME=jsw-i9"])
def test_none_running_is_nothing_to_do(tmp_path, mode):
    done, calls = _bash(tmp_path, f"{mode}; keep_postgres", running="")
    assert (done.returncode, calls) == (0, ["docker ps --format {{.Names}}"])


def test_a_refused_policy_is_said_and_stops_nothing(tmp_path):
    done, _ = _bash(tmp_path, "UPDATE_RC=1 MODE=main; keep_postgres")
    assert done.returncode == 0 and "won't come back by itself" in done.stderr


def test_a_restart_sets_it_as_an_update_does(tmp_path):
    done, calls = _bash(tmp_path, """
        load_env() { :; }; alive() { false; }; main_checkout_only() { :; }; dagster_busy() { echo idle; }; ready_xstate() { :; }
        stop_service() { :; }; start_svc() { :; }; wait_svc() { :; }
        main restart dagster""")
    assert done.returncode == 0, done.stderr
    assert calls[-1] == f"{SET} jsw-postgres jsw-i9-postgres jsw-i12-postgres"
