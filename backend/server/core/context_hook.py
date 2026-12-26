#!/usr/bin/env python3
"""Claude Code's hook that tells a working run its conversation reached its limit (``core.context_limit``): ``python -I
core/context_hook.py <run folder>``, on ``PostToolUse`` of every tool and on ``PreToolUse`` of the Agent tool.

It also keeps what each call says of the model's window (``WINDOW``): Claude Code's own number, known from the first call on.

The app writes the message (``ASKED``) in the run's folder when its heartbeat sees the limit reached; nothing here reads
the conversation. After its next tool call the session is given it once, and again, short, after every ``AGAIN`` more
calls. Once told, it starts no subagent. A subagent's own calls (they carry ``agent_id``) are left alone: its conversation
is another one.

Standard library only: it runs as ``python -I`` and never imports Django. Whatever goes wrong, the call goes on.
"""

import json
import sys
from pathlib import Path

ASKED, TOLD, WINDOW = "context-limit.txt", "context-limit.told", "window.txt"
AGAIN = 20
REMINDER = "You were told that this conversation is full: take no new work, and end now as that message said."
NO_SUBAGENT = "This conversation is full: start no subagent. End as you were told to."


def keep_window(call: dict, folder: Path) -> None:
    said = call.get("context_window")
    size = said.get("context_window_size") if isinstance(said, dict) else None
    kept = folder / WINDOW
    if isinstance(size, int) and size > 0 and (not kept.exists() or kept.read_text() != str(size)):
        kept.write_text(str(size))


def answer(call, folder: Path) -> dict | None:
    if not isinstance(call, dict) or call.get("agent_id"):
        return None
    keep_window(call, folder)
    asked, told = folder / ASKED, folder / TOLD
    if not asked.exists():
        return None
    if call.get("hook_event_name") == "PreToolUse":
        return {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": NO_SUBAGENT} \
            if told.exists() else None
    calls = int(told.read_text() or 0) if told.exists() else 0
    told.write_text(str(calls + 1))
    if calls % AGAIN:
        return None
    return {"hookEventName": "PostToolUse", "additionalContext": REMINDER if calls else asked.read_text(encoding="utf-8")}


if __name__ == "__main__":
    try:
        said = answer(json.load(sys.stdin), Path(sys.argv[1]))
    except (OSError, ValueError, IndexError):
        said = None
    if said is not None:
        print(json.dumps({"hookSpecificOutput": said}))
