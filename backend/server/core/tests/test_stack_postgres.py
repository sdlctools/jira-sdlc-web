"""The app's Postgres and ``./stack``: it comes back when Docker restarts, unless it was stopped on purpose (``start`` and
``restart``, which an update runs, set the running container's restart policy); a new one is ready only once its real server
answers; and ``start`` never makes one that runs anew (backlog 1076). The real functions, sourced; Docker is a fake that
records."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
STACK = ROOT / "stack"
RUNNING = "jsw-postgres jsw-i9-postgres jsw-i12-postgres other-postgres jsw-i9-postgres-old"
SET = "docker update --restart unless-stopped"
STATE = "compose ps --all --format {{.State}} postgres"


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
    assert calls == [STATE, "compose up -d --wait --wait-timeout 60", "docker ps --format {{.Names}}", f"{SET} {wanted}"]


@pytest.mark.parametrize(("state", "anew"), [
    ("echo running", False), ("echo restarting", False), ("echo paused", False),
    ("echo something new", False), ("return 1", False),  # what isn't known to have stopped is left as it is
    (":", True), ("echo exited", True), ("echo created", True), ("echo dead", True),
])
def test_start_never_makes_a_running_database_anew(tmp_path, state, anew):
    """Compose would, for any change of its file: the health check's own change reaches a database that runs."""
    done, calls = _bash(tmp_path, f"""
        MODE=main; compose() {{ echo "compose $*" >>{tmp_path}/calls; [ "$1" != ps ] || {state}; }}; start_postgres""")
    assert done.returncode == 0, done.stderr
    assert calls[:2] == [STATE, "compose up -d --wait --wait-timeout 60" + ("" if anew else " --no-recreate")]


@pytest.mark.parametrize("path", ["ops/docker-compose.yml", "stack.d/compose.instance.yml", ".github/workflows/ci.yml", "stack"])
def test_every_check_asks_over_tcp(path):
    """The image's temporary server, which sets a new volume up and is then stopped, answers on the socket only."""
    checks = re.findall(r"pg_isready[^\"\n]*", re.sub(r"(?m)^\s*#.*$", "", (ROOT / path).read_text()))
    assert checks and all("-h 127.0.0.1" in check for check in checks), checks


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
