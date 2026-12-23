"""The station sync (JSW-46, stations N1): this hub's read-only copies of each station's work, pulled by cursor.

**One writer per row.** A station owns its rows; this module is the only code on the hub that writes a copy of one
(``StationEvent``, ``StationRun``): ``models.copy_writer`` is held only here, and any other write of a copy raises
``CopyRefused`` (the admin lists them read only; no endpoint writes one). Acting on a station's run is a command to
that station (N3), never a write here.

**The pull** (``pull``, one Dagster ``station_sync`` run per station at a time, ``pipeline/stations.py``): with the
station's token (``core.stations``: its file, never logged), the handshake first (``status/version/``: a mismatch stops
the pull), then in a loop, for ``JSW_STATION_PULL_S``:

1. ``GET events/?after=<cursor>&limit=100&wait=<JSW_STATION_WAIT_S>``: the station's outbox after the cursor, its
   heartbeats and its runs' activity left out (the outbox's default). A page with ``next`` is read on with no wait.
   The station's own copy announcements (``ECHO_TYPES``) are skipped, the cursor moved past them: two apps reading
   each other never echo.
2. The runs the page names (``run.*`` / ``setup_run.*`` by their ``Run`` subject, ``ask.*`` by ``payload.run``, as
   ``jsw wait`` reads them), each once: ``GET runs/<id>/``. No answer for one, and the page isn't stored: it is read
   again, so a run's copy never misses its last change.
3. **One transaction**: each event's copy (unique (station, origin id), so a replay can't double one), each run's copy
   replaced from its fresh read (the global id is (station, run id)), and the cursor moved to the page's last id. A
   restart resumes from the cursor, with nothing lost or doubled.

**Offline, stale, stopped.** No answer (or a 5xx) is the station offline: its reason on the row (``pull_error``), and
the pull tries again after ``RETRY_S``; once it has had no answer for ``JSW_STATION_STALE_S`` it is marked stale
(``stale_since``), and the first answer after it clears that and catches up from the cursor. A 401 or 403, an expired
token, a missing token file or a version mismatch **stops** the pull (``pull_stopped``, its reason): it doesn't retry
in a loop; a re-pair, or a check that reads the station cleanly, clears it (``core.stations``).

Hub events (``docs/events.md``): ``station.events_copied`` (a page stored), ``station.run_copied`` (a run's copy, its
subject the ``StationRun``), ``station.pull_state`` (``stale``, ``stopped``, ``pulling`` again). None carries a token.
"""

from __future__ import annotations

import logging
import time
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.debug import sensitive_variables

from . import stations
from .events import EVENTS_VERSION, emit
from .models import Project, Station, StationEvent, StationRun, copy_writer
from .version import API_VERSION

log = logging.getLogger(__name__)

PAGE = 100
RETRY_S = 10.0
# A station's own copies of its stations' work: never copied again, or two hubs that read each other (or an app paired
# with itself) would echo each page back and forth for ever. The cursor still moves past them.
ECHO_TYPES = frozenset({"station.events_copied", "station.run_copied", "station.pull_state"})


class Stop(Exception):
    """The pull stops, with its reason: the token, a version mismatch, a read the station refuses."""


class Offline(Exception):
    """No answer this time: the pull tries again."""


def _int(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _time(value):
    return parse_datetime(value) if isinstance(value, str) else None


def _float(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def run_of(event: dict) -> int | None:
    """The station's run an event names: a run's by its ``Run`` subject, an ask's by ``payload.run``; else None."""
    kind = str(event.get("type") or "")
    if kind.startswith(("run.", "setup_run.")) and event.get("subject_type") == "Run":
        return _int(event.get("subject_id"))
    if kind.startswith("ask."):
        found = event.get("payload")
        return _int(found.get("run")) if isinstance(found, dict) else None
    return None


# --- reading the station -------------------------------------------------------------------------------------------


@sensitive_variables("token")
def _token(station: Station) -> str:
    token = stations._read_token(station)
    if token is None:
        raise Stop(f"no token file for {station.name} on this hub: re-pair it")
    return token


def _refused(status: int, error: str, what: str) -> Stop:
    if status == 401:
        return Stop(f"the station refused its token ({error or '401'}): re-pair it")
    return Stop(f"the station refused {what} ({error or status}): re-pair it with a station session's code")


@sensitive_variables("token")
def handshake(station: Station, token: str) -> None:
    """``status/version/``, as ``jsw`` checks it: a mismatch with this hub's stops the pull."""
    status, version, error = stations.ask(station, "/status/version/", token)
    if status is None:
        raise Offline(error)
    if status in (401, 403):
        raise _refused(status, error, "the handshake")
    if status != 200 or not isinstance(version, dict):
        raise Offline(f"status/version/ answered {status}")
    api, events = _int(version.get("api")), _int(version.get("events"))
    if (api, events) != (API_VERSION, EVENTS_VERSION):
        raise Stop(f"{stations.MISMATCH}the station speaks api {api} and events {events}, this hub api {API_VERSION} "
                   f"and events {EVENTS_VERSION}: update the older one")


@sensitive_variables("token")
def read_page(station: Station, token: str, wait: int) -> tuple[list[dict], bool, int]:
    """The events after the cursor (at most ``PAGE``) to copy, in id order (``ECHO_TYPES`` left out), whether the
    station has more, and the page's last id (the cursor's next place, ``station.cursor`` for an empty page)."""
    path = f"/api/v1/events/?after={station.cursor}&limit={PAGE}&wait={wait}"
    status, page, error = stations.ask(station, path, token, timeout=wait + stations.TIMEOUT_S)
    if status is None:
        raise Offline(error)
    if status in (401, 403):
        raise _refused(status, error, "the outbox read")
    if status >= 500:
        raise Offline(f"events/ answered {status}")
    if status != 200 or not isinstance(page, dict) or not isinstance(page.get("results"), list):
        raise Stop(f"events/ answered {status}{': ' + error if error else ''}: not an outbox page")
    found = sorted((e for e in page["results"] if isinstance(e, dict) and (_int(e.get("id")) or 0) > station.cursor),
                   key=lambda e: e["id"])
    last = found[-1]["id"] if found else station.cursor
    return [e for e in found if e.get("type") not in ECHO_TYPES], bool(page.get("next")), last


@sensitive_variables("token")
def read_runs(station: Station, token: str, ids: list[int]) -> dict[int, dict | None]:
    """Each run's ``runs/<id>/`` (None: the station has no such run). No answer for any is the page not stored."""
    found: dict[int, dict | None] = {}
    for run_id in ids:
        status, run, error = stations.ask(station, f"/api/v1/runs/{run_id}/", token)
        if status is None:
            raise Offline(error)
        if status in (401, 403):
            raise _refused(status, error, f"run {run_id}'s read")
        if status == 404:
            found[run_id] = None
        elif status == 200 and isinstance(run, dict):
            found[run_id] = run
        else:
            raise Offline(f"runs/{run_id}/ answered {status}")
    return found


# --- the copies ------------------------------------------------------------------------------------------------------


def _hub_project(slug: str, key: str) -> Project | None:
    """This hub's project for a station's run: by the station's slug, else as the issue view finds the key's."""
    if slug and (project := Project.objects.filter(slug=slug).first()) is not None:
        return project
    if key:
        from .issue_work import project_of

        return project_of(key)
    return None


def _asks(run: dict) -> list[dict]:
    """Its cards as the hub shows them: kind, status, the tool, the questions' text (a permission's description)."""
    shown = []
    for ask in run.get("asks") if isinstance(run.get("asks"), list) else []:
        if not isinstance(ask, dict):
            continue
        questions = ask.get("questions") if isinstance(ask.get("questions"), list) else []
        text = [str(q.get("question"))[:500] for q in questions if isinstance(q, dict) and q.get("question")]
        given = ask.get("input") if isinstance(ask.get("input"), dict) else {}
        if not text and ask.get("kind") == "permission" and isinstance(given.get("description"), str):
            text = [given["description"][:500]]
        shown.append({"id": _int(ask.get("id")), "kind": str(ask.get("kind") or ""), "status": str(ask.get("status") or ""),
                      "tool_name": str(ask.get("tool_name") or "")[:100], "questions": text,
                      "created": ask.get("created") if isinstance(ask.get("created"), str) else None})
    return shown


def copy_fields(run: dict, project_slug: str) -> dict:
    """A run's copy, from its ``runs/<id>/`` answer."""
    profile = run.get("profile") if isinstance(run.get("profile"), dict) else {}
    asks = _asks(run)
    status = str(run.get("status") or "")[:20]
    keys = run.get("issue_keys") if isinstance(run.get("issue_keys"), list) else []
    prs = run.get("prs") if isinstance(run.get("prs"), list) else []
    return {
        "project_slug": project_slug[:80], "kind": str(run.get("kind") or "")[:20],
        "issue_key": str(run.get("issue_key") or "")[:40], "issue_keys": [str(k)[:40] for k in keys][:50],
        "status": status, "outcome": str(run.get("outcome") or "")[:20],
        "requested_by": str(run.get("requested_by") or "")[:40], "profile": str(profile.get("name") or "")[:40],
        "model": str(run.get("model") or "")[:100], "effort": str(run.get("effort") or "")[:10],
        "team": str(run.get("team") or "")[:40],  # JSW-61: its team's name on the station (a station from before: "")
        "cost_usd": _float(run.get("session_cost_usd", run.get("cost_usd"))), "own_cost_usd": _float(run.get("own_cost_usd")),
        "pr_url": str(run.get("pr_url") or "")[:300], "prs": [p for p in prs if isinstance(p, dict)][:50],
        "report": str(run.get("report") or ""), "error": str(run.get("error") or ""), "asks": asks,
        "waiting": sum(1 for a in asks if a["status"] == "pending") if status == "running" else 0,
        "activity": run.get("activity") if isinstance(run.get("activity"), dict) else {},
        "limit": run.get("limit") if isinstance(run.get("limit"), dict) else None,
        "summary": run.get("summary") if isinstance(run.get("summary"), dict) else None,  # JSW-58
        "created": _time(run.get("created")), "started": _time(run.get("started")),
        "finished": _time(run.get("finished")), "last_line_at": _time(run.get("last_line_at")),
    }


def _copy_run(station: Station, run_id: int, run: dict, project_slug: str, now) -> StationRun:
    fields = copy_fields(run, project_slug)
    copy = StationRun.objects.filter(station=station, origin_id=run_id).first()
    if copy is None:
        copy = StationRun(station=station, origin_id=run_id)
    elif not fields["project_slug"]:
        fields["project_slug"] = copy.project_slug  # an event that named no project: keep the one known
    fields["project"] = _hub_project(fields["project_slug"], fields["issue_key"] or next(iter(fields["issue_keys"]), ""))
    for name, value in fields.items():
        setattr(copy, name, value)
    copy.copied_at = now
    copy.save()
    return copy


def store(station_id: int, cursor: int, results: list[dict], runs: dict[int, dict | None], last: int | None = None) -> dict:
    """One page, in one transaction: the events' copies, the runs' copies and the cursor (to ``last``, the page's last
    id, else its last copied event's). Nothing is stored when the cursor moved meanwhile (another pull got there
    first)."""
    now = timezone.now()
    slugs: dict[int, str] = {}
    for event in results:
        if (run_id := run_of(event)) is not None and event.get("project_slug"):
            slugs[run_id] = str(event["project_slug"])
    with transaction.atomic(), copy_writer():
        station = Station.objects.select_for_update().filter(pk=station_id).first()
        if station is None or station.cursor != cursor:
            return {"stored": 0, "runs": 0, "moved": True}
        StationEvent.objects.bulk_create([
            StationEvent(station=station, origin_id=e["id"], type=str(e.get("type") or "")[:60],
                         subject_type=str(e.get("subject_type") or "")[:30], subject_id=_int(e.get("subject_id")),
                         issue_key=str(e.get("issue_key") or "")[:40], project_slug=str(e.get("project_slug") or "")[:80],
                         payload=e.get("payload") if isinstance(e.get("payload"), dict) else {}, created=_time(e.get("created")))
            for e in results], ignore_conflicts=True)
        copies = [_copy_run(station, run_id, run, slugs.get(run_id, ""), now) for run_id, run in runs.items() if run is not None]
        was_stale = station.stale_since is not None
        station.cursor = max(last or 0, results[-1]["id"] if results else 0, cursor)
        station.pulled_at, station.pull_error, station.stale_since = now, "", None
        station.save(update_fields=["cursor", "pulled_at", "pull_error", "stale_since"])
        for copy in copies:
            emit("station.run_copied", copy, {"station": station.name, "run": copy.origin_id, "kind": copy.kind,
                                              "status": copy.status, "outcome": copy.outcome, "key": copy.issue_key,
                                              "waiting": copy.waiting})
        if results:
            emit("station.events_copied", station, {"name": station.name, "count": len(results), "after": cursor,
                                                    "cursor": station.cursor, "runs": [c.origin_id for c in copies]})
        if was_stale:
            emit("station.pull_state", station, {"name": station.name, "state": "pulling", "was": "stale", "reason": ""})
    return {"stored": len(results), "runs": len(copies), "moved": False}


def _offline(station_id: int, reason: str) -> None:
    """No answer: said on the row; stale once it has had none for ``JSW_STATION_STALE_S``."""
    now = timezone.now()
    with transaction.atomic():
        station = Station.objects.select_for_update().filter(pk=station_id).first()
        if station is None:
            return
        station.pull_error = reason[:300]
        seen = station.pulled_at or station.paired_at
        turned = station.stale_since is None and (seen is None or now - seen > timedelta(seconds=settings.JSW_STATION_STALE_S))
        if turned:
            station.stale_since = now
        station.save(update_fields=["pull_error", "stale_since"])
        if turned:
            emit("station.pull_state", station, {"name": station.name, "state": "stale", "was": "pulling",
                                                 "reason": station.pull_error})


def _stop(station_id: int, reason: str) -> None:
    with transaction.atomic():
        station = Station.objects.select_for_update().filter(pk=station_id).first()
        if station is None or station.pull_stopped:
            return
        station.pull_stopped = reason[:300]
        station.save(update_fields=["pull_stopped"])
        emit("station.pull_state", station, {"name": station.name, "state": "stopped", "was": "pulling",
                                             "reason": station.pull_stopped})


def _look_again(station_id: int, *, was_away: bool) -> None:
    """It answers: checked now when it was away or wasn't all up yet (``stations.look_again``), so the hub says it is
    ready as it becomes so. Its failure is never the pull's."""
    station = Station.objects.filter(pk=station_id).first()
    if station is None or not stations.look_again(station, was_away=was_away):
        return
    try:
        stations.check(station, by="pull", quiet=True)
    except Exception as exc:
        log.warning("station %s: the check after its answer failed: %s", station.name, exc)


# --- the loop --------------------------------------------------------------------------------------------------------


@sensitive_variables("token")
def pull_once(station: Station, wait: int, *, handshaken: bool = False) -> tuple[dict, bool]:
    """One page: read, its runs read, stored. ``(what it stored, whether the station has more)``."""
    if station.token_expires_at is not None and station.token_expires_at <= timezone.now():
        raise Stop(f"its token expired at {station.token_expires_at.isoformat()}: re-pair it")
    token = _token(station)
    if not handshaken:
        handshake(station, token)
    results, more, last = read_page(station, token, wait)
    ids = list(dict.fromkeys(i for i in (run_of(e) for e in results) if i is not None))
    runs = read_runs(station, token, ids)
    return store(station.pk, station.cursor, results, runs, last), more


def pull(station_id: int, *, seconds: float | None = None, wait: int | None = None,
         sleep=time.sleep, clock=time.monotonic) -> dict:
    """Pull a station for ``seconds`` (``JSW_STATION_PULL_S``), then end: the sensor launches the next run."""
    seconds = settings.JSW_STATION_PULL_S if seconds is None else seconds
    wait = settings.JSW_STATION_WAIT_S if wait is None else wait
    deadline = clock() + seconds
    done = {"pages": 0, "events": 0, "runs": 0, "offline": 0}
    handshaken = more = False
    while True:
        station = Station.objects.filter(pk=station_id).first()
        if station is None:
            return {**done, "ended": "removed"}
        if station.pull_stopped:
            return {**done, "ended": "stopped", "reason": station.pull_stopped}
        left = deadline - clock()
        if left <= 0:
            return {**done, "ended": "time", "cursor": station.cursor}
        try:
            stored, more = pull_once(station, 0 if more else max(0, min(wait, int(left))), handshaken=handshaken)
            handshaken = True
            done["pages"] += 1
            done["events"] += stored["stored"]
            done["runs"] += stored["runs"]
            _look_again(station_id, was_away=bool(station.pull_error))
        except Stop as exc:
            log.warning("station %s: pull stopped: %s", station.name, exc)
            _stop(station_id, str(exc))
            return {**done, "ended": "stopped", "reason": str(exc)}
        except Offline as exc:
            log.info("station %s: no answer: %s", station.name, exc)
            _offline(station_id, str(exc))
            done["offline"] += 1
            handshaken = more = False
            sleep(max(0.0, min(RETRY_S, deadline - clock())))
