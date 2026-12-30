"""An issue's and a project's timeline (JSW-48): every recorded step from the request to Done, in order.

**Read, don't invent.** Every entry is one stored row or event (its ``source``); a step the app never recorded is
absent, never guessed, and an unmeasured cost or context is null. The entries, by where each is recorded:

| entry ``kind`` | from | when (``at``) | groups |
| -- | -- | -- | -- |
| ``backlog_item``, ``backlog_request`` | ``BacklogItem`` / ``BacklogRequest`` whose ``issue_keys`` hold the issue | created | plan |
| ``run`` (``detail.role``: ``plan``, ``build``, ``resolve``, ``qa``, ``review``, ``landing_review``, ``resolution_review``) | ``Run``: the issue's by ``issue_key``, the assigner's by ``issue_keys`` | queued | by role; ``stops`` when interrupted or a resume |
| ``approved``, ``edited`` | the ``issue.approved`` / ``issue.edited`` events (the review screen's, JSW-17) | the event | plan |
| ``landing`` | ``Landing``, its ``steps`` inside it (each merge, the lander, the CI wait) | queued | landings (+ pauses) |
| ``resolution`` | ``Resolution``: the conflict that paused the issue, its resolver and its review | started | pauses |
| ``paused`` | a live instance whose issue the story machine reads ``conflict`` (``landing.machine_conflict``: the pause now) | the machine's read | pauses |
| ``merged_outside`` | ``Instance.merged_outside_at`` (merged by hand on GitHub, JSW-44) | then | landings |
| ``status`` | the Jira read model's ``JiraStatusChange`` (``done`` when it is the project's Done): lags by the sync | Jira's | status |
| ``wiped``, ``gone`` | a retired ``Instance`` (JSW-26): the Wipe's ``retired_by``, or found gone | retired | worktree |

**Interruptions** are a run's ``detail.interrupted``: ``limit`` (JSW-47's usage-limit stop: status ``failed``, never a
crash), ``lost`` (``core.liveness.was_lost``: finished while queued or running; a landing's ``detail.lost``),
``full`` (it reached its context limit, ``core.context_limit``), ``cancelled``, ``copied`` (an instance's
copied database held it live); a resume is the run with ``limit_resume`` that ``revises`` it. **Who** is the recorded name (``requested_by``, ``by``: ``core.actors.actor_name``) and its kind:
``agent`` (``manager-2 for admin``), ``app`` (the app's own parts: ``landing 10``, ``resolution 3``, ``grant 2``,
``run 12``, the executor run whose end queued a QA run (JSW-51), ``liveness``), ``unknown`` (a blank name: the row recorded nobody), else ``user``; null where nothing records it (Jira's
transitions). **Where** is ``station_of``: ``hub`` for this hub's own rows, the station's name for a run another
station ran (JSW-46: its read-only copy, ``StationRun``, an entry of kind ``run`` whose ``source`` is the copy and whose
``detail`` says its id there, ``station_run``, and ``link``). **Cost** is a run's own (``run_costs.own_cost``; a
station's run: its copy's); a live run's cost so far is its ``activity``'s.

The project's timeline is every issue's entries (an assigner run once, with every key it made), newest first; the
issue's, the same entries of one issue. Filters (``issue``, ``kinds``: the groups, ``station``) and paging (``limit``,
``offset``: ``count``, ``next``, ``results`` as every list) are the server's; the whole list is built per read, which
is fine at this app's size (hundreds of runs a project).
"""

from __future__ import annotations

import re
from datetime import datetime
from datetime import timezone as dt_timezone

from django.conf import settings

from . import context_limit, run_activity, run_again, run_costs, run_watch
from .convert import MAKER_KINDS
from .issue_work import assigner_runs_of
from .landing import conflict_sensitive, machine_conflict
from .liveness import COPIED_LIVE, was_lost
from .machine import answer_of
from .models import (BacklogItem, BacklogRequest, Event, Instance, JiraStatusChange, Project, Resolution, Run, RunAsk,
                     StationRun)
from .resolutions import REVIEW_LINE, is_resolver
from .serializers import done_status

HUB = "hub"
GROUPS = ("plan", "runs", "reviews", "landings", "pauses", "stops", "status", "worktree")
ORDERS = ("newest", "oldest")
ISSUE_KINDS = ("executor", "reviewer", "qa")
TEXT_MAX = 300  # a marker's or an error's first line, as the entry shows it

# core.actors.name_of: "<label> for <user>"; the app's own parts, as they write requested_by and by.
AGENT_RE = re.compile(r"^\S+ for \S+$")
APP_RE = re.compile(r"^(?:landing|resolution|grant|run) \d+$|^(?:liveness|registration|hand|resolution)$")
ROLE_GROUPS = {"plan": ["plan"], "build": ["runs"], "resolve": ["runs", "pauses"], "qa": ["reviews"],
               "review": ["reviews"],
               "landing_review": ["reviews", "landings"], "resolution_review": ["reviews", "pauses"]}

LANDING_RUN_RE = re.compile(r"^landing (\d+)$")


class BadTimelineFilter(ValueError):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


def station_of(row) -> str:
    """Where a run or a landing ran: this hub, or (JSW-46) the station whose run a ``StationRun`` copies."""
    if isinstance(row, StationRun):
        return row.station.name
    return HUB


def who(name: str | None) -> dict:
    """``{name, kind}``: an agent (``manager-2 for admin``), the app's own part, or a user, as the row recorded it;
    ``unknown`` when it recorded a blank name (never taken for the app's)."""
    name = (name or "").strip()
    if not name:
        return {"name": "", "kind": "unknown"}
    kind = "app" if APP_RE.match(name) else "agent" if AGENT_RE.match(name) else "user"
    return {"name": name, "kind": kind}


def _first_line(text: str) -> str:
    return (text or "").strip().split("\n", 1)[0][:TEXT_MAX]


def _entry(source: tuple[str, int], at, kind: str, groups, keys, detail: dict, *, by=None, unknown_by=False,
           station=None, cost=None) -> dict:
    return {
        "id": f"{source[0].lower()}:{source[1]}" + (f":{kind}" if kind in ("paused", "merged_outside") else ""),
        "at": at, "kind": kind, "groups": [g for g in GROUPS if g in set(groups)], "issue_keys": list(keys),
        "who": None if unknown_by else who(by), "station": station, "cost_usd": cost,
        "source": {"type": source[0], "id": source[1]}, "detail": detail,
    }


# --- runs ------------------------------------------------------------------------------------------------------------


def _role(run: Run, landing_reviews: set[int]) -> str:
    if run.kind in MAKER_KINDS:  # a playground converted to its issue is that issue's plan (JSW-123)
        return "plan"
    if run.kind == "executor":
        return "resolve" if is_resolver(run) else "build"
    if run.kind == "qa":  # JSW-51: its outcome is detail.outcome (qa_passed, qa_failed, qa_incomplete, qa_not_needed)
        return "qa"
    first = (run.note or "").split("\n", 1)[0].strip()
    if first == REVIEW_LINE or run.requested_by.startswith("resolution "):
        return "resolution_review"
    if run.pk in landing_reviews or run.requested_by.startswith("landing "):
        return "landing_review"
    return "review"


def _interrupted(run: Run) -> str:
    if run.outcome == "limit_stopped":
        return "limit"
    if run.outcome == context_limit.REACHED:
        return "full"
    if run.status == "cancelled":
        return "cancelled"
    if was_lost(run):  # core.liveness finished it: queued and never started, or running and gone
        return "lost"
    if run.status == "failed" and run.error.startswith(COPIED_LIVE):
        return "copied"
    return ""


def _run_entry(run: Run, *, landing_reviews: set[int], landing_of: dict[int, int], resolution_of: dict[int, int],
               waiting: dict[int, int]) -> dict:
    role = _role(run, landing_reviews)
    interrupted = _interrupted(run)
    asking = waiting.get(run.pk, 0)
    groups = [*ROLE_GROUPS[role], *(["stops"] if interrupted or run.limit_resume else [])]
    error = run.error or ""
    detail = {
        "run": run.pk, "kind": run.kind, "role": role, "status": run.status, "outcome": run.outcome,
        "marker": _first_line(run.marker), "error": _first_line(error), "interrupted": interrupted,
        "cancelled_by": run_again.cancelled_by(run)[:TEXT_MAX],
        "revises": run.revises_id, "limit_resume": run.limit_resume, "not_before": run.not_before,
        "continues": run.revises is not None and run.revises.status != "done",  # it carries on one that stopped (JSW-177)
        "limit": run_activity.limit_payload(run),
        "created": run.created, "started": run.started, "finished": run.finished,
        "issue_key": run.issue_key, "pr_url": run.pr_url, "prs": run.prs or [],
        "session_cost_usd": run.cost_usd,
        "landing": landing_of.get(run.pk), "resolution": resolution_of.get(run.pk),
        # The live run (JSW-47): what its stream last showed, quiet, waiting on you.
        "activity": run.activity or {}, "last_line_at": run.last_line_at, "waiting": asking,
        "quiet_min": run_activity.quiet_min(run, waiting=asking > 0) if run.status == "running" else None,
        "quiet_after_min": settings.JSW_RUN_QUIET_MIN,
        # Its limits, as the run panel's payload has them (core.setup_runs.payload).
        "time_limit_min": run.time_limit_min, "notice_at": run_watch.notice_at(run), "over_time": run_watch.over_time(run),
        "context_limit": run.context_limit, "context_stop": run.context_stop or None,
    }
    keys = run.issue_keys if run.kind in MAKER_KINDS else [run.issue_key] if run.issue_key else []
    return _entry(("Run", run.pk), run.created, "run", groups, keys, detail, by=run.requested_by,
                  station=station_of(run), cost=run_costs.own_cost(run))


def _run_entries(project: Project, runs: list[Run]) -> list[dict]:
    # A landing's reviewer run (before JSW-87, when a landing ran the reviewer for its landing PR) says so in its
    # requested_by, "landing <pk>": the run's own record, so no landing row has to keep it.
    landing_of = {run.pk: int(m.group(1)) for run in runs if (m := LANDING_RUN_RE.match(run.requested_by or ""))}
    resolution_of: dict[int, int] = {}
    for pk, resolver, review in Resolution.objects.filter(project=project).values_list(
            "pk", "resolver_run_id", "review_run_id"):
        for run_id in (resolver, review):
            if run_id is not None:
                resolution_of[run_id] = pk
    running = [r.pk for r in runs if r.status == "running"]
    waiting: dict[int, int] = {}
    for run_id in RunAsk.objects.filter(setup_run_id__in=running, status="pending").values_list("setup_run_id", flat=True):
        waiting[run_id] = waiting.get(run_id, 0) + 1
    return [_run_entry(run, landing_reviews=set(landing_of), landing_of=landing_of, resolution_of=resolution_of,
                       waiting=waiting) for run in runs]


def _station_role(copy: StationRun) -> str:
    """A station's run's role, from what its copy keeps (its note isn't copied: a review is a review; a QA run, JSW-51,
    is QA, as this hub's own; a convert run, JSW-123, is the plan of the issue it made)."""
    return {"assigner": "plan", "convert": "plan", "executor": "build", "qa": "qa"}.get(copy.kind, "review")


def _station_interrupted(copy: StationRun) -> str:
    if copy.outcome == "limit_stopped":
        return "limit"
    if copy.outcome == context_limit.REACHED:
        return "full"
    return "cancelled" if copy.status == "cancelled" else ""


def _station_run_entry(copy: StationRun) -> dict:
    """A run another station ran (JSW-46), from its read-only copy: the station's own fields, nothing of this hub's."""
    from .station_copies import link_of

    role = _station_role(copy)
    interrupted = _station_interrupted(copy)
    detail = {
        "run": copy.origin_id, "kind": copy.kind, "role": role, "status": copy.status, "outcome": copy.outcome,
        "marker": "", "error": _first_line(copy.error), "interrupted": interrupted, "cancelled_by": "",
        "revises": None, "limit_resume": False, "not_before": None, "continues": False, "limit": copy.limit,
        "created": copy.created, "started": copy.started, "finished": copy.finished,
        "issue_key": copy.issue_key, "pr_url": copy.pr_url, "prs": copy.prs or [], "session_cost_usd": copy.cost_usd,
        "landing": None, "resolution": None, "activity": copy.activity or {}, "last_line_at": copy.last_line_at,
        "waiting": copy.waiting, "quiet_min": None, "quiet_after_min": settings.JSW_RUN_QUIET_MIN,
        "station_run": f"{copy.station.name}:{copy.origin_id}", "link": link_of(copy, copy.station),
    }
    groups = [*ROLE_GROUPS[role], *(["stops"] if interrupted else [])]
    keys = copy.issue_keys if copy.kind in MAKER_KINDS else [copy.issue_key] if copy.issue_key else []
    return _entry(("StationRun", copy.pk), copy.created or copy.copied_at, "run", groups, keys, detail,
                  by=copy.requested_by, station=station_of(copy), cost=copy.own_cost_usd)


def _station_run_entries(project: Project, issue: str | None) -> list[dict]:
    """Every station's copied runs of the project's issues (of ``issue``, when given)."""
    copies = StationRun.objects.filter(project=project).select_related("station")
    if issue:
        copies = [c for c in copies if c.issue_key == issue or (c.kind in MAKER_KINDS and issue in (c.issue_keys or []))]
    return [_station_run_entry(copy) for copy in copies]


# --- landings, pauses, worktrees -------------------------------------------------------------------------------------


def _landing_entry(landing) -> dict:
    steps = [{"step": s.get("step", ""), "ok": bool(s.get("ok", True)), "detail": str(s.get("detail") or "")[:500],
              "at": s.get("at")} for s in landing.steps or [] if isinstance(s, dict)]
    paused = landing.status in ("paused", "resumed") or any(s["step"] == "paused" for s in steps)
    lost = was_lost(landing)
    policy = landing.policy or {}
    detail = {
        "landing": landing.pk, "status": landing.status, "steps": steps, "merged": landing.merged or [],
        "error": _first_line(landing.error), "lost": lost, "resumes": landing.resumes_id,
        "policy": {"policy": policy.get("policy", ""), "by": policy.get("by", "")} if policy else None,
        "created": landing.created, "started": landing.started, "finished": landing.finished,
    }
    groups = ["landings", *(["pauses"] if paused else []), *(["stops"] if lost or landing.status == "cancelled" else [])]
    return _entry(("Landing", landing.pk), landing.created, "landing", groups, [landing.issue_key], detail,
                  by=landing.requested_by, station=station_of(landing))


def _resolution_entry(res: Resolution) -> dict:
    detail = {
        "resolution": res.pk, "status": res.status, "by": res.by, "conflict": res.conflict, "sensitive": res.sensitive,
        "resolver_run": res.resolver_run_id, "review_run": res.review_run_id, "error": _first_line(res.error),
        "grant": res.grant_id, "screen": bool(res.screen), "pushed": bool((res.screen or {}).get("pushed")),
        "created": res.created, "finished": res.finished,
    }
    # Who started it: the user who chose the agent or opened the merge screen, a grant; a merge pushed outside the app
    # names nobody.
    by = res.started_by or (f"grant {res.grant_id}" if res.grant_id else "")
    return _entry(("Resolution", res.pk), res.created, "resolution", ["pauses"], [res.issue_key], detail, by=by,
                  unknown_by=not by)


def _instance_entries(instance: Instance) -> list[dict]:
    found = []
    base = {"instance": instance.pk, "n": instance.n, "branch": instance.branch, "path": instance.worktree_path}
    if not instance.retired and (reason := machine_conflict(instance)):
        answer = answer_of(instance.project, instance.issue_key)
        found.append(_entry(("Instance", instance.pk), answer.read_at, "paused", ["pauses"], [instance.issue_key],
                            {**base, "reason": reason, "sensitive": conflict_sensitive(instance)}, unknown_by=True))
    if instance.merged_outside_at is not None:
        found.append(_entry(("Instance", instance.pk), instance.merged_outside_at, "merged_outside", ["landings"],
                            [instance.issue_key], base, unknown_by=True))
    if instance.retired and instance.retired_at is not None:
        wiped = instance.state == "wiped"
        found.append(_entry(("Instance", instance.pk), instance.retired_at, instance.state, ["worktree"],
                            [instance.issue_key], base, by=instance.retired_by if wiped else None, unknown_by=not wiped))
    return found


# --- the plan, the review screen, Jira -------------------------------------------------------------------------------


def _review_events(project: Project, issue: str | None) -> list[dict]:
    qs = Event.objects.filter(project=project, type__in=("issue.approved", "issue.edited")).order_by("id")
    if issue:
        qs = qs.filter(issue_key=issue)
    found = []
    for event in qs:
        payload = event.payload or {}
        key = payload.get("key") if isinstance(payload.get("key"), str) else event.issue_key
        kind = "approved" if event.type == "issue.approved" else "edited"
        detail = {"fields": payload.get("fields") or []} if kind == "edited" else {}
        found.append(_entry(("Event", event.pk), event.created, kind, ["plan"], [key] if key else [], detail,
                            by=payload.get("by")))
    return found


def _backlog_entries(project: Project, issue: str | None) -> list[dict]:
    found = []
    for item in BacklogItem.objects.filter(project=project).exclude(issue_keys=[]):
        keys = item.issue_keys or []
        if keys and (issue is None or issue in keys):
            found.append(_entry(("BacklogItem", item.pk), item.created, "backlog_item", ["plan"], keys,
                                {"item": item.pk, "title": item.title, "source": item.source}, by=item.by))
    for req in BacklogRequest.objects.filter(project=project).exclude(issue_keys=[]):
        keys = req.issue_keys or []
        if keys and (issue is None or issue in keys):
            found.append(_entry(("BacklogRequest", req.pk), req.created, "backlog_request", ["plan"], keys,
                                {"request": req.pk, "title": req.title, "run": req.run_id}, by=req.by))
    return found


def _jira_time(text: str) -> datetime | None:
    try:
        at = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return at.astimezone(dt_timezone.utc) if at.tzinfo is not None else None


def _status_entries(project: Project, issue: str | None) -> list[dict]:
    done = done_status(project, {})
    qs = JiraStatusChange.objects.filter(issue__project=project).select_related("issue").order_by("pk")
    if issue:
        qs = qs.filter(issue__key=issue)
    found = []
    for change in qs:
        at = _jira_time(change.at)
        if at is None:  # a time the read model can't place is no step in order: left out, never guessed
            continue
        found.append(_entry(("JiraStatusChange", change.pk), at, "status", ["status"], [change.issue.key],
                            {"from": change.from_status, "to": change.to_status, "done": change.to_status == done},
                            unknown_by=True))
    return found


# --- reading ---------------------------------------------------------------------------------------------------------


def entries(project: Project, issue: str | None = None) -> list[dict]:
    """Every entry of ``project`` (of ``issue`` only, when given), oldest first."""
    runs = project.runs.filter(kind__in=(*ISSUE_KINDS, *MAKER_KINDS)).select_related("revises").order_by("created", "pk")
    if issue:
        own = list(runs.filter(kind__in=ISSUE_KINDS, issue_key=issue))
        runs = sorted([*own, *assigner_runs_of(project, issue)], key=lambda r: (r.created, r.pk))
    landings = project.landings.order_by("created", "pk")
    resolutions = Resolution.objects.filter(project=project).order_by("created", "pk")
    instances = project.instances.exclude(issue_key="")
    if issue:
        landings, resolutions = landings.filter(issue_key=issue), resolutions.filter(issue_key=issue)
        instances = instances.filter(issue_key=issue)
    found = [
        *_backlog_entries(project, issue),
        *_run_entries(project, list(runs)),
        *_station_run_entries(project, issue),
        *_review_events(project, issue),
        *(_landing_entry(landing) for landing in landings),
        *(_resolution_entry(res) for res in resolutions),
        *(entry for instance in instances for entry in _instance_entries(instance)),
        *_status_entries(project, issue),
    ]
    found.sort(key=lambda e: (e["at"], e["id"]))
    return found


def _keys_order(key: str):
    prefix, _, number = key.rpartition("-")
    return (prefix, int(number)) if number.isdigit() else (key, 0)


def read(project: Project, params, *, issue: str | None = None) -> dict:
    """The timeline a reader asked for, before paging: ``results`` filtered (``issue``, ``kinds`` a comma list of
    ``GROUPS``, ``station``) and ordered (``order``: ``newest`` first, the default, or ``oldest``), and what the filters
    can pick (``issues``, ``stations``, ``groups``)."""
    order = str(params.get("order") or "newest")
    if order not in ORDERS:
        raise BadTimelineFilter("order", "must be newest or oldest")
    kinds = {k.strip() for k in str(params.get("kinds") or "").split(",") if k.strip()}
    if kinds - set(GROUPS):
        raise BadTimelineFilter("kinds", f"the kinds are {', '.join(GROUPS)}")
    station = str(params.get("station") or "")
    wanted = issue or str(params.get("issue") or "") or None
    every = entries(project, issue)
    picked = [e for e in every
              if (wanted is None or wanted in e["issue_keys"])
              and (not kinds or kinds & set(e["groups"]))
              and (not station or e["station"] == station)]
    if order == "newest":
        picked.reverse()
    return {
        "results": picked,
        "issues": sorted({k for e in every for k in e["issue_keys"]}, key=_keys_order),
        "stations": sorted({e["station"] for e in every if e["station"]}),
        "groups": list(GROUPS),
    }
