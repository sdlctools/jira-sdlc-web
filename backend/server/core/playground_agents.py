"""A playground's subagents: those its chats started, and a lead conversation's that were linked to it.

A **caller** is a chat of the playground (``core.playground_chat``) or a lead conversation (``core.agents``), which works
from its own folder. The page's Subagents tab groups them by caller, then by **batch**: the person's message that led to
them, then a row each (``core.subagents``: what each is read from, its state, its cost).

**A chat's** are its sessions' own, found by themselves; a batch is the turn under way when they started. **A lead's** are
its to name: ``jsw playground agent <playground> <agent id>`` (``link``, a ``PlaygroundAgent`` row) as it starts one (the
Agent tool answers with the id), or later, its session named, while its files are there. What a subagent started itself
comes with it. A subagent is one playground's: that of the nearest linked one above it, itself included.

**Not linked yet** (``unlinked``): a lead's subagent that edited files in this worktree (its edit tools' paths) and that
nobody linked is offered, never counted, until someone links it. One that another playground counts, through a linked one
above it, is offered with that playground's name.

**Costs are counted once.** A chat's subagents are inside what its run cost already (Claude Code's ``total_cost_usd``): a
part of the chat's cost, never added to it. A lead's are in no run of the app's: they are added to the playground's total.
``cost_usd`` sums what is known, null when nothing is, and ``unknown`` counts what isn't (a model without prices, a
transcript that is gone, a chat whose first turn hasn't ended): a total with any is "at least". Convert to issue's runs
are not in it.

**Context and tokens.** A row's ``context`` of ``window`` is how full its conversation is now, or was at its end;
``tokens`` is all it used (``{input, cache_read, cache_write, output, total}``). A caller's ``context`` and ``window`` are
its **own** conversation's (its subagents' added up would mean nothing): a chat's as its header has them
(``playground_chat.context_of``), a lead's its session's last request. Its ``tokens`` are its subagents' **sum**, of those
known (``tokens_unknown``: how many aren't). ``context_levels``: the shares worth a warning.

**While a linked subagent works** in the worktree (``working``), a chat message, a Convert to issue and a Discard are
refused with the reason (``refusal``), as beside a run. The app can't stop it, nor know for sure it is still there, so
the asker may go on (``anyway: true``); and one whose session died is ``lost``, not working, and holds nothing back.

| who | what |
| -- | -- |
| ``GET playgrounds/<id>/agents/`` | anyone: ``read``. ``callers``, the one with the newest batch first, each ``{kind: "chat" \\| "lead", id, label, number, agents, cost_usd, unknown, chat_cost_usd, context, window, tokens, tokens_unknown, batches: [{id, at, text, run, agents: [row]}]}`` (``id``: the chat's, or the lead's session; ``number``: the chat's, by age; ``batches`` newest first; ``run``: the chat's turn); ``unlinked`` (rows, each with its ``lead``: ``{label, session}``, and the ``playground`` that counts it now, ``{id, name, project}`` or null: linking it moves it here), ``agents`` (how many are counted), ``chats``, ``runs`` (its chats' turns and its Converts), ``live`` (the chats' turn under way, else null: it may start more), ``working`` (how many of any caller's), ``holding`` (the linked ones that hold the worktree: ``[{id, description, lead}]``), ``refusal`` (what a message would be told for them), ``cost`` (``{cost_usd, unknown}``), ``context_levels`` (``{warn, high}``, percent) |
| ``POST playgrounds/<id>/agents/`` ``{agent, session?}`` | the ``run`` scope (a session with a lane is refused): link a lead's subagent: 201 with ``{linked: true, playground, agent: row}``, 200 with ``linked: false`` when it already was, 409 with the reason. ``session``: the lead conversation that started it; a lead leaves it out for its own |
| ``GET playgrounds/<id>/agents/<agent>/`` ``?session=&after=`` | anyone: its row, and its conversation from byte ``after`` on (``{agent, entries, offset}``); 404 for one this playground doesn't show |

After Convert to issue they stay with the row, as the chat does: read, never linked to.
"""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

from django.db import IntegrityError, transaction

from . import run_costs, subagents
from .events import emit
from .models import AgentSession, Instance, PlaygroundAgent, Run


class LinkRefused(Exception):
    pass


class NoSuchAgent(LookupError):
    pass


def _leads(sessions=None) -> dict[str, str]:
    """Each lead conversation's label by its session id (``sessions``': those alone); the latest of two with one id."""
    rows = AgentSession.objects.filter(role="lead").exclude(conversation_id="")
    if sessions is not None:
        rows = rows.filter(conversation_id__in=list(sessions))
    return dict(rows.order_by("created", "pk").values_list("conversation_id", "label"))


def has_any(instance: Instance) -> bool:
    return instance.agent_links.exists()


# --- what is linked ----------------------------------------------------------------------------------------------------


class _Lead:
    """One lead conversation's subagents linked to a playground, those they started with them."""

    def __init__(self, instance: Instance, session: str, links: list[PlaygroundAgent], label: str, folder: Path | None,
                 live: set[str] | None):
        self.session, self.label = session, label
        self.links = {link.agent_id: link for link in links}
        self.folder = folder
        self.alive = None if live is None else session in live
        self.found = subagents.of_session(instance.project, session, folder)
        for one in self.links:  # its files are gone: the row says what it was
            self.found.setdefault(one, subagents.Subagent(session=session, id=one))
        # From every link of the session, another playground's too: each goes with the nearest linked one above it.
        everywhere = PlaygroundAgent.objects.filter(session_id=session).values_list("agent_id", flat=True)
        self.roots = {one: root for one, root in subagents.descendants(self.found, {*everywhere, *self.links}).items()
                      if root in self.links}

    def state(self, one: str) -> str:
        return subagents.state_of(self.found[one], self.alive)

    def row(self, one: str, prices: dict, windows: dict) -> dict:
        link = self.links.get(one)
        return subagents.payload(self.found[one], self.state(one), prices, windows,
                                 description=link.description if link else "")

    def context(self, windows: dict) -> dict:
        """Its own conversation's, from Claude Code's transcript, else the app's copy of it."""
        from .recap import transcript_path

        own = self.folder.with_name(f"{self.session}.jsonl") if self.folder is not None else None
        return subagents.session_context(own if own is not None and own.is_file() else transcript_path(self.session), windows)


def _linked(instance: Instance) -> list[_Lead]:
    links: dict[str, list[PlaygroundAgent]] = {}
    for link in instance.agent_links.all():
        links.setdefault(link.session_id, []).append(link)
    if not links:
        return []
    folders, labels, live = subagents.session_folders(links), _leads(links), subagents.live_sessions()
    return [_Lead(instance, session, rows, labels.get(session) or rows[0].lead, folders.get(session), live)
            for session, rows in links.items()]


def _holding(leads: list[_Lead]) -> list[dict]:
    return [{"id": one, "description": lead.row(one, {}, {})["description"], "lead": lead.label}
            for lead in leads for one in lead.roots if lead.state(one) == "working"]


def _refusal(holding: list[dict]) -> str:
    if not holding:
        return ""
    first = holding[0]
    what = f"{first['description'] or first['id']}, started by {first['lead'] or 'a lead'}"
    more = f" and {len(holding) - 1} more" if len(holding) > 1 else ""
    return f"a subagent is working in this worktree ({what}{more}): wait for it to end, or go on anyway"


def refusal(instance: Instance) -> str:
    """Why a message, a Convert or a Discard waits now for a linked subagent ("": for none); the asker may go on."""
    return _refusal(_holding(_linked(instance)))


# --- what isn't --------------------------------------------------------------------------------------------------------


def _inside(worktree: str, paths) -> bool:
    roots = {os.path.normpath(worktree) + os.sep, os.path.realpath(worktree) + os.sep}
    return any(os.path.normpath(path).startswith(root) for path in paths for root in roots)


def _unlinked(instance: Instance, linked: list[_Lead],
              live: set[str] | None) -> list[tuple[subagents.Subagent, str, str, Instance | None]]:
    """The leads' subagents that edited files in this worktree since it was made and are linked nowhere: each as the one
    its lead started (it may be one *it* started that edited), with its state, its lead's label and the other playground it counts
    in now (through a linked one above it), None for none."""
    from .playgrounds import made

    if instance.kind != "playground" or instance.retired or not made(instance):
        return []
    labels = _leads()
    links = {(link.session_id, link.agent_id): link.instance
             for link in PlaygroundAgent.objects.select_related("instance")}
    taken = set(links) | {(lead.session, one) for lead in linked for one in lead.roots}
    offered = []
    for session, folder in subagents.session_folders(labels).items():
        found = subagents.of_session(instance.project, session, folder)
        tops: dict[str, Instance | None] = {}
        for one, agent in found.items():
            if (session, one) in taken or agent.mtime is None or agent.mtime < instance.created:
                continue
            if agent.mentions(instance.worktree_path) and _inside(instance.worktree_path, agent.read.edited):
                # Under another playground's, it is that one's until it is linked itself: offered alone, and said so.
                above = subagents.nearest(found, one, lambda up: (session, up) in links)
                if above is None:
                    tops[subagents.top_of(found, one)] = None
                else:
                    tops[one] = links[session, above]
        offered += [(found[one], subagents.state_of(found[one], None if live is None else session in live), labels[session],
                     theirs) for one, theirs in tops.items()]
    return sorted(offered, key=lambda one: (str(one[0].read.started or ""), one[0].id), reverse=True)


# --- the chats' --------------------------------------------------------------------------------------------------------


def _chat_batches(instance: Instance, rows: list[Run], prices: dict, windows: dict) -> list[dict]:
    """A chat's subagents, by the turn under way when each started (``rows``: its turns, oldest first)."""
    batches: dict[int, dict] = {}
    # The turn under way is the session's process: one silent since before it went with an earlier turn's.
    running = rows[-1].started if rows[-1].status == "running" else None
    for session in dict.fromkeys(run.session_id for run in rows if run.session_id):
        turns = [run for run in rows if run.session_id == session]
        found = subagents.of_session(instance.project, session, subagents.folder_at(turns[0].checkout_path, session))
        tops = {one: subagents.top_of(found, one) for one in found}
        for one, agent in found.items():
            # What a subagent started is beside it, in its batch, even when a later turn woke it.
            began = found[tops[one]].read.started or agent.read.started
            run = next((r for r in reversed(turns) if began is not None and r.started is not None
                        and r.started - timedelta(seconds=1) <= began), turns[0])
            batch = batches.setdefault(run.pk, {"id": str(run.pk), "at": run.created, "run": run.pk, "agents": [],
                                                "text": subagents.one_line(subagents.plain(run.note))})
            alive = running is not None and (agent.mtime is None or agent.mtime >= running)
            state = subagents.state_of(agent, alive, grace=timedelta(0))
            batch["agents"].append(subagents.payload(agent, state, prices, windows))
    return list(batches.values())


# --- the page's --------------------------------------------------------------------------------------------------------


def _sum(costs) -> dict:
    """What is known, added up (null when nothing is), and how many aren't."""
    costs = list(costs)
    known = [c for c in costs if c is not None]
    return {"cost_usd": round(sum(known), 6) if known else None, "unknown": len(costs) - len(known)}


def _tokens(parts) -> dict:
    """The tokens known, added up part by part (null when none are), and how many rows' aren't."""
    parts = list(parts)
    known = [p for p in parts if p is not None]
    return {"tokens": {k: sum(p[k] for p in known) for k in known[0]} if known else None,
            "tokens_unknown": len(parts) - len(known)}


def _caller(kind: str, one, label: str, number: int | None, batches: list[dict], chat_cost: float | None, context: dict) -> dict:
    """``context``: the caller's own, ``{context, window}``."""
    for batch in batches:
        batch["agents"].sort(key=lambda row: (row["started"] is None, str(row["started"] or ""), row["id"]))
    rows = [row for batch in batches for row in batch["agents"]]
    return {"kind": kind, "id": str(one), "label": label, "number": number, "agents": len(rows),
            **_sum(row["cost_usd"] for row in rows), "chat_cost_usd": chat_cost,
            **context, **_tokens(row["tokens"] for row in rows),
            "batches": sorted(batches, key=lambda b: (str(b["at"] or ""), b["id"]), reverse=True)}


def read(instance: Instance) -> dict:
    """The playground's subagents (the module's table)."""
    from .playground_chat import chats_of, context_of
    from .playgrounds import name_of

    prices, windows, leads = run_costs.all_prices(), run_costs.all_windows(), _linked(instance)
    callers, chat_costs = [], []
    chats = chats_of(instance)
    for number, chat in enumerate(sorted(chats), start=1):
        rows = chats[chat]
        # Claude Code reports a session's running total: the latest turn that has one says what the chat cost.
        cost = next((run.cost_usd for run in reversed(rows) if run.cost_usd is not None), None)
        chat_costs.append(cost)
        if batches := _chat_batches(instance, rows, prices, windows):
            callers.append(_caller("chat", chat, "", number, batches, cost, context_of(rows)))
    for lead in leads:
        batches: dict[str, dict] = {}
        for one, root in lead.roots.items():
            link = lead.links[root]
            batches.setdefault(link.asked_id, {"id": link.asked_id, "at": link.asked_at or link.created, "run": None,
                                               "text": subagents.plain(link.asked), "agents": []})["agents"].append(lead.row(one, prices, windows))
        callers.append(_caller("lead", lead.session, lead.label, None, list(batches.values()), None, lead.context(windows)))
    callers.sort(key=lambda c: str(c["batches"][0]["at"] or "") if c["batches"] else "", reverse=True)
    offered = _unlinked(instance, leads, subagents.live_sessions())
    holding = _holding(leads)
    lead_costs = [row["cost_usd"] for c in callers if c["kind"] == "lead" for b in c["batches"] for row in b["agents"]]
    return {
        "callers": callers,
        "unlinked": [{**subagents.payload(agent, state, prices, windows), "lead": {"label": label, "session": agent.session},
                      "playground": None if theirs is None else {
                          "id": theirs.pk, "name": name_of(theirs) or theirs.branch, "project": theirs.project.slug}}
                     for agent, state, label, theirs in offered],
        "agents": sum(c["agents"] for c in callers), "chats": len(chats),
        "runs": sum(len(rows) for rows in chats.values()) + instance.own_runs().filter(kind="convert").count(),
        "live": next((run.pk for rows in chats.values() for run in rows if run.status in ("queued", "running")), None),
        "working": sum(row["state"] == "working" for c in callers for b in c["batches"] for row in b["agents"]),
        "holding": holding, "refusal": _refusal(holding),
        "cost": _sum([*chat_costs, *lead_costs]), "context_levels": run_costs.context_levels(),
    }


def one(instance: Instance, agent_id: str, session: str = "", after: int = 0) -> dict:
    """One of the subagents ``read`` shows, with its conversation from byte ``after`` on; :class:`NoSuchAgent`."""
    shown = read(instance)
    rows = [row for c in shown["callers"] for b in c["batches"] for row in b["agents"]] + shown["unlinked"]
    row = next((r for r in rows if r["id"] == agent_id and session in ("", r["session"])), None)
    if row is None:
        raise NoSuchAgent(f"this playground has no subagent {agent_id}")
    run = next((r for r in instance.runs.filter(kind="playground", session_id=row["session"])[:1]), None)
    folder = (subagents.folder_at(run.checkout_path, row["session"]) if run is not None
              else subagents.session_folders([row["session"]]).get(row["session"]))
    agent = subagents.of_session(instance.project, row["session"], folder).get(agent_id)
    said = subagents.conversation(agent, after) if agent is not None else {"entries": [], "offset": after}
    return {"agent": row, **said}


# --- linking -----------------------------------------------------------------------------------------------------------


def link(instance: Instance, agent_id, *, session="", by: str, caller: AgentSession | None = None) -> tuple[dict, bool]:
    """Link a lead conversation's subagent to the playground: its row, and whether this call did it. ``session``: the
    lead's, needed unless ``caller`` is a lead linking its own. :class:`LinkRefused` with the reason."""
    from .playground_chat import CONVERTED
    from .playgrounds import made, name_of

    if instance.kind != "playground":
        raise LinkRefused(CONVERTED if instance.kind == "issue" else "only a playground has subagents")
    if instance.retired:
        raise LinkRefused(instance.retired_refusal)
    if not made(instance):
        raise LinkRefused("its worktree isn't made yet")
    if not subagents.valid(agent_id):
        raise LinkRefused("agent is a subagent's id, as the Agent tool gave it")
    own = caller.conversation_id if caller is not None and caller.role == "lead" else ""
    if session and not subagents.valid(session):
        raise LinkRefused("session is a lead conversation's id")
    asked_session, session = session, session or own
    if not session:
        raise LinkRefused("name the lead conversation that started it (session): only a lead leaves its own out")
    lead = AgentSession.objects.filter(role="lead", conversation_id=session).order_by("-created", "-pk").first()
    if lead is None:
        raise LinkRefused(f"{session} is no lead conversation of this app's")
    if (held := PlaygroundAgent.objects.filter(session_id=session, agent_id=agent_id)
            .select_related("instance").first()) is not None:
        if held.instance_id != instance.pk:
            raise LinkRefused(f"subagent {agent_id} is linked to {name_of(held.instance) or held.instance.branch} "
                              f"(playground {held.instance_id}) already")
        return _row_of(instance, session, agent_id), False
    folder = subagents.session_folders([session]).get(session)
    found = subagents.of_session(instance.project, session, folder)
    if agent_id not in found:
        hint = "" if asked_session else ": name its session if another lead started it"
        raise LinkRefused(f"no subagent {agent_id} in {lead.label}'s conversation{hint}")
    agent, top = found[agent_id], found[subagents.top_of(found, agent_id)]
    asked = subagents.asked_for(folder, top.text("toolUseId")) or {"id": "", "at": None, "text": ""}
    if folder is not None:  # before Claude Code deletes them; the sync goes on as they grow
        subagents.keep(instance.project, session, folder, only=subagents.descendants(found, [agent_id]))
    try:
        with transaction.atomic():
            row = PlaygroundAgent.objects.create(
                instance=instance, agent_session=lead, lead=lead.label, session_id=session, agent_id=agent_id,
                description=agent.text("description")[:300], asked=asked["text"], asked_at=asked["at"],
                asked_id=asked["id"][:80], linked_by=by[:40])
            emit("instance.agent_linked", instance, {
                "playground": name_of(instance), "link": row.pk, "agent": agent_id, "session": session, "lead": lead.label,
                "description": row.description, "by": by})
    except IntegrityError:  # linked by someone else meanwhile
        return link(instance, agent_id, session=session, by=by, caller=caller)
    return _row_of(instance, session, agent_id), True


def _row_of(instance: Instance, session: str, agent_id: str) -> dict:
    lead = next(one for one in _linked(instance) if one.session == session)
    return lead.row(agent_id, run_costs.all_prices(), run_costs.all_windows())


# --- their copies ------------------------------------------------------------------------------------------------------


def keep_copies(project) -> int:
    """Hard-link the files of every subagent the project's playgrounds show (their chats', and the linked ones) beside its
    conversations' copies, as they are now: the conversations' sync, before Claude Code deletes them. How many files."""
    count = 0
    chats = set(project.runs.filter(kind="playground").exclude(session_id="").values_list("checkout_path", "session_id"))
    for cwd, session in chats:
        folder = subagents.folder_at(cwd, session)
        if (folder / "subagents").is_dir():
            count += subagents.keep(project, session, folder)
    links: dict[str, list[str]] = {}
    for session, agent in PlaygroundAgent.objects.filter(instance__project=project).values_list("session_id", "agent_id"):
        links.setdefault(session, []).append(agent)
    for session, folder in subagents.session_folders(links).items():
        found = subagents.of_session(project, session, folder)
        count += subagents.keep(project, session, folder, only=subagents.descendants(found, links[session]))
    return count
