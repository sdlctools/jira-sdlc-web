"""Run time limits per project and run kind (JSW-114).

``DEFAULTS`` is the one table of every kind's limit, in minutes: a project with no row for a kind runs it with that.
A project's rows (``RunLimit``, the Setup tab's Workers section, beside the tool rules) override a kind's default;
staff set and clear them, every change is kept (who, when) and emits an event (``run_limit.set``,
``run_limit.cleared``). Clearing restores the default.

A run takes its kind's limit **when it starts** (``setup_runs._claim``) and keeps it on its row
(``Run.time_limit_min``): a change made while it runs moves nothing, and a revision or a resume, a run of its own,
takes the one current when it starts. ``worker_proc.run_in_group`` moves the deadline later while a card holds the run,
so time waiting on the human doesn't count; the deadline told to the run at its start (``JSW_RUN_DEADLINE``) is
therefore a lower bound, and ``Run.deadline_at`` follows the real one on its beats.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from .events import emit
from .models import Project, Run, RunLimit

DEFAULTS = {"survey": 45, "stack": 90, "release": 30, "executor": 120, "assigner": 60, "reviewer": 60, "qa": 45,
            "handover": 20, "manager": 90, "agent": 60, "convert": 45, "playground": 60,  # playground: one chat turn (JSW-124)
            "task": 60}  # one agent of a job of version 2
KINDS = tuple(DEFAULTS)
MIN_MINUTES, MAX_MINUTES = 5, 480
HISTORY = 30

assert set(KINDS) == {kind for kind, _ in Run.KINDS}, "every run kind has a default"


class LimitRefused(ValueError):
    """Why a limit can't be set or cleared: said to the caller as it is."""


def _kind(kind) -> str:
    if not isinstance(kind, str) or kind not in DEFAULTS:  # a list or an object can't be looked up: a 400, never a 500
        raise LimitRefused(f"kind must be one of {', '.join(KINDS)}")
    return kind


def _minutes(minutes) -> int:
    if isinstance(minutes, bool) or not isinstance(minutes, int):
        raise LimitRefused("minutes must be a whole number")
    if not MIN_MINUTES <= minutes <= MAX_MINUTES:
        raise LimitRefused(f"minutes must be between {MIN_MINUTES} and {MAX_MINUTES}")
    return minutes


def active(project: Project):
    return project.run_limits.filter(cleared_at__isnull=True)


def limit_for(project: Project, kind: str) -> int:
    """``kind``'s limit for ``project`` now, in minutes: its row in force, else the default."""
    row = active(project).filter(kind=kind).order_by("-set_at", "-pk").first()
    return row.minutes if row is not None else DEFAULTS[kind]


def set_limit(project: Project, *, kind, minutes, by: str) -> RunLimit:
    """``kind``'s limit for ``project``, replacing (clearing) the one in force."""
    kind, minutes = _kind(kind), _minutes(minutes)
    now = timezone.now()
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()  # one setter at a time per project
        replaced = list(active(project).filter(kind=kind).select_for_update())
        for old in replaced:
            old.cleared_by, old.cleared_at = by[:40], now
            old.save(update_fields=["cleared_by", "cleared_at"])
        row = RunLimit.objects.create(project=project, kind=kind, minutes=minutes, set_by=by[:40], set_at=now)
        for old in replaced:
            emit("run_limit.cleared", old, {**_summary(old), "by": by, "replaced_by": row.pk})
        emit("run_limit.set", row, {**_summary(row), "by": by})
    return row


def clear_limit(project: Project, *, kind, by: str) -> RunLimit:
    """Clear ``kind``'s limit for ``project``: its runs take the default again. The row is kept for the record."""
    kind = _kind(kind)
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()
        rows = list(active(project).filter(kind=kind).select_for_update())
        if not rows:
            raise LimitRefused(f"{kind} uses its default ({DEFAULTS[kind]} min) already")
        now = timezone.now()
        for row in rows:
            row.cleared_by, row.cleared_at = by[:40], now
            row.save(update_fields=["cleared_by", "cleared_at"])
            emit("run_limit.cleared", row, {**_summary(row), "by": by})
    return rows[0]


def _summary(row: RunLimit) -> dict:
    return {"kind": row.kind, "minutes": row.minutes, "default": DEFAULTS[row.kind]}


def payload(row: RunLimit) -> dict:
    return {"id": row.pk, "kind": row.kind, "minutes": row.minutes, "set_by": row.set_by, "set_at": row.set_at,
            "cleared_by": row.cleared_by, "cleared_at": row.cleared_at,
            "state": "cleared" if row.cleared_at is not None else "active"}


def limits_payload(project: Project) -> dict:
    """What the Setup tab shows: per kind, its default, the project's row (``minutes`` null without one) and the limit
    in force; the range a limit may take; the history, newest first."""
    rows = {row.kind: row for row in active(project).order_by("set_at", "pk")}  # the latest wins

    def kind_row(kind: str) -> dict:
        row = rows.get(kind)
        return {"kind": kind, "default_min": DEFAULTS[kind], "minutes": row.minutes if row else None,
                "effective_min": row.minutes if row else DEFAULTS[kind], "id": row.pk if row else None,
                "set_by": row.set_by if row else "", "set_at": row.set_at if row else None}

    return {"kinds": [kind_row(kind) for kind in KINDS], "min": MIN_MINUTES, "max": MAX_MINUTES,
            "history": [payload(r) for r in project.run_limits.order_by("-set_at", "-pk")[:HISTORY]]}
