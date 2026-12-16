"""A repo's machine-read stack values (JSW-151, stack contract 4): its own ``stack.d/stack.conf``, the one record.

The stack plugin's ``/stack:survey`` writes it beside ``stack.d/STACK.md`` (which is for people only, never parsed
here): ``MEMBERS`` (a workspace's member repos; ``none`` for a single repo), ``BASE_BRANCH`` and ``PRODUCTION_BRANCH``
(this repo's own; a workspace never names a member's: each member's are its own ``stack.conf``'s), ``RELEASE_BUMP`` and
``RELEASE_MEMBERS``. The release workflows read it, so do the plugin's scripts (``_jst_config.sh``'s
``stackconf_read`` block, the stack plugin's, and ``_jst_config.ps1``) and this app: ``.jst/``'s ``JST_MEMBERS`` and
the branch keys are retired, with **no fallback**: a repo with no ``stack.conf``, or one that isn't the contract's, has
no values, and every reader says so with the message below, which names ``/stack:survey``.

The rules and the messages are the plugin's block, word for word: ``KEY=value`` lines, ``#`` comments and blank lines;
no quotes, ``$``, backquotes or backslashes, no spaces around ``=``; a list is its words separated by single spaces,
``none`` for an empty one; all five keys, each once, and no other. Its cases are the stack plugin's
``skills/_shared/contracts/stack-conf.txt`` (``core/tests/test_contracts.py`` reads every one through :func:`parse`).
"""

from __future__ import annotations

import os
import re
from typing import NamedTuple

CONF = os.path.join("stack.d", "stack.conf")
KEYS = ("MEMBERS", "BASE_BRANCH", "PRODUCTION_BRANCH", "RELEASE_BUMP", "RELEASE_MEMBERS")
BUMPS = ("patch", "minor", "major")
_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_BAD_VALUE_RE = re.compile(r"[\"'$`\\\t\r]")
_LIST_RE = re.compile(r"^[A-Za-z0-9._/ -]+$")
_BAD_PATH_RE = re.compile(r"^/|/$|//|^\.\.?$|^\.\.?/|/\.\.?$|/\.\.?/")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
_BAD_BRANCH_RE = re.compile(r"/$|\.$|\.\.|//|\.lock$|/\.")
_SPACE = " \t\n\r\f\v"  # bash's [[:space:]]


class StackConfError(ValueError):
    """The repo records no usable values; the message is the plugin's, naming the file (and /stack:survey)."""


class StackConf(NamedTuple):
    members: tuple[str, ...]
    base: str
    production: str
    bump: str
    release: tuple[str, ...]


def missing(label: str) -> str:
    """The plugin's message for a repo with no ``stack.conf``."""
    return f"no {label}: it records the repo's members, branches and release (stack contract 4); run /stack:survey"


def parse(text: str, label: str) -> StackConf:
    """The values ``text`` (a ``stack.conf``, shown as ``label`` in messages) records, or :class:`StackConfError`."""
    lines = text.split("\n")
    if text.endswith("\n"):
        lines.pop()
    seen: set[str] = set()
    found: dict[str, object] = {}
    for n, line in enumerate(lines, 1):
        if not line.strip(_SPACE) or line.lstrip(_SPACE).startswith("#"):
            continue
        key, eq, value = line.partition("=")
        if not eq or not _KEY_RE.match(key):
            raise StackConfError(f"{label}:{n} is not KEY=value: {line}")
        if (not value or value.startswith(" ") or value.endswith(" ") or "  " in value
                or _BAD_VALUE_RE.search(value)):
            raise StackConfError(f"{label}:{n}: {key}'s value is empty or has quotes, $, backquotes, backslashes or "
                                 "stray spaces (a list: single spaces; empty: none)")
        if key in seen:
            raise StackConfError(f"{label}:{n}: {key} is set twice")
        seen.add(key)
        if key in ("MEMBERS", "RELEASE_MEMBERS"):
            if not _LIST_RE.match(value):
                raise StackConfError(f"{label}:{n}: {key}: '{value}' isn't a list of members' relative paths")
            items: list[str] = []
            if value != "none":
                for word in value.split(" "):
                    if word == "none":
                        raise StackConfError(f"{label}:{n}: {key} is 'none' or a list, not both")
                    if _BAD_PATH_RE.search(word):
                        raise StackConfError(f"{label}:{n}: {key}: '{word}' isn't a member's relative path")
                    if word in items:
                        raise StackConfError(f"{label}:{n}: {key} names {word} twice")
                    items.append(word)
            found[key] = tuple(items)
        elif key in ("BASE_BRANCH", "PRODUCTION_BRANCH"):
            if not _BRANCH_RE.match(value) or _BAD_BRANCH_RE.search(value):
                raise StackConfError(f"{label}:{n}: {key}: '{value}' isn't a branch name")
            found[key] = value
        elif key == "RELEASE_BUMP":
            if value not in BUMPS:
                raise StackConfError(f"{label}:{n}: RELEASE_BUMP is patch, minor or major, not '{value}'")
            found[key] = value
        else:
            raise StackConfError(f"{label}:{n}: {key} isn't a stack.conf key (MEMBERS, BASE_BRANCH, PRODUCTION_BRANCH, "
                                 "RELEASE_BUMP, RELEASE_MEMBERS)")
    for key in KEYS:
        if key not in seen:
            raise StackConfError(f"{label} sets no {key} (stack contract 4: all five keys; /stack:survey writes them)")
    if found["BASE_BRANCH"] == found["PRODUCTION_BRANCH"]:
        raise StackConfError(f"{label}: BASE_BRANCH and PRODUCTION_BRANCH are both '{found['BASE_BRANCH']}': "
                             "they are two branches")
    for word in found["RELEASE_MEMBERS"]:  # type: ignore[union-attr]
        if word not in found["MEMBERS"]:  # type: ignore[operator]
            raise StackConfError(f"{label}: RELEASE_MEMBERS names {word}, which MEMBERS doesn't")
    return StackConf(found["MEMBERS"], found["BASE_BRANCH"], found["PRODUCTION_BRANCH"],  # type: ignore[arg-type]
                     found["RELEASE_BUMP"], found["RELEASE_MEMBERS"])  # type: ignore[arg-type]


def label_of(repo_path: str, root: str | None = None) -> str:
    """The file as the project's root sees it (``_jst_config.sh``'s ``_jst_stack_label``)."""
    if root is None or os.path.realpath(repo_path) == os.path.realpath(root):
        return "stack.d/stack.conf"
    rel = os.path.relpath(os.path.realpath(repo_path), os.path.realpath(root))
    if rel != os.pardir and not rel.startswith(os.pardir + os.sep):
        return f"{rel}/stack.d/stack.conf"
    return f"{repo_path}/stack.d/stack.conf"


def conf_of(repo_path: str, root: str | None = None) -> StackConf:
    """The values of the repo at ``repo_path``, from its ``stack.d/stack.conf`` as the checkout has it, or
    :class:`StackConfError`. ``root`` (the project's root, for a member) only changes how messages name the file."""
    label = label_of(repo_path, root)
    path = os.path.join(repo_path, CONF)
    if not os.path.isfile(path):
        raise StackConfError(missing(label))
    try:
        with open(path, encoding="utf-8", errors="replace", newline="") as fh:  # as written: a CR stays
            text = fh.read()
    except OSError:
        raise StackConfError(f"{label} can't be read") from None
    return parse(text, label)


def read(repo_path: str, root: str | None = None) -> dict:
    """``{members, base, production, bump, release, error}`` for a payload: the values (lists for the two lists), or
    empty ones and the reason."""
    try:
        conf = conf_of(repo_path, root)
    except StackConfError as exc:
        return {"members": [], "base": "", "production": "", "bump": "", "release": [], "error": str(exc)}
    return {"members": list(conf.members), "base": conf.base, "production": conf.production, "bump": conf.bump,
            "release": list(conf.release), "error": ""}


def read_at(repo_path: str, ref: str) -> dict:
    """:func:`read`'s payload as the file is at ``ref`` in the repo's git (``git show``): a branch that writes it, a
    survey's before it merges. The same rules and words, the file named ``<ref>:stack.d/stack.conf``."""
    from .safe_git import safe_git

    label = f"{ref}:stack.d/stack.conf"
    shown = safe_git(repo_path, "show", f"{ref}:stack.d/stack.conf")
    empty = {"members": [], "base": "", "production": "", "bump": "", "release": []}
    if shown.returncode != 0:
        return {**empty, "error": missing(label)}
    try:
        conf = parse(shown.stdout, label)
    except StackConfError as exc:
        return {**empty, "error": str(exc)}
    return {"members": list(conf.members), "base": conf.base, "production": conf.production, "bump": conf.bump,
            "release": list(conf.release), "error": ""}


def members_of(repo_path: str) -> list[str]:
    """The workspace's members, ``[]`` for a single repo or a repo whose ``stack.conf`` can't be read (its reason:
    :func:`read`). A display copy's source (``Project.members``): what acts on members reads :func:`conf_of`."""
    return read(repo_path)["members"]


def cache_fields(repo_path: str) -> dict:
    """The ``Project`` row's display copy of its members and kind: what ``stack.conf`` records now."""
    members = members_of(repo_path)
    return {"members": members, "kind": "submodules" if members else "single"}
