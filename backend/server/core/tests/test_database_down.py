"""Every request that fails because the database is down is one 503 that says so and what to do (core/database_down.py)."""

from types import SimpleNamespace

import pytest
from django.conf import settings as django_settings
from django.db import OperationalError
from django.test import Client

from core import database_down, this_station


@pytest.fixture
def client(monkeypatch):
    database_down.start_command.cache_clear()
    monkeypatch.setattr(this_station, "repo_paths", lambda: {"workspace": "/home/u/my app", "jira-sdlc-web": "/x"})
    yield Client(raise_request_exception=False)
    database_down.start_command.cache_clear()


@pytest.fixture
def down(monkeypatch):
    def refused(*args, **kwargs):
        raise OperationalError("connection to server at 127.0.0.1, port 53190 failed: Connection refused")

    monkeypatch.setattr("django.db.backends.utils.CursorWrapper.execute", refused)
    monkeypatch.setattr(database_down, "connection", SimpleNamespace(connection=None, ensure_connection=refused))


START = "cd '/home/u/my app' && ./stack start"


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/api/v1/projects/", "/api/v1/events/?limit=1", "/api/v1/events/stream/", "/admin/login/"])
def test_a_page_that_reads_it_says_the_database_is_down(client, down, path):
    client.cookies[django_settings.SESSION_COOKIE_NAME] = "somebodys"  # the session itself is a read of it
    found = client.get(path)
    assert found.status_code == 503
    assert found.json() == {"error": f"the app's database is down; to start it: {START}", "reason": "database_down", "start": START}


@pytest.mark.django_db
def test_an_instance_names_its_own_start_and_another_computer_no_folder(client, down, settings):
    settings.JSW_INSTANCE = "9"
    assert client.get("/api/v1/projects/").json()["start"] == f"{START} --instance auto"
    away = client.get("/api/v1/projects/", REMOTE_ADDR="192.168.1.20", HTTP_AUTHORIZATION="Bearer x")
    assert (away.status_code, away.json()) == (503, {"error": "the app's database is down", "reason": "database_down"})


@pytest.mark.django_db
def test_health_still_answers(client, down):
    assert client.get("/status/health/").status_code == 200


@pytest.mark.django_db
def test_an_error_with_the_database_up_stays_an_error(client, monkeypatch):
    monkeypatch.setattr("core.events.filtered", lambda *a: 1 / 0)
    assert client.get("/api/v1/events/stream/").status_code == 500


def test_a_connection_that_broke_under_the_request_counts_and_is_closed(monkeypatch):
    closed = []
    monkeypatch.setattr(database_down, "connection", SimpleNamespace(
        connection=object(), is_usable=lambda: False, close=lambda: closed.append(True)))
    assert database_down.is_down() and closed == [True]
