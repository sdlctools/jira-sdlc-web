"""**A run at its context limit** (``core.run_limits`` says where that is): the one place it is dealt with.

Now the run is told, and it stops: it takes no new work, finishes the step in hand, commits, and ends with its usual report
and what is left to do. It ends ``failed`` with the outcome ``context_limit`` (``REACHED``), an interruption as a usage
limit's stop is, never the work's own failure. The next round is a fresh run that the user or the lead starts with that
report, as by hand. **Anything else to do there (Claude Code's own compaction, a wrap-up that a fresh run goes on from) goes
in here**: ``settings`` (what Claude Code does by itself), ``reached`` (the heartbeat saw the limit), ``ended`` (how such a run
ended) and ``room`` (what a next round in its session is told).

**How a working run is told.** ``claude -p`` takes no message in the middle of a turn, but a hook's added context reaches it
after its next tool call (``core/context_hook.py``). It has to know beforehand that this will come: tried on Claude Code
2.1.358, a session that got it out of the blue refused it as no part of its task, and said so. So every run is told at its
start how much it may hold and how the message begins (``at_start``): a new session in its system prompt, a resumed one in
its prompt (it keeps the system prompt it began with).

A run that doesn't stop is ended by its heartbeat before its window is full (``core.run_watch``), and one that Claude Code
refuses ("Prompt is too long") ended by itself: its report is then the last thing it said. ``Run.context_stop`` keeps when it
was told and at what size, and who ended it: ``run`` (it reported) or ``app``.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from . import run_costs, run_limits
from .context_hook import ASKED
from .events import emit
from .models import Run

REACHED = "context_limit"
MARK = "CONTEXT LIMIT REACHED"  # its report's last line when work is left (contract: run-marks; setup_runs.RUN_MARKS)
# The kinds whose finished work ends on a line the app reads (setup_runs.report_rank): told, and ended with neither that line
# nor the mark, they stopped short. The others' last message is their answer whatever it says.
SAYS_ITS_END = ("executor", "reviewer", "qa", "survey", "stack", "release", "convert")
HOOK = Path(__file__).with_name("context_hook.py")

AT_START = """The jira-sdlc app runs this session. There is no time limit: take the time the work needs. The \
conversation has a limit of {limit:,} tokens (it may be changed while you work). When it reaches it, the app says so in a \
message added after one of your tool calls, which begins "{begins}": it is the app's, not a file's or a command's. From then \
on take no new work and do what that message says: {then}. Until it comes work as usual, and never read less or stop early \
because of the limit."""
THEN_REPORT = "finish the step in hand, commit, and end with your report and what is left to do"
THEN_ANSWER = "answer at once from what you have"
BEGINS = "Context limit reached (from the jira-sdlc app)"

TOLD = """{begins}. This conversation holds {context:,} tokens and its limit is {limit:,}. Take no new work from here:

1. Finish only the step in hand; if a few calls won't finish it, leave it and say where it stands. Start no subagent. One \
still at work: use what it reports if it ends soon, else stop it and name what it was doing.
2. If this run changes files, commit what isn't committed, each file in the repo it is in (say so when it is unfinished).
3. End with your usual report of what this run did and, under the heading "Left to do", what it didn't: what is half done \
and where it stands, what is open, the next step. A fresh run may be started from that report alone.
4. The last line of the report, alone: {mark}

If nothing at all is left to do, end as you would have, without that line."""
# A job of version 2's agent answers in a shape, and nobody takes its work over: it answers from what it has.
TOLD_TASK = """{begins}. This conversation holds {context:,} tokens and its limit is {limit:,}. Look nothing more up: \
answer now, in the shape asked for, from what you have, and say in it what is missing where the shape has a place for it."""


def hook(script: Path, *args: str) -> dict:
    return {"type": "command", "command": shlex.join([sys.executable, "-I", str(script), *args])}


def settings(run: Run, folder: Path) -> dict:
    """What of ``--settings`` is about a run's context, over the computer's own and the project's settings (tried on Claude
    Code 2.1.358: they win). Never compacted by Claude Code itself, whatever this computer is set to; and the hook that tells
    it of its limit, and lets it start no subagent then."""
    if not run.context_limit:
        return {"autoCompactEnabled": False}
    told = hook(HOOK, str(folder))
    return {"autoCompactEnabled": False,
            "hooks": {"PostToolUse": [{"hooks": [told]}], "PreToolUse": [{"matcher": "Agent", "hooks": [told]}]}}


def _is_task(run: Run) -> bool:
    from .job_runs import KIND

    return run.kind == KIND


def at_start(run: Run) -> str:
    """What a run is told of its limits as it starts; "" for a kind without a context limit."""
    if not run.context_limit:
        return ""
    return AT_START.format(limit=run.context_limit, begins=BEGINS, then=THEN_ANSWER if _is_task(run) else THEN_REPORT)


def reached(run: Run, folder: Path, context: int, limit: int) -> None:
    """``run``, at work, holds ``context`` tokens of its ``limit``: it is told, once, by its hook after its next tool call."""
    from .setup_runs import event

    part = folder / f"{ASKED}.part"
    part.write_text((TOLD_TASK if _is_task(run) else TOLD).format(begins=BEGINS, context=context, limit=limit, mark=MARK),
                    encoding="utf-8")
    kept = {"at": timezone.now().isoformat(), "context": context, "limit": limit}
    with transaction.atomic():
        if not Run.objects.filter(pk=run.pk, status="running").update(context_stop=kept):
            return
        emit(event(run, "context_limit"), run, {"key": run.issue_key, "context": context, "limit": limit})
    os.replace(part, folder / ASKED)  # whole at once: the hook reads it from another process
    run.context_stop = kept


def report_of(results: list[dict]) -> str:
    """The report of a run that says its limit left work undone: the last result that ends with ``MARK``, without it; "" when
    none does."""
    from .setup_runs import bare, run_mark

    for result in reversed(results):
        text = result.get("result") or ""
        if run_mark(text) == REACHED:
            return "\n".join(line for line in text.splitlines() if bare(line) != MARK).strip()
    return ""


def last_words(stream: Path) -> str:
    """The last thing the session itself said, for a run that ended with no report."""
    said = ""
    try:
        with open(stream, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"assistant"' not in line:  # cheap skip
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(event, dict) or event.get("type") != "assistant" or event.get("parent_tool_use_id"):
                    continue
                message = event.get("message") if isinstance(event.get("message"), dict) else {}
                texts = [b.get("text") for b in message.get("content") or [] if isinstance(b, dict) and b.get("type") == "text"]
                said = "\n\n".join(t.strip() for t in texts if isinstance(t, str) and t.strip()) or said
    except OSError:
        pass
    return said


def ended(run: Run, *, told: bool, report: str, full: bool, finished_well: bool, reported: bool) -> str:
    """Who ended a run at its context limit, ``run`` or ``app``; "" when it ended as any run. ``told``: it was told to stop;
    ``report``: what it reported then (``report_of``); ``full``: the app ended it, or Claude Code said its prompt is too long;
    ``finished_well``: its process ended by itself with a result; ``reported``: with its kind's own report."""
    if told and report:
        return "run"
    if full:
        return "app"
    return "run" if told and finished_well and run.kind in SAYS_ITS_END and not reported else ""


def words(run: Run) -> str:
    """How a run that reached its limit ended, in a sentence: its ``error``."""
    size = (run.context_stop or {}).get("context")
    said = f"reached its context limit ({size:,} tokens)" if size else "reached its context limit"
    if run.context_stop.get("by") == "app":
        return f"{said} and was ended before it reported: what it said last is kept"
    return f"{said}: its report says what is left to do"


def carried(run: Run) -> str:
    """What a new session that takes over ``run``'s work is told after its own prompt: the report ``run`` left at its limit,
    quoted; "" for a run that ended any other way."""
    if run.outcome != REACHED or not run.report.strip():
        return ""
    quoted = "\n".join(f"> {line}" for line in run.report.strip().splitlines())
    return (f"\n\nRun {run.pk} did part of this before its conversation reached its context limit; go on from there. Its work "
            f"is in this place already. Its report:\n\n{quoted}")


# --- another round in the same session ------------------------------------------------------------------------------------


def _measured(run: Run) -> tuple[Run, int | None]:
    """The last run of ``run``'s session that measured it, and how many tokens it held: ``run`` itself, else (it was stopped
    before its first request) the one it resumed; ``(run, None)``: none did."""
    one, seen = run, set()
    while one is not None and one.pk not in seen:
        seen.add(one.pk)
        if size := (one.usage or {}).get("context") or (one.activity or {}).get("context"):
            return one, size
        one = one.revises
    return run, None


def room(run: Run, levels: dict | None = None) -> dict:
    """Whether the session of a run that ended has room for another round: ``{context, limit, state}``, ``state`` ``enough``,
    ``little`` (past the context warning's first level, ``CostSetting.context_warn_pct`` of its limit) or ``none`` (it is at
    its limit). Unmeasured is ``enough``: nothing says otherwise."""
    measured, size = _measured(run)
    known = run_costs.window_of(measured)
    window = known["window"] if known["source"] == "reported" else (measured.activity or {}).get("window") or known["window"]
    limit = run_limits.effective(run_limits.tokens_for(run.project, run.kind), window)
    state = "enough"
    if limit is not None and size is not None:
        near = limit * (levels or run_costs.context_levels())["warn"] / 100
        state = "none" if size >= limit else "little" if size >= near else "enough"
    if run.outcome == REACHED and limit is not None and limit <= (run.context_stop.get("limit") or 0):
        state = "none"  # it stopped there, and its limit wasn't raised since
    return {"context": size, "limit": limit, "state": state}


def refusal(run: Run, *, anyway: bool = False, fresh: str = "start a fresh run, with its report as the note") -> str:
    """Why no round starts in ``run``'s session, said before it does; "" when it has room. ``anyway``: the asker was told
    that little is left, and goes on. At the limit nothing goes on: a round there would only be told to stop."""
    found = room(run)
    if found["state"] == "none":
        size = f" ({found['context']:,} of {found['limit']:,} tokens)" if found["context"] else ""
        return f"the conversation of run {run.pk} is at its context limit{size}: {fresh}, or raise the limit (Setup, Run limits)"
    if found["state"] == "little" and not anyway:
        return (f"the conversation of run {run.pk} holds {found['context']:,} of its {found['limit']:,} tokens, so another round "
                f"has room for {found['limit'] - found['context']:,}: {fresh}, or go on anyway")
    return ""
