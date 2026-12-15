"""An instance's app never writes to the real world (JSW-126, JSW-29 before it).

An instance (``./stack start --instance N``) runs the app on a copy of the main database: a copy to look at and QA,
not a second control plane. That copy sees every real issue, worktree and PR this station has, and the paths in it
are real, so anything it did outside its own database would act on the real thing (JSW-119's QA instance started a
reviewer run that approved the real heads; JSW-125's still-running Dagster took a real story's lock). One rule, with
no "is it my own?" exception: in instance mode every write outside the instance's own database is refused,

- to GitHub (reviews, PRs, merges, ``jsw/*`` records), to Jira (comments, transitions, issues), git pushes and
  ``repos.sh`` cuts, advances and lands, a project's checkout (its ``.jst/``, a statuscheck's fetch), the machine's
  credential profiles, ``./stack`` on an instance, a playground's worktree;
- queuing, starting, revising, cancelling or answering any skill run (executor, reviewer, QA, assigner, convert,
  resolution, handover, a job's), a story's actions, a playground's chat turn: the instance's own issue included.

Each call site asks one predicate, ``refusal(what, key=…)`` (or ``refuse``, which raises ``InstanceRefused``: a 403
``{error, reason: "instance", station, link}``). Its words name the station and link the place the real action lives:
the issue's page in the main app on the station that owns it (``link``), else the main app.

**How the app knows it is an instance**: ``settings.JSW_INSTANCE``, which only ``./stack`` writes, into the
instance's own env file (``write_instance_env``); its main mode unsets it, and ``settings_local`` refuses it in
``backend/.env.local``, so the main app can't be mistaken for an instance. Absent: the main app, and nothing here
refuses anything. The station's name (``JSW_STATION_NAME``, else the host's) and the main app's address
(``JSW_MAIN_URL``) come from the same env file, written from the main checkout's settings: never from the copied
database.

**Its Dagster only syncs** (``pipeline/definitions.py``): the acting jobs and their sensor aren't defined on an
instance at all, and a sync queues nothing there (``stories.after_read``).

What stays allowed: the reads, the syncs (read-only on git, Jira and the transcripts; they write the instance's own
database) and the DB-only writes the instance needs to be usable (signing in and out, worker profiles, teams, the
backlog's rows, Django's admin): ``core/tests/test_instance_guard.py``'s route inventory names each.
"""

from __future__ import annotations

import socket

from django.conf import settings
from rest_framework.exceptions import PermissionDenied


class InstanceRefused(PermissionDenied):
    """A write an instance's app doesn't do (403): ``{"error": <why>, "reason": "instance", "station", "link"}``."""

    def __init__(self, why: str, link: str = ""):
        super().__init__({"error": why, "reason": "instance", "station": station_name(), "link": link or main_url()})
        self.why = why

    def __str__(self) -> str:
        return self.why


def instance() -> str | None:
    """The instance this app is (``JSW_INSTANCE``), or None for the main app."""
    value = getattr(settings, "JSW_INSTANCE", None)
    if value is None:
        return None
    return str(value).strip() or None


def is_instance() -> bool:
    return instance() is not None


def station_name() -> str:
    """This station's name (this machine's): ``JSW_STATION_NAME``, else the host's. An instance has it from its env
    file, the main checkout's own setting."""
    return (getattr(settings, "JSW_STATION_NAME", "") or "").strip() or socket.gethostname().split(".", 1)[0] \
        or "this station"


def main_url() -> str:
    """The main app's UI on this station (``JSW_MAIN_URL``), no trailing slash."""
    return (getattr(settings, "JSW_MAIN_URL", "") or "").strip().rstrip("/")


def link(key: str = "", path: str = "") -> str:
    """Where the real action lives: issue ``key``'s page in the main app on the station that owns it (a station the
    hub copies it from, when the copied database names one with a web address), else on this station's main app;
    without a key, ``path`` (``/projects/<slug>/setup``, …) in this station's main app."""
    if key:
        from .models import StationRun

        copy = (StationRun.objects.filter(issue_key=key).exclude(station__web_url="").select_related("station")
                .order_by("-copied_at").first())
        if copy is not None:
            return f"{copy.station.web_url.rstrip('/')}/issues/{key}"
        return f"{main_url()}/issues/{key}"
    return f"{main_url()}{path}"


def refusal(what: str, *, key: str = "", path: str = "") -> str:
    """Why this app doesn't ``what`` ("" on the main app): an instance never writes to the real world."""
    n = instance()
    if n is None:
        return ""
    return (f"instance {n} on {station_name()} is a copy to look at and QA, and never writes to the real world, so it "
            f"doesn't {what}: do it in the main app ({link(key, path)})")


def refuse(what: str, *, key: str = "", path: str = "") -> None:
    """Raise :class:`InstanceRefused` on an instance (``refusal``'s words, its link in the body)."""
    if why := refusal(what, key=key, path=path):
        raise InstanceRefused(why, link(key, path))


def payload() -> dict:
    """What the UI reads (the session, ``auth_views.session_payload``): ``{instance: N | null, station, main_url}``:
    the banner names the station and links the main app."""
    return {"instance": instance(), "station": station_name(), "main_url": main_url() if is_instance() else ""}
