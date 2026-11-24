"""The event outbox's only writer (ControlFreak's ``emit``, copied at ada8bed and cut down).

``emit`` must be called **last** inside the transaction that made the change. On Postgres it
takes a transaction-scoped advisory lock first, so emitting transactions commit in id order
and a reader polling "after id N" never skips an event that became visible late. Never call
git, a subprocess or other slow I/O between ``emit`` and the commit.
"""

from django.db import connection

from .models import Event, Project

EVENT_LOCK_KEY = 0x6A737701  # "jsw" + 1


def _acquire_event_lock():
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [EVENT_LOCK_KEY])


def _project_id_for(subject):
    if isinstance(subject, Project):
        return subject.pk
    return getattr(subject, "project_id", None)


def emit(type: str, subject, payload: dict | None = None) -> Event:
    if not connection.in_atomic_block:
        raise RuntimeError("emit() requires an open transaction")
    _acquire_event_lock()
    return Event.objects.create(
        type=type,
        project_id=_project_id_for(subject),
        subject_type=subject.__class__.__name__,
        subject_id=subject.pk,
        payload=payload or {},
    )
