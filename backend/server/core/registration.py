# copied from controlfreak@f0ef543: backend/server/core/repo_registration.py, then owned here
"""Registering a project from the Projects page: look at a path on this machine, then register it.

The human types a path; ``inspect_repo`` reads what the form proposes from the repository
itself: its main checkout's top level (a linked worktree is refused), origin, branches, the
submodules ``.gitmodules`` declares, and, when ``.jst/`` exists, the team config
(``.jst/jira-sdlc-tools.env``; never the local file, only whether it exists). It proposes a
slug, a name and the Jira key. ``register_project`` checks the values again, creates the
``Project`` with its config from the team file, and queues its first statuscheck; the sensor in
``pipeline/setup.py`` runs that and the project's first syncs.

Git runs read-only and never runs the repository's hooks or fsmonitor (``core.safe_git``).
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path

from django.db import transaction

from . import instance_guard, jst_config, stack_branches
from .events import emit
from .models import Project, StatusCheck
from .safe_git import safe_git

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
SLUG_MESSAGE = "lower-case letters, digits and dashes (up to 60), starting with a letter or digit"
# The API's own words under /projects/: a project can't be called that.
RESERVED_SLUGS = {"inspect", "register"}


class RepoPathError(ValueError):
    """The path can't be registered (the message says why)."""


def suggested_slug(directory_name: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", directory_name.lower()).strip("-")
    return slug[:60] or "project"


def _absolute(raw, what: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise RepoPathError(f"{what} is required")
    text = os.path.expanduser(raw.strip())
    if not os.path.isabs(text):
        raise RepoPathError(f"{what} must be an absolute path: {raw.strip()}")
    return os.path.normpath(text)


def top_level(raw_path) -> str:
    """The git top level of the main checkout holding ``raw_path``, or ``RepoPathError``."""
    path = _absolute(raw_path, "repo path")
    if not os.path.isdir(path):
        raise RepoPathError(f"no such directory: {path}")
    result = safe_git(path, "rev-parse", "--show-toplevel")
    if result.returncode != 0:
        raise RepoPathError(f"not a git repository: {path}")
    top = result.stdout.strip()
    common = safe_git(top, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if common.returncode != 0:
        raise RepoPathError(f"not a git repository: {path}")
    if os.path.realpath(common.stdout.strip()) != os.path.realpath(os.path.join(top, ".git")):
        raise RepoPathError(
            f"{top} is a linked worktree or a submodule: register the project's main checkout"
        )
    return top


def branches(top: str) -> list[str]:
    result = safe_git(top, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    if result.returncode != 0:
        return []
    return sorted(name for name in (line.strip() for line in result.stdout.splitlines()) if name)


def current_branch(top: str) -> str:
    result = safe_git(top, "branch", "--show-current")
    return result.stdout.strip() if result.returncode == 0 else ""


def origin(top: str) -> str:
    result = safe_git(top, "remote", "get-url", "origin")
    return result.stdout.strip() if result.returncode == 0 else ""


def _read_head(path: Path, limit: int = 65536) -> str | None:
    try:
        with path.open("rb") as handle:
            return handle.read(limit).decode("utf-8", errors="replace")
    except OSError:
        return None


def suggested_name(top: str) -> str:
    """The repo's human name: ``package.json`` name, ``pyproject.toml`` name, the README's heading, the directory."""
    root = Path(top)
    text = _read_head(root / "package.json")
    if text:
        try:
            name = json.loads(text).get("name")
        except (ValueError, AttributeError):
            name = None
        if isinstance(name, str) and name.strip():
            return name.strip().split("/")[-1]
    text = _read_head(root / "pyproject.toml")
    if text:
        try:
            name = tomllib.loads(text).get("project", {}).get("name")
        except (tomllib.TOMLDecodeError, AttributeError):
            name = None
        if isinstance(name, str) and name.strip():
            return name.strip()
    for readme in ("README.md", "readme.md", "README"):
        text = _read_head(root / readme, 8192)
        if text:
            for line in text.splitlines():
                if line.startswith("# ") and line[2:].strip():
                    return line[2:].strip()[:200]
            break
    return root.name


def submodules(top: str) -> list[dict]:
    """The submodules the working tree's ``.gitmodules`` declares, in file order: ``{name, path, url, branch}``.

    The same list ``jst-install`` 2e offers as member candidates (``git config -f .gitmodules``).
    """
    if not os.path.isfile(os.path.join(top, ".gitmodules")):
        return []
    result = safe_git(top, "config", "-f", ".gitmodules", "--get-regexp", r"^submodule\..*\.(path|url|branch)$")
    if result.returncode != 0:
        return []
    found: dict[str, dict] = {}
    for line in result.stdout.splitlines():
        key, _sep, value = line.partition(" ")
        name, _dot, field = key[len("submodule."):].rpartition(".")
        found.setdefault(name, {"name": name, "path": "", "url": "", "branch": ""})[field] = value.strip()
    return [m for m in found.values() if m["path"]]


def registered_project(top: str) -> Project | None:
    """The Project already registered for this checkout (by real path), or None."""
    target = os.path.realpath(top)
    for project in Project.objects.order_by("id"):
        if os.path.realpath(project.repo_path) == target:
            return project
    return None


def _free_slug(base: str) -> str:
    slug, n = base, 2
    while slug in RESERVED_SLUGS or Project.objects.filter(slug=slug).exists():
        suffix = f"-{n}"
        slug, n = base[: 60 - len(suffix)] + suffix, n + 1
    return slug


def jst_facts(top: str) -> dict:
    """What ``.jst/`` holds, without opening the local file: the team values, which files exist."""
    folder = jst_config.jst_dir(top)
    return {
        "present": folder.is_dir(),
        "team_config": jst_config.read_team_config(top),
        "local_env_present": (folder / jst_config.LOCAL_FILE).is_file(),
    }


def inspect_repo(raw_path) -> dict:
    """What the "Register a project" form proposes for ``raw_path`` (`RepoPathError` when it can't be one)."""
    top = top_level(raw_path)
    jst = jst_facts(top)
    existing = registered_project(top)
    team = jst["team_config"] or {}
    return {
        "repo_path": top,
        "origin": origin(top),
        "branches": branches(top),
        "current_branch": current_branch(top),
        "submodules": submodules(top),
        "jst": jst,
        # The base and production branch (JSW-148): its stack.d/stack.conf's, {base, production, error}.
        "stack_branches": stack_branches.read(top),
        "registered": {"slug": existing.slug, "name": existing.name} if existing is not None else None,
        "suggested": {
            "slug": _free_slug(suggested_slug(os.path.basename(top))),
            "name": suggested_name(top),
            # Never guessed from the repository's name (jst-install 3b): the team file's, or none.
            "jira_key": team.get("PROJECT_KEY", ""),
        },
    }


def checked_registration(*, slug, name, repo_path, jira_key="") -> dict:
    """The values to save, normalised, or ``RepoPathError`` naming the first problem."""
    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        raise RepoPathError(f"slug: {SLUG_MESSAGE}")
    if slug in RESERVED_SLUGS:
        raise RepoPathError(f"slug: {slug} is reserved")
    if Project.objects.filter(slug=slug).exists():
        raise RepoPathError(f"another project has the slug {slug}")
    if not isinstance(name, str) or not name.strip():
        raise RepoPathError("name is required")
    top = top_level(repo_path)
    given = _absolute(repo_path, "repo path")
    if os.path.realpath(given) != os.path.realpath(top):
        raise RepoPathError(f"register the repository's top level: {top}")
    existing = registered_project(top)
    if existing is not None:
        raise RepoPathError(f"{top} is registered already as {existing.slug}")
    key = (jira_key or "").strip() if isinstance(jira_key, str) else ""
    if key and not jst_config.PROJECT_KEY_RE.match(key):
        raise RepoPathError("jira key: capital letters and digits, starting with a letter (2-10)")
    return {"slug": slug, "name": name.strip()[:200], "repo_path": top, "jira_key": key}


def register_project(data: dict, *, by: str) -> Project:
    """Create the Project (its config from the team file, which wins over a typed key) and queue its first statuscheck."""
    values = checked_registration(
        slug=data.get("slug"), name=data.get("name"), repo_path=data.get("repo_path"),
        jira_key=data.get("jira_key", ""),
    )
    top = values["repo_path"]
    # Its first statuscheck fetches in the checkout, and its .jst/ may be written (JSW-126).
    instance_guard.refuse("register a project", path="/projects")
    config = {**jst_config.config_fields(jst_config.read_team_config(top)), **stack_branches.cache_fields(top)}
    if not config.get("jira_key"):
        config["jira_key"] = values["jira_key"]
    facts = {"remote": origin(top), "current_branch": current_branch(top)}
    with transaction.atomic():
        project = Project.objects.create(slug=values["slug"], name=values["name"], repo_path=top, **facts, **config)
        check = StatusCheck.objects.create(project=project, requested_by="registration")
        emit("project.registered", project, {"by": by, "repo_path": top, "jira_key": project.jira_key})
        emit("statuscheck.queued", check, {"by": "registration"})
    return project
