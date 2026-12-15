#!/usr/bin/env python3
# copied from controlfreak@4a5ca99: pipeline/permit_mcp.py, then owned here (trimmed to setup runs:
# questions and permission prompts, no limits, no manager)
"""The permission server of a setup run (onboarding slice 4b, ``core/asks.py``).

A stdio MCP server Claude Code starts for the run (``--mcp-config``, ``--permission-prompt-tool
mcp__jsw__permit``). Every ``AskUserQuestion`` and every tool call outside the run's allowed
tools arrives as one ``permit`` call: this files it at the app's API as the run's ask, polls it
until the human answers on the Setup tab (or it expires), then answers Claude: ``allow`` (for a
question, with the human's answers in ``updatedInput``) or ``deny`` with a message. While it
waits it sends a progress notification every ``JSW_PERMIT_PROGRESS_S`` seconds, so Claude Code
doesn't give up on the call.

Environment (from the run's MCP config): ``JSW_API_URL``, ``JSW_SETUP_RUN_ID``, ``JSW_RUN_TOKEN``
(the run's own token, sent as ``X-JSW-Run-Token``), ``JSW_PERMIT_POLL_S``.

Standard library only: it runs as ``python -I`` and never imports Django.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

SERVER_NAME = "jsw-permit"
SERVER_VERSION = "1"
TOOL_NAME = "permit"
INPUT_SCHEMA = {
    "type": "object",
    "properties": {"tool_name": {"type": "string"}, "input": {"type": "object"}, "tool_use_id": {"type": "string"}},
    "required": ["tool_name", "input"],
}

DEFAULT_POLL_S = 3.0
DEFAULT_PROGRESS_S = 60.0
API_RETRY_INTERVAL_S = 5.0
API_RETRY_BUDGET_S = 60.0
FALLBACK_TIMEOUT_S = 3600.0
EXTRA_WAIT_AFTER_EXPIRY_S = 60.0
HTTP_TIMEOUT_S = 30.0

# The texts core.asks gives an expired ask, for when the API can't be asked (kept by hand: no Django here).
DENY_SUFFIX = (" Don't work around this (no other command, file or route to the same result); "
               "if you can't go on without it, stop and say why.")
PERMISSION_TIMEOUT_MESSAGE = "No answer to this permission request in time." + DENY_SUFFIX
QUESTION_TIMEOUT_MESSAGE = ("No answer to your question in time. Take your recommended answer, and mark it "
                            "assumed in your report and PR.")
UNREACHABLE_MESSAGE = "The jira-sdlc web app's API is unreachable, so this can't be approved." + DENY_SUFFIX
UNREACHABLE_QUESTION_MESSAGE = ("The jira-sdlc web app's API is unreachable, so nobody can answer your question. "
                                "Take your recommended answer, and mark it assumed in your report and PR.")
RUN_ENDED_MESSAGE = "This run is no longer running."


class ApiError(Exception):
    def __init__(self, message, http_status=None, detail=None):
        super().__init__(message)
        self.http_status = http_status
        self.detail = detail if detail is not None else message


class Api:
    """The run's ask endpoints: ``POST /setup-runs/<id>/asks/``, ``GET /setup-runs/<id>/asks/<ask>/``."""

    def __init__(self, base_url, run_id, token):
        self.base = f"{base_url.rstrip('/')}/setup-runs/{run_id}/asks/"
        self.token = token

    def create(self, body):
        return self._request("POST", self.base, body)

    def get(self, ask_id):
        return self._request("GET", f"{self.base}{ask_id}/")

    def _request(self, method, url, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(url, data=data, method=method, headers={
            "Content-Type": "application/json", "Accept": "application/json", "X-JSW-Run-Token": self.token})
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = None
            try:
                parsed = json.loads(exc.read().decode("utf-8") or "{}")
                detail = parsed.get("error") or parsed.get("detail") if isinstance(parsed, dict) else None
            except Exception:
                pass
            raise ApiError(f"API error {exc.code} for {method} {url}", http_status=exc.code, detail=detail) from exc
        except OSError as exc:
            raise ApiError(f"API unreachable for {method} {url}: {exc}") from exc
        try:
            return json.loads(raw) if raw.strip() else {}
        except ValueError as exc:
            raise ApiError(f"API returned invalid JSON for {method} {url}") from exc


def _log(text):
    sys.stderr.write(f"permit_mcp: {text}\n")
    sys.stderr.flush()


def _env_float(name, default):
    try:
        return float(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def _parse_time(value):
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _deadline(row):
    """Poll until the row's ``expires_at`` + 60 s (the app expires it first)."""
    try:
        wait = _parse_time(row.get("expires_at")) - time.time() + EXTRA_WAIT_AFTER_EXPIRY_S
    except (AttributeError, TypeError, ValueError):
        wait = FALLBACK_TIMEOUT_S + EXTRA_WAIT_AFTER_EXPIRY_S
    return time.monotonic() + max(wait, 0.0)


def _create(api, body):
    """POST the ask, retrying for the retry budget; a 400 or 409 is raised at once."""
    budget = _env_float("JSW_PERMIT_API_RETRY_BUDGET_S", API_RETRY_BUDGET_S)
    interval = _env_float("JSW_PERMIT_API_RETRY_INTERVAL_S", API_RETRY_INTERVAL_S)
    deadline = time.monotonic() + budget
    while True:
        try:
            return api.create(body)
        except ApiError as exc:
            if exc.http_status in (400, 403, 404, 409) or time.monotonic() >= deadline:
                raise
            _log(f"API error ({exc}); retrying in {interval:.0f} s")
            time.sleep(interval)


def wait_for(api, row, on_wait=None):
    """Poll the ask until it leaves ``pending``: the decided row, or None at the deadline."""
    deadline, poll_s = _deadline(row), _env_float("JSW_PERMIT_POLL_S", DEFAULT_POLL_S)
    progress_s = _env_float("JSW_PERMIT_PROGRESS_S", DEFAULT_PROGRESS_S)
    start = time.monotonic()
    next_progress = start + progress_s if on_wait is not None and progress_s > 0 else None
    while True:
        if isinstance(row, dict) and row.get("status") != "pending":
            return row
        if time.monotonic() >= deadline:
            return None
        time.sleep(poll_s)
        now = time.monotonic()
        if next_progress is not None and now >= next_progress:
            on_wait(row.get("id"), now - start)
            next_progress += progress_s
        try:
            fresh = api.get(row.get("id"))
        except ApiError as exc:
            _log(f"poll for ask {row.get('id')} failed ({exc}); continuing")
            continue
        if isinstance(fresh, dict):
            row = fresh


def _allow(tool_input):
    return {"behavior": "allow", "updatedInput": tool_input}


def _deny(message):
    return {"behavior": "deny", "message": message or ""}


def question_allow(tool_input, row):
    """The human's answers as ``AskUserQuestion``'s ``updatedInput``: ``answers`` keyed by each
    question's own text (labels, then typed text, joined with ", "), or a free-form ``response``."""
    questions_in = tool_input.get("questions") if isinstance(tool_input.get("questions"), list) else []
    if row.get("reply"):
        return {"behavior": "allow", "updatedInput": {"questions": questions_in, "response": row["reply"]}}
    answers = {}
    for item in row.get("answers") or []:
        qid = item.get("id") if isinstance(item, dict) else None
        if not (isinstance(qid, str) and qid.startswith("q") and qid[1:].isdigit()):
            continue
        index = int(qid[1:]) - 1
        if not 0 <= index < len(questions_in) or not isinstance(questions_in[index], dict):
            continue
        parts = [str(p) for p in item.get("pick") or []]
        if item.get("text"):
            parts.append(str(item["text"]))
        answers[str(questions_in[index].get("question") or "")] = ", ".join(parts)
    return {"behavior": "allow", "updatedInput": {"questions": questions_in, "answers": answers}}


def run_permit(arguments, api, on_wait=None):
    """File one permit call as an ask and wait: Claude's answer (``behavior`` allow or deny)."""
    arguments = arguments if isinstance(arguments, dict) else {}
    tool_name = str(arguments.get("tool_name") or "")
    tool_input = arguments.get("input") if isinstance(arguments.get("input"), dict) else {}
    question = tool_name == "AskUserQuestion"
    body = {"tool_name": tool_name, "input": tool_input, "tool_use_id": str(arguments.get("tool_use_id") or "")}
    try:
        row = _create(api, body)
    except ApiError as exc:
        if exc.http_status == 409:
            return _deny(RUN_ENDED_MESSAGE)
        if exc.http_status == 400 and question:
            return _deny(f"Your question could not be filed: {exc.detail}. Ask 1-4 questions of 1-6 options "
                         "each, or take your recommended answer and mark it assumed.")
        _log(f"could not file the ask ({exc}); denying")
        return _deny(UNREACHABLE_QUESTION_MESSAGE if question else UNREACHABLE_MESSAGE)
    decided = wait_for(api, row, on_wait)
    if decided is None:
        return _deny(QUESTION_TIMEOUT_MESSAGE if question else PERMISSION_TIMEOUT_MESSAGE)
    status = decided.get("status")
    if question and status == "answered":
        return question_allow(tool_input, decided)
    if not question and status == "allowed":
        return _allow(tool_input)
    return _deny(decided.get("message") or (QUESTION_TIMEOUT_MESSAGE if question else PERMISSION_TIMEOUT_MESSAGE))


def handle(message, api, notify=None):
    """One JSON-RPC message → its reply, or None for a notification."""
    if not isinstance(message, dict) or "id" not in message:
        return None
    msg_id, method = message["id"], message.get("method")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {
            "protocolVersion": params.get("protocolVersion"), "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION}}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": [{
            "name": TOOL_NAME, "description": "Answer a jira-sdlc setup run's permission prompt or question.",
            "inputSchema": INPUT_SCHEMA}]}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/call":
        if params.get("name") != TOOL_NAME:
            return {"jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": -32602, "message": f"unknown tool: {params.get('name')!r}"}}
        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        token = meta.get("progressToken")
        on_wait = None
        if notify is not None and token is not None:
            def on_wait(ask_id, waited_s):
                notify({"jsonrpc": "2.0", "method": "notifications/progress", "params": {
                    "progressToken": token, "progress": waited_s,
                    "message": f"waiting for the human to answer ask {ask_id}"}})
        answer = run_permit(params.get("arguments"), api, on_wait)
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"content": [{"type": "text", "text": json.dumps(answer)}]}}
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": "method not found"}}


def main():
    api = Api(os.environ.get("JSW_API_URL", "http://127.0.0.1:8590/api/v1"),
              os.environ.get("JSW_SETUP_RUN_ID", ""), os.environ.get("JSW_RUN_TOKEN", ""))

    def notify(msg):
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        try:
            reply = handle(message, api, notify)
        except Exception as exc:  # the server must stay up for the next prompt
            _log(f"internal error: {exc!r}")
            reply = ({"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32603, "message": "internal error"}}
                     if isinstance(message, dict) and "id" in message else None)
        if reply is not None:
            notify(reply)


if __name__ == "__main__":
    main()
