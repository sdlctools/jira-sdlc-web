"""Allowed tools per project, and "allow for this run" (JSW-38; ``backlog/agent-run-log-parallel-01.md`` P13).

Every run gets the fixed ``--allowedTools`` (``FIXED``, ``setup_runs.ALLOWED_TOOLS``); any other call reaches the run's
permit server as a permission card. Two kinds of standing answer cut the cards down:

**Tool rules** (``Monitor``, ``WebSearch``, ``WebFetch(domain:docs.djangoproject.com)``, ``Skill(claude-api)``), in
Claude Code's own syntax, passed through as is. Checked when set (``check``), never at queue time: a known tool
(``TOOLS``), well formed (``Name`` or ``Name(specifier)``: WebFetch's ``domain:<host>``, Skill's a skill's name).
Refused: a fixed tool alone (already allowed), ``NotebookEdit`` (disallowed), ``AskUserQuestion`` (questions always reach
the human), the run's own ``mcp__jsw__permit``, a specifier on a tool that takes none (no path rules). A rule is set
"for this run" from a card, or "for this project" from a card or the Setup tab.

**Bash is exact and run-scoped** (the user's decision, 2026-11-28). A Bash card offers Allow once, Allow for this run
(that exact command string, for the rest of the run and its revisions, then gone) and Deny. There are no project or
issue Bash rules, no prefixes, no wildcards: a prefix rule leaks, since most commands run others given the right
arguments (``git -c core.pager=…``, ``npm run``, ``sed e``, ``tar --to-command``, ``rsync -e``, ``find -exec``), and
the shell rewrites the first word before it runs it (``\\bash``, ``$SHELL``). A run's Bash rule matches by exact string
equality, on the server only: it is never passed to ``--allowedTools``, where Claude Code would read a ``*`` in the
command as a wildcard.

**jsw, a job's manager's own command** (JSW-101, R-11): a job's manager run calls the app through ``jsw`` as its frame
tells it, ``bash <the plugin's absolute jsw.sh> …`` (``jsw_path``). No rule a human sets covers it (a ``Bash(jsw:*)``
prefix could never match that form, and project-level Bash prefixes are gone); ``rule_for`` allows it for a job's
manager run by the app's own fixed rule (``JSW_RULE``, ``rule:own:jsw``), on the server, and nothing else for that run.
``is_jsw_call`` takes the command by an allow-list: that script by its absolute path, one of the manager's verbs
(``JSW_VERBS``), every word plain characters or a quoted string with nothing the shell expands (``shell_words``), no
option before the verb, no ``--url``, and every file operand ``-`` (``_stdin_only``: a path would carry any readable file
into the app, past Read's deny rules); optionally fed one quoted here-document (``<<'EOF'`` … ``EOF``: no expansion,
its delimiter only on its last line), which is how the manager hands a plan, a brief or a report with no Write tool.

**A run's own saved output** (backlog 1062): a Bash command that only reads a file Claude Code saved of the run's own
conversation passes by the app's other fixed rule (``rule:own:output``). What passes is one list, ``core/own_output.py``'s.

**Rows** (``models.ToolRule``) are kept like grants (``core.grants``): a project level, or an issue level for one key,
allow or deny; for each rule the issue's row wins over the project's. Setting one clears the one it replaces; each set
and clear emits an event (``tool_rule.set``, ``tool_rule.cleared``); staff only. A row the check refuses today (a Bash
rule saved before the decision) is kept for the record, marked, and in force nowhere.

**A run's list** (``allowed_for``, at queue time): the fixed tools, the rules in force for its issue, and, for a
revision, its chain's "for this run" tool rules; recorded on the run (``Run.allowed_tools``, with each one's source) and
passed after the fixed ones (``passable``, at start, drops any the check refuses today).

**The check** (``rule_for``, from ``core.asks.file_ask``, on the server, before any card exists): a permission ask a rule
a human set covers is never a card: it is recorded ``allowed`` with ``decided_by`` ``rule:<source>:<id>``. Questions
are never checked. **Uses** (``rule_uses``, read at a run's end from its stream): each project or issue rule's matched
tool calls, which the panel sums with the last one's time.

**A URL** is read for its host only when no two parsers could disagree on it (``_host``): http(s), and no backslash,
whitespace or control character, since Claude Code reads it as WHATWG does and this app with Python's ``urlparse``.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import own_output
from .events import emit
from .models import Project, Run, RunAsk, ToolRule

FIXED = ("Bash", "Read", "Grep", "Glob", "Write", "Edit")
LEVELS = ("project", "issue")
RULE_MAX = 300
HISTORY = 30
CHAIN_MAX = 50
PERMIT_TOOL = "mcp__jsw__permit"
# A job's manager run's own command (JSW-101): allowed by the app, never by a rule a human sets (``is_jsw_call``).
JSW_RULE = {"rule": "jsw", "source": "own", "id": "jsw"}
# The here-document jsw may be fed (JSW-101): ``<<'DELIM'`` as the first line's own last word, after a space.
HEREDOC_RE = re.compile(r"^(?P<cmd>.*?)[ \t]+<<'(?P<delim>[A-Za-z_][A-Za-z0-9_]{0,30})'[ \t]*$")
# A word of a jsw call, by an allow-list (review 1 of JSW-101: a deny-list missed ``#``, ``\<<`` and ``$'…'``): runs of
# plain characters, single-quoted strings, and double-quoted strings with nothing the shell expands in them. Never a
# ``$``, a backslash, a backtick, ``#``, ``~``, a glob, a redirection, ``;``, ``&``, ``|`` or a parenthesis.
WORD_SEGMENT_RE = re.compile(r"[A-Za-z0-9_./:=,@%+-]+|'[^']*'|\"[^\"$`\\!]*\"")
# The verbs a job's manager calls (its frame and step texts, and JSW-100's ``backlog add``): ``(command, verb)``.
JSW_VERBS = {("job", "show"), ("job", "plan"), ("job", "agent"), ("job", "report"), ("job", "wait"), ("run", "show"),
             ("backlog", "add")}
# The options of those verbs whose operand is a file jsw reads and sends to the app (review 3 of JSW-101: a path there
# would carry any file the run can read, past Read's deny rules, into the app): a manager's must be ``-``, its stdin.
# Any ``--…-file`` option is held to the same, whichever verb takes it.
JSW_FILE_OPTIONS = ("--propose", "--edits", "--brief-file", "--what-file", "--why-file")
# The tools a rule may name, with the specifier each takes: None (the tool alone), "domain" (WebFetch's
# ``domain:<host>``), "name" (Skill's skill name), "command" (Bash: a run's exact command, by its card only).
TOOLS: dict[str, str | None] = {
    "Bash": "command", "Read": None, "Grep": None, "Glob": None, "Write": None, "Edit": None,
    "WebFetch": "domain", "WebSearch": None, "Monitor": None, "Skill": "name", "Agent": None, "Task": None,
    "TaskOutput": None, "TaskStop": None, "TodoWrite": None, "SlashCommand": None, "ToolSearch": None,
    "BashOutput": None, "KillShell": None, "LSP": None, "ExitPlanMode": None, "EnterPlanMode": None,
    "EnterWorktree": None, "ExitWorktree": None, "PushNotification": None, "ScheduleWakeup": None, "CronCreate": None,
    "CronDelete": None, "CronList": None, "Workflow": None,
}
REFUSED = {
    "NotebookEdit": "NotebookEdit is disallowed for every run (--disallowedTools)",
    "AskUserQuestion": "questions always reach the human: AskUserQuestion can't be allowed",
    PERMIT_TOOL: f"{PERMIT_TOOL} is the run's own permit server, not a tool to allow",
}
BASH_REFUSED = ("a Bash command is allowed once or for this run, by its exact string, on its card: a project or issue "
                "rule for it would be a prefix, and a prefix leaks (git, npm, sed, tar, rsync … run other commands)")
RULE_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)(?:\((.*)\))?$")
HOST_RE = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
SKILL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$")
# Only the card's warning reads these: a build or test command, a script of the repository's own (``./x.sh``) or an
# interpreter given a file runs whatever code the run has written (a Makefile, package.json's scripts, a test file).
BUILDERS = frozenset({
    "make", "gmake", "cmake", "ninja", "meson", "bazel", "npm", "pnpm", "yarn", "pytest", "py.test", "tox", "nox",
    "cargo", "go", "gradle", "gradlew", "mvn", "mvnw", "ant", "rake", "bundle", "just", "task", "jest", "vitest",
    "mocha", "phpunit", "ctest", "dotnet", "swift", "mix", "stack", "uv", "npx",
})
INTERPRETERS_RE = re.compile(r"^(python[\d.]*|pypy[\d.]*|node|deno|bun|bash|sh|zsh|perl|ruby|php)$")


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


def check(rule: str, *, level: str = "project") -> str:
    """The rule as it is kept and passed (stripped), at ``level`` (``project``, ``issue``, or ``run`` for a card's "for
    this run"; a Bash call's run rule is ``bash_run_rule``'s, never this); ``RuleRefused`` with the reason otherwise."""
    if isinstance(rule, str) and rule.strip().split("(", 1)[0] in REFUSED:
        raise RuleRefused(REFUSED[rule.strip().split("(", 1)[0]])
    name, spec = parse(rule)
    if name in REFUSED:
        raise RuleRefused(REFUSED[name])
    if name not in TOOLS:
        raise RuleRefused(f"unknown tool: {name}")
    kind = TOOLS[name]
    if kind == "command":
        if spec is None:
            raise RuleRefused(f"{name} is allowed for every run already")
        raise RuleRefused(BASH_REFUSED)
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
    if not SKILL_RE.match(spec):
        raise RuleRefused("Skill's specifier is a skill's name, as in Skill(claude-api) or Skill(jira-sdlc:jst-status)")
    return f"Skill({spec})"


def bash_run_rule(command) -> str:
    """A Bash card's "for this run" rule: ``Bash(<the exact command>)``, any characters, matched by equality only."""
    return f"Bash({command})" if isinstance(command, str) and command.strip() else ""


def propose(tool_name: str, tool_input: dict) -> str:
    """The rule a permission card offers for "allow for this run" (and, but for Bash, "for this project"): the tool
    alone (Monitor, WebSearch), ``WebFetch(domain:<host>)``, ``Skill(<name>)``, or a Bash call's exact command; "" when
    no rule fits the call (a URL two parsers could read differently, a path tool)."""
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if tool_name == "Bash":
        return bash_run_rule(tool_input.get("command"))
    if tool_name == "WebFetch":
        host = _host(tool_input.get("url"))
        if not host:  # never WebFetch, any URL
            return ""
        proposal = f"WebFetch(domain:{host})"
    elif tool_name == "Skill":
        proposal = f"Skill({tool_input.get('skill') or ''})"
    else:
        proposal = tool_name
    try:
        return check(proposal, level="run")
    except RuleRefused:
        return ""


def runs_written_code(rule: str) -> bool:
    """A Bash rule for a build or test command (``make``, ``npm run``, ``pytest`` …), a script of the repository's own
    (``./x.sh``) or an interpreter given a file: allowed, it runs whatever code the run has written."""
    if not isinstance(rule, str) or not rule.startswith("Bash(") or not rule.endswith(")"):
        return False
    words = rule[len("Bash("):-1].removesuffix(":*").split()
    first = words[0] if words else ""
    base = first.rsplit("/", 1)[-1]
    if "/" in first or base in BUILDERS:
        return True
    return bool(INTERPRETERS_RE.match(base)) and len(words) > 1 and not words[1].startswith("-")  # a file, not -c


def refusal(rule: str, level: str = "project") -> str:
    """Why ``check`` refuses this rule at ``level`` today; "" when it takes it. A row from before (a Bash rule saved at
    the project level) is no longer in force, nor passed to a run's ``--allowedTools``."""
    try:
        check(rule, level=level)
    except RuleRefused as exc:
        return str(exc)
    return ""


def allowed(rule: str, level: str = "project") -> bool:
    return refusal(rule, level) == ""


UNSAFE_URL_RE = re.compile(r"[\\\s\x00-\x1f\x7f]")


def _host(url) -> str:
    """The host of an http(s) URL, or "" for any URL two parsers could read differently. Claude Code reads URLs as the
    WHATWG standard does (Node's ``URL``), where ``\\`` ends the host and tabs and newlines are dropped; Python's
    ``urlparse`` doesn't, so ``https://evil.example\\@docs.djangoproject.com/`` is ``docs.djangoproject.com`` here and
    ``evil.example`` there. So a backslash, whitespace or a control character anywhere is no host, and so is any other
    scheme (``file://docs.djangoproject.com/…``): a doubt gets a card."""
    if not isinstance(url, str) or not url or UNSAFE_URL_RE.search(url):
        return ""
    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
    except ValueError:
        return ""
    if parsed.scheme.lower() not in ("http", "https"):
        return ""
    return host.lower() if HOST_RE.match(host) else ""


def jsw_path() -> str:
    """The plugin's ``jsw.sh``, by its absolute path: how a job's frame tells its runs to call it."""
    from pathlib import Path

    from django.conf import settings

    return str(Path(settings.JSW_PLUGIN_ROOT) / "skills/_shared/scripts/posix/jsw.sh")


def shell_words(text: str) -> list[str] | None:
    """``text`` as the shell would split it into words, their quotes removed, when every word is made of
    ``WORD_SEGMENT_RE``'s segments only; None for anything else (a doubt is no)."""
    words, i = [], 0
    while i < len(text):
        if text[i] in " \t":
            i += 1
            continue
        value = ""
        while i < len(text) and text[i] not in " \t":
            m = WORD_SEGMENT_RE.match(text, i)
            if m is None:
                return None
            segment = m.group(0)
            value += segment[1:-1] if segment[0] in "'\"" else segment
            i = m.end()
        words.append(value)
    return words


def is_jsw_call(command) -> bool:
    """Is this Bash command a call of ``jsw`` and nothing else (JSW-101)? ``bash <jsw_path>`` or ``<jsw_path>``, then one
    of the manager's verbs (``JSW_VERBS``), every word plain (``shell_words``), no option before the verb and no
    ``--url`` anywhere (the job token goes to the app only), every file operand ``-`` (``_stdin_only``); or that, fed one
    quoted here-document: the first line ends
    with ``<<'EOF'`` as its own word (quoted: the shell expands nothing in it), and the delimiter is the last line and no
    other, so no line of the text can end it early and run what follows. Never a carriage return. A doubt is no."""
    if not isinstance(command, str) or "\r" in command or "\x00" in command:
        return False
    command = command.strip(" \t\n")  # only what the shell itself skips: never \x0b, \xa0 and the like (review 3)
    head, _, rest = command.partition("\n")
    if rest:
        m = HEREDOC_RE.match(head)
        if m is None:
            return False
        lines = rest.split("\n")
        delim = m.group("delim")
        if lines[-1] != delim or delim in lines[:-1]:
            return False
        head = m.group("cmd")
    words = shell_words(head)
    if not words:
        return False
    path = jsw_path()
    if words[:2] == ["bash", path]:
        words = words[2:]
    elif words[0] == path:
        words = words[1:]
    else:
        return False
    if len(words) < 2 or (words[0], words[1]) not in JSW_VERBS:
        return False
    if any(w.startswith("--url") for w in words):
        return False
    return _stdin_only(words)


def _stdin_only(words: list[str]) -> bool:
    """Whether every file operand of a jsw call (``JSW_FILE_OPTIONS``, any ``--…-file``, ``job report``'s FILE) is
    ``-``. ``job report``'s FILE is its last positional once ``--project X`` is taken out, wherever it is: ``jsw.sh``
    takes ``--project`` from anywhere among a job verb's words."""
    for i, word in enumerate(words):
        name = word.split("=", 1)[0]
        if name in JSW_FILE_OPTIONS or (name.startswith("--") and name.endswith("-file")):
            if "=" in word or i + 1 >= len(words) or words[i + 1] != "-":
                return False
    if words[:2] == ["job", "report"]:
        positional, rest = [], words[2:]
        while rest:
            if rest[0] == "--project":
                rest = rest[2:]
                continue
            positional.append(rest[0])
            rest = rest[1:]
        if not 1 <= len(positional) <= 2 or positional[-1] != "-":
            return False
    return True


def matches(rule: str, tool_name: str, tool_input: dict, *, source: str = "project") -> bool:
    """Does ``rule`` (from ``source``: ``run``, ``project``, ``issue`` or ``own``) cover this call? Never wider than
    Claude Code's own reading: a doubt doesn't match. Bash: a run's rule by the exact command string; the app's own
    ``jsw`` rule a call of ``jsw`` alone (``is_jsw_call``); nothing else."""
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if not isinstance(rule, str):
        return False
    if source == "own":
        return rule == JSW_RULE["rule"] and tool_name == "Bash" and is_jsw_call(tool_input.get("command"))
    if tool_name == "Bash" or rule.startswith("Bash("):
        command = tool_input.get("command")
        if tool_name != "Bash" or not isinstance(command, str) or not rule.endswith(")"):
            return False
        return source == "run" and rule == bash_run_rule(command)
    try:
        name, spec = parse(rule)
    except RuleRefused:
        return False
    if name != tool_name:
        return False
    if spec is None:
        return True
    if TOOLS.get(name) == "domain":
        host = _host(tool_input.get("url"))
        return bool(host) and spec.startswith("domain:") and host == spec[len("domain:"):].lower()
    if TOOLS.get(name) == "name":
        return tool_input.get("skill") == spec.strip()
    return False


# --- the rows ------------------------------------------------------------------------------------


def active(rows):
    return rows.filter(cleared_at__isnull=True)


def in_force(project: Project, issue_key: str = "") -> list[ToolRule]:
    """The allow rules in force for ``issue_key`` (its project's without one): per rule, the issue's row, else the
    project's; a deny is none, and so is a row the check refuses today."""
    where = Q(level="project") | Q(level="issue", issue_key=issue_key) if issue_key else Q(level="project")
    rows = active(project.tool_rules.filter(where))
    chosen: dict[str, ToolRule] = {}
    for row in rows.order_by("set_at", "pk"):
        held = chosen.get(row.rule)
        if held is None or row.level == "issue" or held.level == "project":
            chosen[row.rule] = row
    return [row for row in chosen.values() if row.allow and allowed(row.rule, row.level)]


def set_rule(project: Project, *, rule: str, level: str, issue_key: str = "", allow: bool = True, by: str,
             source_ask: RunAsk | None = None) -> ToolRule:
    """A new rule in force at its level, replacing (clearing) the one for the same rule there."""
    if level not in LEVELS:
        raise RuleRefused("level must be project or issue")
    rule = check(rule, level=level)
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


def _run_rule_ok(ask: RunAsk) -> bool:
    """A "for this run" rule still good: a Bash call's exact command, or a tool rule the check takes."""
    if ask.tool_name == "Bash":
        return ask.rule == bash_run_rule((ask.input or {}).get("command"))
    return allowed(ask.rule, "run")


def run_rules(run: Run | None) -> list[dict]:
    """The rules a human allowed "for this run" on a card of ``run``'s chain, oldest first."""
    ids = chain(run)
    if not ids:
        return []
    asks = RunAsk.objects.filter(setup_run_id__in=ids, kind="permission", scope="run", status="allowed").exclude(rule="")
    return [{"rule": a.rule, "source": "run", "id": a.pk} for a in asks.order_by("pk") if _run_rule_ok(a)]


def passable(entries: list[dict]) -> list[dict]:
    """The entries of a run's list that go to ``--allowedTools``: the fixed tools, and the rules the check takes today at
    their level. A Bash run rule never does: it matches on the server, by equality, where a ``*`` is no wildcard."""
    out = []
    for e in entries:
        source, rule = e.get("source"), str(e.get("rule") or "")
        if source == "fixed" or (rule and allowed(rule, source if source in LEVELS else "run")):
            out.append(e)
    return out


def allowed_for(project: Project, issue_key: str = "", revises: Run | None = None) -> list[dict]:
    """A new run's ``--allowedTools``: the fixed ones, the rules in force for its issue, and a revision's chain's "for
    this run" tool rules; each ``{rule, source, id}``, once."""
    entries = [{"rule": tool, "source": "fixed", "id": None} for tool in FIXED]
    entries += [{"rule": r.rule, "source": r.level, "id": r.pk} for r in in_force(project, issue_key)]
    entries += passable(run_rules(revises))
    seen: set[str] = set()
    return [e for e in entries if not (e["rule"] in seen or seen.add(e["rule"]))]


def rule_for(run: Run, tool_name: str, tool_input: dict) -> dict | None:
    """The rule that covers this permission ask of ``run``, ``{rule, source, id}``, or None (a card): a job's manager
    run's call of ``jsw`` (the app's own, ``JSW_RULE``, JSW-101), else one a human set, else the app's own for a read of
    the run's own saved output (``core.own_output``)."""
    if run.job_id and run.kind == "manager":  # fixed (JSW-101): the app's jsw rule, never a rule a human set
        return dict(JSW_RULE) if matches(JSW_RULE["rule"], tool_name, tool_input, source="own") else None
    return _human_rule(run, tool_name, tool_input) or own_output.rule_for(run, tool_name, tool_input)


def _human_rule(run: Run, tool_name: str, tool_input: dict) -> dict | None:
    """The rule a human set that covers this ask (``rule_for``)."""
    if run.job_id:  # a job's agent: what it was queued with and its own "for this run" answers, never a newer rule
        entries = [*run_rules(run), *passable([e for e in (run.allowed_tools or []) if e.get("source") != "fixed"])]
        return next((e for e in entries if e.get("id") is not None and matches(
            str(e.get("rule") or ""), tool_name, tool_input, source=str(e.get("source")))), None)
    recorded = passable([e for e in (run.allowed_tools or []) if e.get("source") != "fixed"])
    candidates = [*run_rules(run), *recorded,
                  *[{"rule": r.rule, "source": r.level, "id": r.pk} for r in in_force(run.project, run.issue_key)]]
    for entry in candidates:
        if entry.get("id") is not None and matches(str(entry.get("rule") or ""), tool_name, tool_input,
                                                   source=str(entry.get("source"))):
            return entry
    return None


def decided_by(entry: dict) -> str:
    return f"rule:{entry['source']}:{entry['id']}"


def rule_uses(run: Run, stream) -> dict:
    """``{rule id: {count, last}}``: the run's tool calls (its stream) that a project or issue rule it ran with, or one
    that allowed an ask of it, covered. Read once at its end into ``Run.rule_uses``."""
    entries = [e for e in passable(run.allowed_tools or []) if e.get("source") in LEVELS and e.get("id") is not None]
    known = {e["id"] for e in entries}
    for ask in run.asks.filter(decided_by__startswith="rule:").exclude(decided_by__startswith="rule:run:"):
        source, _, ident = ask.decided_by[len("rule:"):].partition(":")
        if ident.isdigit() and int(ident) not in known and ask.rule:
            entries.append({"rule": ask.rule, "source": source, "id": int(ident)})
            known.add(int(ident))
    if not entries:
        return {}
    uses: dict[str, dict] = {}
    try:
        with open(stream, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"tool_use"' not in line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(event, dict) or event.get("type") != "assistant":
                    continue
                for block in (event.get("message") or {}).get("content") or []:
                    if not isinstance(block, dict) or block.get("type") != "tool_use":
                        continue
                    for e in entries:
                        if matches(e["rule"], str(block.get("name") or ""), block.get("input") or {}, source=e["source"]):
                            seen = uses.setdefault(str(e["id"]), {"count": 0, "last": None})
                            seen["count"] += 1
                            seen["last"] = event.get("timestamp") or seen["last"]
                            break
    except OSError:
        return {}
    return uses


# --- reading -------------------------------------------------------------------------------------


def uses_of(project: Project) -> dict[int, dict]:
    """Each rule's matched calls over the project's runs: ``{rule id: {count, last}}``."""
    total: dict[int, dict] = {}
    for run_uses in project.runs.exclude(rule_uses={}).values_list("rule_uses", flat=True):
        for ident, use in (run_uses or {}).items():
            if not str(ident).isdigit() or not isinstance(use, dict):
                continue
            into = total.setdefault(int(ident), {"count": 0, "last": None})
            into["count"] += int(use.get("count") or 0)
            if use.get("last") and (into["last"] is None or use["last"] > into["last"]):
                into["last"] = use["last"]
    return total


def payload(row: ToolRule | None, uses: dict[int, dict] | None = None) -> dict | None:
    if row is None:
        return None
    use = (uses or {}).get(row.pk) or {"count": 0, "last": None}
    return {"id": row.pk, "rule": row.rule, "level": row.level, "issue_key": row.issue_key, "allow": row.allow,
            "set_by": row.set_by, "set_at": row.set_at, "cleared_by": row.cleared_by, "cleared_at": row.cleared_at,
            "state": "cleared" if row.cleared_at is not None else "active", "source_ask": row.source_ask_id,
            # A row from before a check tightened (a Bash rule): kept for the record, in force no more.
            "refused": refusal(row.rule, row.level) if row.allow else "",
            # The calls it covered in the project's runs, and the last one's time (each run's, read at its end).
            "uses": use["count"], "last_used": use["last"]}


def rules_payload(project: Project, issue_key: str = "") -> dict:
    """What the Setup tab (and an issue's view, with ``issue_key``) shows: the fixed tools, the project's rules in
    force, the issue's, what is in force for it, the known tools, and the history (newest first)."""
    rows = active(project.tool_rules.all())
    history = project.tool_rules.all()
    if issue_key:
        history = history.filter(Q(level="project") | Q(issue_key=issue_key))
    uses = uses_of(project)
    return {
        "fixed": list(FIXED), "tools": sorted(t for t in TOOLS if t != "Bash"), "levels": list(LEVELS),
        "project": [payload(r, uses) for r in rows.filter(level="project").order_by("rule")],
        "issue": [payload(r, uses) for r in rows.filter(level="issue", issue_key=issue_key).order_by("rule")] if issue_key else [],
        "effective": [payload(r, uses) for r in sorted(in_force(project, issue_key), key=lambda r: r.rule)],
        "history": [payload(r, uses) for r in history.order_by("-set_at", "-pk")[:HISTORY]],
    }
