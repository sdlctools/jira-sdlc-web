"""The api starts while its database is down (backlog 1154, ``core/management/commands/runserver.py``): the real command in
a process of its own, and what counts as down."""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.contrib.staticfiles.management.commands.runserver import Command as StaticRunserver
from django.core.management import get_commands, load_command_class
from django.db import OperationalError

from core import database_down
from core.management.commands.runserver import SAID, Command

SERVER = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(url: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


# A server that answers every connection as Postgres refuses one: with the SQLSTATE it is given. A process of its own: libpq's
# ping keeps Python's lock while it waits, so a thread here would never get to answer it.
REFUSES = """
import socket, sys
server = socket.create_server(("127.0.0.1", 0))
print(server.getsockname()[1], flush=True)
said = b"SFATAL\\0VFATAL\\0C" + sys.argv[1].encode() + b"\\0Mrefused by the test\\0\\0"
while True:
    client, _ = server.accept()
    with client:
        while head := client.recv(8):  # a request to encrypt is answered "no"; then the startup message comes
            if head[4:] in (b"\\x04\\xd2\\x16\\x2f", b"\\x04\\xd2\\x16\\x30"):
                client.sendall(b"N")
                continue
            client.recv(4096)
            client.sendall(b"E" + (len(said) + 4).to_bytes(4, "big") + said)
            break
"""


@pytest.fixture
def postgres():
    """``postgres(code)``: the port of a server that refuses every connection with that SQLSTATE (``REFUSES``)."""
    servers = []

    def serve(code):
        servers.append(subprocess.Popen([sys.executable, "-c", REFUSES, code], stdout=subprocess.PIPE, text=True))
        return int(servers[-1].stdout.readline())

    yield serve
    for server in servers:
        server.kill()
        server.communicate()


def _start(tmp_path, port: int, database: int) -> subprocess.Popen:
    """The api as ``./stack`` starts it, on Postgres's settings, with a database at that port."""
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "server.settings_local", "DJANGO_SECRET_KEY": "the-tests", "DJANGO_DEBUG": "1",
           "POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": str(database), "POSTGRES_USER": "jsw", "POSTGRES_DB": "jsw",
           "POSTGRES_PASSWORD": "x", "JSW_ALLOWED_HOSTS": "127.0.0.1", "PYTHONDONTWRITEBYTECODE": "1"}
    with open(tmp_path / "log", "w") as log:
        return subprocess.Popen([sys.executable, "manage.py", "runserver", f"127.0.0.1:{port}", "--noreload"], cwd=SERVER, env=env,
                                stdout=log, stderr=log)


def test_it_starts_with_the_database_down_says_so_and_answers(tmp_path):
    port, nobody = _free_port(), _free_port()
    api = _start(tmp_path, port, nobody)
    try:
        for _ in range(300):
            try:
                assert _get(f"http://127.0.0.1:{port}/status/health/")[0] == 200
                break
            except urllib.error.URLError:
                assert api.poll() is None, (tmp_path / "log").read_text()
                time.sleep(0.1)
        code, said = _get(f"http://127.0.0.1:{port}/api/v1/projects/")
        assert (code, said["reason"]) == (503, "database_down")
    finally:
        api.kill()
        api.wait()
    log = (tmp_path / "log").read_text()
    assert log.count(SAID) == 1 and "Traceback" not in log.split(SAID)[0]


def test_a_database_that_refuses_the_app_still_stops_it(tmp_path, postgres):
    api = _start(tmp_path, _free_port(), postgres("28P01"))  # a wrong password
    assert api.wait(timeout=60) != 0
    log = (tmp_path / "log").read_text()
    assert "refused by the test" in log and SAID not in log


@pytest.mark.parametrize(("code", "down"), [
    ("57P03", True),  # starting up, shutting down, in recovery
    ("28P01", False), ("3D000", False), ("53300", False),  # a wrong password, no such database, too many connections
])
def test_down_is_a_database_that_takes_no_connections(monkeypatch, postgres, code, down):
    at = {"HOST": "127.0.0.1", "PORT": str(postgres(code)), "USER": "jsw", "NAME": "jsw"}
    monkeypatch.setattr(database_down, "connection", SimpleNamespace(vendor="postgresql", settings_dict=at))
    assert database_down.unreachable() is down
    at["PORT"] = str(_free_port())  # nobody there
    assert database_down.unreachable() is True


# --- the check of the migrations, one call at a time --------------------------------------------------


@pytest.fixture
def checked(monkeypatch):
    """The command, its database and what Django's own check answers in turn: an error to raise, or None."""

    def run(*answers, down=()):
        answers, down, calls = iter(answers), iter(down), []

        def check(self):
            calls.append(1)
            if (exc := next(answers)) is not None:
                raise exc

        monkeypatch.setattr(StaticRunserver, "check_migrations", check)
        monkeypatch.setattr(database_down, "unreachable", lambda: next(down))
        err = StringIO()
        try:
            Command(stdout=StringIO(), stderr=err, no_color=True).check_migrations()
        except Exception as exc:  # noqa: BLE001 - what reaches Django
            return len(calls), err.getvalue(), exc
        return len(calls), err.getvalue(), None

    return run


def test_only_a_database_that_is_down_is_passed_over(checked):
    gone, wrong, other = OperationalError("connection refused"), OperationalError("password"), ValueError("a bad migration")
    assert checked(None) == (1, "", None)
    assert checked(gone, down=[True]) == (1, SAID + "\n", None)
    assert checked(gone, None, down=[False]) == (2, "", None)  # back between the two: checked after all
    assert checked(wrong, wrong, down=[False]) == (2, "", wrong)
    assert checked(other) == (1, "", other)


@pytest.mark.django_db
def test_with_the_database_up_unapplied_migrations_are_still_said(monkeypatch):
    from django.db.migrations.recorder import MigrationRecorder

    monkeypatch.setattr(MigrationRecorder, "applied_migrations", lambda self: {})
    out = StringIO()
    Command(stdout=out, stderr=StringIO(), no_color=True).check_migrations()
    assert "unapplied migration(s)" in out.getvalue()


def test_manage_runs_this_one_with_the_static_files():
    assert get_commands()["runserver"] == "core"
    command = load_command_class("core", "runserver")
    assert isinstance(command, Command) and isinstance(command, StaticRunserver)
