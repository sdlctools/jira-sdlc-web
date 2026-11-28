"""Allowed tools per project, and "allow for this run" (JSW-38; ``backlog/agent-run-log-parallel-01.md`` P13).

Every run gets the fixed ``--allowedTools`` (``FIXED``, ``setup_runs.ALLOWED_TOOLS``); any other tool reaches the run's
permit server as a permission card. A project can trust more: **rules** in Claude Code's own syntax (``WebFetch``,
``WebFetch(domain:docs.djangoproject.com)``, ``Monitor``, ``Bash(npm run test:*)``), passed through as is.

**A rule** is checked when it is set (``check``), never at queue time: a known tool (``TOOLS``), well formed (``Name``
or ``Name(specifier)``; WebFetch's specifier ``domain:<host>``, Bash's a command, ``prefix:*`` or with ``*``). Refused:
a fixed tool alone (already allowed), ``NotebookEdit`` (disallowed), ``AskUserQuestion`` (questions always reach the
human), the run's own ``mcp__jsw__permit``, a specifier on a tool that takes none (path rules aren't supported), and a
prefix or wildcard Bash rule on a command that runs other commands or code (``RUNNERS``: a shell, an interpreter, a
wrapper, ``rm``), which would cover any command: those are allowed by their exact command only.

**A URL** is read for its host only when no two parsers could disagree on it (``_host``): http(s), and no backslash,
whitespace or control character, since Claude Code reads it as WHATWG does and this app with Python's ``urlparse``.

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
WORD_RE = re.compile(r"^[A-Za-z0-9_][\w.+-]*$")  # a subcommand (``npm run``), never a flag: part of the prefix
# Commands that run another command, or code, given as their arguments: a shell, an interpreter, a wrapper. A prefix
# rule on one of them (``Bash(bash -c:*)``, ``Bash(env:*)``) covers any command at all, and the chain check sees only
# the outer shell, never inside the quoted argument; so their rules are exact, never a prefix or a wildcard. ``rm`` too:
# a prefix covers ``rm -rf``.
RUNNERS = frozenset({
    "bash", "sh", "zsh", "dash", "ksh", "mksh", "fish", "csh", "tcsh", "busybox",
    "node", "nodejs", "deno", "bun", "perl", "ruby", "php", "lua", "tclsh", "osascript", "awk", "gawk",
    "env", "sudo", "doas", "su", "xargs", "find", "eval", "exec", "source", ".", "command", "builtin", "nohup",
    "timeout", "nice", "ionice", "time", "watch", "stdbuf", "setsid", "strace", "ltrace", "chroot", "unshare", "flock",
    "parallel", "script", "rm",
    "pwsh", "powershell", "docker", "podman", "ssh",  # a shell; they run what they're given
})
# A plain command name, as the shell runs it: anything else (``\\bash``, ``"bash"``, ``b''ash``, ``$SHELL``,
# ``${BASH}``) is read only after its quotes, escapes and variables, so it could be any command (run 140).
PLAIN_WORD_RE = re.compile(r"^[A-Za-z0-9_./+-]+$")
# git's options before its subcommand that run a command of their own (``-c core.pager=…``, ``--exec-path``), and the
# ones that take the next word as their value.
GIT_VALUE_OPTIONS = ("-C", "--git-dir", "--work-tree", "--namespace", "--super-prefix")
# Build and test commands: a rule for one lets it run whatever code the run has written (a Makefile, package.json's
# scripts, a test file, a build script), as does a script of the repository's own (``./x.sh``).
BUILDERS = frozenset({
    "make", "gmake", "cmake", "ninja", "meson", "bazel", "npm", "pnpm", "yarn", "pytest", "py.test", "tox", "nox",
    "cargo", "go", "gradle", "gradlew", "mvn", "mvnw", "ant", "rake", "bundle", "just", "task", "jest", "vitest",
    "mocha", "phpunit", "ctest", "dotnet", "swift", "mix", "stack",
})
RUNNER_RE = re.compile(r"^(python|pypy|pip|pipx|uv|uvx|npx|pnpx)[\d.]*$")  # python3, python3.14, pypy3 …
ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")  # FOO=1 bash -c …: the command is the word after it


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
    if _wide(spec) and (reason := _runner(spec)):
        raise RuleRefused(f"{reason}: a prefix or wildcard rule on it covers any command. Allow that exact command "
                          f"instead, as Bash(<the command>)")
    return f"{name}({spec})"


def _wide(spec: str) -> bool:
    """A command rule that covers more than one command: a ``prefix:*``, or a wildcard."""
    return spec.endswith(":*") or "*" in spec


def _runner(command: str) -> str:
    """Why a command's first word runs other commands or code (a shell, an interpreter, a wrapper, ``rm``, an
    environment assignment, a wildcard), or "" when it doesn't."""
    command = command.strip()
    words = (command[:-2] if command.endswith(":*") else command).split()  # a prefix rule's own ":*" isn't the word's
    first = words[0] if words else ""
    if not first:
        return ""
    if ASSIGNMENT_RE.match(first):
        return f"{first} sets the environment of the command after it"
    if "*" in first:
        return "a wildcard first word could be any command"
    if not PLAIN_WORD_RE.match(first):
        return f"{first} isn't a plain command name: the shell reads it only after its quotes, escapes and variables"
    base = first.rsplit("/", 1)[-1]
    if base in RUNNERS or RUNNER_RE.match(base):
        return f"{base} runs other commands or code" if base != "rm" else "rm removes anything it is given, -r included"
    if base == "git" and _git_runs(words[1:]):
        return "git -c (or --config-env, --exec-path) can run any command"
    return ""


def _git_runs(args: list[str]) -> bool:
    """git's options before its subcommand set one that runs a command (``-c core.pager=…``, ``--config-env``,
    ``--exec-path``)."""
    i = 0
    while i < len(args):
        word = args[i]
        if word == "-c" or (word.startswith("-c") and not word.startswith("--")) or word.startswith(("--config-env",
                                                                                                    "--exec-path")):
            return True
        if word in GIT_VALUE_OPTIONS:
            i += 2
            continue
        if not word.startswith("-"):
            return False  # the subcommand: what comes after is its own (git log -c is a diff option)
        i += 1
    return False


def runs_written_code(rule: str) -> bool:
    """A Bash rule for a build or test command (``make``, ``npm run``, ``pytest`` …), a script of the repository's
    own (``./x.sh``), or an interpreter given a file: it lets that command run whatever code the run has written."""
    try:
        name, spec = parse(rule)
    except RuleRefused:
        return False
    if name != "Bash" or not spec:
        return False
    words = (spec[:-2] if spec.endswith(":*") else spec).split()
    first = words[0] if words else ""
    base = first.rsplit("/", 1)[-1]
    if base in BUILDERS or "/" in first:
        return True
    interpreter = base in RUNNERS - {"rm", "find", "xargs", "env", "sudo", "doas", "su", "nohup", "timeout"} or bool(
        RUNNER_RE.match(base))
    return interpreter and len(words) > 1 and not words[1].startswith("-")


def allowed(rule: str) -> bool:
    """Would ``check`` take this rule today? A row from before a check tightened (run 140: ``Bash(\\bash:*)``) is no
    longer in force, nor passed to a run's ``--allowedTools``: Claude Code matches its own list."""
    try:
        check(rule)
    except RuleRefused:
        return False
    return True


def refusal(rule: str) -> str:
    """Why ``check`` refuses this rule today; "" when it takes it."""
    try:
        check(rule)
    except RuleRefused as exc:
        return str(exc)
    return ""


def propose(tool_name: str, tool_input: dict) -> str:
    """The rule a permission card offers for "allow for this run": the tool alone (Monitor, WebSearch),
    ``WebFetch(domain:<host>)`` for a fetch, a command prefix for Bash (its first word, and a subcommand after it,
    never a flag), or the exact command for a shell, an interpreter, a wrapper or ``rm``; "" when no rule fits the
    call (a URL two parsers could read differently, a runner's command with a wildcard or parentheses in it)."""
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if tool_name == "WebFetch":
        host = _host(tool_input.get("url"))
        if not host:  # a URL read two ways, or not http(s): no rule, the card's Allow alone (never WebFetch, any URL)
            return ""
        proposal = f"WebFetch(domain:{host})"
    elif tool_name == "Bash":
        command = str(tool_input.get("command") or "").strip()
        words = command.split()
        if not words:
            return ""
        if _runner(command):
            # A shell, an interpreter, a wrapper or rm: that exact command, never a prefix. One with a wildcard in it
            # would read as a wildcard rule: no rule fits.
            if "*" in command:
                return ""
            proposal = f"Bash({command})"
        else:
            prefix = words[0] if len(words) == 1 or not WORD_RE.match(words[1]) else f"{words[0]} {words[1]}"
            proposal = f"Bash({prefix}:*)"
    else:
        proposal = tool_name
    try:
        return check(proposal)
    except RuleRefused:
        return ""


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
        # Never a wide rule on a runner, whatever a row from before holds, nor one covering a command that turns out to
        # be a runner (Bash(git:*) and git -c core.pager=… log; a first word in quotes or with a variable).
        if _wide(spec) and (_runner(spec) or _runner(command)):
            return False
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
    return [row for row in chosen.values() if row.allow and allowed(row.rule)]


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
    return [{"rule": a.rule, "source": "run", "id": a.pk} for a in asks.order_by("pk") if allowed(a.rule)]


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
    candidates = [*run_rules(run), *passable([e for e in (run.allowed_tools or []) if e.get("source") != "fixed"]),
                  *[{"rule": r.rule, "source": r.level, "id": r.pk} for r in in_force(run.project, run.issue_key)]]
    for entry in candidates:
        if entry.get("id") is not None and matches(str(entry.get("rule") or ""), tool_name, tool_input):
            return entry
    return None


def passable(entries: list[dict]) -> list[dict]:
    """A recorded ``--allowedTools`` list without the rules ``check`` refuses today (a fixed tool always passes)."""
    return [e for e in entries if e.get("source") == "fixed" or allowed(str(e.get("rule") or ""))]


def decided_by(entry: dict) -> str:
    return f"rule:{entry['source']}:{entry['id']}"


# --- reading -------------------------------------------------------------------------------------


def payload(row: ToolRule | None) -> dict | None:
    if row is None:
        return None
    return {"id": row.pk, "rule": row.rule, "level": row.level, "issue_key": row.issue_key, "allow": row.allow,
            "set_by": row.set_by, "set_at": row.set_at, "cleared_by": row.cleared_by, "cleared_at": row.cleared_at,
            "state": "cleared" if row.cleared_at is not None else "active", "source_ask": row.source_ask_id,
            # A row from before a check tightened: kept for the record, in force no more (run 140).
            "refused": refusal(row.rule) if row.allow else ""}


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
