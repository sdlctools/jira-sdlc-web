"""A project's two limits per kind of run: how long before one notice, and how much its conversation may hold.

**Time is only a notice.** Past its kind's minutes (``DEFAULTS``, or the project's row; a row may say none) a run gets one
``run.over_time`` and works on. **No run is ever stopped by time**: nothing here or in ``core.setup_runs`` gives its worker
a timeout. What a card held it isn't counted (``Run.held_s``).

**Context is the hard one**: ``DEFAULT_TOKENS``, or the project's row. A run that reaches it takes no new work and stops
there (``core.context_limit``). One that doesn't is ended before its window is full:

| the line | where |
| -- | -- |
| its limit (``effective``) | the tokens set, at most ``ROOM_SHARE`` of its model's window, so a small window leaves room too |
| its end (``end_at``) | ``END_ROOM`` tokens past where it was told (in a small window 7% of it), never past ``END_SHARE`` of the window |

A lead's handover run has no context limit: it only writes the brief of a conversation that may be nearly full.

**A change counts at once**, for the runs under way too: each beat reads the limit in force (``core.run_watch``), so a
person who sees a run come near can give it more. What was done stays: a run already told to stop stops, and a
notice already given isn't given again.

A project's rows (``RunLimit``, the Setup tab's Workers section) are set and cleared by staff, every change kept (who,
when) with an event (``run_limit.set``, ``run_limit.cleared``). Clearing restores the default.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from .events import emit
from .models import Project, Run, RunLimit

TIME, CONTEXT = "time", "context"
WHAT = (TIME, CONTEXT)
DEFAULTS = {"survey": 45, "stack": 90, "release": 30, "executor": 120, "assigner": 60, "reviewer": 60, "qa": 45,
            "handover": 20, "manager": 90, "agent": 60, "convert": 45, "playground": 60,  # playground: one chat turn (JSW-124)
            "task": 60}  # one agent of a job of version 2
KINDS = tuple(DEFAULTS)
MIN_MINUTES, MAX_MINUTES = 5, 1440
DEFAULT_TOKENS = 900_000
MIN_TOKENS, MAX_TOKENS = 100_000, 5_000_000
NO_CONTEXT = ("handover",)
ROOM_SHARE, END_SHARE = 0.90, 0.97
END_ROOM = 70_000  # what its end may take: its last step, a commit, its report
HISTORY = 30

assert set(KINDS) == {kind for kind, _ in Run.KINDS}, "every run kind has a default"


class LimitRefused(ValueError):
    """Why a limit can't be set or cleared: said to the caller as it is."""


def _kind(kind) -> str:
    if not isinstance(kind, str) or kind not in DEFAULTS:  # a list or an object can't be looked up: a 400, never a 500
        raise LimitRefused(f"kind must be one of {', '.join(KINDS)}")
    return kind


def _whole(value, what: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise LimitRefused(f"{what} must be a whole number")
    if not low <= value <= high:
        raise LimitRefused(f"{what} must be between {low:,} and {high:,}")
    return value


def active(project: Project, what: str):
    return project.run_limits.filter(cleared_at__isnull=True, what=what)


def _row(project: Project, kind: str, what: str) -> RunLimit | None:
    return active(project, what).filter(kind=kind).order_by("-set_at", "-pk").first()


def minutes_for(project: Project, kind: str) -> int | None:
    """After how many minutes of work a run of ``kind`` gets its notice, now; None: it gets none."""
    row = _row(project, kind, TIME)
    return row.minutes if row is not None else DEFAULTS[kind]


def tokens_for(project: Project, kind: str) -> int | None:
    """How many tokens the conversation of a run of ``kind`` may hold, now; None: this kind has no such limit."""
    if kind in NO_CONTEXT:
        return None
    row = _row(project, kind, CONTEXT)
    return row.tokens if row is not None else DEFAULT_TOKENS


def effective(tokens: int | None, window: int | None) -> int | None:
    """Where a run is told to stop: ``tokens``, but in a small window its ``ROOM_SHARE``."""
    if tokens is None:
        return None
    return min(tokens, round(window * ROOM_SHARE)) if window else tokens


def end_at(asked: int, window: int | None) -> int:
    """Where a run told to stop at ``asked`` tokens is ended when it didn't, before its window is full."""
    if not window:
        return asked + END_ROOM
    return min(asked + min(END_ROOM, round(window * (END_SHARE - ROOM_SHARE))), round(window * END_SHARE))


def set_limit(project: Project, *, kind, what=TIME, value, by: str) -> RunLimit:
    """``kind``'s limit for ``project``, replacing (clearing) the one in force. ``value``: the minutes (None: no notice)
    or the tokens, by ``what``."""
    kind = _kind(kind)
    if what not in WHAT:
        raise LimitRefused(f"what must be one of {', '.join(WHAT)}")
    if what == CONTEXT:
        if kind in NO_CONTEXT:
            raise LimitRefused(f"a {kind} run has no context limit")
        value = _whole(value, "tokens", MIN_TOKENS, MAX_TOKENS)
    elif value is not None:
        value = _whole(value, "minutes", MIN_MINUTES, MAX_MINUTES)
    now = timezone.now()
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()  # one setter at a time per project
        replaced = list(active(project, what).filter(kind=kind).select_for_update())
        for old in replaced:
            old.cleared_by, old.cleared_at = by[:40], now
            old.save(update_fields=["cleared_by", "cleared_at"])
        row = RunLimit.objects.create(project=project, kind=kind, what=what, set_by=by[:40], set_at=now,
                                      **{"tokens" if what == CONTEXT else "minutes": value})
        for old in replaced:
            emit("run_limit.cleared", old, {**_summary(old), "by": by, "replaced_by": row.pk})
        emit("run_limit.set", row, {**_summary(row), "by": by})
    return row


def clear_limit(project: Project, *, kind, what=TIME, by: str) -> RunLimit:
    """Clear ``kind``'s limit for ``project``: its runs take the default again. The row is kept for the record."""
    kind = _kind(kind)
    if what not in WHAT:
        raise LimitRefused(f"what must be one of {', '.join(WHAT)}")
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()
        rows = list(active(project, what).filter(kind=kind).select_for_update())
        if not rows:
            default = f"{DEFAULTS[kind]} min" if what == TIME else f"{DEFAULT_TOKENS:,} tokens"
            raise LimitRefused(f"{kind} uses its default ({default}) already")
        now = timezone.now()
        for row in rows:
            row.cleared_by, row.cleared_at = by[:40], now
            row.save(update_fields=["cleared_by", "cleared_at"])
            emit("run_limit.cleared", row, {**_summary(row), "by": by})
    return rows[0]


def _summary(row: RunLimit) -> dict:
    if row.what == CONTEXT:
        return {"kind": row.kind, "what": CONTEXT, "tokens": row.tokens, "default": DEFAULT_TOKENS}
    return {"kind": row.kind, "what": TIME, "minutes": row.minutes, "default": DEFAULTS[row.kind]}


def payload(row: RunLimit) -> dict:
    return {"id": row.pk, "kind": row.kind, "what": row.what, "minutes": row.minutes, "tokens": row.tokens,
            "set_by": row.set_by, "set_at": row.set_at, "cleared_by": row.cleared_by, "cleared_at": row.cleared_at,
            "state": "cleared" if row.cleared_at is not None else "active"}


def _shown(row: RunLimit | None, default: int | None, field: str) -> dict:
    """One limit of one kind: its default, whether the project set its own (``set``), and what is in force (``value``)."""
    return {"default": default, "set": row is not None, "value": getattr(row, field) if row else default,
            "set_by": row.set_by if row else "", "set_at": row.set_at if row else None}


def limits_payload(project: Project) -> dict:
    """What the Setup tab shows: per kind its ``time`` (``value`` null: no notice) and its ``context`` (null: this kind has
    none); the range each may take; the history, newest first."""
    rows = {(row.kind, row.what): row for row in
            project.run_limits.filter(cleared_at__isnull=True).order_by("set_at", "pk")}  # the latest wins
    return {
        "kinds": [{"kind": kind, "time": _shown(rows.get((kind, TIME)), DEFAULTS[kind], "minutes"),
                   "context": None if kind in NO_CONTEXT else
                   _shown(rows.get((kind, CONTEXT)), DEFAULT_TOKENS, "tokens")} for kind in KINDS],
        "minutes": {"min": MIN_MINUTES, "max": MAX_MINUTES}, "tokens": {"min": MIN_TOKENS, "max": MAX_TOKENS},
        "history": [payload(r) for r in project.run_limits.order_by("-set_at", "-pk")[:HISTORY]],
    }
