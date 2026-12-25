"""The subagents a Claude Code session started (its Agent tool), read from the files Claude Code keeps of them.

Beside a session's transcript, ``<folder>/<session id>.jsonl``, Claude Code writes one pair per subagent, those a subagent
started included (all in the one folder): ``<folder>/<session id>/subagents/agent-<id>.jsonl``, its transcript, and
``agent-<id>.meta.json``. Both are Claude Code's own and may change: a field that is missing, a file that is gone or half
written is unknown (null, ""), never an error and never 0.

**Its figures come from its transcript, not from the run's stream** (``stream.jsonl``), where its requests are too: the
stream gives a request's usage as it starts, so its output tokens are a fraction of the real ones (run 585: 5K of 298K),
it holds nothing of a subagent's own subagents, and no effort. The transcripts add up to what Claude Code reported.

| of the transcript | how |
| -- | -- |
| its own part (``Read.at``) | a **fork** starts with a copy of its caller's conversation, those requests and their usage included; its own begins at the result of the very call that started it (``toolUseId``). Any other's is the whole file |
| ``started``, ``last`` | its first and last message. Never an ``attachment``'s time: what the user had said before it was started is copied in with the old times |
| ``idle_s`` | the time between an end and the message that woke it (SendMessage): how long it took is ``last - started - idle_s`` |
| ``totals`` | each model's tokens, once per message id (one id spans several lines, the last the fullest) |
| ``context`` | how full its conversation is, now or at its end: its last request's whole prompt (``run_costs.context``), never a sum. Its window is its last model's row on Settings → Prices, as a run's (``run_costs.window_of``) before Claude Code reports one: a transcript never does |
| ``model``, ``effort`` | its last request's: what it really ran on, whatever was asked for |
| ``end`` | what its last message says: ``finished`` (its reply, or its ``SubagentHandback``), ``limit`` (the plan's usage limit stopped it: Claude Code's own line, ``apiError`` ``usage_limit_reached``, "You've hit your 5-hour limit …"), ``failed`` (any other API error Claude Code gave up on, a 429 for too many requests at once too), ``stopped`` (its caller, or the person, stopped it); "" while in the middle of something |
| ``resumed`` | a message woke it after it had stopped (``limit``, ``failed`` or ``stopped``), and it hasn't finished since |

**Its state** (``state_of``): ``finished`` is written in the meta file when it ends, and taken out again when a message
wakes it. The limit's stop gets it too, so what the last message says comes first. One that was stopped, or whose session
died, never gets it. So one with no end is ``working`` only while there
is a sign of it: its session lives (Claude Code's ``~/.claude/sessions/<pid>.json``) and its file isn't silent for
``SILENT_MAX``; else it is ``lost``. Nothing waits on a lost one, so a session that died blocks nothing for good.

``JSW_CLAUDE_PROJECTS_DIR`` and ``JSW_CLAUDE_DIR`` name the two folders (the tests' scratch ones). Read-only but for
``keep``, which hard-links a subagent's files beside the conversations' copies: Claude Code deletes old transcripts.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone as dt_timezone
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from . import run_costs
from .conversation_sync import PROVIDER, claude_projects_dir, encode, keep_copy
from .run_activity import LIMIT_TEXT
from .transcript import claude_entries

log = logging.getLogger(__name__)

ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")  # a session's or a subagent's: it names a file, so nothing else
FILE_RE = re.compile(r"agent-([A-Za-z0-9][A-Za-z0-9_-]{0,79})\.(jsonl|meta\.json)")
AGENT_TOOLS = ("Agent", "Task")  # the tool's name, and the one it had before
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
HANDBACK = "SubagentHandback"  # the call a subagent gives its report with
INTERRUPTED = "[Request interrupted by user"
STATES = ("working", "finished", "limit", "failed", "stopped", "lost")
HALTED = ("limit", "failed", "stopped")  # the ends that aren't its work done: a message may still wake it
LIMIT_ERROR = "usage_limit_reached"  # Claude Code's ``apiError`` for the plan's limit
KEPT = "subagents"  # their folder among a project's conversations' copies
WHAT_MAX = 120
TEXT_MAX = 300
# How long a file may be silent before its subagent is taken for lost: its session lives (a long command writes nothing
# until it ends; the longest of 54,000 steps took half an hour), it doesn't, or that can't be told.
SILENT_MAX = timedelta(minutes=60)
SILENT_GONE = timedelta(minutes=2)
SILENT_UNKNOWN = timedelta(minutes=30)


def valid(value) -> bool:
    return isinstance(value, str) and bool(ID_RE.fullmatch(value))


# --- where they are ----------------------------------------------------------------------------------------------------


def session_folders(sessions) -> dict[str, Path]:
    """Each of ``sessions``' own folder (``<projects>/<cwd>/<session id>``), whatever folder it ran in; those that have
    none are left out. One listing of each project's folder, however many sessions are asked for."""
    wanted, found = {s for s in sessions if valid(s)}, {}
    if not wanted:
        return found
    try:
        projects = [entry.path for entry in os.scandir(claude_projects_dir()) if entry.is_dir()]
    except OSError:
        return found
    for project in projects:
        try:
            for name in wanted.intersection(os.listdir(project)):
                found.setdefault(name, Path(project) / name)
        except OSError:
            continue
    return found


def folder_at(cwd: str, session: str) -> Path:
    """The folder of a session that ran in ``cwd`` (it may not exist)."""
    return claude_projects_dir() / encode(cwd) / session


def kept_folder(project, session: str) -> Path:
    """Where ``keep`` puts a session's: ``conversations/<slug>/subagents/claude-code/<session id>``."""
    return Path(settings.JSW_DATA_ROOT) / "conversations" / project.slug / KEPT / PROVIDER / session


def _files(folder: Path) -> dict[str, dict[str, Path]]:
    found: dict[str, dict[str, Path]] = {}
    try:
        names = os.listdir(folder)
    except OSError:
        return found
    for name in names:
        if match := FILE_RE.fullmatch(name):
            found.setdefault(match[1], {})[match[2]] = folder / name
    return found


def of_session(project, session: str, folder: Path | None) -> dict[str, Subagent]:
    """Every subagent of ``session``, by its id: from Claude Code's own ``folder`` (the session's, None when it has none),
    and from the copies for what is no longer there."""
    if not valid(session):
        return {}
    theirs = _files(folder / "subagents") if folder is not None else {}
    kept = _files(kept_folder(project, session))
    return {one: _subagent(session, one, {**kept.get(one, {}), **theirs.get(one, {})}) for one in {**kept, **theirs}}


def keep(project, session: str, folder: Path, only=None) -> int:
    """Hard-link a session's subagents' files (``only`` these ids', when given) among the project's copies; how many."""
    count = 0
    for one, files in _files(folder / "subagents").items():
        if only is not None and one not in only:
            continue
        for path in files.values():
            try:
                keep_copy(project, KEPT, path, name=f"{session}/{path.name}")
                count += 1
            except OSError:
                log.warning("subagents: could not keep %s", path, exc_info=True)
    return count


# --- a transcript ------------------------------------------------------------------------------------------------------


def _when(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=dt_timezone.utc)


def _blocks(record: dict) -> list[dict]:
    """A message's content blocks (a plain text is one block)."""
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def text_of(record: dict) -> str:
    return "\n".join(b["text"] for b in _blocks(record) if b.get("type") == "text" and isinstance(b.get("text"), str))


def one_line(text: str, limit: int = TEXT_MAX) -> str:
    words = " ".join(str(text or "").split())
    return words if len(words) <= limit else words[:limit - 1].rstrip() + "…"


_CODE = re.compile(r"(`+)(?!`)(.+?)(?<!`)\1(?!`)")
_MARKS = (
    (re.compile(r"^[ \t]*(?:```|~~~).*$", re.M), ""),  # a code block's fences, never its code
    (re.compile(r"^[ \t]*(?:#{1,6}[ \t]+|>[ \t]?)+", re.M), ""),  # a heading, a quote
    (re.compile(r"!?\[([^\]\n]*)\]\([^)\s]*\)"), r"\1"),  # a link, a picture: its words
    (re.compile(r"(\*\*|~~)(?=\S)(.+?)(?<=\S)\1"), r"\2"),
    (re.compile(r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)"), r"\1"),
    (re.compile(r"(?<![\w*])\*(?=[^\s*])([^*\n]*?)(?<=\S)\*(?![\w*])"), r"\1"),
    (re.compile(r"(?<!\w)_(?=[^\s_])([^\n]*?)(?<=[^\s_])_(?!\w)"), r"\1"),
)


def plain(text: str) -> str:
    """Markdown as the words it says, its marks left out; what is in a code span stays as written."""
    code: list[str] = []

    def keep(found):
        code.append(found[2].strip())
        return f"\0{len(code) - 1}\0"

    words = _CODE.sub(keep, str(text or "").replace("\0", ""))
    for mark, left in _MARKS:
        words = mark.sub(left, words)
    return re.sub("\0(\\d+)\0", lambda found: code[int(found[1])], words)


@dataclass(frozen=True)
class Read:
    """What a transcript says (the module's table)."""

    at: int = 0  # the byte its own part starts at
    started: datetime | None = None
    last: datetime | None = None
    idle_s: float = 0.0
    model: str = ""
    effort: str = ""
    totals: dict = field(default_factory=dict)
    context: int | None = None
    tool: str = ""  # its last call: the tool, and what on (its description, or the file's name)
    what: str = ""
    end: str = ""
    error: str = ""
    resumed: bool = False
    edited: frozenset = frozenset()  # the files its edit tools were given


def _what(given) -> str:
    """A call, in a few words: its own description, else the file's name, else its pattern or command."""
    given = given if isinstance(given, dict) else {}
    if isinstance(given.get("description"), str) and given["description"].strip():
        return one_line(given["description"], WHAT_MAX)
    for key in ("file_path", "notebook_path"):
        if isinstance(given.get(key), str) and given[key].strip():
            return one_line(os.path.basename(given[key]), WHAT_MAX)
    for key in ("pattern", "command", "query", "url", "skill"):
        if isinstance(given.get(key), str) and given[key].strip():
            return one_line(given[key], WHAT_MAX)
    return ""


def _end_of(record: dict) -> tuple[str, str]:
    """What ``record``, a transcript's last message, says of its subagent's end: ``(end, error)``."""
    blocks, text = _blocks(record), text_of(record).strip()
    if record.get("type") == "assistant":
        if record.get("isApiErrorMessage"):
            limit = record.get("apiError") == LIMIT_ERROR or LIMIT_TEXT.match(text)
            return "limit" if limit else "failed", one_line(text)
        message = record["message"]
        calls = any(b.get("type") == "tool_use" for b in blocks)
        return ("finished", "") if text and not calls and message.get("stop_reason") in ("end_turn", "stop_sequence") else ("", "")
    if text.startswith(INTERRUPTED):
        return "stopped", ""
    return "", ""


@lru_cache(maxsize=1024)
def _read(path: str, tool_use_id: str, _size: int, _mtime: int) -> Read:
    messages: dict[str, dict] = {}
    edited: set[str] = set()
    started = last = None
    idle, own_at, at = 0.0, 0, 0
    model = effort = tool = what = end = error = ""
    resumed = False
    handed = ""  # the call that gives its report: its result is the end
    with open(path, "rb") as f:
        for raw in f:
            at += len(raw)
            if b'"message"' not in raw:
                continue
            try:
                record = json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue  # a line half written
            if not isinstance(record, dict) or record.get("type") not in ("assistant", "user") or not isinstance(record.get("message"), dict):
                continue
            blocks, when, message = _blocks(record), _when(record.get("timestamp")), record["message"]
            results = [b.get("tool_use_id") for b in blocks if b.get("type") == "tool_result"]
            if tool_use_id and tool_use_id in results:  # a fork: all before this was its caller's
                messages, edited, started, idle, own_at = {}, set(), None, 0.0, at - len(raw)
                model = effort = tool = what = end = error = handed = ""
                last, resumed = None, False
            if when is not None:
                if started is None:
                    started = when
                elif end and last is not None and record["type"] == "user" and when > last:
                    idle += (when - last).total_seconds()
                last = when if last is None else max(last, when)
            if record["type"] == "assistant":
                if message.get("model") and message["model"] != "<synthetic>":
                    key = str(message.get("id") or f"line-{len(messages)}")
                    seen = messages.setdefault(key, {"model": str(message["model"])})
                    if isinstance(message.get("usage"), dict):
                        seen["usage"] = run_costs._usage(message["usage"])
                    model = str(message["model"])
                    effort = str(record.get("effort") or "")
                for block in blocks:
                    if block.get("type") != "tool_use":
                        continue
                    if block.get("name") == HANDBACK:
                        handed = str(block.get("id") or "")
                        continue
                    given = block.get("input") if isinstance(block.get("input"), dict) else {}
                    tool, what = str(block.get("name") or ""), _what(given)
                    if tool in EDIT_TOOLS and isinstance(path_ := given.get("file_path") or given.get("notebook_path"), str):
                        edited.add(path_)
            if end:  # something after an end: it was woken
                resumed = end in HALTED
            end, error = ("finished", "") if handed and handed in results else _end_of(record)
    totals: dict[str, dict] = {}
    context = None
    for one in messages.values():
        if "usage" in one:
            context = run_costs.context(one["usage"])
            into = totals.setdefault(one["model"], dict.fromkeys(run_costs.FIELDS, 0))
            for k in run_costs.FIELDS:
                into[k] += one["usage"][k]
    return Read(at=own_at, started=started, last=last, idle_s=idle, model=model, effort=effort, totals=totals,
                context=context, tool=tool, what=what, end=end, error=error, resumed=resumed,
                edited=frozenset(edited))


@lru_cache(maxsize=4096)
def _meta(path: str, _size: int, _mtime: int) -> dict:
    try:
        found = json.loads(Path(path).read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


# --- a subagent --------------------------------------------------------------------------------------------------------


@dataclass
class Subagent:
    session: str
    id: str
    path: Path | None = None  # its transcript; None when it is gone
    meta: dict = field(default_factory=dict)
    size: int = 0
    mtime: datetime | None = None
    _stat: tuple = ()

    def text(self, key: str) -> str:
        return self.meta[key] if isinstance(self.meta.get(key), str) else ""

    @property
    def parent(self) -> str:
        """The subagent that started it; "" when the session itself did."""
        return self.text("parentAgentId")

    @property
    def read(self) -> Read:
        if self.path is None:
            return Read()
        try:
            return _read(str(self.path), self.text("toolUseId"), *self._stat)
        except OSError:
            return Read()

    def mentions(self, needle: str) -> bool:
        """Whether its transcript says ``needle`` at all: asked before the costlier ``read``."""
        try:
            return self.path is not None and _mentions(str(self.path), needle, *self._stat)
        except OSError:
            return False


@lru_cache(maxsize=4096)
def _mentions(path: str, needle: str, _size: int, _mtime: int) -> bool:
    with open(path, "rb") as f:
        return needle.encode() in f.read()


def _subagent(session: str, one: str, files: dict[str, Path]) -> Subagent:
    found = Subagent(session=session, id=one)
    if "meta.json" in files:
        try:
            stat = os.stat(files["meta.json"])
            found.meta = _meta(str(files["meta.json"]), stat.st_size, stat.st_mtime_ns)
        except OSError:
            pass
    if "jsonl" in files:
        try:
            stat = os.stat(files["jsonl"])
            found.path, found.size, found._stat = files["jsonl"], stat.st_size, (stat.st_size, stat.st_mtime_ns)
            found.mtime = datetime.fromtimestamp(stat.st_mtime, tz=dt_timezone.utc)
        except OSError:
            pass
    return found


def descendants(found: dict[str, Subagent], ids) -> dict[str, str]:
    """``ids`` and every subagent they started, theirs too: each id with the one of ``ids`` it comes from."""
    roots = {one: one for one in ids}
    grown = True
    while grown:
        grown = False
        for one, agent in found.items():
            if one not in roots and agent.parent in roots:
                roots[one] = roots[agent.parent]
                grown = True
    return roots


def top_of(found: dict[str, Subagent], one: str) -> str:
    """The subagent its session itself started, up from ``one``."""
    seen = set()
    while (up := found[one].parent) in found and up not in seen:
        seen.add(one)
        one = up
    return one


def nearest(found: dict[str, Subagent], one: str, wanted) -> str | None:
    """The nearest one ``wanted`` above ``one``, ``one`` itself included; None when there is none."""
    seen = set()
    while one in found and one not in seen:
        if wanted(one):
            return one
        seen.add(one)
        one = found[one].parent
    return None


# --- its state ---------------------------------------------------------------------------------------------------------


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except PermissionError:
        return True
    except (OSError, ValueError, TypeError, OverflowError):
        return False
    return True


def live_sessions() -> set[str] | None:
    """The Claude Code sessions running on this machine now; None when that can't be told (no such list)."""
    folder = Path(os.path.expanduser(os.environ.get("JSW_CLAUDE_DIR", "~/.claude"))) / "sessions"
    try:
        files = [name for name in os.listdir(folder) if name.endswith(".json")]
    except OSError:
        return None
    found, readable = set(), False
    for name in files:
        try:
            one = json.loads((folder / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(one, dict) and one.get("sessionId"):
            readable = True
            if _alive(one.get("pid")):
                found.add(str(one["sessionId"]))
    return found if readable else None


def state_of(agent: Subagent, alive: bool | None, *, now: datetime | None = None, grace: timedelta = SILENT_GONE) -> str:
    """One of ``STATES`` (the module's rule). ``alive``: whether its session is running (None: that can't be told);
    ``grace``: how long after its last line one whose session isn't is still taken for working."""
    read = agent.read
    if read.end in HALTED:
        return read.end
    if agent.meta.get("finished") is True:
        return "finished"
    if read.end == "finished" and not (alive and agent.meta):  # its reply may wait on subagents of its own
        return "finished"
    if agent.mtime is None:  # its transcript is gone, or not written yet
        return "working" if alive else "lost"
    silent = (now or timezone.now()) - agent.mtime
    limit = SILENT_MAX if alive else grace if alive is False else SILENT_UNKNOWN
    return "working" if silent < limit else "lost"


def cost_of(agent: Subagent, prices: dict | None = None) -> float | None:
    return run_costs.tokens_cost({"totals": agent.read.totals}, prices)


def tokens_of(totals: dict) -> dict | None:
    """Everything used, over all requests and models (``Read.totals``): ``{input, cache_read, cache_write, output,
    total}``; None when no request was read, never 0."""
    if not totals:
        return None
    of = {k: sum(one[k] for one in totals.values()) for k in run_costs.FIELDS}
    parts = {"input": of["input"], "cache_read": of["cache_read"],
             "cache_write": of["cache_write_5m"] + of["cache_write_1h"], "output": of["output"]}
    return {**parts, "total": sum(parts.values())}


def payload(agent: Subagent, state: str, prices: dict | None = None, windows: dict | None = None, *,
            description: str = "") -> dict:
    """A subagent as its row shows it; what isn't known is null or "". ``ended`` is null while it works, and ``doing``
    (``{tool, what}``) null once it doesn't; ``resumed``: it works again after it had stopped. ``context`` of ``window`` is how full it is, ``tokens`` all it used
    (``tokens_of``)."""
    read = agent.read
    working = state == "working"
    return {
        "id": agent.id, "session": agent.session, "parent": agent.parent,
        "description": agent.text("description") or description, "type": agent.text("agentType"),
        "model": read.model, "effort": read.effort, "started": read.started,
        "ended": None if working else read.last, "idle_s": round(read.idle_s),
        "context": read.context, "window": run_costs.model_window(read.model, windows), "tokens": tokens_of(read.totals),
        "cost_usd": cost_of(agent, prices), "state": state, "error": read.error,
        "resumed": working and read.resumed,
        "doing": {"tool": read.tool, "what": read.what} if working and read.tool else None,
        "transcript": agent.path is not None,
    }


def _entries(record: dict) -> list[dict]:
    """A record's entries as the viewer reads them: its own conversation, so nothing in it is a side one; the report it
    hands back is its reply, not a call."""
    found = []
    handed = {b.get("id"): b.get("input") for b in _blocks(record) if b.get("type") == "tool_use" and b.get("name") == HANDBACK}
    for entry in claude_entries(record):
        entry.pop("sidechain", None)
        if entry["kind"] == "tool" and entry["id"] in handed:
            message = (handed[entry["id"]] or {}).get("message")
            if isinstance(message, str) and message.strip():
                found.append({**({"at": entry["at"]} if "at" in entry else {}), "kind": "text", "text": message})
        elif not (entry["kind"] == "tool_result" and entry["text"].startswith('{"success":true,"message":"Report delivered')):
            found.append(entry)
    return found


def conversation(agent: Subagent, after: int = 0) -> dict:
    """Its transcript from byte ``after`` (0: from where its own part starts), up to its last whole line: ``{entries,
    offset}``, ``offset`` what to ask after next."""
    if agent.path is None:
        return {"entries": [], "offset": after}
    start, entries = max(after, agent.read.at), []
    try:
        with open(agent.path, "rb") as f:
            f.seek(start)
            data = f.read()
    except OSError:
        return {"entries": [], "offset": after}
    end = data.rfind(b"\n") + 1
    for raw in data[:end].splitlines():
        if b'"message"' not in raw:
            continue
        try:
            record = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if isinstance(record, dict):
            entries.extend(_entries(record))
    return {"entries": entries, "offset": start + end}


# --- its caller's own ---------------------------------------------------------------------------------------------------

TAIL = 1024 * 1024  # how much of a session's transcript is read first, from its end


@lru_cache(maxsize=256)
def _last_request(path: str, size: int, _mtime: int) -> tuple[str, int] | None:
    """A session's last request in its transcript: its model and its context. Read from the end, since a lead's runs to
    tens of megabytes; None when it made none."""
    tail = TAIL
    with open(path, "rb") as f:
        while True:
            f.seek(max(0, size - tail))
            lines = f.read(min(tail, size)).split(b"\n")
            for raw in reversed(lines if tail >= size else lines[1:]):  # the first may be a line's end
                if b'"assistant"' not in raw or b'"usage"' not in raw:
                    continue
                try:
                    record = json.loads(raw)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if not isinstance(record, dict) or record.get("type") != "assistant" or record.get("isSidechain"):
                    continue
                message = record.get("message") if isinstance(record.get("message"), dict) else {}
                if isinstance(message.get("usage"), dict) and message.get("model") not in (None, "", "<synthetic>"):
                    return str(message["model"]), run_costs.context(run_costs._usage(message["usage"]))
            if tail >= size:
                return None
            tail *= 4


def session_context(transcript: Path | None, windows: dict | None = None) -> dict:
    """How full a session's own conversation is, now or at its end: ``{context, window}``, null when not known (its
    ``transcript`` is gone, or its model's window isn't on Settings → Prices)."""
    found = None
    if transcript is not None:
        try:
            stat = os.stat(transcript)
            found = _last_request(str(transcript), stat.st_size, stat.st_mtime_ns)
        except OSError:
            pass
    if found is None:
        return {"context": None, "window": None}
    return {"context": found[1], "window": run_costs.model_window(found[0], windows)}


# --- the message that started it ---------------------------------------------------------------------------------------

_COMMAND = re.compile(r"<command-name>\s*(/?[^<]*?)\s*</command-name>")
_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
_REMINDER = re.compile(r"<system-reminder\b.*?</system-reminder>", re.S)


def _said(record: dict) -> str:
    """What the person said in ``record`` ("" when it is not a message of theirs): a command as it was typed."""
    if record.get("type") == "attachment":  # sent while Claude was working
        sent = record.get("attachment") if isinstance(record.get("attachment"), dict) else {}
        origin = sent.get("origin") if isinstance(sent.get("origin"), dict) else {}
        text = sent.get("prompt")
        if sent.get("type") != "queued_command" or sent.get("isMeta") or origin.get("kind") != "human" or not isinstance(text, str):
            return ""
    elif record.get("type") == "user":
        origin = record.get("origin") if isinstance(record.get("origin"), dict) else {}
        if record.get("isMeta") or record.get("isSidechain") or record.get("isCompactSummary") or origin.get("kind", "human") != "human":
            return ""
        if any(b.get("type") == "tool_result" for b in _blocks(record)):
            return ""
        text = text_of(record)
    else:
        return ""
    if command := _COMMAND.search(text):
        args = _ARGS.search(text)
        return one_line(f"/{command[1].lstrip('/')} {args[1] if args else ''}")
    text = _REMINDER.sub("", text).strip()
    return "" if text.startswith(("<task-notification>", "<local-command", INTERRUPTED)) else one_line(text)


def asked_for(folder: Path | None, tool_use_id: str) -> dict | None:
    """The person's message in a session (``folder``, its own) that led to the call ``tool_use_id``: ``{id, at, text}``;
    None when the session's transcript doesn't say."""
    if folder is None or not tool_use_id:
        return None
    asked = None
    needle = tool_use_id.encode()
    try:
        with open(f"{folder}.jsonl", "rb") as f:
            for raw in f:
                called = needle in raw
                if not called and b'"user"' not in raw and b'"queued_command"' not in raw:
                    continue
                try:
                    record = json.loads(raw)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if not isinstance(record, dict):
                    continue
                if called and record.get("type") == "assistant" and any(
                        b.get("type") == "tool_use" and b.get("id") == tool_use_id for b in _blocks(record)):
                    return asked
                if text := _said(record):
                    asked = {"id": str(record.get("uuid") or ""), "at": _when(record.get("timestamp")), "text": text}
    except OSError:
        return None
    return None
