"""A stand-in for ``claude -p`` with a role's answer (``--json-schema``), as Claude Code 2.1.357 behaves (checked against the
real one, 2026-12-24): its sessions belong to the folder it runs in; it offers the tools of ``--tools`` and its own
``StructuredOutput``; an answer it can't give the shape of still ends in ``success``, with no ``structured_output``.

Its answers come from a plan, ``{"<role>:<question's id><#…>" | "<role><#…>": what}``, ``#told`` once it was told that its
answer had the wrong shape, ``#<n>`` its session's n-th turn, neither: any; the first that is there. ``what`` is one of

- ``{"data": …}``: this answer, in the shape or not;
- ``{"none": "text"}``: only words;
- ``{"limit": epoch or null}``: the usage limit, with its reset;
- ``{"fail": "why"}``: exit 3; ``{"gave_up": true}``: the documented end for an answer that never got its shape;
- ``{"die": "early" or "late"}``: whoever runs it dies, before or after its first message (in process only);
- ``{"during": name}``: something happens while it works, then it answers (``Claude.during``, in process only);
- ``{"tool": name}``: it tries a tool first; one it wasn't given isn't there.

Only the standard library: it runs as a program too (``FAKE_OUT``: a folder with ``plan.json``, where it keeps its calls).
"""

import json
import os
import re
import sys
from pathlib import Path

ROLES = {"You plan": "planner", "You look": "researcher", "You check": "checker", "You write": "writer", "You work": "worker"}
LISTS = ("--tools", "--allowedTools", "--mcp-config")
QUESTIONS = [{"id": "q1", "text": "What exists today?"}, {"id": "q2", "text": "What does it cost?"}]


def options(argv: list[str]) -> dict:
    """``{flag: value, a list of values, or True}``."""
    found, at = {}, 0
    while at < len(argv):
        flag, values = argv[at], []
        at += 1
        while at < len(argv) and not argv[at].startswith("--") and argv[at] != "-p":
            values.append(argv[at])
            at += 1
        found[flag] = [v for v in values if v] if flag in LISTS else values[0] if values else True
    return found


def usual(role: str, asked: str) -> dict:
    return {"planner": {"questions": QUESTIONS}, "checker": {"gaps": []}, "writer": {"report": "# Report"},
            "worker": {"said": "done"},
            "researcher": {"findings": [{"questionId": asked, "claim": f"about {asked}", "url": f"https://example.com/{asked}",
                                         "quote": "a short quote", "readOn": "2026-12-23"}]}}[role]


class Died(BaseException):
    """The worker that ran it is gone."""


def claude(argv: list[str], prompt: str, cwd: str, store: Path, plan: dict, say, during=None) -> tuple[int, str]:
    """One run: ``say`` gets each stream event. ``(exit code, stderr)``."""
    given = options(argv)
    resumed = "--resume" in given
    session = given["--resume" if resumed else "--session-id"]
    kept = store / re.sub(r"\W", "-", cwd) / f"{session}.json"
    if resumed and not kept.exists():
        return 1, f"No conversation found with session ID: {session}"
    if not resumed and kept.exists():
        return 1, f"Error: Session ID {session} is already in use."
    role = next(name for words, name in ROLES.items() if given["--system-prompt"].startswith(words))
    if resumed:
        talk = json.loads(kept.read_text())
    else:
        about = json.loads(prompt[prompt.index("Your task, as data:") + 19:])
        talk = {"asked": about.get("id", "") if isinstance(about, dict) else "", "turns": 0, "told": False}
    talk["turns"] += 1
    talk["told"] = talk["told"] or "Answer again" in prompt
    offered = sorted([*given["--tools"], "StructuredOutput"])
    with open(store / "calls.jsonl", "a", encoding="utf-8") as calls:
        calls.write(json.dumps({"argv": argv, "prompt": prompt, "cwd": cwd, "role": role, "session": session,
                                "resumed": resumed, "turn": talk["turns"], "asked": talk["asked"],
                                "settings": json.loads(Path(given["--settings"]).read_text())}) + "\n")
    names = [f"{role}:{talk['asked']}", role]
    keys = [f"{name}#told" for name in names if talk["told"]] + [f"{name}#{talk['turns']}" for name in names] + names
    what = next((plan[key] for key in keys if key in plan), {})
    say({"type": "system", "subtype": "init", "session_id": session, "tools": offered, "model": given["--model"]})
    if what.get("die") == "early":
        raise Died

    def message(*content) -> None:
        say({"type": "assistant", "session_id": session, "message": {
            "id": f"msg-{session}-{talk['turns']}", "model": given["--model"], "role": "assistant", "content": list(content),
            "usage": {"input_tokens": 5, "output_tokens": 7}}})

    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps(talk))
    message({"type": "text", "text": "Working on it."})
    if what.get("die"):
        raise Died
    if tool := what.get("tool"):
        message({"type": "tool_use", "id": "t1", "name": tool, "input": {}})
        said = "ok" if tool in offered else f"<tool_use_error>Error: No such tool available: {tool}</tool_use_error>"
        say({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": said, "is_error": tool not in offered}]}})
    if "during" in what and during is not None and not during(what["during"]):
        return -15, ""  # stopped
    end = {"type": "result", "subtype": "success", "is_error": False, "session_id": session, "num_turns": 2,
           "total_cost_usd": 0.01, "result": ""}
    if "fail" in what:
        return 3, what["fail"]
    if "limit" in what:
        info = {"status": "rejected", "rateLimitType": "five_hour", **({"resetsAt": what["limit"]} if what["limit"] else {})}
        say({"type": "rate_limit_event", "rate_limit_info": info})
        say({**end, "is_error": True, "api_error_status": 429, "result": "You've hit your session limit"})
        return 1, ""
    if what.get("gave_up"):
        say({**end, "subtype": "error_max_structured_output_retries", "is_error": True})
        return 1, ""
    if "none" in what:
        say({**end, "result": what["none"]})
        return 0, ""
    data = what.get("data", usual(role, talk["asked"]))
    message({"type": "tool_use", "id": "t2", "name": "StructuredOutput", "input": data})
    say({**end, "result": json.dumps(data), "structured_output": data})
    return 0, ""


if __name__ == "__main__":
    home = Path(os.environ["FAKE_OUT"])
    code, error = claude(sys.argv[1:], sys.stdin.read(), os.getcwd(), home, json.loads((home / "plan.json").read_text()),
                         lambda event: print(json.dumps(event), flush=True))
    print(error, file=sys.stderr)
    sys.exit(code)
