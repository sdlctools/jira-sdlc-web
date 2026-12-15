"""Teams (JSW-61, phase 1): which worker profiles a request's runs get, chosen once per request, per station.

**A team** (``Team``) is this station's: a name and a worker profile per role (``ROLES``: assigner, executor, reviewer,
QA, and the manager, JSW-62: a job's manager runs' seat). A role left unset means the built-in default for that role. Staff create and edit teams (Settings → Teams); one
can be the **station's default** (at most one, a partial unique constraint). A team never holds a retired profile: a
retired one is refused here, and retiring a profile a team holds is refused in ``profiles.update_profile``, naming the
teams (a gate, never a silent fallback). Teams are machine-specific because the subscriptions and models a station has
are: a team is never copied across stations.

**The built-in default** (``BUILTIN``) is a model and an effort per role, not profile rows (a station need not have a
profile named opus-high): what a station with no default team gives, and what a team's unset role gives.

**A request's team** (``BacklogRequest.team``) is chosen at Plan it (``backlog.plan``; none chosen: the station's
default then) and can change any time after (``change_request_team``): the change applies to runs not yet queued, as
the profile is read at queue time; a queued or running run keeps its own, and a revision keeps its run's.

**A job's runs** (JSW-62, ``core.jobs``) take the job's team (``Job.team``; none: the station's default then): its
manager runs the manager seat, each agent the seat for its node's role (a review's reviewers: the reviewer seat).

**Resolution** (``resolve``, from ``profiles.resolve`` at queue time), for a run with no profile picked: the team of
the request whose issues include the run's issue (or its parent: sub-tasks included; ``request_of``), else, for the
assigner a plan queues, the request's own; else the station's default team; else the built-in default. The run records
the team's name (``Run.team``), or ``built-in``.

Every write emits its event: ``team.created``, ``team.updated``, ``team.default_set``, and
``backlog_request.team_changed``.
"""

from __future__ import annotations

from django.db import transaction

from .events import emit
from .models import BacklogRequest, Project, Team, WorkerProfile

ROLES = Team.ROLES
BUILTIN_NAME = "built-in"
# The built-in default: (model, effort) per role. QA's is Sonnet at the CLI's default effort (QA's fallback since JSW-51).
BUILTIN = {"assigner": ("opus", "high"), "executor": ("opus", "high"), "reviewer": ("sonnet", "high"),
           "qa": ("sonnet", ""), "manager": ("opus", "high")}
# A run kind's role; the others (survey, stack, release, handover) have none: only a profile picked for the run applies to them.
# A convert run (JSW-123) is the assigner's playground mode: the assigner's seat; a playground's chat turn (JSW-124)
# does the executor's work, live.
ROLE_OF = {"assigner": "assigner", "executor": "executor", "reviewer": "reviewer", "qa": "qa", "manager": "manager",
           "convert": "assigner", "playground": "executor"}
LIVE_REQUEST = ("planning", "planned")  # a request whose team still decides runs, and may change


class TeamRefused(ValueError):
    """A team, or a pick of one, the app won't take; ``fields`` names the fields at fault, ``status`` the HTTP answer."""

    def __init__(self, message: str, fields: dict | None = None, status: int = 400):
        super().__init__(message)
        self.fields = fields or {}
        self.status = status


# --- reading --------------------------------------------------------------------------------------


def brief(team: Team | None) -> dict | None:
    return {"id": team.pk, "name": team.name} if team is not None else None


def payload(team: Team) -> dict:
    from .profiles import payload as profile_payload

    return {"id": team.pk, "name": team.name, "default": team.is_default,
            "roles": {role: profile_payload(getattr(team, role)) for role in ROLES},
            "created": team.created, "updated": team.updated}


def builtin_payload() -> dict:
    return {role: {"model": model, "effort": effort} for role, (model, effort) in BUILTIN.items()}


def station_default() -> Team | None:
    return Team.objects.filter(is_default=True).first()


def listing() -> dict:
    """``GET teams/``: this station's teams, its default's id, and the built-in default."""
    from .qa import station_name

    teams = list(Team.objects.select_related(*ROLES).order_by("name"))
    default = next((t.pk for t in teams if t.is_default), None)
    return {"teams": [payload(t) for t in teams], "default": default, "builtin": builtin_payload(),
            "roles": list(ROLES), "station": station_name()}


def holding(profile: WorkerProfile) -> list[str]:
    """The names of the teams that hold ``profile`` in any role."""
    from django.db.models import Q

    found = Q()
    for role in ROLES:
        found |= Q(**{role: profile})
    return list(Team.objects.filter(found).order_by("name").values_list("name", flat=True))


# --- writing --------------------------------------------------------------------------------------


def _checked(data, current: Team | None) -> tuple[dict, dict, bool | None]:
    """``(fields, roles, default)`` to write, checked: ``TeamRefused`` otherwise. ``roles`` maps a role to a profile
    (locked: a retire can't slip in between the check and the write) or None; ``default`` None = not named."""
    from .profiles import NAME_RE

    if not isinstance(data, dict):
        raise TeamRefused("body must be an object")
    unknown = sorted(set(data) - {"name", "roles", "default"})
    errors, fields, roles = {}, {}, {}
    if unknown:
        errors["body"] = f"unknown field(s): {', '.join(unknown)}"
    if "name" in data or current is None:
        name = data.get("name")
        if not isinstance(name, str):
            errors["name"] = "must be a string"
        else:
            name = name.strip()
            if not NAME_RE.match(name):
                errors["name"] = "lowercase letters, digits, '.', '_' or '-', at most 40, e.g. opus-team"
            elif name == BUILTIN_NAME:
                errors["name"] = f"{BUILTIN_NAME} names the built-in default: pick another"
            elif Team.objects.filter(name=name).exclude(pk=current.pk if current else None).exists():
                errors["name"] = "another team has this name"
            else:
                fields["name"] = name
    given = data.get("roles", {})
    if not isinstance(given, dict):
        errors["roles"] = "an object: {role: a profile's id, or null}"
        given = {}
    bad = []
    for role, value in given.items():
        if role not in ROLES:
            bad.append(f"{role}: not a role (one of {', '.join(ROLES)})")
        elif value is None or value == "":
            roles[role] = None
        elif not isinstance(value, int) or isinstance(value, bool):
            bad.append(f"{role}: a profile's id, or null")
        elif (profile := WorkerProfile.objects.select_for_update().filter(pk=value).first()) is None:
            bad.append(f"{role}: no profile {value}")
        elif profile.retired:
            bad.append(f"{role}: {profile.name} is retired")
        else:
            roles[role] = profile
    if bad:
        errors["roles"] = "; ".join(bad)
    default = data.get("default")
    if "default" in data and not isinstance(default, bool):
        errors["default"] = "must be true or false"
    if errors:
        raise TeamRefused("; ".join(f"{k}: {v}" for k, v in errors.items()), errors)
    return fields, roles, default if "default" in data else None


def _set_default(team: Team, wanted: bool, *, by: str) -> None:
    """Make ``team`` the station's default (the previous one loses it), or leave the station with none."""
    if team.is_default == wanted:
        return
    before = Team.objects.filter(is_default=True).exclude(pk=team.pk).first()
    if wanted and before is not None:
        Team.objects.filter(pk=before.pk).update(is_default=False)
    Team.objects.filter(pk=team.pk).update(is_default=wanted)
    team.is_default = wanted
    emit("team.default_set", team, {"by": by, "team": team.name if wanted else None,
                                    "from": (before.name if before else None) if wanted else team.name})


def create_team(data, *, by: str) -> Team:
    with transaction.atomic():
        list(Team.objects.select_for_update().all())  # the teams' lock: one default at a time
        fields, roles, default = _checked(data, None)
        team = Team.objects.create(**fields, **roles)
        emit("team.created", team, {"by": by, **_event_fields(team)})
        if default:
            _set_default(team, True, by=by)
    return Team.objects.select_related(*ROLES).get(pk=team.pk)


def update_team(team: Team, data, *, by: str) -> Team:
    """Rename it, set its roles (the ones named), make it the default or not."""
    with transaction.atomic():
        list(Team.objects.select_for_update().all())
        team = Team.objects.get(pk=team.pk)
        fields, roles, default = _checked(data, team)
        changed = [k for k, v in fields.items() if getattr(team, k) != v]
        changed += [role for role, profile in roles.items()
                    if getattr(team, f"{role}_id") != (profile.pk if profile else None)]
        for key in changed:
            setattr(team, key, fields[key] if key in fields else roles[key])
        if changed:
            team.save()
            emit("team.updated", team, {"by": by, "changed": sorted(changed), **_event_fields(team)})
        if default is not None:
            _set_default(team, default, by=by)
    return Team.objects.select_related(*ROLES).get(pk=team.pk)


def _event_fields(team: Team) -> dict:
    return {"name": team.name, "roles": {role: getattr(getattr(team, role), "name", None) for role in ROLES}}


def pick(value) -> Team | None:
    """The team a request names (its id; null or absent = none), or ``TeamRefused``."""
    if value is None or value == "":
        return None
    if not isinstance(value, int) or isinstance(value, bool):
        raise TeamRefused("team must be a team's id, or null", {"team": "a team's id"})
    team = Team.objects.filter(pk=value).first()
    if team is None:
        raise TeamRefused(f"no team {value}", {"team": f"no team {value}"})
    return team


# --- a request's team -----------------------------------------------------------------------------


def changes(req: BacklogRequest) -> list[dict]:
    """The request's team switches, oldest first: who, when, from which team to which (their names then)."""
    from .models import Event

    events = Event.objects.filter(subject_type="BacklogRequest", subject_id=req.pk,
                                  type="backlog_request.team_changed").order_by("id")
    return [{"by": e.payload.get("by", ""), "at": e.created, "from": e.payload.get("from"), "to": e.payload.get("to")}
            for e in events]


def change_request_team(req: BacklogRequest, team: Team | None, *, by: str) -> BacklogRequest:
    """Switch a planned (or planning) request's team: the runs of its issues not yet queued take their profiles from
    the new one; a run queued or running keeps its own."""
    from .backlog import BacklogRefused

    if team is None:
        raise BacklogRefused("say which team", 400)
    with transaction.atomic():
        req = BacklogRequest.objects.select_for_update(of=("self",)).select_related("team").get(pk=req.pk)
        if req.status not in LIVE_REQUEST:
            raise BacklogRefused(f"request {req.pk} is {req.status}: a team is changed once the request is planned "
                                 "(planning or planned)")
        if req.team_id == team.pk:
            return req
        before = req.team.name if req.team_id else None
        req.team = team
        req.save(update_fields=["team", "updated"])
        emit("backlog_request.team_changed", req, {"by": by, "from": before, "to": team.name})
    return req


def request_of(project: Project, key: str) -> BacklogRequest | None:
    """The request (planning or planned) whose issues include ``key``, or its parent's: the newest such. Filtered here
    rather than with ``issue_keys__contains``, which SQLite (the tests') lacks. An Epic parent doesn't count (JSW-75):
    an epic holds the work of several requests."""
    if not key:
        return None
    from .stories import parent_of

    keys = {key}
    if parent := parent_of(project, key):
        keys.add(parent)
    for req in (project.backlog_requests.filter(status__in=LIVE_REQUEST).select_related("team", "run")
                .order_by("-created", "-pk")):
        found = set(req.issue_keys or [])
        if req.status == "planning" and req.run_id:
            from .backlog import newest_run

            current = newest_run(req.run)
            if current is not None and current.keys_kept_at is not None:
                found |= set(current.issue_keys or [])
        if found & keys:
            return req
    return None


# --- resolution -----------------------------------------------------------------------------------


def resolve(project: Project, kind: str, *, issue_key: str = "", request: BacklogRequest | None = None,
            role: str = "", team: Team | None = None) -> tuple[WorkerProfile | None, str, str, str]:
    """``(profile, model, effort, team)`` for a run of ``kind`` with no profile picked: the request's team (``request``,
    else the one ``issue_key`` belongs to), else the station's default team, else the built-in default. ``team`` is the
    team's name, or ``built-in``; a kind with no role gets nothing (the CLI's default) and no team. A job's run (JSW-62)
    names its ``role`` (an agent's: its node's) and its job's ``team``."""
    role = role or ROLE_OF.get(kind)
    if role is None:
        return None, "", "", ""
    if team is None:
        if request is None and issue_key:
            request = request_of(project, issue_key)
        team = request.team if request is not None and request.team_id else station_default()
    if team is None:
        model, effort = BUILTIN[role]
        return None, model, effort, BUILTIN_NAME
    profile = getattr(team, role)
    if profile is None:  # the team leaves this role to the built-in default
        model, effort = BUILTIN[role]
        return None, model, effort, team.name
    return profile, profile.model, profile.effort, team.name
