"""Allowed tools per project, and "allow for this run" (JSW-38; ``backlog/agent-run-log-parallel-01.md`` P13).

Every run gets the fixed ``--allowedTools`` (``FIXED``, ``setup_runs.ALLOWED_TOOLS``); any other tool reaches the run's
permit server as a permission card. A project can trust more: **rules** in Claude Code's own syntax (``WebFetch``,
``WebFetch(domain:docs.djangoproject.com)``, ``Monitor``, ``Bash(npm run test:*)``), passed through as is.

**A rule** is checked when it is set (``check``), never at queue time: a known tool (``TOOLS``), well formed (``Name``
or ``Name(specifier)``; WebFetch's specifier ``domain:<host>``, Bash's a command, ``prefix:*`` or with ``*``). Refused:
a fixed tool alone (already allowed), ``NotebookEdit`` (disallowed), ``AskUserQuestion`` (questions always reach the
human), the run's own ``mcp__jsw__permit``, and a specifier on a tool that takes none (path rules aren't supported).

**Rows** (``models.ToolRule``) are kept like grants (``core.grants``): a project level, or an issue level for one key,
allow or deny; for each rule the issue's row wins over the project's, so an issue can add a rule or deny a project's
for itself. Setting one clears the one it replaces; each set and clear emits an event (``tool_rule.set``,
``tool_rule.cleared``); staff only.

**A run's list** (``allowed_for``, at queue time): the fixed tools, the rules in force for its issue, and, for a
revision, every rule its chain's human allowed "for this run" (an ask's ``scope`` ``run``). Recorded on the run
(``Run.allowed_tools``, with where each came from) and passed after the fixed ones.

**The check** (``rule_for``, from ``core.asks.file_ask``, on the server, before any card exists): a permission ask that
a rule a human set covers (its chain's run rules, the run's recorded ones, the project's and the issue's in force now,
for one added mid-run) is never a card: it is recorded ``allowed`` with ``decided_by`` ``rule:<source>:<id>``. The
permit server then hands back allow as for any decided ask, and stays stdlib-only; the list never sits where the
agent's process can write it. Questions are never checked: they always reach the human.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .events import emit
from .models import Project, Run, RunAsk, ToolRule

FIXED = ("Bash", "Read", "Grep", "Glob", "Write", "Edit")
LEVELS = ("project", "issue")
RULE_MAX = 300
HISTORY = 30
CHAIN_MAX = 50
PERMIT_TOOL = "mcp__jsw__permit"
# The tools a rule may name, with the specifier each takes: None (the tool alone), "domain" (WebFetch's
# ``domain:<host>``) or "command" (Bash's command, exact, ``prefix:*`` or with ``*``). A fixed tool takes a rule only
# with a specifier: Bash's still asks for some commands (outside the worktree, say), which a narrower rule answers.
TOOLS: dict[str, str | None] = {
    "Bash": "command", "Read": None, "Grep": None, "Glob": None, "Write": None, "Edit": None,
    "WebFetch": "domain", "WebSearch": None, "Monitor": None, "Agent": None, "Task": None, "TaskOutput": None,
    "TaskStop": None, "TodoWrite": None, "Skill": None, "SlashCommand": None, "ToolSearch": None, "BashOutput": None,
    "KillShell": None, "LSP": None, "ExitPlanMode": None, "EnterPlanMode": None, "EnterWorktree": None,
    "ExitWorktree": None, "PushNotification": None, "ScheduleWakeup": None, "CronCreate": None, "CronDelete": None,
    "CronList": None, "Workflow": None,
}
REFUSED = {
    "NotebookEdit": "NotebookEdit is disallowed for every run (--disallowedTools)",
    "AskUserQuestion": "questions always reach the human: AskUserQuestion can't be allowed",
    PERMIT_TOOL: f"{PERMIT_TOOL} is the run's own permit server, not a tool to allow",
}
RULE_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)(?:\((.*)\))?$")
HOST_RE = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
WORD_RE = re.compile(r"^-{0,2}[A-Za-z0-9_][\w.+-]*$")  # a subcommand or a flag: part of the prefix


class RuleRefused(ValueError):
    """A rule the app won't take; its text is safe to show."""


# --- the syntax ----------------------------------------------------------------------------------


def parse(rule: str) -> tuple[str, str | None]:
    """``(tool, specifier)`` of a well-formed rule; ``RuleRefused`` otherwise."""
    if not isinstance(rule, str):
        raise RuleRefused("a rule is a string")
    rule = rule.strip()
    if not rule or len(rule) > RULE_MAX or any(c in rule for c in "\r\n\t\x00"):
        raise RuleRefused(f"a rule is one line of at most {RULE_MAX} characters")
    m = RULE_RE.match(rule)
    if m is None:
        if rule.startswith("mcp__"):
            name = rule.split("(", 1)[0]
            raise RuleRefused(REFUSED.get(name, f"unknown tool: {name} (this app's runs have no MCP server but its own)"))
        raise RuleRefused(f"not a rule: {rule!r} (write Name or Name(specifier), as Claude Code's --allowedTools takes)")
    return m.group(1), m.group(2)


def check(rule: str) -> str:
    """The rule as it is kept and passed (stripped), once it is known and well formed; ``RuleRefused`` with the
    reason otherwise."""
    if isinstance(rule, str) and rule.strip().split("(", 1)[0] in REFUSED:
        raise RuleRefused(REFUSED[rule.strip().split("(", 1)[0]])
    name, spec = parse(rule)
    if name in REFUSED:
        raise RuleRefused(REFUSED[name])
    if name not in TOOLS:
        raise RuleRefused(f"unknown tool: {name}")
    kind = TOOLS[name]
    if spec is None:
        if name in FIXED:
            raise RuleRefused(f"{name} is allowed for every run already")
        return name
    spec = spec.strip()
    if kind is None:
        raise RuleRefused(f"{name} takes no specifier here: write {name} alone")
    if not spec:
        raise RuleRefused(f"{name}() needs a specifier, or write {name} alone")
    if kind == "domain":
        host = spec[len("domain:"):] if spec.startswith("domain:") else None
        if host is None or not HOST_RE.match(host):
            raise RuleRefused("WebFetch's specifier is domain:<host>, as in WebFetch(domain:docs.djangoproject.com)")
        return f"WebFetch(domain:{host.lower()})"
    if spec.strip("*: ") == "":
        raise RuleRefused(f"{name}({spec}) is every command: {name} is allowed for every run already")
    if "(" in spec or ")" in spec:
        raise RuleRefused("a command rule can't hold parentheses")
    return f"{name}({spec})"


def propose(tool_name: str, tool_input: dict) -> str:
    """The rule a permission card offers for "allow for this run": the tool alone (Monitor, WebSearch),
    ``WebFetch(domain:<host>)`` for a fetch, a command prefix for Bash; "" when no rule fits the call."""
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if tool_name == "WebFetch":
        host = _host(tool_input.get("url"))
        proposal = f"WebFetch(domain:{host})" if host else "WebFetch"
    elif tool_name == "Bash":
        words = str(tool_input.get("command") or "").split()
        if not words:
            return ""
        prefix = words[0] if len(words) == 1 or not WORD_RE.match(words[1]) else f"{words[0]} {words[1]}"
        proposal = f"Bash({prefix}:*)"
    else:
        proposal = tool_name
    try:
        return check(proposal)
    except RuleRefused:
        return ""


def _host(url) -> str:
    try:
        host = urlparse(str(url or "")).hostname or ""
    except ValueError:
        return ""
    return host.lower() if HOST_RE.match(host) else ""


def _plain(command: str) -> bool:
    """A command with no second command in it: no ``;``, ``&``, ``|``, redirection, newline or substitution outside
    single quotes. A prefix or wildcard rule matches only such a command, so it never lets ``x && rm …`` through:
    a card is what a doubt gets."""
    quote = ""
    i = 0
    while i < len(command):
        c = command[i]
        if quote == "'":
            if c == "'":
                quote = ""
        elif c == "\\":
            i += 1
        elif c == "`" or command.startswith("$(", i) or c in "\n\r":
            return False
        elif quote == '"':
            if c == '"':
                quote = ""
        elif c in "'\"":
            quote = c
        elif c in ";&|<>":
            return False
        i += 1
    return quote == ""


def matches(rule: str, tool_name: str, tool_input: dict) -> bool:
    """Does ``rule`` cover this call? Never wider than Claude Code's own reading: a doubt doesn't match."""
    try:
        name, spec = parse(rule)
    except RuleRefused:
        return False
    if name != tool_name:
        return False
    if spec is None:
        return True
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if TOOLS.get(name) == "domain":
        host = _host(tool_input.get("url"))
        return bool(host) and spec.startswith("domain:") and host == spec[len("domain:"):].lower()
    if TOOLS.get(name) == "command":
        command = tool_input.get("command")
        if not isinstance(command, str):
            return False
        command = command.strip()
        if spec.endswith(":*"):
            prefix = spec[:-2].strip()
            return _plain(command) and (command == prefix or command.startswith(prefix + " "))
        if "*" in spec:
            pattern = ".*".join(re.escape(part) for part in spec.split("*"))
            return _plain(command) and re.fullmatch(pattern, command, flags=re.DOTALL) is not None
        return command == spec.strip()
    return False


# --- the rows ------------------------------------------------------------------------------------


def active(rows):
    return rows.filter(cleared_at__isnull=True)


def in_force(project: Project, issue_key: str = "") -> list[ToolRule]:
    """The allow rules in force for ``issue_key`` (its project's without one): per rule, the issue's row, else the
    project's; a deny is none."""
    where = Q(level="project") | Q(level="issue", issue_key=issue_key) if issue_key else Q(level="project")
    rows = active(project.tool_rules.filter(where))
    chosen: dict[str, ToolRule] = {}
    for row in rows.order_by("set_at", "pk"):
        held = chosen.get(row.rule)
        if held is None or row.level == "issue" or held.level == "project":
            chosen[row.rule] = row
    return [row for row in chosen.values() if row.allow]


def set_rule(project: Project, *, rule: str, level: str, issue_key: str = "", allow: bool = True, by: str,
             source_ask: RunAsk | None = None) -> ToolRule:
    """A new rule in force at its level, replacing (clearing) the one for the same rule there."""
    rule = check(rule)
    if level not in LEVELS:
        raise RuleRefused("level must be project or issue")
    issue_key = (issue_key or "").strip() if level == "issue" else ""
    if level == "issue" and not issue_key:
        raise RuleRefused("an issue's rule needs its issue_key")
    if not isinstance(allow, bool):
        raise RuleRefused("allow must be true or false")
    now = timezone.now()
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()  # one setter at a time per project
        replaced = list(active(project.tool_rules.filter(rule=rule, level=level, issue_key=issue_key)).select_for_update())
        for old in replaced:
            old.cleared_by, old.cleared_at = by[:40], now
            old.save(update_fields=["cleared_by", "cleared_at"])
        row = ToolRule.objects.create(project=project, rule=rule, level=level, issue_key=issue_key, allow=allow,
                                      set_by=by[:40], set_at=now, source_ask=source_ask)
        for old in replaced:
            emit("tool_rule.cleared", old, {**_summary(old), "by": by, "replaced_by": row.pk})
        emit("tool_rule.set", row, {**_summary(row), "by": by, "ask": source_ask.pk if source_ask else None})
    return row


def clear_rule(row: ToolRule, *, by: str) -> ToolRule:
    """Clear a rule in force; it is kept for the record."""
    with transaction.atomic():
        row = ToolRule.objects.select_for_update().get(pk=row.pk)
        if row.cleared_at is not None:
            raise RuleRefused(f"rule {row.pk} was cleared already, by {row.cleared_by}")
        row.cleared_by, row.cleared_at = by[:40], timezone.now()
        row.save(update_fields=["cleared_by", "cleared_at"])
        emit("tool_rule.cleared", row, {**_summary(row), "by": by})
    return row


def _summary(row: ToolRule) -> dict:
    return {"rule": row.rule, "level": row.level, "key": row.issue_key, "allow": row.allow}


# --- a run's list, and the check -------------------------------------------------------------------


def chain(run: Run | None) -> list[int]:
    """``run`` and the runs it revises, back to the first (a revision resumes its chain's session)."""
    ids: list[int] = []
    while run is not None and len(ids) < CHAIN_MAX and run.pk not in ids:
        ids.append(run.pk)
        run = run.revises
    return ids


def run_rules(run: Run | None) -> list[dict]:
    """The rules a human allowed "for this run" on a card of ``run``'s chain, oldest first."""
    ids = chain(run)
    if not ids:
        return []
    asks = RunAsk.objects.filter(setup_run_id__in=ids, kind="permission", scope="run", status="allowed").exclude(rule="")
    return [{"rule": a.rule, "source": "run", "id": a.pk} for a in asks.order_by("pk")]


def allowed_for(project: Project, issue_key: str = "", revises: Run | None = None) -> list[dict]:
    """A new run's ``--allowedTools``: the fixed ones, the rules in force for its issue, and a revision's chain's run
    rules; each ``{rule, source, id}``, once."""
    entries = [{"rule": tool, "source": "fixed", "id": None} for tool in FIXED]
    entries += [{"rule": r.rule, "source": r.level, "id": r.pk} for r in in_force(project, issue_key)]
    entries += run_rules(revises)
    seen: set[str] = set()
    return [e for e in entries if not (e["rule"] in seen or seen.add(e["rule"]))]


def rule_for(run: Run, tool_name: str, tool_input: dict) -> dict | None:
    """The rule a human set that covers this permission ask of ``run``, ``{rule, source, id}``, or None (a card)."""
    candidates = [*run_rules(run), *[e for e in (run.allowed_tools or []) if e.get("source") != "fixed"],
                  *[{"rule": r.rule, "source": r.level, "id": r.pk} for r in in_force(run.project, run.issue_key)]]
    for entry in candidates:
        if entry.get("id") is not None and matches(str(entry.get("rule") or ""), tool_name, tool_input):
            return entry
    return None


def decided_by(entry: dict) -> str:
    return f"rule:{entry['source']}:{entry['id']}"


# --- reading -------------------------------------------------------------------------------------


def payload(row: ToolRule | None) -> dict | None:
    if row is None:
        return None
    return {"id": row.pk, "rule": row.rule, "level": row.level, "issue_key": row.issue_key, "allow": row.allow,
            "set_by": row.set_by, "set_at": row.set_at, "cleared_by": row.cleared_by, "cleared_at": row.cleared_at,
            "state": "cleared" if row.cleared_at is not None else "active", "source_ask": row.source_ask_id}


def rules_payload(project: Project, issue_key: str = "") -> dict:
    """What the Setup tab (and an issue's view, with ``issue_key``) shows: the fixed tools, the project's rules in
    force, the issue's, what is in force for it, the known tools, and the history (newest first)."""
    rows = active(project.tool_rules.all())
    history = project.tool_rules.all()
    if issue_key:
        history = history.filter(Q(level="project") | Q(issue_key=issue_key))
    return {
        "fixed": list(FIXED), "tools": sorted(TOOLS), "levels": list(LEVELS),
        "project": [payload(r) for r in rows.filter(level="project").order_by("rule")],
        "issue": [payload(r) for r in rows.filter(level="issue", issue_key=issue_key).order_by("rule")] if issue_key else [],
        "effective": [payload(r) for r in sorted(in_force(project, issue_key), key=lambda r: r.rule)],
        "history": [payload(r) for r in history.order_by("-set_at", "-pk")[:HISTORY]],
    }
