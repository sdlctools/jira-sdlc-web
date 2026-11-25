"""Setup runs: the plugin's onboarding skills run headless for a project (docs/onboarding.md §6.1).

**Queue** (``queue_run``, the Setup tab's Run button): one run at a time per project, since both
skills make a worktree, push a branch and open a PR. A run queued or running past its timeout
(Dagster lost it) is marked failed, so it never blocks the next one.

**Run** (``run_setup``, Dagster's ``setup_run`` job): claim the row, then one ``claude -p`` in
the project's main checkout, in its own process group (``worker_proc.run_in_group``):

    claude -p --output-format stream-json --verbose --plugin-dir <JSW_PLUGIN_ROOT>
      --session-id <uuid> --permission-mode default --disallowedTools NotebookEdit
      --mcp-config runs/setup-<id>/mcp.json --strict-mcp-config
      --permission-prompt-tool mcp__jsw__permit
      --allowedTools Bash Read Grep Glob Write Edit          # the skills' own allowed-tools
    stdin: /jira-sdlc:jst-survey [the human's note]

Its stdout goes to ``runs/setup-<id>/stream.jsonl`` line by line (the stream is the truth: a
server restart or a closed tab loses nothing), stderr to ``stderr.txt``. Every 10 s the run
heartbeats; a row the human cancelled stops it (the whole group is killed).

**Asking** (slice 4b, ``core.asks``): the skill's ``AskUserQuestion`` and any tool outside the
allowed ones reach ``core/permit_mcp.py`` (the MCP config, ``0600``, holds the run's own token and
is removed when the run ends), which files a ``RunAsk`` the human answers on the Setup tab. The
run's clock is paused while one waits; its pending asks expire when it ends or is cancelled.

**Ask for changes** (slice 4c, ``queue_revision``): a finished step's latest run can be revised.
The revision is a run of its own (``revises``) that resumes the same session (``--resume``, same
session id), so the skill keeps its context, worktree and branch; its prompt is the human's note
in ``REVISION_PROMPT``, a framing of the request, not process logic: what to do with it is the
skill's. It asks and ends like any run.

**The end**: the result event's text ends with the skill's marker line, which gives ``outcome``
and the PR's URL. ``done`` = the process ended on its own with a result; ``failed`` = an exit
code, a timeout or no result; ``cancelled`` = the human stopped it.
"""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import asks, worker_proc
from .events import emit
from .models import Project, SetupRun

COMMANDS = {"survey": "/jira-sdlc:jst-survey", "stack": "/jira-sdlc:jst-stack"}
TIMEOUTS = {"survey": timedelta(minutes=45), "stack": timedelta(minutes=90)}
ALLOWED_TOOLS = ["Bash", "Read", "Grep", "Glob", "Write", "Edit"]
HEARTBEAT_S = 10
QUEUED_STALE = timedelta(minutes=10)
LOST_AFTER = timedelta(minutes=5)
LIVE = ("queued", "running")
MARKER_RE = re.compile(
    r"^`?(STACK DOC WRITTEN|STACK DOC NOT WRITTEN|STACK WRITTEN, TRIAL NOT RUN|STACK WRITTEN|STACK SKIPPED|STACK NOT WRITTEN)"
    r"\b:?\s*(.*?)`?\s*$")
OUTCOME_OF = {
    "STACK DOC WRITTEN": "written", "STACK WRITTEN": "written", "STACK SKIPPED": "skipped",
    # jst-stack wrote the stack but its trial didn't run (a shared service down, or declined): a draft PR.
    "STACK WRITTEN, TRIAL NOT RUN": "untried",
    "STACK DOC NOT WRITTEN": "not_written", "STACK NOT WRITTEN": "not_written",
}
URL_RE = re.compile(r"https://github\.com/\S+/pull/\d+")
NOTE_MAX = 2000
REVISABLE = ("done", "failed")
REVISION_PROMPT = """The human read what you did in this session and asks for changes:

{note}

Make them where you made the rest (the same worktree and branch), commit and push, so the same pull request
updates; open a new one only if that one was merged or closed. Ask (AskUserQuestion) if the request is unclear.
End with your marker line, as before.
"""
TEXT_MAX = 4000


class RunRefused(ValueError):
    pass


def run_dir(run: SetupRun) -> Path:
    return Path(settings.JSW_DATA_ROOT) / "runs" / f"setup-{run.pk}"


# --- queueing ------------------------------------------------------------------------------------


def _expire_stale(project: Project) -> None:
    now = timezone.now()
    for run in project.setup_runs.filter(status__in=LIVE):
        queued = run.status == "queued"
        since = run.created if queued else (run.heartbeat_at or run.started or run.created)
        if now - since > (QUEUED_STALE if queued else LOST_AFTER):
            run.status, run.finished = "failed", now
            run.error = ("never started within 10 min (is Dagster running?)" if queued
                         else "lost: no heartbeat for 5 min (the Dagster run died?)")
            run.save(update_fields=["status", "finished", "error"])
            emit("setup_run.finished", run, {"status": "failed", "error": run.error})


def queue_run(project: Project, kind: str, *, by: str, note: str = "", revises: SetupRun | None = None) -> SetupRun:
    if kind not in COMMANDS:
        raise RunRefused(f"kind must be one of {', '.join(COMMANDS)}")
    if not os.path.isdir(project.repo_path):
        raise RunRefused(f"the main checkout is missing: {project.repo_path}")
    note = (note or "").strip()
    if len(note) > NOTE_MAX:
        raise RunRefused(f"the note is longer than {NOTE_MAX} characters")
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()
        _expire_stale(project)
        busy = project.setup_runs.filter(status__in=LIVE).first()
        if busy is not None:
            raise RunRefused(f"a {busy.get_kind_display()} run is {busy.status} for this project (run {busy.pk})")
        if revises is not None:
            latest = project.setup_runs.filter(kind=kind).order_by("-created").first()
            if latest is None or latest.pk != revises.pk:
                raise RunRefused(f"only the latest {revises.get_kind_display()} run can be revised")
        run = SetupRun.objects.create(project=project, kind=kind, requested_by=by[:40], note=note, revises=revises)
        emit("setup_run.queued", run, {"kind": kind, "by": by, "revises": revises.pk if revises else None})
    return run


def queue_revision(run: SetupRun, *, by: str, note: str) -> SetupRun:
    """Ask for changes: a run that resumes ``run``'s session with the human's note."""
    if run.status not in REVISABLE or not run.session_id:
        raise RunRefused(f"run {run.pk} is {run.status}: only a run that ended with a session can be revised")
    if not (note or "").strip():
        raise RunRefused("say what to change")
    return queue_run(run.project, run.kind, by=by, note=note, revises=run)


def cancel_run(run: SetupRun, *, by: str) -> SetupRun:
    """Queued → cancelled now; running → cancelled, and the run's next heartbeat kills it."""
    with transaction.atomic():
        run = SetupRun.objects.select_for_update().get(pk=run.pk)
        if run.status not in LIVE:
            raise RunRefused(f"run {run.pk} is {run.status}")
        was = run.status
        run.status = "cancelled"
        if was == "queued":
            run.finished = timezone.now()
        run.error = f"cancelled by {by}"
        run.save(update_fields=["status", "finished", "error"])
        emit("setup_run.cancelled", run, {"by": by, "was": was})
    asks.expire_for_run(run.pk, "run cancelled")
    return run


# --- running -------------------------------------------------------------------------------------


PERMIT_MCP = Path(__file__).resolve().parent / "permit_mcp.py"
PERMIT_TOOL = "mcp__jsw__permit"


def command(run: SetupRun, mcp_config: Path) -> list[str]:
    # A revision resumes its run's session under the same id; a new run gets the id we chose.
    session = ["--resume", run.session_id] if run.revises_id else ["--session-id", run.session_id]
    return [
        settings.JSW_CLAUDE_BIN, "-p", "--output-format", "stream-json", "--verbose",
        "--plugin-dir", str(settings.JSW_PLUGIN_ROOT),
        *session,
        "--permission-mode", "default",
        "--disallowedTools", "NotebookEdit",
        "--mcp-config", str(mcp_config), "--strict-mcp-config",
        "--permission-prompt-tool", PERMIT_TOOL,
        "--allowedTools", *ALLOWED_TOOLS,  # variadic: last
    ]


def write_mcp_config(path: Path, run: SetupRun, token: str) -> None:
    """The run's permit server, ``python -I core/permit_mcp.py``, with its token: ``0600``."""
    config = {"mcpServers": {"jsw": {
        "command": sys.executable, "args": ["-I", str(PERMIT_MCP)],
        "env": {"JSW_API_URL": settings.JSW_API_URL, "JSW_SETUP_RUN_ID": str(run.pk), "JSW_RUN_TOKEN": token,
                "JSW_PERMIT_POLL_S": str(settings.JSW_PERMIT_POLL_S)},
    }}}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(config, f)


def prompt(run: SetupRun) -> str:
    if run.revises_id:
        return REVISION_PROMPT.format(note=run.note)
    text = COMMANDS[run.kind]
    return f"{text} {run.note}".strip() + "\n"


def _env() -> dict:
    """The app's environment, minus a parent Claude Code session's markers (a stack started from
    inside one must not make the run look nested)."""
    return {k: v for k, v in os.environ.items() if not (k == "CLAUDECODE" or k.startswith("CLAUDE_CODE_"))}


def _claim(run_id: int) -> tuple[SetupRun, str] | None:
    """The run, now running, and the token its permit server files asks with."""
    with transaction.atomic():
        run = SetupRun.objects.select_for_update().select_related("project").filter(pk=run_id).first()
        if run is None or run.status != "queued":
            return None
        run.status, run.started, run.heartbeat_at = "running", timezone.now(), timezone.now()
        run.session_id = run.revises.session_id if run.revises_id else str(uuid.uuid4())
        token = asks.new_token(run)
        run.save(update_fields=["status", "started", "heartbeat_at", "session_id", "ask_token_hash"])
        emit("setup_run.started", run, {"session_id": run.session_id})
    return run, token


def _heartbeat(run_id: int) -> bool:
    """Still wanted? Records the heartbeat; False once the human cancelled it."""
    return SetupRun.objects.filter(pk=run_id, status="running").update(heartbeat_at=timezone.now()) == 1


def marker_of(text: str) -> tuple[str, str, str]:
    """``(marker line, outcome, PR url)`` from the skill's final text; empty when it has none."""
    for line in reversed([ln.strip() for ln in (text or "").splitlines() if ln.strip()]):
        m = MARKER_RE.match(line)
        if m:
            url = URL_RE.search(m.group(2) or "")
            return line.strip("`"), OUTCOME_OF[m.group(1)], url.group(0) if url else ""
        break
    return "", "", ""


def final_result(stream: Path) -> dict | None:
    """The stream's ``result`` event (the last one), or None."""
    found = None
    try:
        with open(stream, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"type":"result"' in line.replace(" ", ""):
                    try:
                        found = json.loads(line)
                    except json.JSONDecodeError:
                        pass
    except OSError:
        return None
    return found


def run_setup(run_id: int) -> dict:
    """Dagster's op: claim, run the skill, record how it ended."""
    claimed = _claim(run_id)
    if claimed is None:
        return {"run": run_id, "skipped": "not queued"}
    run, token = claimed
    folder = run_dir(run)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "prompt.md").write_text(prompt(run), encoding="utf-8")
    stream, stderr, mcp_config = folder / "stream.jsonl", folder / "stderr.txt", folder / "mcp.json"
    write_mcp_config(mcp_config, run, token)

    def on_start(pid: int) -> None:
        SetupRun.objects.filter(pk=run.pk).update(pid=pid)

    try:
        with open(folder / "prompt.md", "rb") as stdin, open(stream, "wb") as out, open(stderr, "wb") as err:
            result = worker_proc.run_in_group(
                command(run, mcp_config), timeout_s=TIMEOUTS[run.kind].total_seconds(),
                heartbeat=lambda: _heartbeat(run.pk), heartbeat_s=HEARTBEAT_S, on_start=on_start,
                paused=lambda: asks.run_waiting(run.pk),
                cwd=run.project.repo_path, env=_env(), stdin=stdin, stdout=out, stderr=err,
            )
        exit_code, why = result.exit_code, ("timed out" if result.timed_out else "cancelled" if result.stopped else "")
    except OSError as exc:
        exit_code, why, result = None, f"could not start {settings.JSW_CLAUDE_BIN}: {exc}", None
    finally:
        mcp_config.unlink(missing_ok=True)
    asks.expire_for_run(run.pk, "run ended")

    final = final_result(stream)
    text = (final or {}).get("result") or ""
    marker, outcome, pr_url = marker_of(text)
    with transaction.atomic():
        run = SetupRun.objects.select_for_update().get(pk=run.pk)
        run.exit_code, run.finished = exit_code, timezone.now()
        run.marker, run.outcome, run.pr_url = marker, outcome, pr_url
        run.cost_usd = (final or {}).get("total_cost_usd")
        if run.status == "cancelled" or (result is not None and result.stopped):
            run.status = "cancelled"
        elif exit_code == 0 and final is not None and not final.get("is_error"):
            run.status = "done"
        else:
            run.status = "failed"
            tail = stderr.read_text(errors="replace").strip()[-500:] if stderr.exists() else ""
            run.error = why or (f"exit {exit_code}" + (f": {tail}" if tail else "")) or "no result"
        run.save()
        emit("setup_run.finished", run, {"status": run.status, "outcome": run.outcome, "pr_url": run.pr_url})
    return {"run": run.pk, "status": run.status, "outcome": run.outcome, "marker": run.marker}


# --- reading -------------------------------------------------------------------------------------


def payload(run: SetupRun | None) -> dict | None:
    if run is None:
        return None
    return {
        "id": run.pk, "kind": run.kind, "status": run.status, "requested_by": run.requested_by, "note": run.note,
        "created": run.created, "started": run.started, "finished": run.finished, "session_id": run.session_id,
        "exit_code": run.exit_code, "outcome": run.outcome, "marker": run.marker, "pr_url": run.pr_url,
        "cost_usd": run.cost_usd, "error": run.error,
        # A pending question or permission: the run waits for the human (slice 4b).
        "waiting": run.asks.filter(status="pending").count() if run.status == "running" else 0,
        # Ask for changes (slice 4c): the run it revises, and whether it can be revised itself.
        "revises": run.revises_id,
        "revisable": run.status in REVISABLE and bool(run.session_id),
    }


def latest_runs(project: Project) -> dict:
    latest = {kind: payload(project.setup_runs.filter(kind=kind).order_by("-created").first()) for kind in COMMANDS}
    latest["history"] = [payload(r) for r in project.setup_runs.order_by("-created")[:10]]
    return latest


def _clip(text: str) -> str:
    return text if len(text) <= TEXT_MAX else text[:TEXT_MAX] + f"… ({len(text) - TEXT_MAX} more characters)"


def _tool_summary(name: str, data: dict) -> str:
    for key in ("command", "file_path", "pattern", "path", "url", "description"):
        if isinstance(data.get(key), str):
            return data[key]
    return json.dumps(data, ensure_ascii=False)[:300]


def entries_of(event: dict) -> list[dict]:
    """A stream-json event as the transcript's entries: ``system``, ``text``, ``tool``,
    ``tool_result``, ``result``. Anything else (rate-limit notes, partial messages) yields none."""
    kind = event.get("type")
    if kind == "system" and event.get("subtype") == "init":
        return [{"kind": "system", "text": f"session {event.get('session_id', '')} · {event.get('model', '')}"}]
    if kind == "result":
        return [{"kind": "result", "text": _clip(event.get("result") or ""), "is_error": bool(event.get("is_error")),
                 "cost_usd": event.get("total_cost_usd"), "turns": event.get("num_turns")}]
    out = []
    if kind in ("assistant", "user"):
        for block in (event.get("message") or {}).get("content") or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and kind == "assistant" and block.get("text", "").strip():
                out.append({"kind": "text", "text": _clip(block["text"])})
            elif block.get("type") == "tool_use":
                out.append({"kind": "tool", "id": block.get("id", ""), "name": block.get("name", ""),
                            "summary": _tool_summary(block.get("name", ""), block.get("input") or {})})
            elif block.get("type") == "tool_result":
                content = block.get("content")
                if isinstance(content, list):
                    content = "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
                out.append({"kind": "tool_result", "id": block.get("tool_use_id", ""),
                            "is_error": bool(block.get("is_error")), "text": _clip(str(content or ""))})
    return out


def read_stream(run: SetupRun, offset: int) -> dict:
    """The transcript's entries from byte ``offset`` to the last complete line; the new offset."""
    path = run_dir(run) / "stream.jsonl"
    entries: list[dict] = []
    try:
        with open(path, "rb") as f:
            f.seek(max(offset, 0))
            data = f.read()
    except OSError:
        return {"entries": [], "offset": offset, "status": run.status}
    end = data.rfind(b"\n") + 1  # a half-written last line waits for the next read
    for raw in data[:end].splitlines():
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            entries.extend(entries_of(event))
    return {"entries": entries, "offset": offset + end, "status": run.status}


def read_follow(run: SetupRun, offset: int) -> dict:
    """What the Setup tab follows: the transcript from ``offset``, the run, and its asks."""
    return {**read_stream(run, offset), "run": payload(run), "asks": asks.run_asks(run.pk)}
