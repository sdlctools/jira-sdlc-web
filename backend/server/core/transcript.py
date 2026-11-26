"""A conversation's transcript as the web viewer reads it (onboarding slice 4c, JSW-5).

One entry format for every source, so one viewer shows them all:

- a setup run's stream (``claude -p --output-format stream-json``, ``core.setup_runs``), read
  incrementally by byte offset;
- a Claude Code session file (``~/.claude/projects/…``, the synced conversations' copies): the
  same ``user`` / ``assistant`` messages among records of its own (skipped), ``isMeta`` messages
  skipped, a subagent's marked ``sidechain``;
- a Muse Code session (``<store>/…/session.jsonl``, its events unwrapped and ordered by
  ``core.muse_profile.read_events``): what the human typed is a run's ``started`` event's
  ``prompt``; the assistant's text, its tool calls and their results (in batches, by order), and
  the questions it asked come from their own events; Muse's own reminders are skipped.

An entry is a dict with ``kind``:

| kind | fields |
| -- | -- |
| ``system`` | ``text`` (the session's start: its id and model) |
| ``user`` | ``text`` (what the human, or the harness on its behalf, sent) |
| ``text`` | ``text`` (the assistant's) |
| ``thinking`` | ``text`` |
| ``tool`` | ``id``, ``name``, ``summary`` (one line: its command, path or pattern), ``input`` (the whole input, JSON) |
| ``tool_result`` | ``id`` (its call's), ``is_error``, ``text`` |
| ``note`` | ``text`` (a question the session put to the human, and its answer) |
| ``result`` | ``text``, ``is_error``, ``cost_usd``, ``turns`` (the run's end) |

``at`` (ISO time) and ``sidechain`` are added when known. A call's result is its own entry (the
stream is read in pieces, so a result can come in a later read than its call); the viewer joins
them by ``id``. Long texts are clipped. Ported in spirit from ControlFreak's ``core/transcript.py``
(controlfreak@4a5ca99, ``cf.transcript/1``), which joins them server-side instead. Pure and
read-only: a line that isn't JSON is skipped.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from .muse_profile import read_events

TEXT_MAX = 20_000
TOOL_MAX = 6_000
SUMMARY_KEYS = ("command", "file_path", "notebook_path", "pattern", "path", "url", "description", "prompt")
# A session can be long: the viewer gets its first entries, and says how many it didn't.
ENTRY_LIMIT = 5_000


def clip(text: str, limit: int = TEXT_MAX) -> str:
    return text if len(text) <= limit else text[:limit] + f"… ({len(text) - limit} more characters)"


def _as_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text" and isinstance(block.get("text"), str):
                    parts.append(block["text"])
                elif block.get("type") == "image":
                    parts.append("[image]")
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(parts)
    return ""


def summary_of(data) -> str:
    """A tool call's one line: its command, path or pattern, else its input's start."""
    if isinstance(data, dict):
        for key in SUMMARY_KEYS:
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.split("\n")[0][:300]
    try:
        return json.dumps(data, ensure_ascii=False)[:300]
    except (TypeError, ValueError):
        return str(data)[:300]


def _input(data) -> str:
    if isinstance(data, str):
        return clip(data, TOOL_MAX)
    try:
        return clip(json.dumps(data, ensure_ascii=False, indent=1), TOOL_MAX)
    except (TypeError, ValueError):
        return clip(str(data), TOOL_MAX)


# --- Claude: a stream-json event or a session file's record ---------------------------------------


def claude_entries(rec: dict) -> list[dict]:
    """One Claude record's entries (none for records of its own, or meta messages)."""
    kind = rec.get("type")
    base: dict = {}
    if isinstance(rec.get("timestamp"), str):
        base["at"] = rec["timestamp"]
    if rec.get("isSidechain") or rec.get("parent_tool_use_id"):
        base["sidechain"] = True
    if kind == "system" and rec.get("subtype") == "init":
        return [{**base, "kind": "system", "text": f"session {rec.get('session_id', '')} · {rec.get('model', '')}"}]
    if kind == "result":
        text = rec.get("result") if isinstance(rec.get("result"), str) else ""
        return [{**base, "kind": "result", "text": clip(text), "is_error": bool(rec.get("is_error")),
                 "cost_usd": rec.get("total_cost_usd"), "turns": rec.get("num_turns")}]
    if kind not in ("assistant", "user") or rec.get("isMeta"):
        return []
    message = rec.get("message") if isinstance(rec.get("message"), dict) else {}
    content = message.get("content")
    if isinstance(content, str):
        return [{**base, "kind": "text" if kind == "assistant" else "user", "text": clip(content)}] if content.strip() else []
    out = []
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        if btype == "text" and isinstance(block.get("text"), str) and block["text"].strip():
            out.append({**base, "kind": "text" if kind == "assistant" else "user", "text": clip(block["text"])})
        elif btype == "thinking" and isinstance(block.get("thinking"), str) and block["thinking"].strip():
            out.append({**base, "kind": "thinking", "text": clip(block["thinking"])})
        elif btype == "tool_use":
            data = block.get("input") or {}
            out.append({**base, "kind": "tool", "id": str(block.get("id") or ""), "name": str(block.get("name") or "?"),
                        "summary": summary_of(data), "input": _input(data)})
        elif btype == "tool_result":
            out.append({**base, "kind": "tool_result", "id": str(block.get("tool_use_id") or ""),
                        "is_error": bool(block.get("is_error")), "text": clip(_as_text(block.get("content")), TOOL_MAX)})
    return out


# --- Muse: a session's events ------------------------------------------------------------------


def _iso(us) -> str | None:
    return datetime.fromtimestamp(us / 1_000_000, UTC).isoformat().replace("+00:00", "Z") if isinstance(us, int) else None


def muse_entries(events: list[dict]) -> list[dict]:
    out, calls = [], {}  # a batch's calls, by its message id: its results come in that order
    for e in sorted(events, key=lambda e: e.get("sequence") or 0):
        event = ((e.get("payload") or {}).get("event") or {}) if isinstance(e.get("payload"), dict) else {}
        kind = event.get("kind")
        base = {"at": _iso(e.get("recorded_at"))} if isinstance(e.get("recorded_at"), int) else {}
        if kind == "started" and isinstance(event.get("prompt"), str) and event["prompt"].strip():
            # A run's start carries what the human typed (other ``started`` events, a task's, have no prompt).
            out.append({**base, "kind": "user", "text": clip(event["prompt"])})
        elif kind == "model_user_messages":
            for text in event.get("messages") or []:
                # Muse hands the model its harness's reminders as user messages: not the human's.
                if isinstance(text, str) and text.strip() and not text.lstrip().startswith("<system-reminder"):
                    out.append({**base, "kind": "user", "text": clip(text)})
        elif kind == "assistant_message_committed" and isinstance(event.get("text"), str) and event["text"].strip():
            out.append({**base, "kind": "text", "text": clip(event["text"])})
        elif kind == "assistant_tool_calls_committed":
            batch = []
            for call in event.get("tool_calls") or []:
                args = call.get("args")
                try:
                    data = json.loads(args) if isinstance(args, str) else args
                except ValueError:
                    data = args
                call_id = str(call.get("call_id") or call.get("id") or "")
                batch.append(call_id)
                out.append({**base, "kind": "tool", "id": call_id, "name": str(call.get("name") or "?"),
                            "summary": summary_of(data), "input": _input(data)})
            calls[event.get("message_id")] = batch
        elif kind == "tool_result_batch_committed":
            ids = calls.get(event.get("batch_id"), [])
            for i, result in enumerate(event.get("results") or []):
                text = result.get("text") if isinstance(result, dict) else ""
                status = ""
                try:
                    status = json.loads(text).get("terminal_status", "") if isinstance(text, str) else ""
                except (ValueError, AttributeError):
                    pass
                out.append({**base, "kind": "tool_result", "id": ids[i] if i < len(ids) else "",
                            "is_error": status not in ("", "completed"), "text": clip(text or "", TOOL_MAX)})
        elif kind == "user_input_prompt_requested":
            asked = "; ".join(str(q.get("question") or "") for q in event.get("questions") or [] if isinstance(q, dict))
            out.append({**base, "kind": "note", "text": clip(f"Asked the human: {asked}")})
        elif kind == "user_input_prompt_settled":
            picked = ", ".join(str(a.get("selected_label") or a.get("text") or "") for a in event.get("answers") or []
                               if isinstance(a, dict))
            out.append({**base, "kind": "note", "text": clip(f"The human answered: {picked or event.get('outcome', '')}")})
    return out


# --- a whole file ------------------------------------------------------------------------------


@lru_cache(maxsize=32)
def _parse(path: str, provider: str, _size: int, _mtime: int) -> tuple:
    if provider == "muse-code":
        return tuple(muse_entries(read_events(Path(path))))
    entries = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict):
                entries.extend(claude_entries(rec))
    return tuple(entries)


def file_transcript(path: Path, provider: str) -> dict | None:
    """``{entries, total, truncated}`` of a session file; None when it is gone."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    entries = _parse(str(path), provider, stat.st_size, stat.st_mtime_ns)
    return {"entries": list(entries[:ENTRY_LIMIT]), "total": len(entries), "truncated": len(entries) > ENTRY_LIMIT}
