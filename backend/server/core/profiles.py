"""Worker profiles (JSW-20): runs are given a profile (a name for a model and an effort), never a model name.

**The profiles** (``WorkerProfile``) are workspace level: staff create, edit and retire them (Settings → Worker
profiles). A profile is never deleted: old runs keep pointing at it. A retired one can't be picked for a new run, nor
put in a team; and a profile a team holds can't be retired (JSW-61): the refusal names the teams.

**Which profile a run gets** (``resolve``, at queue time): a revision keeps the run it revises' profile, model, effort
and team (it resumes that session; a playground's chat turn may take another profile with its message, the session
kept: ``CHANGES_PROFILE``); else the profile picked for the run; else its team's (``core.teams``: the request's
team, else the station's default team, else the built-in default). The run records the model and effort its profile
said then (``Run.model``, ``Run.effort``) and the team (``Run.team``), so a later edit doesn't rewrite what it ran
with; ``setup_runs.command`` passes them as ``--model`` and ``--effort``.

**A chat's subagents** (``subagents_of``): a playground's chat turn also records what the agents it starts with Claude
Code's Agent tool run on: ``SAME`` as the chat (the default: nothing recorded), or a profile the person fixed, with its
model and effort then (``Run.subagents_*``; ``setup_runs`` enforces it).

(A project's own role defaults, and the station's QA profile, were folded into teams by JSW-61's migration.)
"""

from __future__ import annotations

import re

from django.db import transaction

from .events import emit
from .models import BacklogRequest, Project, Run, WorkerProfile

EFFORTS = tuple(effort for effort, _ in WorkerProfile.EFFORTS)
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")
# A model's name or alias as ``claude --model`` takes it ("claude-opus-5-5", "opus", "claude-opus-5-5[1m]").
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,99}$")
NOTE_MAX = 500
# The kinds whose revision may run on another profile: a playground's chat, whose person picks the model it goes on with.
CHANGES_PROFILE = ("playground",)
SAME = "same"  # what a message says to have its chat's subagents run as the chat does again


class ProfileRefused(ValueError):
    """A profile, or a pick of one, the app won't take; ``fields`` names the fields at fault."""

    def __init__(self, message: str, fields: dict | None = None):
        super().__init__(message)
        self.fields = fields or {}


def payload(profile: WorkerProfile | None) -> dict | None:
    if profile is None:
        return None
    return {"id": profile.pk, "name": profile.name, "model": profile.model, "effort": profile.effort,
            "note": profile.note, "retired": profile.retired}


def all_profiles() -> list[dict]:
    return [payload(p) for p in WorkerProfile.objects.order_by("retired", "name")]


def _checked(data: dict, current: WorkerProfile | None) -> dict:
    """The fields of ``data`` to write (a new profile needs name and model), checked; ``ProfileRefused`` otherwise."""
    if not isinstance(data, dict):
        raise ProfileRefused("body must be an object")
    fields, errors = {}, {}
    for key in ("name", "model", "effort", "note"):
        if key in data or (current is None and key in ("name", "model")):
            value = data.get(key)
            if not isinstance(value, str):
                errors[key] = "must be a string"
                continue
            fields[key] = value.strip()
    if "retired" in data:
        if isinstance(data["retired"], bool):
            fields["retired"] = data["retired"]
        else:
            errors["retired"] = "must be true or false"
    if "name" in fields and not NAME_RE.match(fields["name"]):
        errors["name"] = "lowercase letters, digits, '.', '_' or '-', at most 40, e.g. opus-high"
    elif "name" in fields and WorkerProfile.objects.filter(name=fields["name"]).exclude(
            pk=current.pk if current else None).exists():
        errors["name"] = "another profile has this name"
    if "model" in fields and not MODEL_RE.match(fields["model"]):
        errors["model"] = "a model's name or alias as claude --model takes it, e.g. claude-opus-5-5 or opus"
    if "effort" in fields and fields["effort"] not in EFFORTS:
        errors["effort"] = f"one of {', '.join(e for e in EFFORTS if e)}, or empty for the CLI's default"
    if "note" in fields and len(fields["note"]) > NOTE_MAX:
        errors["note"] = f"at most {NOTE_MAX} characters"
    if errors:
        raise ProfileRefused("; ".join(f"{k}: {v}" for k, v in errors.items()), errors)
    return fields


def create_profile(data: dict, *, by: str) -> WorkerProfile:
    fields = _checked(data, None)
    with transaction.atomic():
        profile = WorkerProfile.objects.create(**fields)
        emit("profile.created", profile, {"by": by, **payload(profile)})
    return profile


def update_profile(profile: WorkerProfile, data: dict, *, by: str) -> WorkerProfile:
    """Edit (or retire, or bring back) a profile. The runs that ran with it keep the model and effort they recorded."""
    fields = _checked(data, profile)
    with transaction.atomic():
        profile = WorkerProfile.objects.select_for_update().get(pk=profile.pk)
        changed = {k: v for k, v in fields.items() if getattr(profile, k) != v}
        if changed.get("retired") is True:
            from .teams import holding

            if names := holding(profile):  # under the profile's lock: a team write locks it too
                reason = f"profile {profile.name} is in team(s) {', '.join(names)}: take it out of them first"
                raise ProfileRefused(reason, {"retired": reason})
        for key, value in changed.items():
            setattr(profile, key, value)
        if changed:
            profile.save()
            emit("profile.retired" if changed.get("retired") is True else "profile.updated", profile,
                 {"by": by, "changed": sorted(changed), **payload(profile)})
    return profile


def pick(value) -> WorkerProfile | None:
    """The profile a request picked for one run (its id; null or absent = none), or ``ProfileRefused``."""
    if value is None or value == "":
        return None
    if not isinstance(value, int) or isinstance(value, bool):
        raise ProfileRefused("profile must be a profile's id, or null")
    profile = WorkerProfile.objects.filter(pk=value).first()
    if profile is None:
        raise ProfileRefused(f"no profile {value}")
    return profile


def pick_subagents(value) -> WorkerProfile | str | None:
    """What a message picked for its chat's subagents: a profile's id, ``SAME``, or nothing (null or absent: the
    chat's own goes on); ``ProfileRefused`` otherwise."""
    if value is None or value == "" or value == SAME:
        return value or None
    if not isinstance(value, int) or isinstance(value, bool):
        raise ProfileRefused(f'subagents must be a profile\'s id, "{SAME}" (as the chat), or null')
    return pick(value)


def subagents_of(chosen: WorkerProfile | str | None, latest: Run | None) -> tuple[WorkerProfile | None, str, str]:
    """``(profile, model, effort)`` a turn's subagents are fixed to, ``(None, "", "")`` when they run as the chat does:
    what was ``chosen`` with its message, else what ``latest``, the turn it goes on from, had (a profile retired since
    goes on), else nothing."""
    if isinstance(chosen, WorkerProfile):
        if chosen.retired:
            raise ProfileRefused(f"profile {chosen.name} is retired: pick another for the subagents")
        return chosen, chosen.model, chosen.effort
    if chosen == SAME or latest is None:
        return None, "", ""
    return latest.subagents_profile, latest.subagents_model, latest.subagents_effort


def subagents_payload(run: Run) -> dict | None:
    """What ``run``'s subagents were fixed to, ``{profile, model, effort}``; None: the same as the chat."""
    if not run.subagents_model:
        return None
    return {"profile": payload(run.subagents_profile), "model": run.subagents_model, "effort": run.subagents_effort}


def resolve(project: Project, kind: str, *, chosen: WorkerProfile | None = None, revises: Run | None = None,
            issue_key: str = "", request: BacklogRequest | None = None, role: str = "",
            team=None) -> tuple[WorkerProfile | None, str, str, str]:
    """``(profile, model, effort, team)`` a new run of ``kind`` gets: its revised run's, else the one chosen for it
    (``team`` empty; before its revised run's for ``CHANGES_PROFILE``'s kinds), else its team's (``core.teams.resolve``: ``request``'s team, else that of the request ``issue_key``
    belongs to, else the station's default, else the built-in default)."""
    if revises is not None and (chosen is None or kind not in CHANGES_PROFILE):
        if chosen is not None and chosen.pk != revises.profile_id:
            raise ProfileRefused("a revision keeps its run's profile")
        return revises.profile, revises.model, revises.effort, revises.team
    if chosen is not None:
        if chosen.retired:
            raise ProfileRefused(f"profile {chosen.name} is retired: pick another")
        return chosen, chosen.model, chosen.effort, ""
    from . import teams

    return teams.resolve(project, kind, issue_key=issue_key, request=request, role=role, team=team)
