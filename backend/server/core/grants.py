"""Grants: standing answers to the app's own questions, per project, overridden per issue (JSW-33).

The merge-conflict pause asks a question: resolve it yourself, or let the agent resolve it. A grant answers it ahead
of time. It is a row (``models.Grant``): a ``scope`` (what it answers), a ``level`` (``project``, or ``issue`` with its
key), ``allow`` or deny, who set it and when, and an optional expiry.

| scope | answers | settable |
| -- | -- | -- |
| ``resolve-conflicts`` | start the resolver on a merge-conflict pause, without asking (``core.resolutions``) | yes |
| ``done``, ``wipe`` | an agent may mark the issue Done, or wipe its instance (JSW-41, ``core.actors``): never standing | yes |
| ``merge`` | merge by policy into the base (JSW-44, ``core.merge_policy``): an allow's ``value`` is when an agent may | yes |
| ``qa`` | the project's QA (JSW-51, ``core.qa``): an allow's ``value`` is ``reported`` or ``required``; a deny, or none, is off | yes |
| ``start-features`` | a story's ready features start without the Start button (JSW-73, ``core.stories.after_plan``): each plan read that finds one ``ready`` cuts it and queues its executor; set on the story (an issue grant) or the project | yes |
| ``answer-recommended`` | A0's later scope (``backlog/agent-interface.md``) | not yet |

**Merge by policy** (``merge``, JSW-44) is the one scope with a choice, the project's setting on the Setup tab beside the
grants: **You merge** (no grant, or a deny: the default), **Agents, when approved and checks are green**
(``value`` ``approved-green``), **Agents, when approved** (``approved``: a project without CI). An issue overrides it
either way, as every grant does (``merge_policy``). Into the production branch it is always the human: not a setting.

**Resolution** (``resolve``): the issue's grant, else the project's, else none. Either can deny, so an issue can
override its project both ways. A cleared or expired grant is none: it is kept for the record (``history``), never
read as granted. Setting a grant clears the one it replaces at the same scope and level; every set and clear emits an
event (``grant.set``, ``grant.cleared``).

A grant answers only the app's question. Claude Code's permission asks inside a run it starts stay the user's click,
and a sensitive path (the plugin's reading, ``repos.sh conflicts``) always asks, grant or not.
"""

from __future__ import annotations

from datetime import datetime

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .events import emit
from .models import Grant, Project

# Every scope the model knows; only SETTABLE ones can be set today. A new scope is a new value here, never a migration.
SCOPES = ("resolve-conflicts", "answer-recommended", "merge", "done", "wipe", "qa", "start-features")
SETTABLE = ("resolve-conflicts", "done", "wipe", "merge", "qa", "start-features")
# What a ``merge`` allow allows (``Grant.value``); a deny, or no grant, is "you merge".
MERGE_POLICIES = ("approved-green", "approved")
# The scopes with a choice, and what an allow of each takes (``Grant.value``): QA's is JSW-51's (``core.qa.MODES``).
VALUES = {"merge": MERGE_POLICIES, "qa": ("reported", "required")}
MERGE_LABELS = {"you": "You merge", "approved-green": "agents when approved and green",
                "approved": "agents when approved"}
LEVELS = ("project", "issue")
HISTORY = 20


class GrantRefused(ValueError):
    pass


def active(rows, now: datetime | None = None):
    """The rows still in force: not cleared, not expired."""
    from django.db.models import Q

    now = now or timezone.now()
    return rows.filter(cleared_at__isnull=True).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))


def current(project: Project, scope: str, level: str, issue_key: str = "") -> Grant | None:
    """The grant in force at one level ("" key for the project's)."""
    rows = project.grants.filter(scope=scope, level=level, issue_key=issue_key if level == "issue" else "")
    return active(rows).order_by("-set_at", "-pk").first()


def resolve(project: Project, scope: str, issue_key: str = "") -> Grant | None:
    """What answers ``scope`` for ``issue_key``: the issue's grant, else the project's, else None. The caller reads
    ``allow``: a deny is an answer too."""
    if issue_key:
        found = current(project, scope, "issue", issue_key)
        if found is not None:
            return found
    return current(project, scope, "project")


def allows(project: Project, scope: str, issue_key: str = "") -> Grant | None:
    """The grant that allows ``scope`` here, or None (no grant, or a deny)."""
    found = resolve(project, scope, issue_key)
    return found if found is not None and found.allow else None


def merge_policy(project: Project, issue_key: str = "") -> tuple[str, Grant | None]:
    """Who merges ``issue_key`` into the base (JSW-44): ``you`` (no grant, or a deny), ``approved-green`` or
    ``approved``, and the grant that says so (None: the default)."""
    found = resolve(project, "merge", issue_key)
    if found is None or not found.allow:
        return "you", found
    # An allow without a policy it knows (a row from before the choice, a hand edit) is the stricter one.
    return (found.value if found.value in MERGE_POLICIES else "approved-green"), found


def _value(scope: str, allow: bool, value) -> str:
    value = "" if value is None else str(value).strip()
    if scope not in VALUES:
        if value:
            raise GrantRefused(f"{scope} takes no value")
        return ""
    if not allow:
        if value:
            raise GrantRefused("a merge deny takes no value: it is \"you merge\"" if scope == "merge"
                               else f"a {scope} deny takes no value: it is off")
        return ""
    if value not in VALUES[scope]:
        raise GrantRefused(f"a {scope} allow needs its value: one of {', '.join(VALUES[scope])}")
    return value


def _expiry(value) -> datetime | None:
    if value in (None, ""):
        return None
    when = value if isinstance(value, datetime) else parse_datetime(str(value))
    if when is None:
        raise GrantRefused("expires_at must be an ISO 8601 date and time")
    if timezone.is_naive(when):
        when = timezone.make_aware(when)
    if when <= timezone.now():
        raise GrantRefused("expires_at is in the past")
    return when


def set_grant(project: Project, *, scope: str, level: str, issue_key: str = "", allow: bool = True, by: str,
              expires_at=None, value=None) -> Grant:
    """A new grant in force, replacing (clearing) the one at its scope and level."""
    if scope not in SCOPES:
        raise GrantRefused(f"scope must be one of {', '.join(SCOPES)}")
    if scope not in SETTABLE:
        raise GrantRefused(f"{scope} can't be granted yet: only {', '.join(SETTABLE)} can")
    if level not in LEVELS:
        raise GrantRefused("level must be project or issue")
    issue_key = (issue_key or "").strip()
    if level == "issue" and not issue_key:
        raise GrantRefused("an issue grant needs its issue_key")
    if level == "project":
        issue_key = ""
    if not isinstance(allow, bool):
        raise GrantRefused("allow must be true or false")
    value = _value(scope, allow, value)
    expires = _expiry(expires_at)
    now = timezone.now()
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()  # one setter at a time per project
        replaced = list(active(project.grants.filter(scope=scope, level=level, issue_key=issue_key)).select_for_update())
        for old in replaced:
            old.cleared_by, old.cleared_at = by[:40], now
            old.save(update_fields=["cleared_by", "cleared_at"])
        grant = Grant.objects.create(project=project, scope=scope, level=level, issue_key=issue_key, allow=allow,
                                     value=value, set_by=by[:40], set_at=now, expires_at=expires)
        for old in replaced:
            emit("grant.cleared", old, {**_summary(old), "by": by, "replaced_by": grant.pk})
        emit("grant.set", grant, {**_summary(grant), "by": by})
    return grant


def clear_grant(grant: Grant, *, by: str) -> Grant:
    """Clear a grant in force; it is kept for the record."""
    with transaction.atomic():
        grant = Grant.objects.select_for_update().get(pk=grant.pk)
        if grant.cleared_at is not None:
            raise GrantRefused(f"grant {grant.pk} was cleared already, by {grant.cleared_by}")
        grant.cleared_by, grant.cleared_at = by[:40], timezone.now()
        grant.save(update_fields=["cleared_by", "cleared_at"])
        emit("grant.cleared", grant, {**_summary(grant), "by": by})
    return grant


def _summary(grant: Grant) -> dict:
    return {"scope": grant.scope, "level": grant.level, "key": grant.issue_key, "allow": grant.allow,
            "value": grant.value}


def state(grant: Grant, now: datetime | None = None) -> str:
    """``active``, ``cleared`` or ``expired``."""
    now = now or timezone.now()
    if grant.cleared_at is not None:
        return "cleared"
    if grant.expires_at is not None and grant.expires_at <= now:
        return "expired"
    return "active"


def payload(grant: Grant | None) -> dict | None:
    if grant is None:
        return None
    return {"id": grant.pk, "scope": grant.scope, "level": grant.level, "issue_key": grant.issue_key,
            "allow": grant.allow, "value": grant.value, "set_by": grant.set_by, "set_at": grant.set_at, "expires_at": grant.expires_at,
            "cleared_by": grant.cleared_by, "cleared_at": grant.cleared_at, "state": state(grant)}


def grants_payload(project: Project, issue_key: str = "") -> dict:
    """What the settings and the issue view show: per settable scope, the project's grant, the issue's (with
    ``issue_key``) and what resolves; then the history (newest first, cleared and expired ones included)."""
    scopes = []
    for scope in SETTABLE:
        scopes.append({
            "scope": scope,
            "project": payload(current(project, scope, "project")),
            "issue": payload(current(project, scope, "issue", issue_key)) if issue_key else None,
            "effective": payload(resolve(project, scope, issue_key)),
        })
    history = project.grants.all()
    if issue_key:
        from django.db.models import Q

        history = history.filter(Q(level="project") | Q(issue_key=issue_key))
    return {"scopes": scopes, "settable": list(SETTABLE), "levels": list(LEVELS),
            "merge_policies": list(MERGE_POLICIES), "qa_modes": list(VALUES["qa"]),
            "history": [payload(g) for g in history.order_by("-set_at", "-pk")[:HISTORY]]}
