"""./stack's LAN bind (JSW-45): off by default, one of the machine's own addresses, only the API, never an instance."""

import subprocess
from pathlib import Path

import pytest

STACK = Path(__file__).resolve().parents[4] / "stack"


def _run(body: str, **env) -> subprocess.CompletedProcess:
    """Source ./stack (functions only), then run ``body``; this machine's addresses are 10.0.0.3 and fe80::3."""
    script = f"""
        . {STACK}
        machine_addresses() {{ printf '%s\\n' 127.0.0.1 10.0.0.3 fe80::3; }}
        API_PORT=8590 SERVICES="api dagster frontend" BIND=127.0.0.1 HOST=127.0.0.1
        {body}
    """
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30,
                          env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", **env})


def test_off_by_default_only_the_three_services():
    out = _run('LAN=""; services; echo "bind=$(svc_bind api-lan)"')
    assert out.stdout.split("\n")[0] == "api dagster frontend" and "bind=\n" in out.stdout


def test_on_the_api_has_a_second_listener_on_the_lan_address_and_nothing_else_does():
    out = _run('LAN=10.0.0.3; services; for s in api api-lan dagster frontend; do '
               'echo "$s $(svc_bind $s) $(svc_port $s)"; done; svc_url api-lan')
    lines = out.stdout.splitlines()
    assert lines[0] == "api api-lan dagster frontend"
    assert lines[1:5] == ["api 127.0.0.1 8590", "api-lan 10.0.0.3 8590", "dagster 127.0.0.1 8690", "frontend 127.0.0.1 8790"]
    # Its wait expects the front door's 401: from the machine itself its own LAN address isn't loopback.
    assert lines[5] == "http://10.0.0.3:8590/status/health/ 401"


def test_an_ipv6_address_is_bracketed():
    out = _run('LAN=fe80::3; addr_port "$LAN" 8590; svc_url api-lan')
    assert out.stdout.splitlines() == ["[fe80::3]:8590", "http://[fe80::3]:8590/status/health/ 401"]


@pytest.mark.parametrize("address", ["10.0.0.3", "fe80::3"])
def test_the_machines_own_address_is_accepted(address):
    out = _run(f'LAN={address}; check_lan_bind')
    assert out.returncode == 0, out.stderr
    assert "the api also listens on" in out.stderr and "docs/stations.md" in out.stderr


@pytest.mark.parametrize(("address", "said"), [
    ("0.0.0.0", "never a wildcard or loopback"),
    ("::", "never a wildcard or loopback"),
    ("127.0.0.1", "never a wildcard or loopback"),
    ("::1", "never a wildcard or loopback"),
    ("203.0.113.9", "isn't one of this machine's addresses (10.0.0.3,127.0.0.1,fe80::3)"),
    ("pc2.lan", "must be an IP address"),
    ("10.0.0.3;rm", "must be an IP address"),
])
def test_start_refuses_an_address_that_isnt_the_machines_own(address, said):
    out = _run(f"LAN='{address}'; check_lan_bind")
    assert out.returncode == 2 and said in out.stderr, out.stderr


def test_the_setting_is_read_from_the_env_file(tmp_path):
    env = tmp_path / ".env.local"
    env.write_text("POSTGRES_PORT=53190\n# JSW_LAN_BIND=10.0.0.9\nJSW_LAN_BIND=10.0.0.3\n")
    out = _run(f'ENV_FILE={env}; env_get JSW_LAN_BIND')
    assert out.stdout.strip() == "10.0.0.3"
    env.write_text("POSTGRES_PORT=53190\n# JSW_LAN_BIND=10.0.0.3\n")
    assert _run(f'ENV_FILE={env}; env_get JSW_LAN_BIND').stdout.strip() == ""


def test_an_instance_never_binds_off_loopback(tmp_path):
    home = tmp_path / "i70"   # an issue's N (ISSUE_RANGE 64-127, stack contract 3)
    home.mkdir()
    out = _run('LAN=10.0.0.3; use_instance 70; echo "lan=[$LAN]"; services',
               STACK_INSTANCE_HOME=str(home), STACK_MAIN_CHECKOUT=str(tmp_path), HOME=str(tmp_path))
    assert out.returncode == 0, out.stderr
    assert "lan=[]" in out.stdout and "api dagster frontend" in out.stdout


def test_the_example_env_file_documents_it_commented_out():
    text = (STACK.parent / "backend" / ".env.local.example").read_text()
    assert "# JSW_LAN_BIND=" in text and "\nJSW_LAN_BIND=" not in text
