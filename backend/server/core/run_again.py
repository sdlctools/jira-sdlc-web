"""**A run that stopped for a mechanical reason goes on**: the usage limit (JSW-47), or a run the app lost (JSW-19). One rule
for every job, below both versions (``core.jobs``, ``core.job_runs``), which queue the run it says each in its own way.

| the run | then |
| -- | -- |
| stopped on the usage limit | its session goes on (before it had one: the same run once more), not before the reset while the window is still closed (``usage_limit.limit_hold``) |
| lost, with a session | its session goes on, once |
| lost before it had one | the same run once more, as it was |
| lost again after that | it doesn't go on: why |
| anything else | not mechanical: how it ended is its own |

Whether it has a conversation to go on with is ``core.go_on``'s to say, as for every run (``session_made``).

**What its session is told** (``resume_note``, ``lost_note``; the user's own resume says the same, ``setup_runs.queue_resume``, and
Continue after any other stop, ``continue_note``, JSW-177): the truth about its stop, when and by whom; that the commands it had
running in the background may still run (which do can't be known here: ``core.worker_proc``, *What it doesn't reach*); and each of its subagents that stopped with it and hasn't finished since
(``core.run_subagents``), by its description and its id. Claude Code resumes none by itself, but SendMessage to its id does: its conversation goes on, a
command cut off in the middle included, and one started by another subagent too. It answers "could not be resumed" once the
transcript is gone, so the note says what to do then. With no such subagent the note is its first lines alone. What the person
adds comes last, in their own words (``with_message``). A chat's next message after a turn that stopped is a new one, not asked to
go on: it is told of the stop alone (``turn_note``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone

from . import context_limit, go_on, liveness, run_subagents
from .models import Run
from .subagents import one_line
from .usage_limit import limit_hold

LOST_NOTE = "Your run stopped when the app lost it (a restart, or its worker died) at {at}; continue where you stopped."
CANCELLED_NOTE = "Your run was stopped at {at}: {by} cancelled it. Continue where you stopped."
FAILED_NOTE = "Your run ended at {at} before its work was done: {why}. Continue where you stopped."
FULL_NOTE = "Your run stopped at {at} at its context limit, which was raised since; continue where you stopped."
TURN_NOTE = "your last turn was stopped at {at}: {why}."
BACKGROUND = ("Commands you had running in the background may have ended with it or may still run, above all one you had detached: "
              "look before you start any of them again.")
SAID = "The person who continues it says:"
WHY_MAX = 300
# What a session is told of its subagents (``subagents_request``): which, then what to do with them.
REQUEST_LIMIT = "{count} stopped on the usage limit and {hasnt} finished since:"
REQUEST_LOST = "{count} stopped before the work was done, on the usage limit or cut off with your run, and {hasnt} finished since:"
REQUEST_DO = """Resume each one with SendMessage to its agent id: it still has its whole conversation, so tell it to go on from where \
it stopped. If that is refused, start it again with the same task. Leave out one whose work was done since, by another \
subagent or by you. Once they end, use what they report. Say in your report which you resumed, which you started again \
and which you left out."""
NAMED_MAX = 40  # by description and id; the rest by id alone, up to IDS_MAX: a note has a limit (setup_runs.NOTE_MAX)
IDS_MAX = 200
NAME_MAX = 100


@dataclass(frozen=True)
class Again:
    """How to queue the run that goes on: ``resumes``, in the stopped one's session, told ``note``; else as that one was."""

    resumes: bool
    note: str = ""
    not_before: datetime | None = None
    limit_resume: bool = False
    lost_resume: bool = False


def _name(agent) -> str:
    return f'"{one_line(agent.text("description"), NAME_MAX) or "no description"}"'


def _named(one, among: set[str]) -> str:
    said = f"- {_name(one.agent)}, agent id {one.agent.id}"
    if one.starter is None:
        return said
    if one.starter.id in among:  # it is told to go on itself, and this one is its own to wake
        return f"{said}: started by {_name(one.starter)}, in this list too, so have that one resume it"
    return f"{said} (started by your subagent {_name(one.starter)})"


def subagents_request(standings: list) -> str:
    """What asks a session to resume ``standings``, its subagents that stopped (``run_subagents.to_resume``); "" for none."""
    if not standings:
        return ""
    lost = any(one.state != "limit" for one in standings)
    among = {one.agent.id for one in standings}
    count = "1 of your subagents" if len(standings) == 1 else f"{len(standings)} of your subagents"
    lines = [_named(one, among) for one in standings[:NAMED_MAX]]
    if rest := [one.agent.id for one in standings[NAMED_MAX:]]:
        left = f", and {len(rest) - IDS_MAX} more" if len(rest) > IDS_MAX else ""
        lines.append(f"- and by agent id alone: {', '.join(rest[:IDS_MAX])}{left}")
    head = (REQUEST_LOST if lost else REQUEST_LIMIT).format(count=count, hasnt="hasn't" if len(standings) == 1 else "haven't")
    return "\n".join([head, *lines, "", REQUEST_DO])


def _note(first: str, request: str) -> str:
    return "\n\n".join(part for part in (f"{first} {BACKGROUND}", request) if part)


def with_message(note: str, message: str) -> str:
    """``note`` with what the person says, in their own words, after it."""
    return f"{note}\n\n{SAID}\n\n{message.strip()}" if message.strip() else note


def _at(run: Run, now: datetime) -> str:
    return (run.finished or now).astimezone(dt_timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def resume_note(run: Run, now: datetime) -> str:
    """What the resume of ``run``, stopped on the usage limit, tells its session."""
    from .setup_runs import RESUME_NOTE

    return _note(RESUME_NOTE.format(at=_at(run, now)), subagents_request(run_subagents.to_resume(run)))


def lost_note(run: Run, now: datetime) -> str:
    """What the resume of ``run``, which the app lost, tells its session."""
    return _note(LOST_NOTE.format(at=_at(run, now)), subagents_request(run_subagents.to_resume(run)))


def cancelled_by(run: Run) -> str:
    """Who cancelled ``run``; "" when it wasn't, or nobody wrote it down."""
    said = (run.error or "").strip().split("\n", 1)[0]
    return said.removeprefix("cancelled by ") if run.status == "cancelled" and said.startswith("cancelled by ") else ""


def continue_note(run: Run) -> str:
    """What ``run`` tells the session of the one it carries on, which stopped short: how that ended, read as this one starts,
    then its own note, the person's message."""
    before = run.revises
    now, cut_off = before.finished or run.created, subagents_request(run_subagents.to_resume(before))
    if before.outcome == "limit_stopped":
        said = resume_note(before, now)
    elif liveness.was_lost(before):
        said = lost_note(before, now)
    elif before.outcome == context_limit.REACHED:
        said = _note(FULL_NOTE.format(at=_at(before, now)), cut_off)
    elif before.status == "cancelled":
        said = _note(CANCELLED_NOTE.format(at=_at(before, now), by=cancelled_by(before) or "someone"), cut_off)
    else:
        why = one_line(before.error, WHY_MAX).rstrip(".") or "no reason was recorded"
        said = _note(FAILED_NOTE.format(at=_at(before, now), why=why), cut_off)
    return with_message(said, run.note)


def turn_note(before: Run | None) -> str:
    """What a chat's next message says first when the turn it follows, ``before``, stopped short; "" when it finished."""
    if before is None or before.status == "done":
        return ""
    why = (f"{cancelled_by(before) or 'someone'} cancelled it" if before.status == "cancelled" else
           "it met the usage limit" if before.outcome == "limit_stopped" else
           "the app lost it (a restart, or its worker died)" if liveness.was_lost(before) else
           one_line(before.error, WHY_MAX).rstrip(".") or "no reason was recorded")
    return f"{TURN_NOTE.format(at=_at(before, before.created), why=why)} {BACKGROUND}"


def again(run: Run, now: datetime) -> Again | str | None:
    """What carries ``run`` on; a text, why it stopped mechanically and can't go on; None when it wasn't mechanical."""
    session = go_on.session_made(run)
    if run.outcome == "limit_stopped":
        # Not before the reset, while the window is closed: the user's word (JSW-65) or a later run may have opened it.
        ahead = run.limit_resets_at if run.limit_resets_at and run.limit_resets_at > now else None
        return Again(session, resume_note(run, now), limit_resume=True,
                     not_before=ahead if ahead and limit_hold(now) is not None else None)
    if liveness.was_lost(run):
        if run.lost_resume:
            return f"was lost again after its resume: {run.error}"
        if session:
            return Again(True, lost_note(run, now), lost_resume=True)
        return Again(False, lost_resume=True)
    return None
