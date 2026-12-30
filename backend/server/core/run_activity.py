"""A run's activity while it runs, and how it stopped on the usage limit (JSW-47).

**Activity, live.** Nothing in Python sees a run's stream lines as they arrive: ``claude -p`` writes them straight
into ``runs/setup-<id>/stream.jsonl`` (``setup_runs._run_claimed``). So on each heartbeat (every ``HEARTBEAT_S``, which
is also the throttle) ``Tail.update`` reads the bytes added since its last offset, up to the last complete line, and
keeps on the row what the stream last showed (``Run.activity``):

| key | what |
| -- | -- |
| ``at`` | when the stream last grew: the file's mtime when new lines arrived (also ``Run.last_line_at``) |
| ``tool`` | the main session's last tool call, short: its name and its ``input.description`` ("Bash: Run the suite"), else its name |
| ``turns`` | the main session's requests so far (an assistant message, once per message id) |
| ``context`` | the last request's whole prompt (``run_costs.context``); null before any request |
| ``model`` | the last request's model, as the stream names it ("" before any request) |
| ``window`` | the session's context window: as Claude Code says it with each call (``core/context_hook.py``), before one the model's row on Settings → Prices (``run_costs.model_window``); null = unknown |
| ``share`` | ``context`` / ``window`` (0–1); null when either is unknown, never a made-up percentage |
| ``limit`` | how many tokens it may hold before it is told to stop (``run_limits.effective``, read again on every beat); null: its kind has no such limit |
| ``cost_usd`` | this run's own tokens at the run model's prices (``run_costs.tokens_cost``); null without prices, never 0 |

Parsed as ``run_costs.read_usage`` does: assistant events only, a sub-agent's lines (``parent_tool_use_id``) left out.
Only a tool's name and its description leave the stream: no transcript text is copied onto the row or into events.
An update that changed something emits ``run.activity`` (``setup_run.activity``), hidden from the outbox's readers
unless they ask (``include=activity``, ``core.events``): it is a heartbeat, one per beat per live run at most.

**Context warnings** (JSW-58): when a beat's ``context`` first reaches ``CostSetting.context_warn_pct`` of its ``limit`` (90
by default: from there its session has little room for another round, ``core.context_limit.room``), then ``context_high_pct`` (97:
it is about to stop), it emits ``run.context_high`` (``setup_run.context_high``) ``{key, level, threshold, context, window,
share, limit}``, ``level`` ``warn`` or ``high``: once per level per run (a beat that jumps past both warns ``high`` only). The
level warned is kept on the row (``Run.context_warned``) and raised by a conditional update, so a restarted heartbeat (a new
``Tail``) never warns twice. Never hidden: ``jsw wait`` wakes on it. What happens at the limit is ``core.run_watch``'s.

**Quiet** (``quiet_min``): a running run whose stream showed no line for ``JSW_RUN_QUIET_MIN`` minutes, and isn't
waiting on a card (``asks.run_waiting``: waiting on you is not quiet). It reads ``last_line_at`` (else ``started``),
never ``heartbeat_at``: ``core.liveness`` owns "lost" (no beat), and a quiet run still beats: it is alive.

**A usage-limit stop** (``LimitWatch``, JSW-65): a result of the run's last turn is the API's usage-limit refusal (a
429: ``api_error_status``, or ``api_error_type`` ``rate_limit_error``, with ``is_error``), and the last ``rate_limit_event``
says ``rejected`` in its ``rate_limit_info.status`` (an
``allowed_warning`` doesn't count, and a later event that isn't rejected means the run got past it, that refusal and every
one before it). **Claude Code's own fields alone say it, never the words** "You've hit your … limit" (JSW-177): a report, a
tool's output or a subagent may quote them, and all 30 stops kept by December 2026 had the fields. A subagent that was
refused while the session itself goes on is no stop: the session's own result says so. The last turn is
every result after the last turn the user or the app started (a ``user`` event with text of its own: never a
``tool_result``, a sub-agent's line or a task notification), so a result that comes after the 429 (a background task's
notice, ``origin.kind`` ``task-notification``, which ``claude -p`` answers with a turn of its own) doesn't hide it: the
refusal counts wherever it is in that turn, whatever the last result says. The window is the last rejected event's
``rateLimitType``, the reset its ``resetsAt`` (epoch seconds), never a result's text.

It is read as the stream grows, a line at a time: by each heartbeat (``Tail.limit``; what it does about it is
``core.run_watch``'s, since the process may stay alive after it), and whole at the run's end (``limit_stop``).
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import run_costs, run_limits
from .events import emit
from .models import Run

log = logging.getLogger(__name__)

TOOL_MAX = 200  # a tool's short form, at most
LEVELS = ("warn", "high")  # the context warnings, in order (JSW-58)
READ_MAX = 8 * 1024 * 1024  # one beat reads at most this much of the stream (a huge tool result waits for the next)


def tool_line(block: dict) -> str:
    """A ``tool_use`` block in short form: ``<name>: <input.description>``, else its name."""
    name = str(block.get("name") or "").strip() or "a tool"
    given = block.get("input") if isinstance(block.get("input"), dict) else {}
    description = " ".join(str(given.get("description") or "").split())
    text = f"{name}: {description}" if description else name
    return text if len(text) <= TOOL_MAX else text[: TOOL_MAX - 1] + "…"


class Tail:
    """A live run's stream, read a beat at a time from where the last read ended."""

    def __init__(self, path: Path, model: str = ""):
        self.path, self.model = Path(path), model
        self.offset = 0
        self.messages: dict[str, dict] = {}  # message id -> {model, usage}, the main session's
        self.tool = ""
        self.at: datetime | None = None
        self.shown: dict = {}
        # As core.run_watch reads them before each update: its context limit as set now, and its session's window.
        self.tokens: int | None = None
        self.window: int | None = None
        self.limit = LimitWatch()  # whether it stopped on the usage limit, by the lines so far

    def read(self) -> bool:
        """Read the lines added since the last read; whether any arrived."""
        try:
            size = os.path.getsize(self.path)
            if size <= self.offset:
                return False
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                data = f.read(min(size - self.offset, READ_MAX))
            mtime = os.path.getmtime(self.path)
        except OSError:
            return False
        end = data.rfind(b"\n") + 1  # a half-written last line waits for the next read
        if end == 0:
            if len(data) < READ_MAX:
                return False
            end = len(data)  # one line longer than a read: skipped, never re-read forever
        self.offset += end
        for raw in data[:end].splitlines():
            self._line(raw)
        self.at = datetime.fromtimestamp(mtime, tz=dt_timezone.utc)
        return True

    def _line(self, raw: bytes) -> None:
        self.limit.line(raw)
        if b'"assistant"' not in raw:
            return
        try:
            event = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        if not isinstance(event, dict) or event.get("type") != "assistant" or event.get("parent_tool_use_id"):
            return
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        key = str(message.get("id") or f"line-{len(self.messages)}")
        seen = self.messages.setdefault(key, {"model": message.get("model") or ""})
        if isinstance(message.get("usage"), dict):  # the message's events repeat it, the last the fullest
            seen["usage"] = run_costs._usage(message["usage"])
        for block in message.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                self.tool = tool_line(block)

    def activity(self, prices: dict | None = None, windows: dict | None = None) -> dict:
        """What the stream showed so far (the module's table)."""
        requests = [m for m in self.messages.values() if "usage" in m]
        totals: dict[str, dict] = {}
        for m in requests:
            into = totals.setdefault(m["model"] or self.model or "unknown", dict.fromkeys(run_costs.FIELDS, 0))
            for k in run_costs.FIELDS:
                into[k] += m["usage"][k]
        context = run_costs.context(requests[-1]["usage"]) if requests else None
        model = requests[-1]["model"] if requests else ""
        window = self.window or (run_costs.model_window(model, windows) if model else None)
        return {
            "at": self.at.isoformat() if self.at else None,
            "tool": self.tool,
            "turns": len(requests),
            "context": context,
            "model": model,
            "window": window,
            "share": run_costs.share(context, window),
            "limit": run_limits.effective(self.tokens, window),
            "cost_usd": run_costs.tokens_cost({"totals": totals}, prices) if totals else None,
        }

    def update(self, run: Run) -> bool:
        """One beat: read what arrived; when what the row shows changed, keep it and emit ``run.activity``. Never
        raises (a beat must go on); whether it emitted."""
        from .setup_runs import event

        try:
            if not self.read() and (not self.shown or self.shown["limit"] == run_limits.effective(
                    self.tokens, self.shown["window"])):
                return False
            shown = self.activity()
            if shown == self.shown:
                return False
            with transaction.atomic():
                if not Run.objects.filter(pk=run.pk, status="running").update(activity=shown, last_line_at=self.at):
                    return False
                emit(event(run, "activity"), run, shown)
                warn_context(run, shown)
            self.shown = shown
            return True
        except Exception:  # noqa: BLE001 - the heartbeat is what keeps the run alive
            log.exception("run %s: reading its activity failed", run.pk)
            return False


def context_level(share: float | None, levels: dict) -> str:
    """The warning ``share`` has reached: ``high``, ``warn`` or ``""``."""
    if share is None:
        return ""
    if share * 100 >= levels["high"]:
        return "high"
    return "warn" if share * 100 >= levels["warn"] else ""


def warn_context(run: Run, shown: dict) -> str:
    """Emit ``run.context_high`` when ``shown`` reached a level this run hasn't been warned of (the module's rule), in
    the caller's transaction; the level emitted, else ``""``."""
    from .setup_runs import event

    levels = run_costs.context_levels()
    level = context_level(run_costs.share(shown.get("context"), shown.get("limit")), levels)
    if not level:
        return ""
    below = ("",) if level == "warn" else ("", "warn")
    if not Run.objects.filter(pk=run.pk, context_warned__in=below).update(context_warned=level):
        return ""  # warned of it already (this beat's Tail or an earlier one)
    run.context_warned = level
    emit(event(run, "context_high"), run, {
        "key": run.issue_key, "level": level, "threshold": levels[level], "context": shown.get("context"),
        "window": shown.get("window"), "share": shown.get("share"), "limit": shown.get("limit")})
    return level


def quiet_min(run: Run, *, waiting: bool | None = None, now: datetime | None = None) -> int | None:
    """Minutes the running ``run``'s stream has been quiet, once that reaches ``JSW_RUN_QUIET_MIN``; None while it
    isn't quiet, isn't running, or waits on a card (``waiting``: asked when not given)."""
    if run.status != "running":
        return None
    since = run.last_line_at or run.started
    if since is None:
        return None
    quiet = (now or timezone.now()) - since
    if quiet < timedelta(minutes=settings.JSW_RUN_QUIET_MIN):
        return None
    if waiting is None:
        from .asks import run_waiting

        waiting = run_waiting(run.pk)
    return None if waiting else int(quiet.total_seconds() // 60)


# --- the usage limit -------------------------------------------------------------------------------------------------


def _rejected(event: dict) -> dict | None:
    info = event.get("rate_limit_info") if isinstance(event.get("rate_limit_info"), dict) else {}
    return info if info.get("status") == "rejected" else None


def is_429(result: dict | None) -> bool:
    """``result`` is the API's usage-limit refusal: an error with its status or its type."""
    return isinstance(result, dict) and bool(result.get("is_error")) and (
        result.get("api_error_status") == 429 or result.get("api_error_type") == "rate_limit_error")


def _user_turn(event: dict) -> bool:
    """A turn the user or the app started: a main-session ``user`` event with text of its own (never a tool's result,
    a sub-agent's line or a task notification)."""
    if event.get("parent_tool_use_id"):
        return False
    content = (event.get("message") or {}).get("content") if isinstance(event.get("message"), dict) else None
    if isinstance(content, str):
        return "<task-notification>" not in content
    if not isinstance(content, list):
        return False
    kinds = {b.get("type") for b in content if isinstance(b, dict)}
    texts = " ".join(str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return "text" in kinds and "tool_result" not in kinds and "<task-notification>" not in texts


class LimitWatch:
    """Whether a run stopped on the usage limit (the module's rule), its stream read a line at a time."""

    KINDS = (b'"rate_limit_event"', b'"result"', b'"user"')

    def __init__(self) -> None:
        self.rejected: dict | None = None  # the last rate-limit event, when it was a rejection
        self.refused = False  # a result of the turn under way was the refusal, and nothing got past it since

    def line(self, raw: bytes) -> None:
        if not any(kind in raw for kind in self.KINDS):  # cheap skip
            return
        try:
            event = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        kind = event.get("type") if isinstance(event, dict) else None
        if kind == "rate_limit_event":
            self.rejected = _rejected(event)
            self.refused = self.refused and self.rejected is not None
        elif kind == "result":
            self.refused = self.refused or is_429(event)
        elif kind == "user" and _user_turn(event):
            self.refused = False

    def stopped(self) -> dict | None:
        """``{window, resets_at}`` when it did, else None. ``resets_at`` is an aware datetime, or None when the event gave no
        ``resetsAt``."""
        if self.rejected is None or not self.refused:
            return None
        resets = self.rejected.get("resetsAt")
        try:
            at = datetime.fromtimestamp(int(resets), tz=dt_timezone.utc) if resets not in (None, "") else None
        except (TypeError, ValueError, OverflowError, OSError):
            at = None
        return {"window": str(self.rejected.get("rateLimitType") or "")[:20], "resets_at": at}


def limit_stop(stream: Path) -> dict | None:
    """``LimitWatch.stopped`` of a whole stream."""
    watch = LimitWatch()
    try:
        with open(stream, "rb") as f:
            for raw in f:
                watch.line(raw)
    except OSError:
        return None
    return watch.stopped()


def ended(stream: Path) -> bool:
    """The stream holds its run's end: a result with no turn after it."""
    found = False
    try:
        with open(stream, encoding="utf-8", errors="replace") as f:
            for line in f:
                if not any(kind in line for kind in ('"result"', '"assistant"', '"user"')):  # cheap skip
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict) and event.get("type") in ("result", "assistant", "user"):
                    found = event["type"] == "result"
    except OSError:
        return False
    return found


TOO_LONG = re.compile(r"^\s*prompt is too long\b", re.IGNORECASE)


def prompt_too_long(result: dict | None) -> bool:
    """``result`` is Claude Code's refusal of a conversation past its model's window: an error whose text says so (its
    subtype is still ``success``)."""
    return bool(result and result.get("is_error") and TOO_LONG.match(str(result.get("result") or "")))


def limit_payload(run: Run) -> dict | None:
    """The run's limit stop as its JSON says it: ``{window, resets_at}``, or None."""
    if run.outcome != "limit_stopped":
        return None
    return {"window": run.limit_window, "resets_at": run.limit_resets_at}
