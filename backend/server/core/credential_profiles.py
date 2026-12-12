"""Credential profiles (JSW-37): one file of credentials per organization, outside every repo.

A machine runs many projects on the same three Jira accounts and one GitHub PAT. Instead of a copy in each
project's ``.jst/jira-sdlc-tools.local.env``, a **profile** holds them once:
``<config>/jira-sdlc/profiles/<name>.env`` (``<config>`` is ``$XDG_CONFIG_HOME``, else ``~/.config``), in the same
``NAME = value`` format, mode ``0600``. It holds the credential group (``jst_config.CREDENTIAL_KEYS``: the three role
pairs and ``GITHUB_PAT_TOKEN``) and ``PROFILE_GITHUB_OWNERS``, the GitHub owners its PAT is for. A project names one
with ``JST_CREDENTIALS`` in its team file; ``<config>/jira-sdlc/default`` names the machine default.

**The plugin decides, this module only writes.** Which source a project's scripts really use (its own ``.jst/``, a
named profile, the default) and whether the profile covers its owners is the plugin's ``_jst_config.sh``, shown by
statuscheck's ``credentials`` row (``statuscheck.credential_source``). This module lists the profiles, writes them,
and finds the projects that use one from that row (else from the team file's ``JST_CREDENTIALS``), so a change can
rerun their checks.

**Write-only, like the local file.** A value never leaves here: the listing says per key only ``set`` /
``placeholder`` (the plugin template's) / ``unset``, and no answer, error, event or log line carries one
(``sensitive_variables`` keeps them out of Django's error reports). The owners are not secret and are shown.
Files are written ``0600`` in a ``0700`` folder, in one rename.

On an instance (JSW-29) a write is refused unless the folder is under the instance's own home: the profiles of the
machine are the real ones.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.views.decorators.debug import sensitive_variables

from . import instance_guard, jst_config
from .events import emit
from .models import Project, StatusCheck

OWNERS_KEY = "PROFILE_GITHUB_OWNERS"
PROFILE_KEYS = (*jst_config.CREDENTIAL_KEYS, OWNERS_KEY)
OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


class ProfileRefused(ValueError):
    """A write refused; ``fields`` maps a key to what's wrong with it (never its value)."""

    def __init__(self, message: str, fields: dict[str, str] | None = None):
        super().__init__(message)
        self.fields = fields or {}


# --- where they live -----------------------------------------------------------------------------


def config_home() -> Path:
    """``<config>/jira-sdlc``, by the plugin's rule (``jst_config_home``), read each time: tests move it."""
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / "jira-sdlc"


def profiles_dir() -> Path:
    return config_home() / "profiles"


def checked_name(name) -> str:
    if not isinstance(name, str) or not jst_config.PROFILE_NAME_RE.match(name):
        raise ProfileRefused("a profile name: letters, digits, '.', '_' and '-'", {"name": "letters, digits, '.', '_' and '-'"})
    return name


def profile_path(name: str) -> Path:
    return profiles_dir() / f"{checked_name(name)}.env"


def default_name() -> str | None:
    """The machine default's name (the first non-comment line of ``<config>/jira-sdlc/default``), or None."""
    try:
        text = (config_home() / "default").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return None


def template() -> str:
    """The plugin's placeholder profile (``skills/_shared/templates/credential-profile.env.example``)."""
    path = Path(getattr(settings, "JSW_PROFILE_TEMPLATE", "") or
                settings.JSW_PLUGIN_ROOT / "skills/_shared/templates/credential-profile.env.example")
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _tilde(path: Path) -> str:
    home = os.path.expanduser("~")
    text = str(path)
    return "~" + text[len(home):] if text.startswith(home + "/") else text


def owners_of(text: str | None) -> list[str]:
    value = jst_config.get_value(text or "", OWNERS_KEY) or ""
    return sorted({o.lower() for o in value.replace(",", " ").split()})


# --- reading: names, owners and states, never a value ---------------------------------------------


@sensitive_variables("text", "tpl", "value", "placeholder")
def _state(name: str) -> dict:
    path = profile_path(name)
    text = path.read_text(encoding="utf-8", errors="replace")
    mode = path.stat().st_mode & 0o777
    tpl = template()
    keys = []
    for key in jst_config.CREDENTIAL_KEYS:
        value = jst_config.get_value(text, key)
        placeholder = jst_config.get_value(tpl, key)
        if not value or not jst_config._unquoted(value):
            state = "unset"
        elif placeholder is not None and jst_config._unquoted(value) == jst_config._unquoted(placeholder):
            state = "placeholder"
        else:
            state = "set"
        keys.append({"key": key, "state": state, "secret": key.endswith("_TOKEN")})
    owners = owners_of(text)
    complete = all(k["state"] == "set" for k in keys) and bool(owners)
    return {
        "name": name,
        "path": _tilde(path),
        "mode": f"{mode:04o}",
        "private": mode & 0o077 == 0,
        "owners": owners,
        "keys": keys,
        "complete": complete,
        "default": default_name() == name,
    }


def names() -> list[str]:
    folder = profiles_dir()
    if not folder.is_dir():
        return []
    return sorted(p.stem for p in folder.glob("*.env") if p.is_file() and jst_config.PROFILE_NAME_RE.match(p.stem))


def credential_source_of(project: Project) -> dict | None:
    """The project's ``credentials`` row, as its latest finished check read it (None: never checked, or an old plugin)."""
    from .statuscheck import credential_source  # statuscheck imports this module's callers

    check = (StatusCheck.objects.filter(project=project, status="done").order_by("-created").first())
    return credential_source(check.results) if check is not None else None


def profile_uses() -> list[tuple[Project, str | None, str]]:
    """Each project, the profile it uses and how that was seen: ``check`` (its last check's ``credentials`` row; a
    check that read no profile is ``None``), else ``team-file`` (its team file's ``JST_CREDENTIALS``). Every project's
    latest check is read in one query (JSW-68: a listing reads this once, not per profile and project)."""
    from django.db.models import OuterRef, Subquery

    from .statuscheck import credential_source

    latest = StatusCheck.objects.filter(project=OuterRef("pk"), status="done").order_by("-created").values("pk")[:1]
    projects = list(Project.objects.order_by("slug").annotate(latest_check=Subquery(latest)))
    checks = StatusCheck.objects.in_bulk([p.latest_check for p in projects if p.latest_check is not None])
    uses = []
    for project in projects:
        check = checks.get(project.latest_check)
        source = credential_source(check.results) if check is not None else None
        if source is not None and source.get("source") in ("project", "profile", "error"):
            uses.append((project, source.get("profile"), "check"))
            continue
        team = jst_config.read_team_config(project.repo_path) if os.path.isdir(project.repo_path) else None
        uses.append((project, (team or {}).get("JST_CREDENTIALS"), "team-file"))
    return uses


def projects_using(name: str, uses: list | None = None) -> list[dict]:
    """The projects whose last check ran on ``name``; else, unchecked, whose team file names it. ``uses``:
    ``profile_uses()``, when the caller read it already."""
    uses = profile_uses() if uses is None else uses
    return [{"slug": project.slug, "name": project.name, "seen": seen} for project, used, seen in uses if used == name]


def payload(name: str, uses: list | None = None) -> dict:
    return {**_state(name), "projects": projects_using(name, uses)}


def listing() -> dict:
    uses = profile_uses()
    return {
        "folder": _tilde(profiles_dir()),
        "default": default_name(),
        "profiles": [payload(n, uses) for n in names()],
        "keys": list(jst_config.CREDENTIAL_KEYS),
        "read_only": instance_guard.refusal("write the machine's credential profiles", path="/settings/credentials"),
    }


def owner_of_remote(url: str) -> str | None:
    """The github.com owner of a remote URL, lowercased (the plugin's ``_jst_owner``)."""
    m = re.search(r"github\.com[:/]+([^/]+)/[^/]+?(?:\.git)?/?$", url or "")
    return m.group(1).lower() if m else None


def offers(owner: str | None) -> list[dict]:
    """The complete profiles whose owners include ``owner``: what onboarding offers a new project."""
    if not owner:
        return []
    out = []
    for name in names():
        try:
            state = _state(name)
        except OSError:
            continue
        if state["complete"] and owner.lower() in state["owners"]:
            out.append({"name": name, "owners": state["owners"], "default": state["default"], "private": state["private"]})
    return out


# --- writing ---------------------------------------------------------------------------------------


@sensitive_variables("data", "raw", "value", "out")
def _checked(data, *, required: bool) -> dict[str, str]:
    if not isinstance(data, dict):
        raise ProfileRefused("body must be an object")
    unknown = sorted(k for k in data if k not in (*PROFILE_KEYS, "name"))
    if unknown:
        raise ProfileRefused(f"unknown keys: {', '.join(unknown)}", {k: "unknown key" for k in unknown})
    errors: dict[str, str] = {}
    out: dict[str, str] = {}
    for key in PROFILE_KEYS:
        raw = data.get(key)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            if required:
                errors[key] = "required: a profile holds all seven keys and its owners"
            continue
        try:
            value = jst_config.clean_value(key, raw)
        except jst_config.ConfigError as exc:
            errors.update(exc.fields)
            continue
        if key == OWNERS_KEY:
            owners = value.replace(",", " ").split()
            if not owners or not all(OWNER_RE.match(o) for o in owners):
                errors[key] = "GitHub owners (users or organizations), space-separated"
                continue
            value = " ".join(sorted({o.lower() for o in owners}))
        elif key.endswith("_EMAIL") and (" " in value or "@" not in value):
            errors[key] = "an email address"
            continue
        elif key.endswith("_TOKEN") and any(c.isspace() for c in value):
            errors[key] = "a token has no spaces"
            continue
        out[key] = value
    if errors:
        raise ProfileRefused("some values were refused", errors)
    if not out:
        raise ProfileRefused("nothing to write: fill in at least one field")
    return out


def _guard() -> None:
    instance_guard.refuse("write the machine's credential profiles", path="/settings/credentials")  # JSW-126


@sensitive_variables("text", "values")
def _write(path: Path, text: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    jst_config._write_atomic(path, text, 0o600)


def _requeue(name: str, by: str) -> list[str]:
    """Rerun statuscheck for every project using the profile: the change reaches them on their next check."""
    from .statuscheck import queue_check

    queued = []
    for used in projects_using(name):
        project = Project.objects.get(slug=used["slug"])
        if instance_guard.is_instance():  # never reached: _guard refused first (JSW-126)
            continue
        queue_check(project, by=by)
        queued.append(project.slug)
    return queued


def _emit(name: str, keys: list[str], by: str, kind: str) -> None:
    """One event per project using the profile (an event needs a subject; the names only, never a value)."""
    users = [Project.objects.get(slug=used["slug"]) for used in projects_using(name)]
    with transaction.atomic():
        for project in users:
            emit(f"project.credential_profile_{kind}", project, {"profile": name, "keys": keys, "by": by})


@sensitive_variables("data", "values", "text")
def create_profile(data, *, by: str) -> dict:
    """A new profile with all seven keys and its owners; refused when the name exists.

    The plugin's contract: ``contract: credential-profile`` in _jst_config.sh, its reader, its cases in
    ``skills/_shared/contracts/credential-profile.txt`` (``core/tests/test_contracts.py``).
    """
    _guard()
    name = checked_name((data or {}).get("name") if isinstance(data, dict) else None)
    path = profile_path(name)
    if path.exists():
        raise ProfileRefused(f"profile {name} exists: replace its keys one at a time instead", {"name": "exists"})
    values = _checked(data, required=True)
    text = template() or ""
    text = jst_config.set_values(text, values)
    _write(path, text)
    _emit(name, sorted(values), by, "created")
    return {**payload(name), "checks_queued": _requeue(name, by)}


@sensitive_variables("data", "values", "text")
def update_profile(name: str, data, *, by: str) -> dict:
    """Replace the keys given (a token, the owners), keeping the others; then rerun the users' checks."""
    _guard()
    path = profile_path(name)
    if not path.is_file():
        raise ProfileRefused(f"no profile {name}")
    if isinstance(data, dict) and "name" in data:
        raise ProfileRefused("a profile isn't renamed: projects name it", {"name": "can't be changed"})
    values = _checked(data, required=False)
    text = path.read_text(encoding="utf-8", errors="replace")
    _write(path, jst_config.set_values(text, values))
    _emit(name, sorted(values), by, "changed")
    return {**payload(name), "checks_queued": _requeue(name, by)}
