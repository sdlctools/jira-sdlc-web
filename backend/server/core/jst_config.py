"""A project's two ``.jst/`` env files, read and written the way the plugin reads them.

| file | holds | here |
| -- | -- | -- |
| ``jira-sdlc-tools.env`` | ``PROJECT_KEY``, the two branches, the four ``STATUS_*``, ``JST_MEMBERS`` (committed, secret-free) | read freely, written from the team-config form |
| ``jira-sdlc-tools.local.env`` | ``WORKTREES_DIR``, ``JIRA_ACCOUNT_URL``, the three Jira role pairs, ``GITHUB_PAT_TOKEN`` (gitignored) | **write-only** (principle 5) |

**The grammar is the plugin's** (``statuscheck.sh``'s ``cfg``, ``jira.sh``'s ``_cfg``): a line
``NAME = value``, spaces optional around ``=``, the value everything after it with surrounding
whitespace dropped, the **last** matching line winning; ``PROJECT_KEY`` is also spelled
``PROJECT-KEY``. Values are never quoted here: ``gh.sh`` strips one pair of quotes, ``jira.sh``
doesn't. A write changes the last matching line's value in place (keeping its spelling and its
spacing), drops earlier duplicates, and appends a key the file doesn't have; every other line,
comments included, stays as it was.

**The local file is never shown.** ``local_env_state`` parses it in memory and reports, per key,
only whether it is ``set``, still the plugin template's ``placeholder``, or ``unset``;
``write_local_env`` parses it to change the keys it was given and keep the others. Neither
returns, logs or raises with a value in it (``sensitive_variables`` keeps them out of Django's
error reports too). The file is written ``0600``, only once ``.jst/.gitignore`` ignores it, and
never while git tracks it.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from . import instance_guard
from .safe_git import safe_git

JST_DIR = ".jst"
TEAM_FILE = "jira-sdlc-tools.env"
LOCAL_FILE = "jira-sdlc-tools.local.env"
# The one line .jst/.gitignore needs (jst-install 1b): the rule lives beside the file it protects.
GITIGNORE_RULE = LOCAL_FILE

STATUS_KEYS = ("STATUS_TODO", "STATUS_IN_PROGRESS", "STATUS_IN_REVIEW", "STATUS_DONE")
TEAM_KEYS = ("PROJECT_KEY", "DEFAULT_BASE_BRANCH", "PRODUCTION_BRANCH", *STATUS_KEYS, "JST_MEMBERS")
ROLES = ("assigner", "executor", "reviewer")
SECRET_KEYS = ("GITHUB_PAT_TOKEN", *(f"JIRA_{r.upper()}_TOKEN" for r in ROLES))
LOCAL_KEYS = (
    "WORKTREES_DIR",
    "JIRA_ACCOUNT_URL",
    "GITHUB_PAT_TOKEN",
    *(f"JIRA_{r.upper()}_{half}" for r in ROLES for half in ("EMAIL", "TOKEN")),
)

PROJECT_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,9}$")
HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::[0-9]{1,5})?$")
MAX_VALUE = 2000


class ConfigError(ValueError):
    """A write refused; ``fields`` maps a key to what's wrong with it (never its value)."""

    def __init__(self, message: str, fields: dict[str, str] | None = None):
        super().__init__(message)
        self.fields = fields or {}


# --- the grammar -------------------------------------------------------------------------------


def _name_pattern(key: str) -> str:
    return "PROJECT[-_]KEY" if key == "PROJECT_KEY" else re.escape(key)


def _line_re(key: str) -> re.Pattern:
    return re.compile(rf"^(\s*(?:{_name_pattern(key)})\s*=\s*)(.*?)(\s*)$")


def get_value(text: str, key: str) -> str | None:
    """The key's value as the plugin reads it (last line wins), or None when no line sets it."""
    pattern, found = _line_re(key), None
    for line in text.splitlines():
        m = pattern.match(line)
        if m:
            found = m.group(2)
    return found


def set_values(text: str, updates: dict[str, str | None]) -> str:
    """``text`` with each key set (or, for None, removed); everything else kept line for line."""
    lines = text.splitlines()
    for key, value in updates.items():
        pattern = _line_re(key)
        hits = [i for i, line in enumerate(lines) if pattern.match(line)]
        if value is None:
            lines = [line for i, line in enumerate(lines) if i not in hits]
            continue
        if hits:
            m = pattern.match(lines[hits[-1]])
            lines[hits[-1]] = f"{m.group(1)}{value}"
            lines = [line for i, line in enumerate(lines) if i not in hits[:-1]]
        else:
            lines.append(f"{key}={value}")
    return "\n".join(lines) + "\n" if lines else ""


def _unquoted(value: str) -> str:
    for q in ('"', "'"):
        if len(value) >= 2 and value.startswith(q) and value.endswith(q):
            return value[1:-1]
    return value


def clean_value(key: str, raw) -> str:
    """One line's value: a string, trimmed, on one line. The message never quotes the value."""
    if not isinstance(raw, str):
        raise ConfigError(f"{key} must be a string", {key: "must be a string"})
    value = raw.strip()
    if any(c in value for c in "\r\n\0"):
        raise ConfigError(f"{key} must be one line", {key: "must be one line"})
    if len(value) > MAX_VALUE:
        raise ConfigError(f"{key} is too long", {key: f"at most {MAX_VALUE} characters"})
    return value


# --- files -------------------------------------------------------------------------------------


def jst_dir(repo: str) -> Path:
    return Path(repo) / JST_DIR


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None


def _write_atomic(path: Path, text: str, mode: int) -> None:
    """Replace ``path`` in one step; the new file is created with ``mode`` (never wider first)."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    os.chmod(path, mode)


def ensure_scaffold(repo: str) -> list[str]:
    """``.jst/`` and its ``.gitignore`` rule for the local file (jst-install 1b); what it created."""
    made = []
    folder = jst_dir(repo)
    if not folder.is_dir():
        folder.mkdir(mode=0o755)
        made.append(f"{JST_DIR}/")
    ignore = folder / ".gitignore"
    text = _read(ignore)
    if text is None or GITIGNORE_RULE not in (line.strip() for line in text.splitlines()):
        prefix = "" if not text or text.endswith("\n") else "\n"
        _write_atomic(ignore, (text or "") + prefix + GITIGNORE_RULE + "\n", _mode_of(ignore, 0o644))
        made.append(f"{JST_DIR}/.gitignore")
    return made


def _mode_of(path: Path, default: int) -> int:
    try:
        return path.stat().st_mode & 0o777
    except FileNotFoundError:
        return default


def jst_git_status(repo: str) -> list[str]:
    """``git status --porcelain`` for ``.jst/``: what is still uncommitted there (jst-install 4d)."""
    result = safe_git(repo, "status", "--porcelain", "--untracked-files=all", "--", JST_DIR)
    if result.returncode != 0:
        return []
    return [line for line in result.stdout.splitlines() if line.strip()]


# --- the team config ---------------------------------------------------------------------------


def read_team_config(repo: str) -> dict | None:
    """The team file's values (``""`` for a key it lacks; ``JST_MEMBERS`` a list), None without the file."""
    try:
        text = _read(jst_dir(repo) / TEAM_FILE)
    except OSError:
        return None
    if text is None:
        return None
    values = {key: get_value(text, key) or "" for key in TEAM_KEYS}
    values["JST_MEMBERS"] = values["JST_MEMBERS"].split()
    return values


def config_fields(values: dict | None) -> dict:
    """The ``Project`` fields the team file decides; nothing when there is no file."""
    if values is None:
        return {}
    statuses = [values[k] for k in STATUS_KEYS if values[k]]
    return {
        "jira_key": values["PROJECT_KEY"],
        "default_base_branch": values["DEFAULT_BASE_BRANCH"],
        "production_branch": values["PRODUCTION_BRANCH"],
        "statuses": statuses,
        "members": values["JST_MEMBERS"],
        "kind": "submodules" if values["JST_MEMBERS"] else "single",
    }


def _branch_problem(repo: str, name: str) -> str | None:
    result = safe_git(repo, "check-ref-format", "--branch", name)
    return None if result.returncode == 0 else "not a valid branch name"


def checked_team_config(repo: str, data, submodule_paths: list[str]) -> dict:
    """The values to write, cleaned, or ``ConfigError`` with a message per field."""
    if not isinstance(data, dict):
        raise ConfigError("body must be an object")
    errors: dict[str, str] = {}
    out: dict = {}
    for key in TEAM_KEYS[:-1]:
        try:
            out[key] = clean_value(key, data.get(key, ""))
        except ConfigError as exc:
            errors.update(exc.fields)
            continue
        if not out[key]:
            errors[key] = "required"
    key = out.get("PROJECT_KEY")
    if key and not PROJECT_KEY_RE.match(key):
        errors["PROJECT_KEY"] = "a Jira project key: capital letters and digits, starting with a letter (2-10)"
    for name in ("DEFAULT_BASE_BRANCH", "PRODUCTION_BRANCH"):
        if out.get(name) and (problem := _branch_problem(repo, out[name])):
            errors[name] = problem
    if out.get("DEFAULT_BASE_BRANCH") and out.get("DEFAULT_BASE_BRANCH") == out.get("PRODUCTION_BRANCH"):
        errors["PRODUCTION_BRANCH"] = "must differ from the base branch: Gitflow needs two long-lived branches"
    members = data.get("JST_MEMBERS", [])
    if isinstance(members, str):
        members = members.split()
    if not isinstance(members, list) or not all(isinstance(m, str) for m in members):
        errors["JST_MEMBERS"] = "a list of submodule paths"
    else:
        members = list(dict.fromkeys(m.strip().rstrip("/") for m in members if m.strip()))
        unknown = [m for m in members if m not in submodule_paths]
        if unknown:
            errors["JST_MEMBERS"] = f"not a top-level submodule: {', '.join(unknown)}"
        out["JST_MEMBERS"] = members
    if errors:
        raise ConfigError("the team config has problems", errors)
    return out


def write_team_config(repo: str, values: dict) -> list[str]:
    """Write checked values into ``.jst/jira-sdlc-tools.env`` (creating it, and ``.jst/``, as needed)."""
    instance_guard.check(instance_guard.path_refusal(repo, "project's checkout"))  # JSW-29
    made = ensure_scaffold(repo)
    path = jst_dir(repo) / TEAM_FILE
    text = _read(path)
    if text is None:
        text = "# jira-sdlc team settings: committed and secret-free (skills/_shared/project-config.md)\n"
        made.append(f"{JST_DIR}/{TEAM_FILE}")
    updates: dict[str, str | None] = {k: values[k] for k in TEAM_KEYS[:-1]}
    updates["JST_MEMBERS"] = " ".join(values["JST_MEMBERS"]) or None
    _write_atomic(path, set_values(text, updates), _mode_of(path, 0o644))
    return made


# --- the local file: write-only ----------------------------------------------------------------


def local_template() -> str | None:
    """The plugin's placeholder file (``skills/_shared/templates/…local.env.example``)."""
    try:
        return _read(Path(settings.JSW_LOCAL_ENV_TEMPLATE))
    except OSError:
        return None


def _git_ok(repo: str, *args: str) -> bool:
    return safe_git(repo, *args).returncode == 0


def local_tracked(repo: str) -> bool:
    return _git_ok(repo, "ls-files", "--error-unmatch", "--", f"{JST_DIR}/{LOCAL_FILE}")


def local_ignored(repo: str) -> bool:
    return _git_ok(repo, "check-ignore", "-q", "--no-index", "--", f"{JST_DIR}/{LOCAL_FILE}")


@sensitive_variables("text", "template", "value", "placeholder")
def local_env_state(repo: str) -> dict:
    """Which keys are set, never what they are: ``set`` / ``placeholder`` (the template's) / ``unset``."""
    path = jst_dir(repo) / LOCAL_FILE
    try:
        text = _read(path)
        mode = _mode_of(path, 0) if text is not None else None
    except OSError:
        text, mode = None, None
    template = local_template() or ""
    keys = []
    for key in LOCAL_KEYS:
        value = get_value(text, key) if text is not None else None
        placeholder = get_value(template, key)
        if not value or not _unquoted(value):
            state = "unset"
        elif placeholder is not None and _unquoted(value) == _unquoted(placeholder):
            state = "placeholder"
        else:
            state = "set"
        keys.append({"key": key, "state": state, "secret": key in SECRET_KEYS or key.endswith("_TOKEN")})
    return {
        "path": f"{JST_DIR}/{LOCAL_FILE}",
        "exists": text is not None,
        "mode": f"{mode:04o}" if mode is not None else None,
        "private": mode is not None and mode & 0o077 == 0,
        "ignored": local_ignored(repo),
        "tracked": local_tracked(repo),
        "keys": keys,
    }


@sensitive_variables("data", "value", "updates", "raw")
def checked_local_values(data) -> dict[str, str]:
    """The keys to write (empty fields left out: writing one key keeps the others)."""
    if not isinstance(data, dict):
        raise ConfigError("body must be an object")
    unknown = sorted(k for k in data if k not in LOCAL_KEYS)
    if unknown:
        raise ConfigError(f"unknown keys: {', '.join(unknown)}", {k: "unknown key" for k in unknown})
    errors: dict[str, str] = {}
    updates: dict[str, str] = {}
    for key, raw in data.items():
        if raw is None:
            continue
        try:
            value = clean_value(key, raw)
        except ConfigError as exc:
            errors.update(exc.fields)
            continue
        if not value:
            continue
        if key == "WORKTREES_DIR" and not os.path.isabs(value):
            errors[key] = "must be an absolute path"
        elif key == "JIRA_ACCOUNT_URL":
            value = re.sub(r"^[A-Za-z]+://", "", value).rstrip("/")
            if not HOST_RE.match(value):
                errors[key] = "the site's host, like your-site.atlassian.net"
        elif key.endswith("_EMAIL") and (" " in value or "@" not in value):
            errors[key] = "an email address"
        elif key.endswith("_TOKEN") and any(c.isspace() for c in value):
            errors[key] = "a token has no spaces"
        updates[key] = value
    if errors:
        raise ConfigError("some values were refused", errors)
    if not updates:
        raise ConfigError("nothing to write: fill in at least one field")
    return updates


@sensitive_variables("updates", "text", "new_text")
def write_local_env(repo: str, updates: dict[str, str]) -> list[str]:
    """Set ``updates`` in ``.jst/jira-sdlc-tools.local.env``, keeping every other key; the keys written.

    Order matters (jst-install 1b): the ``.gitignore`` rule first, then the file, and only when
    git really ignores it. A missing file starts from the plugin's template, so its comments
    explain each key to whoever opens it in an editor.
    """
    instance_guard.check(instance_guard.path_refusal(repo, "project's checkout"))  # JSW-29
    if local_tracked(repo):
        raise ConfigError(f"{JST_DIR}/{LOCAL_FILE} is tracked by git: untrack it first (git rm --cached), then rotate its tokens")
    ensure_scaffold(repo)
    if not local_ignored(repo):
        raise ConfigError(f"git doesn't ignore {JST_DIR}/{LOCAL_FILE} even with the rule in {JST_DIR}/.gitignore: a negation rule elsewhere un-ignores it")
    path = jst_dir(repo) / LOCAL_FILE
    text = _read(path)
    if text is None:
        text = local_template() or ""
    new_text = set_values(text, dict(updates))
    _write_atomic(path, new_text, 0o600)
    return sorted(updates)
