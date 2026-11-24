"""Profile one Muse Code session file (``<store>/YYYY/MM/DD/<id>/session.jsonl``).

A Muse session is an event log, not a chat transcript like Claude Code's:

- **records**, some wrapped in a *frame* (``{"retained_frame": …, "children": [{"record_json":
  "<a record as a JSON string>"}]}``) that is unwrapped first; ordered by ``sequence``;
- each record's ``payload.event.kind`` says what happened: ``model_completed`` (one model call,
  with ``usage``), ``skill_read_observed`` (a skill was loaded: ``skill_id`` ``…:<skill>``),
  ``assistant_tool_calls_committed`` / ``tool_result_batch_committed`` (tool calls and their
  results); ``tool_batch.effect.terminal`` records say how each call ended;
- ``recorded_at`` is microseconds since the epoch; the workspace is
  ``payload.record.workspace_root`` (or its session metadata, or ``cwd``), in the first lines.

Ported from the GitHub Web Viewer's ``providers/muse-code.sh`` (a record per skill run: the
events from the skill's first load up to the next skill's; ``no-skill`` / ``stub`` otherwise),
with ControlFreak's rule for Muse's usage (``core/usage/muse.py`` there): **``input_tokens`` is
the whole prompt, cached tokens included** (verified 2026-11-24 on 6,078 calls: ``cached_tokens``
never exceeds it, and it equals the call's estimated prompt). Stored here as *uncached* input, so
a Muse row's token total compares with a Claude row's; the viewer added the two and counted the
cache twice. ``reasoning_tokens`` is Muse's own figure, kept apart.

Pure: reads one file, returns plain dicts. A line that isn't JSON is skipped.
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path

from .conversation_profile import ANALYZABLE_SKILLS

WORKSPACE_LINES = 20


def _unwrap(record: dict):
    if "children" in record:
        for child in record.get("children") or []:
            try:
                inner = json.loads((child or {}).get("record_json") or "")
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(inner, dict):
                yield inner
    else:
        yield record


def read_events(path: Path, limit: int | None = None) -> list[dict]:
    events = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for n, line in enumerate(fh):
            if limit is not None and n >= limit:
                break
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict):
                events.extend(_unwrap(record))
    return events


def _payload(e: dict) -> dict:
    p = e.get("payload")
    return p if isinstance(p, dict) else {}


def kind(e: dict) -> str:
    event = _payload(e).get("event")
    return (event.get("kind") or "") if isinstance(event, dict) else ""


def workspace_of(events: list[dict]) -> tuple[str, str]:
    """``(workspace root, branch)`` as the session recorded them ('' when absent)."""
    ws = branch = ""
    for e in events:
        p = _payload(e)
        record = p.get("record") if isinstance(p.get("record"), dict) else {}
        meta = ((p.get("payload") or {}).get("session_metadata") if isinstance(p.get("payload"), dict) else None) or {}
        command_meta = ((record.get("command") or {}).get("session_metadata") if isinstance(record.get("command"), dict) else None) or {}
        if not ws:
            ws = record.get("workspace_root") or meta.get("workspace_root") or command_meta.get("workspace_root") or record.get("cwd") or ""
        if not branch and e.get("payload_type") == "session.workspace_branch.observed":
            branch = ((record.get("reference") or {}).get("name") or "") if isinstance(record.get("reference"), dict) else ""
        if ws and branch:
            break
    return ws, branch


def _iso(us: int) -> str:
    return datetime.fromtimestamp(us // 1_000_000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def metrics(events: list[dict]) -> dict:
    models = [e for e in events if kind(e) == "model_completed"]
    usages = [(_payload(e)["event"].get("usage") or {}) for e in models]

    def cached(u: dict) -> int:
        return u.get("cache_read_tokens") if u.get("cache_read_tokens") is not None else (u.get("cached_tokens") or 0)

    calls = [{"id": c.get("call_id"), "name": c.get("name")}
             for e in events if kind(e) == "assistant_tool_calls_committed"
             for c in (_payload(e)["event"].get("tool_calls") or []) if isinstance(c, dict)]
    terminals = [((_payload(e).get("record") or {}).get("call_id"),
                  ((_payload(e).get("record") or {}).get("outcome") or {}).get("kind", "completed") != "completed")
                 for e in events if e.get("payload_type") == "tool_batch.effect.terminal"]
    bad = {cid for cid, failed in terminals if failed}
    error_calls = [c for c in calls if c["id"] in bad]
    tools: dict[str, dict] = {}
    for c in calls:
        t = tools.setdefault(c["name"], {"name": c["name"], "calls": 0, "errors": 0 if terminals else None})
        t["calls"] += 1
        if terminals and c["id"] in bad:
            t["errors"] += 1
    stamps = [e.get("recorded_at") for e in models if isinstance(e.get("recorded_at"), int)]
    last = max(models, key=lambda e: e.get("recorded_at") or 0) if models else None
    last_usage = (_payload(last)["event"].get("usage") or {}) if last else {}
    return {
        "models": sorted({_payload(e)["event"].get("model") for e in models} - {None}),
        "tokens_in": sum(max((u.get("input_tokens") or 0) - cached(u), 0) for u in usages),
        "tokens_out": sum(u.get("output_tokens") or 0 for u in usages),
        "tokens_cache_read": sum(cached(u) for u in usages),
        "tokens_cache_write": sum(u.get("cache_write_tokens") or 0 for u in usages),
        "tokens_reasoning": sum(u.get("reasoning_tokens") or 0 for u in usages),
        "skill_turns": len(models),
        "tool_calls": len(calls),
        "tool_errors": len(error_calls) if terminals else None,
        "tools": sorted(tools.values(), key=lambda t: (-t["calls"], t["name"])),
        "first_ts": _iso(min(stamps)) if stamps else "",
        "last_ts": _iso(max(stamps)) if stamps else "",
        "wall_clock_s": (max(stamps) - min(stamps)) // 1_000_000 if stamps else None,
        # The last call's prompt (input already holds the cache) plus what it wrote and its output.
        "last_turn_tokens": ((last_usage.get("input_tokens") or 0) + (last_usage.get("cache_write_tokens") or 0)
                             + (last_usage.get("output_tokens") or 0)) if last else None,
    }


NULL_METRICS = {
    "models": None, "tokens_in": None, "tokens_out": None, "tokens_cache_read": None, "tokens_cache_write": None,
    "tokens_reasoning": None, "skill_turns": None, "tool_calls": None, "tool_errors": None, "tools": None,
    "first_ts": "", "last_ts": "", "wall_clock_s": None, "last_turn_tokens": None,
}


def _result_texts(events: list[dict], call_id=None):
    for e in events:
        if kind(e) != "tool_result_batch_committed":
            continue
        for r in _payload(e)["event"].get("results") or []:
            if isinstance(r, dict) and (call_id is None or r.get("tool_call_id") == call_id):
                yield r.get("text") or ""


def recover_key(events: list[dict], skill: str, project_key: str) -> str:
    if not project_key:
        return ""
    key_re = re.compile(rf"{re.escape(project_key)}-[0-9]+")
    calls = [c for e in events if kind(e) == "assistant_tool_calls_committed"
             for c in (_payload(e)["event"].get("tool_calls") or []) if isinstance(c, dict)]
    if skill == "jira-task-assigner":
        cid = next((c.get("call_id") for c in calls if re.search(r"issue\s+create", str(c.get("args") or ""))), None)
        if cid is None:
            return ""
        for text in _result_texts(events, cid):
            m = key_re.search(text)
            if m:
                return m.group(0)
        return ""
    lines = [line for text in _result_texts(events) for line in text.split("\n")]
    for pattern in (r"issue_key", r"\|\s*branch\s*\|"):
        for line in lines:
            if re.search(pattern, line):
                m = key_re.search(line)
                if m:
                    return m.group(0)
    return ""


def profile(path: Path, *, project_key: str, known_key: str = "") -> list[dict]:
    """One record per skill run (or one ``no-skill`` / ``stub``), each with its metrics."""
    events = sorted(read_events(path), key=lambda e: e.get("sequence") or 0)
    if not any(kind(e) == "model_completed" for e in events):
        return [{"skill": "", "issue_key": known_key, "key_status": "stub", **NULL_METRICS}]
    firsts: dict[str, int] = {}
    for e in events:
        if kind(e) != "skill_read_observed":
            continue
        skill = str(_payload(e)["event"].get("skill_id") or "").split(":")[-1]
        if skill in ANALYZABLE_SKILLS and skill not in firsts:
            firsts[skill] = e.get("sequence") or 0
    starts = sorted(firsts.items(), key=lambda kv: kv[1])
    out = []
    for i, (skill, lo) in enumerate(starts):
        hi = starts[i + 1][1] if i + 1 < len(starts) else None
        scope = [e for e in events if (e.get("sequence") or 0) >= lo and (hi is None or (e.get("sequence") or 0) < hi)]
        m = metrics(scope)
        if not m["skill_turns"]:
            continue
        found = "" if known_key else recover_key(scope, skill, project_key)
        out.append({
            "skill": skill,
            "issue_key": known_key or found,
            "key_status": "given" if known_key else "expected" if found else "unexpected",
            **m,
        })
    if not out:
        out.append({"skill": "", "issue_key": known_key, "key_status": "no-skill", **metrics(events)})
    return out
