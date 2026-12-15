"""Profile one Claude Code transcript (``.jsonl``): which jira-sdlc skills it ran, and per skill
its tokens, turns, tool calls and timing.

A port of the GitHub Web Viewer's ``collect_run.sh`` (the plugin's conversation-debugger
profiler), metric for metric:

- a record per analysable skill the session invoked (``<command-name>/…:<skill></command-name>``
  in a user message), its assistant messages being those whose ``attributionSkill`` ends with
  the skill; a session with assistant turns but no such skill is one ``no-skill`` record over all
  of them; a session with no assistant turn is a ``stub`` with null metrics;
- assistant messages deduplicated by ``message.id`` (Claude Code writes one line per content
  block); sidechain (subagent) turns counted apart and kept out of the main figures;
- the issue key: the folder's (``given``), else recovered from the run (``expected``: the
  assigner's ``issue create`` result, else statuscheck's ``issue_key`` or ``branch`` row), else
  ``unexpected``.

One difference, on purpose: a line that isn't JSON is skipped, not the whole file. A session
that is still running ends in a half-written line, and live runs are what this app watches.

**A fork counts only its own turns** (JSW-56). ``claude --resume <id> --fork-session`` copies the parent's turns into
the new transcript with their usage, most keeping the parent's ``message.id`` and ``uuid``, and names the parent in a
``derived-from`` row (``{"id": <parent>, "via": "fork"}``). Counted as they are, the parent's tokens are counted twice
(a probe's fork showed 163,700 of its parent's 166,702 output tokens). So ``own_records`` drops the rows whose
``message.id`` or ``uuid`` is in the parent's transcript (beside it: the same folder); when the parent's file is gone,
the rows from before the fork's first queued prompt (the copies carry their old times). The fork's ``cost-state`` is
its own already.

Pure: reads one file, returns plain dicts.
"""

import json
import re
from datetime import datetime
from pathlib import Path

ANALYZABLE_SKILLS = ("jira-task-assigner", "jira-task-executor", "jira-task-reviewer")
COMMAND_RE = re.compile(r"<command-name>/([^<]*)</command-name>")


def read_records(path: Path) -> list[dict]:
    records = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict):
                records.append(rec)
    return records


def fork_parents(records: list[dict]) -> list[str]:
    """The sessions a transcript was forked from (its ``derived-from`` rows' ``via: fork`` entries)."""
    found = []
    for rec in records:
        if rec.get("type") != "derived-from":
            continue
        for s in rec.get("sessions") or []:
            if isinstance(s, dict) and s.get("via") == "fork" and isinstance(s.get("id"), str) and s["id"] not in found:
                found.append(s["id"])
    return found


def own_records(records: list[dict], folder: Path | None) -> list[dict]:
    """``records`` without the turns a fork copied from its parent(s) (the module's docstring); unchanged otherwise."""
    parents = fork_parents(records)
    if not parents:
        return records
    ids, uuids, missing = set(), set(), False
    for parent in parents:
        path = folder / f"{parent}.jsonl" if folder is not None else None
        if path is None or not path.is_file():
            missing = True
            continue
        for rec in read_records(path):
            mid = (rec.get("message") or {}).get("id") if isinstance(rec.get("message"), dict) else None
            if mid:
                ids.add(str(mid))
            if rec.get("uuid"):
                uuids.add(str(rec["uuid"]))
    kept = [r for r in records
            if not ((isinstance(r.get("message"), dict) and str(r["message"].get("id") or "") in ids)
                    or (r.get("uuid") and str(r["uuid"]) in uuids))]
    if missing:
        # Without the parent's file: the copies are the turns stamped before the fork's first queued prompt.
        starts = sorted(str(r.get("timestamp")) for r in records
                        if r.get("type") == "queue-operation" and r.get("operation") == "enqueue" and r.get("timestamp"))
        if starts:
            kept = [r for r in kept if r.get("type") not in ("user", "assistant")
                    or not r.get("timestamp") or str(r["timestamp"]) >= starts[0]]
    return kept


def _content_items(rec: dict) -> list:
    content = (rec.get("message") or {}).get("content")
    return content if isinstance(content, list) else []


def _user_texts(records: list[dict]):
    for rec in records:
        if rec.get("type") != "user":
            continue
        content = (rec.get("message") or {}).get("content")
        if isinstance(content, str):
            yield content
        elif isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    yield item.get("text") or ""


def skills_run(records: list[dict]) -> list[str]:
    commands = [m for text in _user_texts(records) for m in COMMAND_RE.findall(text)]
    found = []
    for skill in ANALYZABLE_SKILLS:
        if any(c == skill or c.endswith(f":{skill}") for c in commands):
            found.append(skill)
    return found


def _tool_results(records: list[dict]):
    for rec in records:
        if rec.get("type") != "user":
            continue
        for item in _content_items(rec):
            if isinstance(item, dict) and item.get("type") == "tool_result":
                yield item


def _as_text(content) -> str:
    if isinstance(content, str):
        return content
    return json.dumps(content)


def recover_key(records: list[dict], skill: str, project_key: str) -> str:
    if not project_key:
        return ""
    key_re = re.compile(rf"\b{re.escape(project_key)}-[0-9]+\b")
    if skill == "jira-task-assigner":
        create_id = None
        for rec in records:
            if rec.get("type") != "assistant":
                continue
            for item in _content_items(rec):
                if (isinstance(item, dict) and item.get("type") == "tool_use"
                        and re.search(r"issue\s+create", str((item.get("input") or {}).get("command") or ""))):
                    create_id = item.get("id")
                    break
            if create_id:
                break
        if not create_id:
            return ""
        for result in _tool_results(records):
            if result.get("tool_use_id") == create_id:
                m = key_re.search(_as_text(result.get("content")))
                if m:
                    return m.group(0)
        return ""
    lines = [line for r in _tool_results(records) for line in _as_text(r.get("content")).splitlines()]
    for row_name in ("issue_key", "branch"):
        for line in lines:
            if re.match(rf"^\|\s*{row_name}\s*\|", line):
                m = key_re.search(line)
                if m:
                    return m.group(0)
                break
    return ""


def _secs(ts: str) -> int:
    """Whole seconds: fractions dropped before subtracting, as the viewer's jq (``sub("\\.[0-9]+Z$";"Z")``) does."""
    return int(datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp())


def metrics(records: list[dict], skill: str = "") -> dict | None:
    """The figures over the assistant messages attributed to ``skill`` (all of them for ``""``)."""
    every = [r for r in records if r.get("type") == "assistant"
             and (skill == "" or str(r.get("attributionSkill") or "").endswith(skill))]
    if not every:
        return None
    main = [r for r in every if r.get("isSidechain") is not True]

    def dedup(rs):
        seen, out = set(), []
        for r in sorted(rs, key=lambda r: str((r.get("message") or {}).get("id") or "")):
            mid = str((r.get("message") or {}).get("id") or "")
            if mid not in seen:
                seen.add(mid)
                out.append(r)
        return out

    d = dedup(main)
    usage = [((r.get("message") or {}).get("usage") or {}) for r in d]
    calls = [{"id": i.get("id"), "name": i.get("name")} for r in main for i in _content_items(r)
             if isinstance(i, dict) and i.get("type") == "tool_use"]
    error_ids = {t.get("tool_use_id") for t in _tool_results(records) if t.get("is_error") is True}
    error_calls = [c for c in calls if c["id"] in error_ids]
    tools: dict[str, dict] = {}
    for c in calls:
        t = tools.setdefault(c["name"], {"name": c["name"], "calls": 0, "errors": 0})
        t["calls"] += 1
    for c in error_calls:
        tools[c["name"]]["errors"] += 1
    stamps = [r.get("timestamp") for r in every if r.get("timestamp")]
    last = max(d, key=lambda r: r.get("timestamp") or "") if d else None
    last_usage = ((last or {}).get("message") or {}).get("usage") or {}
    return {
        "models": sorted({(r.get("message") or {}).get("model") for r in d} - {None}),
        "tokens_in": sum(u.get("input_tokens") or 0 for u in usage),
        "tokens_out": sum(u.get("output_tokens") or 0 for u in usage),
        "tokens_cache_read": sum(u.get("cache_read_input_tokens") or 0 for u in usage),
        "tokens_cache_write": sum(u.get("cache_creation_input_tokens") or 0 for u in usage),
        "skill_turns": len(d),
        "sidechain_turns": len(dedup([r for r in every if r.get("isSidechain") is True])),
        "tool_calls": len(calls),
        "tool_errors": len(error_calls),
        "tools": sorted(tools.values(), key=lambda t: (-t["calls"], t["name"])),
        "first_ts": min(stamps) if stamps else "",
        "last_ts": max(stamps) if stamps else "",
        "wall_clock_s": _secs(max(stamps)) - _secs(min(stamps)) if stamps else None,
        "last_turn_tokens": sum(last_usage.get(k) or 0 for k in
                                ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
                                 "output_tokens")) if last else None,
    }


NULL_METRICS = {
    "models": None, "tokens_in": None, "tokens_out": None, "tokens_cache_read": None, "tokens_cache_write": None,
    "skill_turns": None, "sidechain_turns": None, "tool_calls": None, "tool_errors": None, "tools": None,
    "first_ts": "", "last_ts": "", "wall_clock_s": None, "last_turn_tokens": None,
}


def session_cost(records: list[dict]) -> dict | None:
    """Claude Code's own cost-state totals: the session's last ``cost-state`` line."""
    lines = [r for r in records if r.get("type") == "cost-state"]
    if not lines:
        return None
    c = lines[-1]
    return {
        "session_id": c.get("sessionId") or "",
        "total_cost_usd": c.get("totalCostUSD"),
        "total_api_duration_ms": c.get("totalAPIDuration"),
        "total_duration_ms": c.get("totalDuration"),
        "total_lines_added": c.get("totalLinesAdded"),
        "total_lines_removed": c.get("totalLinesRemoved"),
        "start_time_ms": c.get("startTime"),
        "has_unknown_model_cost": bool(c.get("hasUnknownModelCost")),
        "model_usage": [{"model": m, **(v or {})} for m, v in (c.get("modelUsage") or {}).items()],
        "raw": c,
    }


def profile(path: Path, *, project_key: str, known_key: str = "") -> tuple[list[dict], dict | None]:
    """``(records, cost)``: one record per skill run (or one ``no-skill`` / ``stub``), and the cost."""
    records = own_records(read_records(path), path.parent)
    versions = [r.get("version") for r in records if r.get("version")]
    base = {"session_id": path.stem, "client_version": versions[-1] if versions else ""}
    has_assistant = any(r.get("type") == "assistant" for r in records)
    out = []
    if not has_assistant:
        out.append({**base, **NULL_METRICS, "skill": "", "issue_key": known_key, "key_status": "stub"})
    else:
        for skill in skills_run(records):
            m = metrics(records, skill)
            if m is None:
                continue
            if known_key:
                key, status = known_key, "given"
            else:
                key = recover_key(records, skill, project_key)
                status = "expected" if key else "unexpected"
            out.append({**base, **m, "skill": skill, "issue_key": key, "key_status": status})
        if not out:
            out.append({**base, **(metrics(records) or NULL_METRICS), "skill": "", "issue_key": known_key,
                        "key_status": "no-skill"})
    return out, session_cost(records)
