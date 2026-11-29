"""Worker profiles (JSW-20): runs are given a profile (a name for a model and an effort), never a model name.

**The profiles** (``WorkerProfile``) are workspace level: staff create, edit and retire them (Settings → Worker
profiles). A profile is never deleted: old runs keep pointing at it. A retired one can't be picked for a new run,
nor set as a project's default.

**A project's defaults** (``ProjectProfile``): one profile per role (``ROLES``). ``landing`` and ``manager`` have no
run kind yet; they are stored for the slices that will read them.

**Resolution** (``resolve``, at queue time): the profile picked for the run, else the project's default for the
run's role (a retired default is passed over), else none, which is the CLI's default model (no ``--model``). A
revision keeps the run it revises' profile, model and effort: it resumes that session. The run records the model
and effort its profile said then (``Run.model``, ``Run.effort``), so a later edit of the profile doesn't rewrite
what it ran with; ``setup_runs.command`` passes them as ``--model`` and ``--effort``.

**A QA run** (JSW-51) without a profile picked or a project default for ``qa`` gets the station's QA profile
(``QaSetting.profile``, Settings → QA), else Sonnet (``QA_MODEL``): never the CLI's default, a strong model's price for
clicking through a UI.
"""

from __future__ import annotations

import re

from django.db import transaction

from .events import emit
from .models import Project, ProjectProfile, Run, WorkerProfile

ROLES = tuple(role for role, _ in ProjectProfile.ROLES)
# A run kind's role; survey and stack have none (only a profile picked for the run applies to them).
ROLE_OF = {"assigner": "assigner", "executor": "executor", "reviewer": "reviewer", "qa": "qa"}
QA_MODEL = "sonnet"
EFFORTS = tuple(effort for effort, _ in WorkerProfile.EFFORTS)
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")
# A model's name or alias as ``claude --model`` takes it ("claude-opus-5-5", "opus", "claude-opus-5-5[1m]").
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,99}$")
NOTE_MAX = 500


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
        for key, value in changed.items():
            setattr(profile, key, value)
        if changed:
            profile.save()
            emit("profile.retired" if changed.get("retired") is True else "profile.updated", profile,
                 {"by": by, "changed": sorted(changed), **payload(profile)})
    return profile


def project_defaults(project: Project) -> dict:
    """``{role: profile payload | None}`` for every role."""
    chosen = {pp.role: pp.profile for pp in project.role_profiles.select_related("profile")}
    return {role: payload(chosen.get(role)) for role in ROLES}


def set_project_defaults(project: Project, data: dict, *, by: str) -> dict:
    """Set the roles ``data`` names (``{role: profile id | null}``; null clears it). A retired profile is refused."""
    if not isinstance(data, dict):
        raise ProfileRefused("body must be an object")
    errors, wanted = {}, {}
    for role, value in data.items():
        if role not in ROLES:
            errors[role] = f"not a role: one of {', '.join(ROLES)}"
        elif value is None or value == "":
            wanted[role] = None
        elif not isinstance(value, int) or isinstance(value, bool):
            errors[role] = "a profile's id, or null"
        elif (profile := WorkerProfile.objects.filter(pk=value).first()) is None:
            errors[role] = f"no profile {value}"
        elif profile.retired:
            errors[role] = f"{profile.name} is retired"
        else:
            wanted[role] = profile
    if errors:
        raise ProfileRefused("; ".join(f"{k}: {v}" for k, v in errors.items()), errors)
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()
        before = {pp.role: pp.profile_id for pp in project.role_profiles.all()}
        changed = {}
        for role, profile in wanted.items():
            if before.get(role) == (profile.pk if profile else None):
                continue
            changed[role] = profile.name if profile else None
            if profile is None:
                project.role_profiles.filter(role=role).delete()
            else:
                ProjectProfile.objects.update_or_create(project=project, role=role, defaults={"profile": profile})
        if changed:
            emit("project.profiles_set", project, {"by": by, "changed": changed})
    return project_defaults(project)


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


def resolve(project: Project, kind: str, *, chosen: WorkerProfile | None = None,
            revises: Run | None = None) -> tuple[WorkerProfile | None, str, str]:
    """``(profile, model, effort)`` a new run of ``kind`` gets: its revised run's, else the one chosen for it, else the
    project's default for its role, else none (the CLI's default model: no ``--model``)."""
    if revises is not None:
        if chosen is not None and chosen.pk != revises.profile_id:
            raise ProfileRefused("a revision keeps its run's profile")
        return revises.profile, revises.model, revises.effort
    if chosen is not None:
        if chosen.retired:
            raise ProfileRefused(f"profile {chosen.name} is retired: pick another")
        return chosen, chosen.model, chosen.effort
    role = ROLE_OF.get(kind)
    default = project.role_profiles.select_related("profile").filter(role=role).first() if role else None
    if default is not None and not default.profile.retired:
        return default.profile, default.profile.model, default.profile.effort
    if kind == "qa":
        from .qa import station_setting

        station = station_setting().profile
        if station is not None and not station.retired:
            return station, station.model, station.effort
        return None, QA_MODEL, ""
    return None, "", ""
