"""**A run that stopped for a mechanical reason goes on**: the usage limit (JSW-47), or a run the app lost (JSW-19). One rule
for every job, below both versions (``core.jobs``, ``core.job_runs``), which queue the run it says each in its own way.

| the run | then |
| -- | -- |
| stopped on the usage limit | its session goes on (before it had one: the same run once more), not before the reset while the window is still closed (``usage_limit.limit_hold``) |
| lost, with a session | its session goes on, once |
| lost before it had one | the same run once more, as it was |
| lost again after that | it doesn't go on: why |
| anything else | not mechanical: how it ended is its own |
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone

from .models import Run
from .usage_limit import limit_hold

LOST_NOTE = "Your run stopped when the app lost it (a restart, or its worker died) at {at}; continue where you stopped."


@dataclass(frozen=True)
class Again:
    """How to queue the run that goes on: ``resumes``, in the stopped one's session, told ``note``; else as that one was."""

    resumes: bool
    note: str = ""
    not_before: datetime | None = None
    limit_resume: bool = False
    lost_resume: bool = False


def again(run: Run, now: datetime, *, session: bool) -> Again | str | None:
    """What carries ``run`` on; a text, why it stopped mechanically and can't go on; None when it wasn't mechanical.
    ``session``: whether there is one to resume."""
    from . import liveness
    from .setup_runs import RESUME_NOTE, resumable

    if run.outcome == "limit_stopped":
        if not resumable(run):
            return f"stopped on the usage limit and can't be resumed: {run.reply_closed or 'no session'}"
        # Not before the reset, while the window is closed: the user's word (JSW-65) or a later run may have opened it.
        ahead = run.limit_resets_at if run.limit_resets_at and run.limit_resets_at > now else None
        at = (run.finished or now).astimezone(dt_timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        return Again(session, RESUME_NOTE.format(at=at), limit_resume=True,
                     not_before=ahead if ahead and limit_hold(now) is not None else None)
    if liveness.was_lost(run):
        if run.lost_resume:
            return f"was lost again after its resume: {run.error}"
        if session:
            at = (run.finished or now).strftime("%Y-%m-%d %H:%M UTC")
            return Again(True, LOST_NOTE.format(at=at), lost_resume=True)
        return Again(False, lost_resume=True)
    return None
