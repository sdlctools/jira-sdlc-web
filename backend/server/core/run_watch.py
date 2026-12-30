"""What a live run's heartbeat does about its limits (``core.run_limits``), after it read the stream (``run_activity.Tail``).

**Its context.** At its limit the run is told, once (``context_limit.reached``). Some way past where it was told (``end_at``) the
beat answers False and the worker stops it, ``full`` saying why. A limit made lower than what a run holds tells it first too. What counts is its own conversation as its last request
measured it: a subagent at work is another conversation, and the run is told when it goes on itself.

**The usage limit** (JSW-177). A session it refused has stopped, but its process stays while a command it had started in the
background still runs: for minutes, or hours. Once ``LIMIT_BEATS`` beats in a row see the stop (``run_activity.LimitWatch``;
the second leaves time for a process that is just ending by itself), the beat answers False and the worker ends the process,
that command with it, ``limited`` saying why. The run then ends as any that stopped on the limit, and its resume says that its
background commands were ended (``core.run_again``).

**Its time**: one ``run.over_time`` once it worked longer than its kind's minutes, a card's wait not counted (``held``, the
seconds the worker says it was held, kept as ``Run.held_s``). It says how long, what the run does or waits for, and whether it
is quiet. A second one only if it goes quiet after the first; none after that. Nothing here stops a run for its time.

Both limits are read on every beat: a change counts at once. What was said is kept on the row and raised by a conditional
update, so a second worker's beat never says it twice.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from . import context_limit, run_activity, run_limits
from .context_hook import WINDOW
from .events import emit
from .models import Run

log = logging.getLogger(__name__)

LIMIT_BEATS = 2


def worked(run: Run, now=None) -> timedelta:
    """How long ``run`` has worked: since it started (to its end), what a card held it left out."""
    if run.started is None:
        return timedelta(0)
    return (run.finished or now or timezone.now()) - run.started - timedelta(seconds=run.held_s)


def notice_at(run: Run):
    """When a run's notice is due: its start, its minutes, and what a card held it; None: it gets none."""
    if run.started is None or run.time_limit_min is None:
        return None
    return run.started + timedelta(minutes=run.time_limit_min, seconds=run.held_s)


def over_time(run: Run, now=None) -> dict | None:
    """``{limit_min, worked_min}`` of a running run past its minutes; else None."""
    now = now or timezone.now()
    due = notice_at(run)
    if run.status != "running" or due is None or now < due:
        return None
    return {"limit_min": run.time_limit_min, "worked_min": int(worked(run, now).total_seconds() // 60)}


class Watch:
    def __init__(self, run: Run, tail: run_activity.Tail, folder: Path):
        self.run, self.tail, self.folder = run, tail, folder
        self.held = 0.0
        self.told = False
        self.full: int | None = None  # what it held when the app ended it
        self.refusals = 0  # the beats in a row that saw it stopped on the usage limit

    @property
    def limited(self) -> bool:
        """The app ended it: it had stopped on the usage limit, and its process hadn't."""
        return self.refusals >= LIMIT_BEATS

    @property
    def ended_it(self) -> bool:
        """The app ended it for a limit of its own, never for a cancel."""
        return self.limited or self.full is not None

    def resume(self) -> None:
        """Of a run whose worker is gone: what that one knew, read again from the row, the folder and the whole stream."""
        self.held, self.told = self.run.held_s, bool(self.run.context_stop)
        self.tail.tokens, self.tail.window = run_limits.tokens_for(self.run.project, self.run.kind), self._window()
        while self.tail.read():
            pass

    def moved(self, seconds: float) -> None:
        """A card held the run for another ``seconds``."""
        self.held += max(seconds, 0.0)

    def beat(self) -> bool:
        """One beat, the stream read; False: end the run. A failure to read or write says nothing about the run."""
        try:
            tokens = run_limits.tokens_for(self.run.project, self.run.kind)
            self.tail.tokens, self.tail.window = tokens, self._window()
            self.tail.update(self.run)
            self._keep(minutes=run_limits.minutes_for(self.run.project, self.run.kind), tokens=tokens)
            self._time()
            self.refusals = self.refusals + 1 if self.tail.limit.stopped() is not None else 0
            return not self.limited and self._context(tokens)
        except Exception:  # noqa: BLE001 - the heartbeat is what keeps the run alive
            log.exception("run %s: watching its limits failed", self.run.pk)
            return True

    def _window(self) -> int | None:
        """The session's window as its hook kept it (``core/context_hook.py``); None before its first call."""
        try:
            return int((self.folder / WINDOW).read_text())
        except (OSError, ValueError):
            return None

    def _keep(self, *, minutes: int | None, tokens: int | None) -> None:
        now = {"time_limit_min": minutes, "held_s": int(self.held),
               "context_limit": run_limits.effective(tokens, self.tail.shown.get("window"))}
        changed = {k: v for k, v in now.items() if getattr(self.run, k) != v}
        if changed and Run.objects.filter(pk=self.run.pk, status="running").update(**changed):
            for name, value in changed.items():
                setattr(self.run, name, value)

    def _context(self, tokens: int | None) -> bool:
        context, window = self.tail.shown.get("context"), self.tail.shown.get("window")
        limit = run_limits.effective(tokens, window)
        if limit is None or context is None:
            return True
        if self.told:  # ended only some way past where it was told, whatever a change made of the limit since
            told = self.run.context_stop or {}
            end = run_limits.end_at(max(told.get("limit") or 0, told.get("context") or 0) or limit, window)
        else:
            end = run_limits.end_at(max(limit, context), window)
        if context >= end:
            self.full = context
            return False
        if context >= limit and not self.told:
            context_limit.reached(self.run, self.folder, context, limit)
            self.told = True
        return True

    def _time(self) -> None:
        from .asks import run_waiting
        from .setup_runs import event

        now = timezone.now()
        if self.run.time_noticed == "quiet" or over_time(self.run, now) is None:
            return
        row = Run.objects.get(pk=self.run.pk)
        waiting = run_waiting(row.pk)
        quiet = run_activity.quiet_min(row, waiting=waiting, now=now)
        if row.time_noticed == "over" and quiet is None:
            self.run.time_noticed = "over"
            return
        said = "quiet" if quiet is not None else "over"
        with transaction.atomic():
            below = ("", "over") if said == "quiet" else ("",)
            if Run.objects.filter(pk=row.pk, status="running", time_noticed__in=below).update(time_noticed=said):
                emit(event(row, "over_time"), row, {
                    "key": row.issue_key, "limit_min": self.run.time_limit_min,
                    "worked_min": int(worked(self.run, now).total_seconds() // 60),
                    "doing": (row.activity or {}).get("tool") or "", "waiting": waiting, "quiet_min": quiet,
                    "again": row.time_noticed == "over"})
        self.run.time_noticed = said
