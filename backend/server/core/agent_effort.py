#!/usr/bin/env python3
"""Claude Code's ``PreToolUse`` hook on the Agent tool, for a playground's chat whose subagents are fixed to a profile
(``setup_runs.subagents_settings``): ``python -I core/agent_effort.py <effort>`` writes that effort on each call, over the
one Claude chose and an agent's own; with an empty one (the profile names none) it takes away what Claude chose.

Standard library only: it runs as ``python -I`` and never imports Django. A call it can't read goes on as it is.
"""

import json
import sys


def fixed(call, effort: str) -> dict | None:
    """The hook's answer to ``call``; None when there is nothing to say."""
    given = call.get("tool_input") if isinstance(call, dict) else None
    if not isinstance(given, dict):
        return None
    given = {**{k: v for k, v in given.items() if k != "effort"}, **({"effort": effort} if effort else {})}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": given}}


if __name__ == "__main__":
    try:
        answer = fixed(json.load(sys.stdin), sys.argv[1] if len(sys.argv) > 1 else "")
    except ValueError:
        answer = None
    if answer is not None:
        print(json.dumps(answer))
