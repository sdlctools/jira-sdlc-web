"""A repo's base and production branch (JSW-148): its own ``stack.d/STACK.md``, the one record.

The stack plugin's ``/stack:survey`` and ``/stack:release`` write the line ``Branches: . base=<branch>
production=<branch>`` in the document's Branches section; the release workflows read it, and so do the plugin's
scripts (``_jst_config.sh``'s ``jst_branches``) and this app. The ``.jst/`` keys that held them before
(``DEFAULT_BASE_BRANCH``, ``PRODUCTION_BRANCH``) are retired, with **no fallback**: a repo with no document, or no
valid line, has no branches, and every reader says so with the message below, which names ``/stack:survey``. Never a
default name. A member's branches are its own document's (``<member>/stack.d/STACK.md``), never a line in the
workspace's.

The rules and the messages are the plugin's (``jst_branches_in``), word for word: the line is found anywhere in the
document by its first two words (``Branches:`` and ``.``), must be there once, have exactly the shape above (trailing
blanks allowed, a CRLF's carriage return included), and name two different branches.

The plugin's contract: ``contract: stack-branches`` in ``_jst_config.sh``, its cases in
``skills/_shared/contracts/stack-branches.txt`` (``core/tests/test_contracts.py``).
"""

from __future__ import annotations

import os
import re
from typing import NamedTuple

DOCUMENT = os.path.join("stack.d", "STACK.md")
SHAPE = "`Branches: . base=<branch> production=<branch>`"
_SPACE = r"[ \t\n\r\f\v]"  # bash's [[:space:]]
_LINE_RE = re.compile(rf"^Branches:{_SPACE}+\.{_SPACE}+base=([^ \t\n\r\f\v]+){_SPACE}+production=([^ \t\n\r\f\v]+){_SPACE}*$")


class BranchesError(ValueError):
    """The repo records no usable branches; the message is the plugin's, naming the document (and /stack:survey)."""


class Branches(NamedTuple):
    base: str
    production: str


def parse_branches(text: str, label: str) -> Branches:
    """The branches ``text`` (a stack document, shown as ``label`` in messages) records, or :class:`BranchesError`."""
    lines = [line for line in text.split("\n") if re.split(r"[ \t]+", line.strip(" \t\n"))[:2] == ["Branches:", "."]]
    if not lines:
        raise BranchesError(f"{label} records no branches: its Branches section needs the line {SHAPE} "
                            "(/stack:survey writes it)")
    if len(lines) > 1:
        raise BranchesError(f"{label} records its branches {len(lines)} times: keep one `Branches: . …` line")
    m = _LINE_RE.match(lines[0])
    if m is None:
        raise BranchesError(f"{label}: '{lines[0].removesuffix(chr(13))}' isn't {SHAPE}")
    if m.group(1) == m.group(2):
        raise BranchesError(f"{label}: the base and production are both '{m.group(1)}': they are two branches")
    return Branches(m.group(1), m.group(2))


def _label(repo_path: str, root: str | None) -> str:
    """The document as the project's root sees it (``jst_branches``' rule)."""
    if root is None or os.path.realpath(repo_path) == os.path.realpath(root):
        return "stack.d/STACK.md"
    rel = os.path.relpath(os.path.realpath(repo_path), os.path.realpath(root))
    if rel != os.pardir and not rel.startswith(os.pardir + os.sep):
        return f"{rel}/stack.d/STACK.md"
    return f"{repo_path}/stack.d/STACK.md"


def branches_of(repo_path: str, root: str | None = None) -> Branches:
    """The base and production branch of the repo at ``repo_path``, from its ``stack.d/STACK.md`` as the checkout has
    it, or :class:`BranchesError`. ``root`` (the project's root, for a member) only changes how messages name the
    document; without it the repo is the root."""
    label = _label(repo_path, root)
    path = os.path.join(repo_path, DOCUMENT)
    if not os.path.isfile(path):
        raise BranchesError(f"no {label}: the stack records the repo's base and production branch there; "
                            "run /stack:survey")
    try:
        with open(path, encoding="utf-8", errors="replace", newline="") as fh:  # as written: a CR stays
            text = fh.read()
    except OSError:
        text = ""  # as the plugin's `cat` of an unreadable file: it records no branches
    return parse_branches(text, label)


def read(repo_path: str, root: str | None = None) -> dict:
    """``{base, production, error}`` for a payload or a cache: the branches, or ``""`` for both and the reason."""
    try:
        found = branches_of(repo_path, root)
    except BranchesError as exc:
        return {"base": "", "production": "", "error": str(exc)}
    return {"base": found.base, "production": found.production, "error": ""}


def base_of(repo_path: str, root: str | None = None) -> str:
    """The base branch, or ``""`` when the repo records none (its reason: :func:`branches_of`)."""
    return read(repo_path, root)["base"]


def read_at(repo_path: str, ref: str) -> dict:
    """``{base, production, error}`` as the document is at ``ref`` in the repo's git (``git show``): a branch that
    writes the record, a survey's before it merges. The same rules and words, the document named ``<ref>:stack.d/STACK.md``."""
    from .safe_git import safe_git

    label = f"{ref}:stack.d/STACK.md"
    shown = safe_git(repo_path, "show", f"{ref}:stack.d/STACK.md")
    if shown.returncode != 0:
        return {"base": "", "production": "", "error": f"no {label}: the stack records the repo's base and production "
                                                       "branch there; run /stack:survey"}
    try:
        found = parse_branches(shown.stdout, label)
    except BranchesError as exc:
        return {"base": "", "production": "", "error": str(exc)}
    return {"base": found.base, "production": found.production, "error": ""}


def cache_fields(repo_path: str) -> dict:
    """The ``Project`` row's display copy of its branches (``default_base_branch``, ``production_branch``): what the
    document records now, ``""`` when it records none. Nothing that acts reads these fields: it reads the document."""
    found = read(repo_path)
    return {"default_base_branch": found["base"], "production_branch": found["production"]}
