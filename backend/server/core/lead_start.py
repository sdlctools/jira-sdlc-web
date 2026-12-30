"""How a lead conversation starts and hands over (JSW-56): the standing instructions, the handover brief, the start line.

**The standing instructions** (``LeadInstructions``): the user's working rules for the lead, a text in Settings → Lead,
versioned (``save_instructions``: each save a new version, who and when; staff only). The start line carries the
current one in ``--append-system-prompt``, so it survives a compaction or a ``/clear``; each lead records the version
it started with (``AgentSession.instructions``), and ``whoami`` says when it moved since (``instructions_state``), for
the lead to read it again (``jsw lead instructions``). Routes stay in ``docs/agent-operations.md``: the text points at
it.

**The handover brief** (``LeadHandover``): what only the whole conversation holds, written into the app by the
outgoing lead (``/jira-sdlc:handover`` → ``jsw lead handover``, ``write_handover``: the live lead's own token only),
versioned. A lead that ended without one can still get it later (``queue_handover_run``): a ``handover`` run forks its
conversation headless (``claude --resume <id> --fork-session -p "/jira-sdlc:handover"``) where that conversation ran,
on this station only, and its final message is stored as the brief (``handover_run_ended``, ``how`` ``late``). Its cost
is estimated first (``handover_estimate``): the transcript's context written to the cache once, at its model's 1-hour
write price.

**How long a brief may be** (``ARGUMENT_MAX``, backlog 992): as long as it helps the next lead; there is no budget to
fit (JSW-59's 8,000 characters are gone: reading a longer brief costs less than finding its facts again). What stays is
a guard for what one shell argument can carry, in bytes, over the whole argument the brief rides in (the command, the
code, the header, the brief: ``too_long``). Over it a brief is refused when it is written (``_brief``: 400, the size in
plain words), and a late handover run's final message isn't stored (its outcome ``brief_too_long``, the reason on its
run's payload), never clipped.

**The start line** (``start_line``, JSW-59): ``claude --plugin-dir <plugin> --append-system-prompt '<instructions>'
'/jira-sdlc:lead <code>`` + newline + ``<the predecessor's brief>'``, every argument shell-quoted here (single quotes,
each ``'`` as ``'\\''``), so the user sees exactly what goes into the session and the shell hands each one over byte for
byte. The brief goes after the command, as the skill's arguments, never in the system prompt; no recap rides the line
(``jsw recap`` reads one on demand). The predecessor (``predecessor``) is the live lead when the code is made, else the
latest that started; none → nothing follows the code. **The gate** (``starting_with``): while the predecessor has no
brief, no code is made unless the user chose to start without it (``{"without_brief": true}``), and then the line says
so in one line, with where its facts are. The lead keeps what it started with (``brief_of``, ``start_brief``,
``without_brief``); ``whoami`` says when that brief was rewritten since (``brief_state``).
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Max

from . import recap as recaps
from .events import emit
from .models import AgentSession, Conversation, LeadHandover, LeadInstructions, Run

# The skills' names are the contract (the plugin's contracts/lead-start.txt): the line runs the first, a handover run the second.
LEAD_SKILL = "/jira-sdlc:lead"
HANDOVER_SKILL = "/jira-sdlc:handover"
INSTRUCTIONS_MAX = 32_000
# The most bytes the start line's last argument (command, code, header, brief) may have: Linux refuses to start a
# program with one argument over 131,072 bytes (MAX_ARG_STRLEN), so the line would fail in the user's terminal. The rest
# is room to spare. Measured 2026-12-25: a 100,000-byte argument pasted whole and exact in gnome-terminal, xterm, VS Code, tmux.
ARGUMENT_MAX = 100_000
CODE_CHARS = 32  # a start code's length (``agents``: ``secrets.token_urlsafe(24)``): a brief is written before its code


class LeadRefused(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def sh_quote(text: str) -> str:
    """``text`` as one shell word: single quotes, each ``'`` as ``'\\''``, newlines and everything else kept."""
    return "'" + text.replace("'", "'\\''") + "'"


# --- the standing instructions -------------------------------------------------------------------------------------


def current_instructions() -> LeadInstructions | None:
    return LeadInstructions.objects.order_by("-version").first()


def instructions_payload(row: LeadInstructions | None, *, history: bool = False) -> dict:
    out = {"version": row.version if row else None, "text": row.text if row else "", "by": row.by if row else "",
           "at": row.created if row else None}
    if history:
        out["versions"] = [{"version": v.version, "by": v.by, "at": v.created, "chars": len(v.text)}
                           for v in LeadInstructions.objects.order_by("-version")[:50]]
    return out


def save_instructions(data, *, by: str) -> LeadInstructions:
    """A new version of the instructions (``{text}``); the caller checked it is the user. The same text again is no new
    version (409)."""
    text = data.get("text") if isinstance(data, dict) else None
    if not isinstance(text, str):
        raise LeadRefused('body must be {"text": "<the instructions>"}')
    text = text.replace("\r\n", "\n").strip("\n")
    if len(text) > INSTRUCTIONS_MAX:
        raise LeadRefused(f"the instructions are longer than {INSTRUCTIONS_MAX} characters: the start line carries them")
    if "\x00" in text:
        raise LeadRefused("the instructions can't hold a NUL character: no shell argument can")
    with transaction.atomic():
        LeadInstructions.objects.select_for_update().order_by("-version").first()
        latest = current_instructions()
        if latest is not None and latest.text == text:
            raise LeadRefused(f"that is version {latest.version} already", 409)
        row = LeadInstructions.objects.create(version=(latest.version if latest else 0) + 1, text=text, by=by[:60])
        emit("agent.lead_instructions_changed", row, {"version": row.version, "by": by, "chars": len(text),
                                                       "previous": latest.version if latest else None})
    return row


def instructions_state(session: AgentSession, latest: LeadInstructions | None = ...) -> dict:
    """What ``whoami`` says a lead started with and what is current: ``{started, current, moved}``; ``latest``: the
    current instructions, when the caller read them already (a list of leads reads them once)."""
    latest = current_instructions() if latest is ... else latest
    started = session.instructions.version if session.instructions_id else None
    current = latest.version if latest else None
    return {"started": started, "current": current, "moved": current != started}


# --- the handover brief --------------------------------------------------------------------------------------------


def latest_handover(session: AgentSession) -> LeadHandover | None:
    return session.handovers.order_by("-version").first()


def handover_payload(row: LeadHandover | None) -> dict | None:
    if row is None:
        return None
    return {"version": row.version, "text": row.text, "how": row.how, "by": row.by, "at": row.created,
            "run": row.run_id}


def _store(session: AgentSession, text: str, *, how: str, by: str, run: Run | None = None) -> LeadHandover:
    """A new version of ``session``'s brief, and its event; inside the caller's transaction."""
    version = (session.handovers.aggregate(m=Max("version"))["m"] or 0) + 1
    row = LeadHandover.objects.create(session=session, version=version, text=text, how=how, by=by[:60], run=run)
    emit("agent.handover_written", session, {"label": session.label, "version": version, "how": how, "by": by,
                                             "chars": len(text), "run": run.pk if run else None})
    return row


def _brief(text, session: AgentSession, how: str) -> str:
    if not isinstance(text, str) or not text.strip():
        raise LeadRefused('body must be {"text": "<the brief>"}, not empty')
    text = text.replace("\r\n", "\n").strip()
    if (why := too_long(text, session, how)):
        raise LeadRefused(why)
    if "\x00" in text:
        raise LeadRefused("the brief can't hold a NUL character: no shell argument can")
    return text


def late_text(report: str | None) -> str:
    """A late handover run's final message as its brief would be: NUL characters dropped (no shell argument, and so no
    start line, can carry one, and no reader sees one: never a reason to lose a brief the run was paid for), the mark
    that ends it taken off (``END OF HANDOVER BRIEF``, JSW-128: contract run-marks), trimmed. Only a last line is that
    mark: one with text after it is the lead's own words, kept as every other character is (backlog 1088)."""
    from .setup_runs import RUN_MARKS, bare

    text = (report or "").replace("\x00", "").strip()
    before, _, last = text.rpartition("\n")  # never splitlines(): a form feed or U+2028 ends no line here
    return before.strip() if bare(last) == RUN_MARKS["handover"] else text


def too_long(text: str, session: AgentSession | None, how: str) -> str:
    """Why ``text`` can't be ``session``'s brief for its size, or ``""``: the argument it would ride in, whole, is over
    ``ARGUMENT_MAX`` bytes. ``session`` None (a handover run whose lead is gone): no brief, so nothing to refuse."""
    if session is None:
        return ""
    brief = LeadHandover(session=session, version=(session.handovers.aggregate(m=Max("version"))["m"] or 0) + 1,
                         text=text, how=how)
    size = len(first_message("x" * CODE_CHARS, brief_text(brief)).encode("utf-8"))
    if size <= ARGUMENT_MAX:
        return ""
    return (f"the brief is too long for the next lead's start command: the part that carries it would be {size:,} "
            f"bytes, and it can be {ARGUMENT_MAX:,} at most, because a terminal command can't carry much more. Make the brief "
            f"at least {size - ARGUMENT_MAX:,} bytes shorter (an English letter is one byte, most others are two or "
            "three)")


def write_handover(session: AgentSession | None, data, *, by: str) -> LeadHandover:
    """The live lead writes its own brief (``{text}``). ``session``: the caller's agent session; anybody else, the user
    included, is refused: a brief is what that conversation holds."""
    from .agents import live_lead

    if session is None:
        raise LeadRefused("a handover is written by the live lead conversation (/jira-sdlc:handover in it), not by the "
                          "user's session: for a lead that ended without one, the Lead view makes it from its "
                          "conversation", 403)
    if session.role != "lead":
        raise LeadRefused(f"{session.label} is a {session.role}: a handover is the lead conversation's", 403)
    text = _brief(data.get("text") if isinstance(data, dict) else None, session, "lead")
    with transaction.atomic():
        lead = live_lead()
        if lead is None or lead.pk != session.pk:
            raise LeadRefused(f"{session.label} isn't the live lead conversation: only the live lead writes its handover",
                              403)
        return _store(session, text, how="lead", by=by)


# --- the start line ------------------------------------------------------------------------------------------------


def predecessor(now=None) -> AgentSession | None:
    """Whose brief a new lead starts with: the live lead, else the latest that started (ended since)."""
    from .agents import live_lead

    lead = live_lead(now)
    if lead is not None:
        return lead
    return (AgentSession.objects.select_related("user").filter(role="lead", exchanged_at__isnull=False)
            .order_by("-exchanged_at", "-pk").first())


def without_line(before: AgentSession) -> str:
    """What the line says in place of a brief the user chose to start without."""
    return (f"The user chose to start without {before.label}'s handover brief: it has none. Its facts: "
            f"`jsw recap --session {before.pk}`.")


def brief_text(brief: LeadHandover) -> str:
    """A brief as the line carries it: a header naming whose and which version, then its text."""
    return f"Handover brief of {brief.session.label} (v{brief.version}, {brief.get_how_display()}):\n\n{brief.text}"


def first_message(code: str, after: str = "") -> str:
    """The line's last argument, unquoted: the skill's command, the code, then ``after`` on its own lines."""
    return f"{LEAD_SKILL} {code}" + (f"\n{after.rstrip()}" if after.strip() else "")


def start_line(code: str, *, instructions: LeadInstructions | None, after: str = "") -> str:
    """The whole line, every argument quoted for a POSIX shell; ``after`` what follows the code on its own lines (the
    brief, or the line saying it was started without one).

    The plugin's contract: ``contract: lead-start`` in lead/SKILL.md and handover/SKILL.md, its cases in
    ``skills/_shared/contracts/lead-start.txt`` (``core/tests/test_contracts.py``).
    """
    from django.conf import settings

    parts = ["claude", "--plugin-dir", sh_quote(str(settings.JSW_PLUGIN_ROOT))]
    if instructions is not None and instructions.text.strip():
        parts += ["--append-system-prompt", sh_quote(instructions.text)]
    parts.append(sh_quote(first_message(code, after)))
    return " ".join(parts)


def starting_with(data: dict) -> dict:
    """What a new lead starts with, kept on its row as its code is made (``AgentSession`` fields), inside the caller's
    transaction: the instructions' current version, its predecessor and that one's latest brief. **The gate**: a
    predecessor with no brief refuses the code (409) unless ``data`` says ``without_brief: true``; with a brief there
    is nothing to choose, and the brief goes on the line."""
    without = data.get("without_brief", False)
    if not isinstance(without, bool):
        raise LeadRefused("without_brief is true or false")
    before = predecessor()
    brief = latest_handover(before) if before is not None else None
    if before is not None and brief is None and not without:
        how = ("run /jira-sdlc:handover in it" if before.revoked_at is None else
               "it has ended: make it from its conversation (a late handover)")
        raise LeadRefused(f"{before.label} has no handover brief yet: {how}, or start without it "
                          '({"without_brief": true})', 409)
    return {"instructions": current_instructions(), "brief_of": before, "start_brief": brief,
            "without_brief": before is not None and brief is None}


def line_for(session: AgentSession, code: str) -> str:
    """The line ``session`` was made with: the brief it started with, read from its version (the latest when the code
    was made), or the line saying it started without one."""
    after = (brief_text(session.start_brief) if session.start_brief_id else
             without_line(session.brief_of) if session.without_brief and session.brief_of_id else "")
    return start_line(code, instructions=session.instructions, after=after)


def brief_state(session: AgentSession, latest: LeadHandover | None = ...) -> dict:
    """What ``whoami`` says of the brief a lead started with: ``{of, started, current, moved, without}``; ``moved``:
    its predecessor's brief was (re)written after the line was built, so the lead reads it again (``jsw lead brief``).
    ``latest``: the predecessor's latest brief, when the caller read it already."""
    before = session.brief_of
    if latest is ...:
        latest = latest_handover(before) if before is not None else None
    started = session.start_brief.version if session.start_brief_id else None
    current = latest.version if latest is not None else None
    return {"of": {"id": before.pk, "label": before.label} if before is not None else None, "started": started,
            "current": current, "moved": current != started, "without": session.without_brief}


def brief_payload(lead: AgentSession, version=None) -> dict:
    """``GET agent/lead/<id>/brief/``: a lead's brief (its latest, or ``version``) and its versions, never the recap.
    ``LeadRefused`` 404 when it has none (or not that version)."""
    rows = list(lead.handovers.order_by("-version"))
    if version not in (None, ""):
        try:
            version = int(version)
        except (TypeError, ValueError):
            raise LeadRefused("version is a number") from None
    row = next((h for h in rows if version in (None, "") or h.version == version), None)
    if row is None:
        raise LeadRefused(f"{lead.label} has no handover brief" + (f" v{version}" if version not in (None, "") else ""),
                          404)
    return {"lead": {"id": lead.pk, "label": lead.label}, **handover_payload(row), "chars": len(row.text),
            "versions": [{"version": h.version, "how": h.how, "by": h.by, "at": h.created, "chars": len(h.text)}
                         for h in rows]}


# --- the late handover ---------------------------------------------------------------------------------------------


def _conversation_of(session: AgentSession) -> tuple[Conversation | None, str]:
    """``(its conversation's synced row, why it can't be resumed here)``."""
    if not session.conversation_id:
        return None, f"{session.label} never bound a conversation"
    row = (Conversation.objects.select_related("project").filter(session_id=session.conversation_id)
           .order_by("first_ts", "pk").first())
    if row is None:
        return None, (f"{session.label}'s conversation {session.conversation_id} isn't synced on this station: its "
                      "handover can be made only where its transcript is (a hub can't start a run on a station yet)")
    if recaps.transcript_path(session.conversation_id) is None:
        return row, f"{session.label}'s transcript isn't on this station any more"
    return row, ""


def handover_estimate(session: AgentSession) -> dict:
    """What a late handover would cost (``{available, reason, context, model, model_from, cost_usd, project, cwd}``):
    the whole context written to the cache once (a cold resume), at the run's model's 1-hour write price, plus a
    brief's output. The model is the conversation's own: the one it used, or, when it used several, the model of its
    last turn (``model_from`` says which, in words). ``cost_usd`` null when unmeasured or unpriced."""
    from .run_costs import price_of

    row, reason = _conversation_of(session)
    out = {"available": not reason, "reason": reason, "context": None, "model": "", "model_from": "", "cost_usd": None,
           "project": row.project.slug if row else None, "cwd": ""}
    if row is None:
        return out
    rows = list(Conversation.objects.filter(session_id=session.conversation_id))
    path = recaps.transcript_path(session.conversation_id)
    records = recaps.read_records(path) if path else []
    out["model"], out["model_from"] = _model_of(rows, records)
    out["context"] = max((r.last_turn_tokens for r in rows if r.last_turn_tokens), default=None)
    price = price_of(out["model"]) if out["model"] else None
    if price is not None and out["context"]:
        out["cost_usd"] = round(out["context"] * float(price["cache_write_1h"]) / 1e6
                                + 3_000 * float(price["output"]) / 1e6, 4)
    out["cwd"] = recaps.cwd_of(records)
    if not reason and not out["cwd"]:
        out["available"], out["reason"] = False, f"{session.label}'s transcript doesn't say where it ran"
    return out


def _model_of(rows: list[Conversation], records: list[dict]) -> tuple[str, str]:
    """``(model, where it came from)``: the one model the conversation used, else its last turn's of the several, else
    none (the CLI's default)."""
    used = sorted({m for r in rows for m in (r.models_used or [])})
    if len(used) == 1:
        return used[0], "the one model the conversation used"
    last = next((str(rec["message"]["model"]) for rec in reversed(records)
                 if rec.get("type") == "assistant" and not rec.get("isSidechain")
                 and isinstance(rec.get("message"), dict) and rec["message"].get("model")
                 and rec["message"]["model"] != "<synthetic>"), "")
    if last:
        return last, (f"the model of its last turn: it used {len(used)} ({', '.join(used)})" if len(used) > 1 else
                      "the model of its last turn")
    return "", "unknown: the transcript names no model, so the run takes the CLI's default"


def queue_handover_run(session: AgentSession, *, by: str) -> Run:
    """A ``handover`` run for a lead with no brief (``LeadRefused`` otherwise): it forks the lead's conversation where it
    ran. The user's (the caller checked). A live lead is asked too: the fork leaves the conversation as it is."""
    from . import instance_guard
    from .setup_runs import RunRefused, queue_run

    instance_guard.refuse("start a lead's handover run", path="/settings/lead")  # first (JSW-126)
    if session.role != "lead":
        raise LeadRefused(f"{session.label} isn't a lead conversation", 404)
    if latest_handover(session) is not None:
        raise LeadRefused(f"{session.label} has a handover already", 409)
    if session.handover_runs.filter(status__in=recaps.LIVE).exists():
        raise LeadRefused(f"a handover run for {session.label} is under way already", 409)
    estimate = handover_estimate(session)
    if not estimate["available"]:
        raise LeadRefused(estimate["reason"], 409)
    row, _ = _conversation_of(session)
    try:
        return queue_run(row.project, "handover", by=by, lead=session, checkout=estimate["cwd"],
                         model=estimate["model"])
    except RunRefused as exc:
        raise LeadRefused(str(exc), 409) from None


def handover_run_ended(run: Run) -> None:
    """A handover run's end: its final message, when it ended done with one a start line can carry, is its lead's brief
    (``late``), recorded as the app's, saying who asked: ``late_text`` (a NUL character dropped). A longer one
    (``too_long``) isn't stored, never clipped: the run's outcome is ``brief_too_long`` (``setup_runs``), and its
    payload says why
    (``handover_run_payload``)."""
    text = late_text(run.report)
    if run.kind != "handover" or run.lead_id is None or run.status != "done" or not text \
            or too_long(text, run.lead, "late"):
        return
    with transaction.atomic():
        session = AgentSession.objects.select_for_update().get(pk=run.lead_id)
        if latest_handover(session) is not None:  # the lead wrote its own meanwhile: that one stands
            return
        _store(session, _brief(text, session, "late"), how="late", by=f"run {run.pk}, asked by {run.requested_by}",
               run=run)


def handover_run_payload(run: Run | None) -> dict | None:
    from .run_costs import own_cost

    if run is None:
        return None
    return {"id": run.pk, "status": run.status, "outcome": run.outcome, "by": run.requested_by, "created": run.created,
            "finished": run.finished, "cost_usd": own_cost(run), "error": run.error, "session_id": run.session_id,
            "project": run.project.slug,
            # Why its final message wasn't stored as the brief (too long for a start line), or "".
            "refused": too_long(late_text(run.report), run.lead, "late") if run.outcome == "brief_too_long" else ""}

