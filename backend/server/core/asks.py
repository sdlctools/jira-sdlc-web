"""What a setup run asks the human while it runs (onboarding slice 4b, docs/onboarding.md §6.1).

A run's ``claude -p`` has ``--permission-prompt-tool mcp__jsw__permit``: its ``AskUserQuestion``
calls and every tool call outside its allowed tools reach ``core/permit_mcp.py``, which files a
``RunAsk`` here (``file_ask``, with the run's token) and polls it (``ask_for_permit``) until the
human answers on the Setup tab (``answer_question``, ``decide_permission``). The answer goes back
into the same session. The normalizing and the answer's shape follow ControlFreak's worker
questions (controlfreak@4a5ca99 ``core/services``: ``normalize_questions``, ``answer_question``),
trimmed to Claude and to one answerer, the human.

An ask expires at ``expires_at`` (``JSW_ASK_TIMEOUT_S``, 60 min) or when its run ends; the run is
then told to take its recommendation and say it assumed it, which is what the plugin's skills do
when no answer can come. While one waits, the run's clock is paused (``paused``).

**Where an ask expires** (JSW-68): only in the worker and the liveness sweep, never on a read. The run's worker
expires its due asks on each heartbeat step (``paused``, ``worker_proc.run_in_group``) and all of them when the run ends
(``expire_for_run``, also a cancel and a lost run); the sweep (``liveness.sweep``, each minute) expires any left due,
for a worker that stopped stepping. Every GET (the run's pages and stream, the permit server's poll) reads: a pending
ask past ``expires_at`` shows as pending until one of those writes it, within about ten seconds.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import instance_guard, job_runs, jobs, tool_rules
from .events import emit
from .models import RunAsk, Run, ToolRule

QUESTION_TOOL = "AskUserQuestion"
MAX_INPUT_BYTES = 64 * 1024
MAX_DEPTH = 20
TEXT_MAX = 4000

# What the run is told. A denial says not to work around it; the skill then stops with its NOT
# WRITTEN marker if it can't go on. An unanswered question falls back to the skills' own rule.
DENY_SUFFIX = " Don't work around this (no other command, file or route to the same result); if you can't go on without it, stop and say why."
DENIED_MESSAGE = "The human denied this."
PERMISSION_EXPIRED_MESSAGE = "No answer to this permission request in time." + DENY_SUFFIX
QUESTION_EXPIRED_MESSAGE = ("No answer to your question in time. Take your recommended answer, and mark it "
                            "assumed in your report and PR.")
RUN_ENDED_MESSAGE = "This run is no longer running."

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class AskRefused(ValueError):
    """The request is malformed or not allowed; its text is safe to show."""


class RunNotRunning(AskRefused):
    pass


# --- the run's token ----------------------------------------------------------------------------


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token(run: Run) -> str:
    """A fresh token for the run's permit server; only its hash is kept."""
    token = secrets.token_urlsafe(32)
    run.ask_token_hash = _hash(token)
    return token


def token_ok(run: Run, token: str | None) -> bool:
    return bool(run.ask_token_hash) and bool(token) and secrets.compare_digest(run.ask_token_hash, _hash(token))


# --- normalizing ---------------------------------------------------------------------------------


def _check_input(value) -> None:
    if len(json.dumps(value, ensure_ascii=False)) > MAX_INPUT_BYTES:
        raise AskRefused("input is too large")

    def walk(v, depth):
        if depth > MAX_DEPTH:
            raise AskRefused("input is nested too deeply")
        if isinstance(v, str) and "\x00" in v:
            raise AskRefused("input contains a NUL character")
        if isinstance(v, dict):
            for k, item in v.items():
                walk(k, depth + 1)
                walk(item, depth + 1)
        elif isinstance(v, list):
            for item in v:
                walk(item, depth + 1)

    walk(value, 0)


def _clean(text: str, limit: int) -> str:
    return _CONTROL.sub("", text)[:limit]


def normalize_questions(tool_input) -> list[dict]:
    """``AskUserQuestion``'s input as ``[{id: q1, header, question, multi, options: [{label, description}]}]``."""
    if not isinstance(tool_input, dict):
        raise AskRefused("input must be an object")
    raw = tool_input.get("questions")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 4:
        raise AskRefused("questions must be a list of 1-4 questions")
    out, seen = [], set()
    for i, q in enumerate(raw):
        if not isinstance(q, dict):
            raise AskRefused("each question must be an object")
        text = q.get("question")
        if not isinstance(text, str) or not text.strip():
            raise AskRefused("each question needs text")
        text = _clean(text, 1000)
        if text in seen:
            raise AskRefused("duplicate question text")
        seen.add(text)
        options = q.get("options")
        if not isinstance(options, list) or not 1 <= len(options) <= 6:
            raise AskRefused("each question needs 1-6 options")
        opts, labels = [], set()
        for o in options:
            label = o.get("label") if isinstance(o, dict) else None
            if not isinstance(label, str) or not label.strip() or len(label) > 200 or _CONTROL.search(label):
                raise AskRefused("each option needs a label of at most 200 characters")
            if label in labels:
                raise AskRefused(f"duplicate option label: {label!r}")
            labels.add(label)
            opts.append({"label": label, "description": _clean(str(o.get("description") or ""), 500)})
        out.append({"id": f"q{i + 1}", "header": _clean(str(q.get("header") or ""), 60), "question": text,
                    "multi": bool(q.get("multiSelect", False)), "options": opts})
    return out


def validate_answers(questions: list[dict], answers, reply) -> tuple[list[dict], str]:
    """``answers`` ``[{id, pick: [labels], text}]`` covering every question, or a ``reply`` alone."""
    reply = (reply or "").strip() if isinstance(reply, str) else ""
    if reply:
        if answers:
            raise AskRefused("give answers or a reply, not both")
        return [], _clean(reply, TEXT_MAX)
    if not isinstance(answers, list) or not answers:
        raise AskRefused("answer each question, or give a reply")
    by_id = {q["id"]: q for q in questions}
    out, done = [], set()
    for a in answers:
        if not isinstance(a, dict) or a.get("id") not in by_id or a["id"] in done:
            raise AskRefused("each answer names one of the questions, once")
        q = by_id[a["id"]]
        pick = a.get("pick") or []
        if not isinstance(pick, list) or not all(isinstance(p, str) for p in pick):
            raise AskRefused("pick is a list of option labels")
        labels = {o["label"] for o in q["options"]}
        if any(p not in labels for p in pick):
            raise AskRefused(f"{q['id']}: pick only from its options")
        if len(pick) > 1 and not q["multi"]:
            raise AskRefused(f"{q['id']}: pick one option")
        text = a.get("text") or ""
        if not isinstance(text, str):
            raise AskRefused("text is a string")
        text = _clean(text.strip(), TEXT_MAX)
        if not pick and not text:
            raise AskRefused(f"{q['id']}: pick an option or write an answer")
        done.add(q["id"])
        out.append({"id": q["id"], "pick": pick, "text": text})
    if done != set(by_id):
        raise AskRefused("answer every question")
    return out, ""


# --- the run's side (permit_mcp, with the run's token) -------------------------------------------


def file_ask(run: Run, data) -> RunAsk:
    """A new pending ask of a running run: ``{tool_name, input, tool_use_id}``."""
    if not isinstance(data, dict):
        raise AskRefused("the body must be an object")
    tool_name = data.get("tool_name")
    tool_input = data.get("input") if isinstance(data.get("input"), dict) else {}
    if not isinstance(tool_name, str) or not tool_name or len(tool_name) > 200:
        raise AskRefused("tool_name is required")
    _check_input(tool_input)
    # A job of version 2's agent asks nobody: a question too is refused below, as a permission is.
    kind = "question" if tool_name == QUESTION_TOOL and not run.attempt_id else "permission"
    questions = normalize_questions(tool_input) if kind == "question" else []
    with transaction.atomic():
        run = Run.objects.select_for_update(of=("self",)).select_related("project", "revises").get(pk=run.pk)
        if run.status != "running":
            raise RunNotRunning(RUN_ENDED_MESSAGE)
        # A rule covers it (JSW-38; a job's manager's jsw, JSW-101; a read of the run's own saved output, own_output): no
        # card, recorded as allowed by that rule. Never a question.
        # A job's run asking for what its environment never gives it (JSW-101, D1): refused here, never a card, and before
        # any rule (a manager's jsw call isn't refused: the app's own rule allows it below).
        refused = (job_runs.refusal(tool_name) if run.attempt_id else
                   jobs.tool_refusal(run, tool_name, tool_input) if kind == "permission" else "")
        rule = tool_rules.rule_for(run, tool_name, tool_input) if kind == "permission" and not refused else None
        now = timezone.now()
        decided = ({"status": "allowed", "decided_by": tool_rules.decided_by(rule), "decided_at": now,
                    "rule": rule["rule"], "tool_rule_id": rule["id"] if rule["source"] in tool_rules.LEVELS else None}
                   if rule else
                   {"status": "denied", "decided_by": "environment", "decided_at": now, "message": refused[:2000]}
                   if refused else {})
        ask = RunAsk.objects.create(
            setup_run=run, kind=kind, tool_name=tool_name[:200], input=tool_input, questions=questions,
            tool_use_id=str(data.get("tool_use_id") or "")[:100],
            expires_at=now + timedelta(seconds=settings.JSW_ASK_TIMEOUT_S), **decided)
        emit("ask.created", ask, {"run": run.pk, "kind": kind, "tool_name": ask.tool_name})
        if rule:
            emit("ask.answered", ask, {"run": run.pk, "kind": kind, "status": "allowed", "by": ask.decided_by,
                                       "rule": ask.rule})
        elif refused:
            emit("ask.answered", ask, {"run": run.pk, "kind": kind, "status": "denied", "by": "environment",
                                       "message": ask.message})
    return ask


def ask_for_permit(ask: RunAsk) -> dict:
    """What permit_mcp reads: the status and, once decided, what to hand back. A read: the worker expires a due ask."""
    ask.refresh_from_db()
    return {"id": ask.pk, "status": ask.status, "expires_at": ask.expires_at, "questions": ask.questions,
            "answers": ask.answers, "reply": ask.reply, "message": ask.message}


# --- the human's side ----------------------------------------------------------------------------


def _decide(ask_id: int, kind: str, fields: dict, by: str, *, scope: str = "", rule: str = "",
            agent: bool = False, relayed: bool = False) -> RunAsk:
    with transaction.atomic():
        ask = RunAsk.objects.select_for_update().select_related("setup_run").get(pk=ask_id)
        instance_guard.refuse("answer a run's ask", key=ask.setup_run.issue_key)  # JSW-126
        instance = ask.setup_run.instance
        if instance is not None and instance.retired:  # its run's worktree is gone: nothing there to answer (JSW-26)
            raise AskRefused(instance.retired_refusal)
        if ask.kind != kind:
            raise AskRefused(f"ask {ask.pk} is a {ask.kind}")
        if ask.status != "pending":
            raise AskRefused(f"ask {ask.pk} is {ask.status}")
        for name, value in fields.items():
            setattr(ask, name, value)
        # ``human:<user>`` on the human's card; an agent's answer (JSW-41) as the agent: ``manager-2 for admin``.
        ask.decided_by, ask.decided_at = (by if agent else f"human:{by}")[:100], timezone.now()
        ask.scope, ask.rule = scope, rule
        if scope == "project":  # "Allow for this project from now on": the rule joins the project's (JSW-38)
            try:
                ask.tool_rule = tool_rules.set_rule(ask.setup_run.project, rule=rule, level="project", by=by,
                                                    source_ask=ask)
            except tool_rules.RuleRefused as exc:
                raise AskRefused(str(exc)) from None
        ask.save()
        emit("ask.answered", ask, {"run": ask.setup_run_id, "kind": ask.kind, "status": ask.status, "by": by,
                                   **({"scope": scope, "rule": rule} if scope else {}),
                                   **({"relayed": True} if relayed else {})})
    return ask


SCOPES = ("run", "project")


def answer_question(ask: RunAsk, *, by: str, answers=None, reply="", scope="", agent: bool = False,
                    relayed: bool = False) -> RunAsk:
    """Answer a question card; ``agent``: by an agent session (JSW-41), recorded as itself, not as the human;
    ``relayed`` (JSW-55): the human's own answer, recorded by an agent (``by``: ``admin (relayed by lead-3)``)."""
    if scope:  # questions always reach the human: nothing allows them ahead (JSW-38)
        raise AskRefused("a question is answered each time: it takes no run or project scope")
    answers, reply = validate_answers(ask.questions, answers, reply)
    return _decide(ask.pk, "question", {"status": "answered", "answers": answers, "reply": reply}, by, agent=agent,
                   relayed=relayed)


def decide_permission(ask: RunAsk, *, by: str, allow, note="", scope="", rule="", agent: bool = False) -> RunAsk:
    """Allow or deny; an allow with ``scope`` ``run`` also allows ``rule`` (the card's proposal, maybe narrowed) for
    the rest of the run and its revisions, ``project`` for the project's runs from now on (JSW-38). A Bash call takes
    only ``run``, and its rule is its exact command: no prefix, no project rule (the user's decision, 2026-11-28).
    ``agent`` (JSW-55): the lead, under away mode's box, recorded as itself; it decides this call only, since a rule
    for the run or the project is a tool rule, the user's."""
    if not isinstance(allow, bool):
        raise AskRefused("allow must be true or false")
    scope = scope if isinstance(scope, str) else None
    if scope is None or (scope and scope not in SCOPES):
        raise AskRefused("scope must be run or project")
    if scope and agent:
        raise AskRefused("an agent decides this call only: allowing it for the run or the project is a tool rule, "
                         "the user's")
    if scope and ask.kind != "permission":
        raise AskRefused("a question is answered each time: it takes no run or project scope")
    if scope and not allow:
        raise AskRefused("only an allow has a scope")
    if scope and ask.tool_name == "Bash":
        if scope != "run":
            raise AskRefused(f"can't allow it for the project: {tool_rules.BASH_REFUSED}")
        exact = tool_rules.bash_run_rule((ask.input or {}).get("command"))
        if not exact:
            raise AskRefused("can't allow it for the run: the call has no command")
        if isinstance(rule, str) and rule.strip() and rule != exact:
            raise AskRefused("a Bash command is allowed for the run by its exact string only: the rule can't be changed")
        rule = exact
    elif scope:
        try:
            rule = tool_rules.check(rule if isinstance(rule, str) and rule.strip() else tool_rules.propose(
                ask.tool_name, ask.input) or ask.tool_name, level=scope)
        except tool_rules.RuleRefused as exc:
            raise AskRefused(f"can't allow it for the {scope}: {exc}") from None
        if tool_rules.parse(rule)[0] != ask.tool_name:
            raise AskRefused(f"the rule is for {tool_rules.parse(rule)[0]}, and this call is {ask.tool_name}")
    else:
        rule = ""
    note = _clean((note or "").strip(), TEXT_MAX) if isinstance(note, str) else ""
    denied = "The lead denied this, for the human while they are away." if agent else DENIED_MESSAGE
    message = "" if allow else denied + (f" Their note: {note}" if note else "") + DENY_SUFFIX
    return _decide(ask.pk, "permission", {"status": "allowed" if allow else "denied", "note": note,
                                          "message": message}, by, scope=scope, rule=rule, agent=agent)


# --- expiry and the clock ------------------------------------------------------------------------


def _expire(asks, why: str) -> int:
    n = 0
    for ask in asks:
        ask.status, ask.decided_by, ask.decided_at = "expired", why, timezone.now()
        ask.message = QUESTION_EXPIRED_MESSAGE if ask.kind == "question" else PERMISSION_EXPIRED_MESSAGE
        ask.save(update_fields=["status", "decided_by", "decided_at", "message"])
        emit("ask.answered", ask, {"run": ask.setup_run_id, "kind": ask.kind, "status": "expired", "by": why})
        n += 1
    return n


def _expire_due(**scope) -> list[int]:
    with transaction.atomic():
        due = list(RunAsk.objects.select_for_update().filter(status="pending", expires_at__lte=timezone.now(), **scope))
        _expire(due, "timeout")
    return [ask.pk for ask in due]


def expire_due(run_id: int) -> int:
    """The run's pending asks past ``expires_at`` → ``expired``: the worker's step (``paused``)."""
    return len(_expire_due(setup_run_id=run_id))


def expire_due_in(project) -> list[int]:
    """Every pending ask of ``project`` past ``expires_at`` → ``expired`` (the liveness sweep, each minute): for a
    worker that stopped stepping. Their ids."""
    return _expire_due(setup_run__project=project)


def expire_for_run(run_id: int, why: str) -> int:
    """Every pending ask of a run that ended or was cancelled → ``expired``."""
    with transaction.atomic():
        return _expire(list(RunAsk.objects.select_for_update().filter(setup_run_id=run_id, status="pending")), why)


def run_waiting(run_id: int) -> bool:
    """A pending ask: the run waits for the human (a read; one past its time stays pending until the worker or the
    sweep expires it)."""
    return RunAsk.objects.filter(setup_run_id=run_id, status="pending").exists()


def paused(run_id: int) -> bool:
    """The worker's step (``worker_proc.run_in_group``'s ``paused``, every heartbeat): the run's due asks expire, then
    whether one still waits, which pauses the run's clock."""
    expire_due(run_id)
    return run_waiting(run_id)


# --- reading -------------------------------------------------------------------------------------


def allowed_by(ask: RunAsk) -> dict | None:
    """The rule that allowed an ask without a card (``decided_by`` ``rule:<source>:<id>``), and who set it when:
    ``{rule, source, set_by, set_at}``; None for any other ask. The app's own (``source`` ``own``, ``rule`` ``own-output``,
    ``core.own_output``, or ``jsw``, a job's manager's) were set by nobody."""
    parts = ask.decided_by.split(":") if ask.decided_by.startswith("rule:") else []
    if parts[1:2] == ["own"]:
        return {"rule": ask.rule, "source": "own", "set_by": "", "set_at": None}
    if len(parts) != 3 or not parts[2].isdigit():
        return None
    source, ident = parts[1], int(parts[2])
    set_by, set_at = "", None
    if source == "run":
        origin = RunAsk.objects.filter(pk=ident).first()
        if origin is not None:
            set_by, set_at = origin.decided_by.removeprefix("human:"), origin.decided_at
    elif (row := ask.tool_rule or ToolRule.objects.filter(pk=ident).first()) is not None:
        set_by, set_at = row.set_by, row.set_at
    return {"rule": ask.rule, "source": source, "set_by": set_by, "set_at": set_at}


def payload(ask: RunAsk) -> dict:
    return {
        "id": ask.pk, "kind": ask.kind, "status": ask.status, "tool_use_id": ask.tool_use_id, "tool_name": ask.tool_name,
        "input": ask.input,
        "questions": ask.questions, "answers": ask.answers, "reply": ask.reply, "note": ask.note,
        "decided_by": ask.decided_by, "decided_at": ask.decided_at, "expires_at": ask.expires_at,
        "created": ask.created,
        # JSW-38: what a human's allow also allowed (scope run / project, and the rule), the rule a pending permission
        # card proposes for that, and the rule that allowed an ask with no card.
        "scope": ask.scope, "rule": ask.rule,
        "proposed_rule": (proposed := tool_rules.propose(ask.tool_name, ask.input) if ask.kind == "permission" else ""),
        # The proposal is for a build or test command, or a script: it would run whatever code the run has written.
        "proposed_rule_runs_code": tool_rules.runs_written_code(proposed) if proposed else False,
        "allowed_by": allowed_by(ask),
    }


def run_asks(run_id: int) -> list[dict]:
    """The run's asks as they stand (a read: never expires one)."""
    return [payload(a) for a in RunAsk.objects.filter(setup_run_id=run_id)]
