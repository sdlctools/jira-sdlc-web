"""The app's database is down: said, once, instead of an error for every page (backlog item 1147).

With Postgres stopped (Docker restarted, ``./stack stop --infra``) every request that reads it fails wherever it first does:
the session, the front door, a view. ``DatabaseDown``, the outermost middleware, answers a 503 for each: from a view's
own database error, at once (Django's debug page of one would ask the database again for every query it shows, seconds each
where the container's address is gone); from a 500 of anything before a view, once the database, asked then, doesn't
answer. The 503: ``{error, reason: "database_down", start}``, ``start`` the command that
brings it back (to this computer only). An error with the database up stays a 500. The page shows it and waits (``frontend/src/api/databaseDown.ts``);
``jsw`` prints ``error``.

The api itself starts while it is down (``management/commands/runserver.py``, backlog 1154), asking ``unreachable``.
"""

from __future__ import annotations

import functools
import shlex

from django.db import DatabaseError, InterfaceError, OperationalError, connection
from django.http import JsonResponse
from psycopg import pq
from psycopg.conninfo import make_conninfo

from . import instance_guard, this_station
from .front_door import is_loopback

REASON = "database_down"


@functools.cache
def start_command() -> str:
    """What brings the database back, whole: the outermost checkout's ``./stack start``."""
    root = next(iter(this_station.repo_paths().values()))
    return f"cd {shlex.quote(root)} && ./stack start" + (" --instance auto" if instance_guard.is_instance() else "")


def is_down() -> bool:
    """Whether the database went away under this request (its connection broke), or doesn't answer now."""
    try:
        if connection.connection is not None and not connection.is_usable():
            connection.close()
            return True
        connection.ensure_connection()
    except (DatabaseError, InterfaceError):
        return True
    return False


def unreachable() -> bool:
    """Whether no database takes connections there at all: it is stopped, or starting or stopping (libpq's own ping, which
    ``pg_isready`` is). One that answers and refuses this app (a wrong password, no such database) isn't down: False."""
    if connection.vendor != "postgresql":
        return False
    at = connection.settings_dict
    where = make_conninfo(host=at["HOST"] or None, port=at["PORT"] or None, user=at["USER"] or None, dbname=at["NAME"],
                          connect_timeout=5)
    return pq.PGconn.ping(where.encode()) in (pq.Ping.REJECT, pq.Ping.NO_RESPONSE)


def said_down(request) -> JsonResponse:
    said = {"error": "the app's database is down", "reason": REASON}
    if is_loopback(request.META.get("REMOTE_ADDR")):  # a folder of this computer's: nobody else's to know
        said |= {"error": f"{said['error']}; to start it: {start_command()}", "start": start_command()}
    return JsonResponse(said, status=503)


class DatabaseDown:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        return said_down(request) if response.status_code == 500 and is_down() else response

    def process_exception(self, request, exc):
        # No connection after the error: making one is what failed.
        if isinstance(exc, (OperationalError, InterfaceError)) and (connection.connection is None or is_down()):
            return said_down(request)
        return None
