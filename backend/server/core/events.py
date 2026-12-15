"""The event outbox: its only writer, ``emit`` (ControlFreak's, copied at ada8bed and cut down), and its readers'
filters and wake-up (JSW-42). The types, their subjects and payloads are a contract: ``docs/events.md``, versioned by
``EVENTS_VERSION`` (a test fails when a type is emitted that it doesn't list).

``emit`` must be called **last** inside the transaction that made the change. On Postgres it takes a
transaction-scoped advisory lock first, so emitting transactions commit in id order and a reader polling "after id
N" never skips an event that became visible late. Never call git, a subprocess or other slow I/O between ``emit``
and the commit.

**The wait is pushed.** On Postgres ``emit`` also sends ``NOTIFY jsw_events, '<id>'`` in its transaction, delivered
at commit (never for a transaction that rolls back). A reader waiting for events (``events/?wait=``, the streams in
``core.stream_views``) holds a ``Listener``: ``LISTEN jsw_events`` on a psycopg connection of its own, which wakes it
when any process (the API, Dagster's runs) commits one. It reads the table again on waking and at least every few
seconds besides, so a notification lost (a dropped connection) only delays it. On SQLite (the local tests) there is
no LISTEN: it reads the table again every ``POLL_S``.
"""

from __future__ import annotations

import logging
import time

from django.db import connection
from django.db.models import Q, QuerySet

from .models import Event, Project

log = logging.getLogger(__name__)

EVENT_LOCK_KEY = 0x6A737701  # "jsw" + 1
# The plugin's jsw.sh parses it (JSW_EVENTS): ``contract: jsw-api``, skills/_shared/contracts/jsw-api.txt.
EVENTS_VERSION = 1  # docs/events.md's: a type renamed or removed, or a payload key, is a new version
CHANNEL = "jsw_events"
POLL_S = 0.25  # without LISTEN (SQLite), how often a waiting reader reads the table again
RECHECK_S = 5.0  # with LISTEN, the longest a reader waits without reading the table again


def _acquire_event_lock():
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [EVENT_LOCK_KEY])


def _project_id_for(subject):
    """The project an event belongs to: the subject, its own project, or its instance's (an op) or run's (an ask)."""
    if isinstance(subject, Project):
        return subject.pk
    if (found := getattr(subject, "project_id", None)) is not None:
        return found
    if getattr(subject, "instance_id", None):
        return subject.instance.project_id
    if getattr(subject, "setup_run_id", None):
        return subject.setup_run.project_id
    return None


def _issue_key_for(subject, payload: dict) -> str:
    """The issue an event is about (``events/?issue=``): its subject's own ``issue_key`` (a run, an instance, a landing,
    a resolution, a grant, a tool rule), its instance's (an op), its run's (an ask), else the payload's ``key``."""
    key = getattr(subject, "issue_key", "") or ""
    if not key and getattr(subject, "instance_id", None):
        key = getattr(subject.instance, "issue_key", "") or ""
    if not key and getattr(subject, "setup_run_id", None):
        key = subject.setup_run.issue_key or ""
    if not key and isinstance(payload.get("key"), str):
        key = payload["key"]
    return key[:40]


def emit(type: str, subject, payload: dict | None = None) -> Event:
    if not connection.in_atomic_block:
        raise RuntimeError("emit() requires an open transaction")
    payload = payload or {}
    # Before the lock: they may read the subject's instance or run.
    issue_key, project_id = _issue_key_for(subject, payload), _project_id_for(subject)
    _acquire_event_lock()
    event = Event.objects.create(
        type=type,
        project_id=project_id,
        issue_key=issue_key,
        subject_type=subject.__class__.__name__,
        subject_id=subject.pk,
        payload=payload,
    )
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_notify(%s, %s)", [CHANNEL, str(event.pk)])
    return event


# --- reading ---------------------------------------------------------------------------------------------------------


class BadFilter(ValueError):
    """A reader's filter that can't be read: ``field`` names the query parameter."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


def is_sync(type_: str) -> bool:
    """A sync's heartbeat (``project.*_synced``): about 90% of the outbox, hidden unless ``include=sync``."""
    return type_.startswith("project.") and type_.endswith("_synced")


SYNC_Q = Q(type__startswith="project.", type__endswith="_synced")
# A live run's activity (JSW-47): one per beat per live run, hidden unless ``include=activity``, so a reader of
# ``run.*`` (``jsw wait``) wakes on a run's changes of state, not on each of its beats.
ACTIVITY_TYPES = ("run.activity", "setup_run.activity")
ACTIVITY_Q = Q(type__in=ACTIVITY_TYPES)
INCLUDES = ("sync", "activity")


def is_activity(type_: str) -> bool:
    return type_ in ACTIVITY_TYPES


def cursor_of(raw, field: str = "after") -> int | None:
    """A non-negative event id from a query parameter (or a ``Last-Event-ID`` header); None when absent."""
    if raw is None or raw == "":
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise BadFilter(field, "must be a non-negative integer") from None
    if value < 0:
        raise BadFilter(field, "must be a non-negative integer")
    return value


def filtered(params, qs: QuerySet | None = None) -> QuerySet:
    """The events a reader asked for, in id order, by its query parameters (all optional):

    - ``project=<slug>``; ``issue=<KEY>``; ``subject=<Type>:<id>`` (``Run:12``);
    - ``types=`` a comma list, each a type (``run.finished``) or a prefix (``run.*``: every ``run.`` type);
    - ``include=sync``: also the syncs' heartbeats (``project.*_synced``), hidden otherwise; ``include=activity``: also
      the live runs' activity (``run.activity``, ``setup_run.activity``, JSW-47), hidden otherwise; both: ``sync,activity``.

    The cursor (``after``) is the caller's: the streams take it from ``Last-Event-ID`` too.
    """
    qs = (Event.objects.all() if qs is None else qs).select_related("project").order_by("id")
    if params.get("project"):
        qs = qs.filter(project__slug=params["project"])
    if params.get("issue"):
        qs = qs.filter(issue_key=params["issue"])
    if params.get("subject"):
        kind, _, raw_id = str(params["subject"]).partition(":")
        if not kind or not raw_id.isdigit():
            raise BadFilter("subject", "must be <Type>:<id>, as Run:12")
        qs = qs.filter(subject_type=kind, subject_id=int(raw_id))
    if params.get("types"):
        wanted = Q()
        for name in (t.strip() for t in str(params["types"]).split(",")):
            if not name:
                continue
            if name.endswith(".*"):
                wanted |= Q(type__startswith=name[:-1])
            elif "*" in name:
                raise BadFilter("types", "a prefix ends with .* (run.*)")
            else:
                wanted |= Q(type=name)
        if not wanted:
            raise BadFilter("types", "name at least one type or prefix")
        qs = qs.filter(wanted)
    include = {v.strip() for v in str(params.get("include") or "").split(",") if v.strip()}
    if include - set(INCLUDES):
        raise BadFilter("include", "the values are sync and activity")
    if "sync" not in include:
        qs = qs.exclude(SYNC_Q)
    if "activity" not in include:
        qs = qs.exclude(ACTIVITY_Q)
    return qs


def latest_id() -> int:
    """The newest event's id (0 with none): where a stream asked for from now starts."""
    return Event.objects.order_by("-id").values_list("id", flat=True).first() or 0


class Listener:
    """``LISTEN jsw_events`` on a psycopg connection of its own, for one waiting reader (a context manager).

    ``wait(timeout)`` returns once an event was committed, or after ``timeout``, and never later than ``RECHECK_S``:
    the reader then reads the table again and checks its own deadline. Without Postgres, or when the connection can't
    be made or breaks, it sleeps ``POLL_S`` instead.
    """

    def __init__(self):
        self.conn = None

    def __enter__(self) -> Listener:
        if connection.vendor != "postgresql":
            return self
        try:
            import psycopg

            params = connection.get_connection_params()
            params.pop("cursor_factory", None)
            params.pop("context", None)
            self.conn = psycopg.connect(**params, autocommit=True)
            self.conn.execute(f"LISTEN {CHANNEL}")
        except Exception as exc:  # noqa: BLE001 - a reader falls back to reading the table
            log.warning("events: LISTEN %s failed, reading the table every %ss: %s", CHANNEL, POLL_S, exc)
            self.close()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @property
    def listening(self) -> bool:
        return self.conn is not None

    def close(self) -> None:
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:  # noqa: BLE001
                pass
            self.conn = None

    def wait(self, timeout: float) -> None:
        if timeout <= 0:
            return
        if self.conn is None:
            time.sleep(min(POLL_S, timeout))
            return
        try:
            # Every notification queued meanwhile is drained: one read of the table covers them all.
            for _ in self.conn.notifies(timeout=min(RECHECK_S, timeout), stop_after=1):
                pass
            for _ in self.conn.notifies(timeout=0):
                pass
        except Exception as exc:  # noqa: BLE001 - the connection broke: fall back to reading the table
            log.warning("events: LISTEN connection lost, reading the table every %ss: %s", POLL_S, exc)
            self.close()
