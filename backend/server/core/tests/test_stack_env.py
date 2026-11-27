"""./stack's write_instance_env (JSW-30): an instance's env file keeps its secrets, or the step fails."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

STACK = Path(__file__).resolve().parents[4] / "stack"

SECRETS = "POSTGRES_PASSWORD=pw-kept\nDJANGO_SECRET_KEY=key-kept\n"
OLD_FILE = (
    "# jira-sdlc-web instance 7, written by ./stack. Kept until ./stack teardown.\n"
    "POSTGRES_HOST=10.231.7.20\n"
    "JSW_ALLOWED_HOSTS=10.231.7.1\n" + SECRETS + "JSW_API_URL=http://10.231.7.1:8590/api/v1\n"
)


def _write_env(home: Path, env_file: Path | None = None):
    """Source ./stack (functions only) and run its env-file step for instance 7 in `home`."""
    script = f"""
        . {STACK}
        N=7 H={home} ENV_FILE={env_file or home / "env"} PY={sys.executable}
        LOGS=$H/logs RUN=$H/run DAGSTER_HOME_DIR=$H/dagster PG_IP=10.231.7.20
        HOST=i7.localhost BIND=127.0.0.1 API_PORT=23018 DAGSTER_PORT=23019 FRONTEND_PORT=23020
        step "Write the instance's env file" write_instance_env
    """
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30)


def _leftovers(home: Path):
    return sorted(p.name for p in home.glob(".env.*"))


def test_a_fresh_file_then_present(tmp_path):
    first = _write_env(tmp_path)
    assert first.returncode == 0, first.stderr
    text = (tmp_path / "env").read_text()
    assert "POSTGRES_PASSWORD=" in text and "DJANGO_SECRET_KEY=" in text
    assert "JSW_ALLOWED_HOSTS=i7.localhost" in text
    assert oct((tmp_path / "env").stat().st_mode & 0o777) == "0o600"
    again = _write_env(tmp_path)
    assert again.returncode == 0 and "  present" in again.stderr
    assert (tmp_path / "env").read_text() == text


def test_the_addresses_rewritten_the_secrets_kept(tmp_path):
    (tmp_path / "env").write_text(OLD_FILE)
    out = _write_env(tmp_path)
    assert out.returncode == 0, out.stderr
    text = (tmp_path / "env").read_text()
    assert SECRETS in text and "POSTGRES_HOST=10.231.7.20" in text
    assert "10.231.7.1" not in text and "JSW_ALLOWED_HOSTS=i7.localhost" in text
    assert "addresses rewritten (secrets kept)" in out.stderr
    assert _leftovers(tmp_path) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
def test_an_unreadable_file_fails_the_step_and_stays(tmp_path):
    env = tmp_path / "env"
    env.write_text(OLD_FILE)
    env.chmod(0)
    try:
        out = _write_env(tmp_path)
    finally:
        env.chmod(0o600)
    assert out.returncode != 0
    assert "::step-failed::Write the instance's env file" in out.stderr
    assert "can't read" in out.stderr
    assert "secrets kept" not in out.stderr
    assert env.read_text() == OLD_FILE
    assert _leftovers(tmp_path) == []


def test_a_step_that_dies_after_mktemp_leaves_no_temp_file(tmp_path):
    # The env file's directory is missing: the new file is written in the home, then its mv fails
    # (an errexit, not one of the step's own refusals), so only the EXIT trap removes it.
    out = _write_env(tmp_path, env_file=tmp_path / "missing" / "env")
    assert out.returncode != 0
    assert "::step-failed::Write the instance's env file" in out.stderr
    assert not (tmp_path / "missing").exists()
    assert _leftovers(tmp_path) == []


def test_a_file_without_a_secret_is_refused(tmp_path):
    env = tmp_path / "env"
    broken = OLD_FILE.replace("DJANGO_SECRET_KEY=key-kept\n", "")
    env.write_text(broken)
    out = _write_env(tmp_path)
    assert out.returncode != 0
    assert "would have no DJANGO_SECRET_KEY" in out.stderr
    assert env.read_text() == broken
    assert _leftovers(tmp_path) == []
