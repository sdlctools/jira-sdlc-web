"""Claude Code's files of a session and its subagents, as the tests write them (``core.subagents`` reads them): under the
scratch ``JSW_CLAUDE_PROJECTS_DIR`` and ``JSW_CLAUDE_DIR`` (conftest), never the machine's."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from core.conversation_sync import claude_projects_dir, encode

MODEL = "claude-opus-5-6"
LIMIT = "You've hit your 5-hour limit · resets 1:10am (UTC)"
# At these prices (per MTok) a request of ``usage(output=N)`` costs N dollars per million.
PRICES = {"input": 0, "cache_read": 0, "cache_write_5m": 0, "cache_write_1h": 0, "output": 1_000_000}


def price(model=MODEL):
    from core.models import ModelPrice

    ModelPrice.objects.update_or_create(model=model, defaults=PRICES)


def iso(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def usage(output=0, *, input=1, read=2, w5=3, w1=0) -> dict:
    return {"input_tokens": input, "cache_read_input_tokens": read, "output_tokens": output,
            "cache_creation_input_tokens": w5 + w1,
            "cache_creation": {"ephemeral_5m_input_tokens": w5, "ephemeral_1h_input_tokens": w1}}


class Script:
    """A transcript, record by record, a second apart."""

    def __init__(self, at: datetime):
        self.at, self.records, self.n = at, [], 0

    def add(self, record: dict, after: float = 1) -> Script:
        self.at += timedelta(seconds=after)
        self.records.append({"uuid": f"u{len(self.records)}", "timestamp": iso(self.at), **record})
        return self

    def user(self, text: str, after: float = 1, **more) -> Script:
        return self.add({"type": "user", "message": {"role": "user", "content": text}, **more}, after)

    def result(self, call: str, text: str = "ok", after: float = 1) -> Script:
        return self.add({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call, "content": text}]}}, after)

    def says(self, text: str = "", *, call: tuple | None = None, output=0, model=MODEL, after: float = 1, message="", used=None, **more) -> Script:
        """The assistant's: words (an end), or ``call``, ``(id, tool, input)``. ``message``: another line of that id;
        ``used``: the request's ``usage``, when its input and cache matter."""
        self.n += 0 if message else 1
        blocks = [{"type": "text", "text": text}] if text else []
        if call:
            blocks.append({"type": "tool_use", "id": call[0], "name": call[1], "input": call[2]})
        return self.add({"type": "assistant", "effort": "high", **more, "message": {
            "id": message or f"m{id(self)}-{self.n}", "model": model, "role": "assistant", "content": blocks,
            "stop_reason": "tool_use" if call else "end_turn", "usage": used or usage(output)}}, after)


    def limit(self, after: float = 1) -> Script:
        """The plan's usage limit stops it: the line Claude Code 2.1.358 writes, but for its ids."""
        self.says(LIMIT, model="<synthetic>", after=after, error="rate_limit", isApiErrorMessage=True, apiErrorStatus=429,
                  apiError="usage_limit_reached", apiErrorType="rate_limit_error",
                  apiErrorParams={"rate_limit_info": {"status": "rejected", "rateLimitType": "five_hour"}})
        self.records[-1]["message"]["stop_reason"] = "stop_sequence"
        return self

    def woken(self, text: str = "Go on where you stopped.", after: float = 60) -> Script:
        """A message to its id (SendMessage) wakes it."""
        return self.user(text, after, isMeta=True, origin={"kind": "coordinator"})


def folder(cwd: str, session: str) -> Path:
    return claude_projects_dir() / encode(cwd) / session


def write(path: Path, records, *, tail: str = "", mtime: datetime | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records) + tail, encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime.timestamp(), mtime.timestamp()))
    return path


def conversation(cwd: str, session: str) -> None:
    """A session's own transcript, there and empty: Claude Code hasn't deleted it."""
    path = folder(cwd, session).with_name(f"{session}.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def subagent(cwd: str, session: str, agent: str, script: Script, *, meta: dict | None = None, finished=True, mtime=None,
             tail: str = "") -> Path:
    """One subagent's two files. ``meta`` None: no meta file; ``mtime``: its last line's time unless given."""
    path = folder(cwd, session) / "subagents" / f"agent-{agent}.jsonl"
    write(path, script.records, tail=tail, mtime=mtime or script.at)
    if meta is not None:
        body = {"agentType": "general-purpose", "description": f"Do {agent}", "toolUseId": f"t-{agent}", **meta,
                **({"finished": True} if finished else {})}
        path.with_name(f"agent-{agent}.meta.json").write_text(json.dumps(body), encoding="utf-8")
    return path


def sessions(*live: str) -> None:
    """Claude Code's list of the sessions running now: ``live``, in this very process; and one that died."""
    where = Path(os.environ["JSW_CLAUDE_DIR"]) / "sessions"
    where.mkdir(parents=True, exist_ok=True)
    for old in where.glob("*.json"):
        old.unlink()
    for n, session in enumerate(live):
        (where / f"{n}.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": session}))
    (where / "dead.json").write_text(json.dumps({"pid": 2 ** 22 + 1, "sessionId": "dead-one"}))
