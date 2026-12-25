"""What the hub shows of its stations' copies (JSW-46, stations N1): read only, written by ``core.station_sync`` alone.

A copied run shows where the hub's own runs do (Active, the issue view's runs) with its station's badge and whether
that station is stale (``stations.is_stale``). It is never acted on here: its ``link`` opens the issue on the station's
own UI (``Station.web_url``, when the hub knows it), and an open card on it waits there ("answer on pc2"; answering
from the hub is N3).

On Active, a station's issue is a row of its own (the station owns its rows; the hub's own row for the same key, if
any, stays beside it): shown while one of its copied runs is queued or running, and for ``RECENT`` after its latest
ended, unless this hub's Jira read model has the issue Done.
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from . import stations
from .convert import MAKER_KINDS
from .liveness import LIVE
from .models import Station, StationRun

RECENT = timedelta(hours=24)
WORKTREE_KINDS = ("executor", "reviewer")
HISTORY = 20


def station_brief(station: Station, now=None) -> dict:
    """The badge a copied run carries: its station's name, its entry point and UI, and whether it is stale."""
    return {"name": station.name, "url": station.url, "web_url": station.web_url,
            "stale": stations.is_stale(station, now), "stopped": station.pull_stopped, "pulled_at": station.pulled_at}


def link_of(copy: StationRun, station: Station) -> str:
    """Where to act on it: the issue on the station's own UI; ``""`` when the hub doesn't know that UI."""
    if not station.web_url:
        return ""
    key = copy.issue_key or next(iter(copy.issue_keys or []), "")
    return f"{station.web_url}/issues/{key}" if key else station.web_url


def run_payload(copy: StationRun, brief: dict | None = None, now=None) -> dict:
    """A copied run, as the issue view shows it: the station's run as it last answered, read only."""
    station = copy.station
    return {
        "station": brief or station_brief(station, now), "id": copy.origin_id, "global_id": f"{station.name}:{copy.origin_id}",
        "kind": copy.kind, "status": copy.status, "outcome": copy.outcome, "issue_key": copy.issue_key,
        "issue_keys": copy.issue_keys, "project_slug": copy.project_slug, "requested_by": copy.requested_by,
        "profile": copy.profile, "model": copy.model, "effort": copy.effort, "team": copy.team,
        "cost_usd": copy.cost_usd, "own_cost_usd": copy.own_cost_usd, "pr_url": copy.pr_url, "prs": copy.prs,
        "report": copy.report, "error": copy.error, "asks": copy.asks, "waiting": copy.waiting,
        "activity": copy.activity or {}, "limit": copy.limit, "summary": copy.summary,
        "created": copy.created or copy.copied_at, "started": copy.started, "finished": copy.finished, "last_line_at": copy.last_line_at,
        "copied_at": copy.copied_at, "link": link_of(copy, station), "read_only": True,
    }


def _newest(copies) -> list[StationRun]:
    return sorted(copies, key=lambda c: (c.created or c.copied_at, c.origin_id), reverse=True)


def issue_runs(key: str, now=None) -> list[dict]:
    """Every station's copied runs of the issue, newest first: its executor's and reviewer's, and the assigner runs
    that created it, a convert run among them (``MAKER_KINDS``; ``issue_keys``, filtered here: SQLite lacks
    ``__contains`` on JSON)."""
    now = now or timezone.now()
    found = list(StationRun.objects.filter(issue_key=key).select_related("station"))
    found += [c for c in StationRun.objects.filter(kind__in=MAKER_KINDS).exclude(issue_key=key).select_related("station")
              if key in (c.issue_keys or [])]
    briefs: dict[int, dict] = {}
    shown = []
    for copy in _newest(found)[:HISTORY * 3]:
        brief = briefs.setdefault(copy.station_id, station_brief(copy.station, now))
        shown.append(run_payload(copy, brief, now))
    return shown


def project_of(key: str) -> dict | None:
    """The project a station's copy names for the key (when this hub has none): as the station called it."""
    copy = (StationRun.objects.filter(issue_key=key).order_by("-copied_at").first()
            or next((c for c in StationRun.objects.filter(kind__in=MAKER_KINDS).order_by("-copied_at")
                     if key in (c.issue_keys or [])), None))
    if copy is None:
        return None
    if copy.project is not None:
        p = copy.project
        return {"slug": p.slug, "name": p.name, "jira_key": p.jira_key, "jira_url": p.jira_url}
    return {"slug": copy.project_slug, "name": copy.project_slug, "jira_key": key.rsplit("-", 1)[0], "jira_url": ""}


def latest_brief(copy: StationRun) -> dict:
    """An Active row's run, as the hub's own (``issue_work._latest_brief``) with its cost: a copy has no quiet reading
    or scheduled resume of its own, nor its station's context levels."""
    return {"id": copy.origin_id, "kind": copy.kind, "status": copy.status, "created": copy.created or copy.copied_at,
            "started": copy.started,
            "outcome": copy.outcome, "activity": copy.activity or {}, "last_line_at": copy.last_line_at,
            "quiet_min": None, "limit": copy.limit, "not_before": None, "cost_usd": copy.cost_usd,
            "own_cost_usd": copy.own_cost_usd, "finished": copy.finished}


def active_groups(now=None) -> dict[tuple[int, str], list[StationRun]]:
    """Each station's issues with a copied worktree run, their copies newest first."""
    groups: dict[tuple[int, str], list[StationRun]] = {}
    for copy in (StationRun.objects.filter(kind__in=WORKTREE_KINDS).exclude(issue_key="")
                 .select_related("station", "project")):
        groups.setdefault((copy.station_id, copy.issue_key), []).append(copy)
    return {k: _newest(v) for k, v in groups.items()}


def in_flight(copies: list[StationRun], now=None) -> bool:
    """Live, or its latest ended within ``RECENT``."""
    now = now or timezone.now()
    if any(c.status in LIVE for c in copies):
        return True
    ended = copies[0].finished or copies[0].copied_at
    return ended is not None and now - ended <= RECENT


def live_of(copies: list[StationRun]) -> dict:
    """``live`` / ``waiting_on`` / ``running`` as the hub's rows say them; an open card on the station waits there."""
    running = any(c.status in LIVE for c in copies)
    waiting = any(c.status == "running" and c.waiting > 0 for c in copies)
    return {"live": "waiting" if waiting else "running" if running else "", "waiting_on": "station" if waiting else "",
            "running": running}
