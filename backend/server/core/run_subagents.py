"""How a run's subagents stand, for every kind of run alike: a playground's turn, an issue's run, a job's agent.

**The one place that says it**, from what Claude Code's transcripts say (``core.subagents``) and which run was under way.
Read from here: the Subagents tab (``core.playground_agents``), a run's end and a turn's card (``unfinished_subagents`` in
``GET runs/<id>/``, the run's follow and ``GET playgrounds/<id>/chat/``, so in ``jsw run show`` and ``jsw playground
chat``), and the note a resume tells the session (``core.run_again``). Nothing is kept: a subagent that finishes later is
off every one of them at the next read.

A session's runs are those with its id: a run, then its resumes, its revisions or a chat's next turns. Each subagent has
two of them (``Standing``): the run it **began** in (its top one did: what a subagent started is beside it), which the tab
groups by, and the run it **last worked** in, whose end names it when it never finished. So one that a later turn resumed
and the limit stopped again is named by that turn, and one that nobody resumed stays with the turn it stopped in.

**Unfinished** (``unfinished``): it stopped on the usage limit (``limit``), failed, was stopped, or was cut off (``lost``),
and its id hasn't worked since. Nothing here can tell whether another subagent did its work under another id: it stays
listed, and the session judges.

**One press** (``ask``): when a run ended and only its subagents were stopped by the limit, its session is sent the request
a resume's note makes (``run_again.subagents_request``), as its next message: a chat's next turn, another run's revision.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from . import subagents
from .models import Run

UNFINISHED = ("limit", "failed", "stopped", "lost")
LIVE = ("queued", "running")


@dataclass(frozen=True)
class Standing:
    agent: subagents.Subagent
    state: str  # one of subagents.STATES
    began: int  # the run under way when its top one started
    worked: int  # the run under way when it last did something
    starter: subagents.Subagent | None = None  # the subagent that started it; None when the session itself did


def _under_way(rows: list[Run], at) -> int:
    """The run of ``rows`` (oldest first) under way ``at`` a time; the first when that isn't known."""
    return next((r for r in reversed(rows) if at is not None and r.started is not None
                 and r.started - timedelta(seconds=1) <= at), rows[0]).pk


def of_session(rows: list[Run]) -> list[Standing]:
    """The subagents of one session, whose runs are ``rows``, oldest first."""
    if not rows or not rows[0].session_id:
        return []
    project, session, latest = rows[0].project, rows[0].session_id, rows[-1]
    found = subagents.of_session(project, session, subagents.folder_at(rows[0].checkout_path or project.repo_path, session))
    # The run under way is the session's process: one silent since before it went with an earlier run's.
    running = latest.started if latest.status == "running" else None
    standings = []
    for one, agent in found.items():
        alive = running is not None and (agent.mtime is None or agent.mtime >= running)
        read = agent.read
        # What a subagent started is beside it, even when a later run woke it.
        top = found[subagents.top_of(found, one)].read
        standings.append(Standing(agent, subagents.state_of(agent, alive, grace=timedelta(0)),
                                  _under_way(rows, top.started or read.started), _under_way(rows, read.last or read.started),
                                  found.get(agent.parent)))
    return sorted(standings, key=lambda s: (str(s.agent.read.started or ""), s.agent.id))


def session_runs(run: Run) -> list[Run]:
    """Every run of ``run``'s session, oldest first."""
    if not run.session_id:
        return []
    return list(Run.objects.filter(project=run.project_id, session_id=run.session_id).select_related("project")
                .only("pk", "session_id", "checkout_path", "status", "started", "project").order_by("created", "pk"))


def _row(standing: Standing) -> dict:
    agent = standing.agent
    return {"id": agent.id, "description": subagents.one_line(agent.text("description")), "state": standing.state,
            "parent": agent.parent}


def unfinished(rows: list[Run], standings: list[Standing] | None = None) -> dict[int, list[dict]]:
    """Of one session's runs (``rows``, oldest first), by the id of each that ended: the subagents that last worked in it
    and never finished, ``{id, description, state, parent}`` each, the oldest first."""
    named: dict[int, list[dict]] = {}
    ended = {r.pk for r in rows if r.status not in LIVE}
    for one in of_session(rows) if standings is None else standings:
        if one.state in UNFINISHED and one.worked in ended:
            named.setdefault(one.worked, []).append(_row(one))
    return named


def of_run(run: Run) -> list[dict]:
    """``unfinished_subagents``: those ``run``'s end names. [] while it is under way."""
    return [] if run.status in LIVE else unfinished(session_runs(run)).get(run.pk, [])


def to_resume(run: Run) -> list[Standing]:
    """The subagents a session that ``run`` was the last of is asked to resume: every one the limit stopped, in whichever
    of its runs, and those cut off with ``run`` as its process ended (JSW-177: at the limit too, or by a cancel), never those
    cut off with an earlier one."""
    return [one for one in of_session(session_runs(run))
            if one.state == "limit" or (one.state == "lost" and one.worked == run.pk)]


def ask(run: Run, *, by: str, agent=None, little_room: bool = False) -> Run:
    """The one press: ``run``'s session asked to resume its subagents the limit stopped. ``little_room``: also in a
    conversation with little room left, which whoever presses was told (backlog 1148). :class:`setup_runs.RunRefused`
    with the reason."""
    from . import go_on, instance_guard, playground_agents, playground_chat, setup_runs
    from .run_again import subagents_request

    instance_guard.refuse("ask a session to resume its subagents", key=run.issue_key)
    if run.status in LIVE:
        raise setup_runs.RunRefused(f"run {run.pk} is {run.status}: wait for it to end")
    way = go_on.answer(run)
    if way.run == run and way.how == go_on.RESUME:
        raise setup_runs.RunRefused(f"run {run.pk} stopped on the usage limit itself: resume it, and it is asked the same")
    if not (request := subagents_request([one for one in to_resume(run) if one.state == "limit"])):
        raise setup_runs.RunRefused(f"none of run {run.pk}'s subagents is stopped on the usage limit")
    if run.kind != setup_runs.PLAYGROUND:
        return setup_runs.queue_revision(run, by=by, note=request, agent=agent, little_room=little_room)
    if run.instance is None:
        raise setup_runs.RunRefused("its playground is gone")
    if reason := playground_agents.refusal(run.instance, playground_agents.INSTEAD):
        raise setup_runs.RunRefused(reason)
    try:
        return playground_chat.say(run.instance, request, by=by, agent=agent, chat=playground_chat.chat_of(run),
                                   little_room=little_room)
    except playground_chat.ChatRefused as exc:
        raise setup_runs.RunRefused(str(exc)) from None
