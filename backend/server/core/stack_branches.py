"""A repo's base and production branch (JSW-148): its own ``stack.d/stack.conf``'s ``BASE_BRANCH`` and
``PRODUCTION_BRANCH`` (JSW-151, stack contract 4), the one record.

The branch view of :mod:`core.stack_conf`, which reads the file by the stack plugin's rules (its cases:
``contracts/stack-conf.txt``): the ``.jst/`` keys that held them once (``DEFAULT_BASE_BRANCH``, ``PRODUCTION_BRANCH``)
and ``stack.d/STACK.md``'s old ``Branches: .`` line are never read, with **no fallback**: a repo with no
``stack.conf``, or an invalid one, has no branches, and every reader says so with the plugin's message, which names
``/stack:survey``. Never a default name. A member's branches are its own ``stack.conf``'s
(``<member>/stack.d/stack.conf``), never the workspace's.
"""

from __future__ import annotations

from typing import NamedTuple

from . import stack_conf

BranchesError = stack_conf.StackConfError


class Branches(NamedTuple):
    base: str
    production: str


def branches_of(repo_path: str, root: str | None = None) -> Branches:
    """The base and production branch of the repo at ``repo_path``, from its ``stack.d/stack.conf`` as the checkout has
    it, or :class:`BranchesError`. ``root`` (the project's root, for a member) only changes how messages name the
    file; without it the repo is the root."""
    conf = stack_conf.conf_of(repo_path, root)
    return Branches(conf.base, conf.production)


def read(repo_path: str, root: str | None = None) -> dict:
    """``{base, production, error}`` for a payload or a cache: the branches, or ``""`` for both and the reason."""
    found = stack_conf.read(repo_path, root)
    return {"base": found["base"], "production": found["production"], "error": found["error"]}


def base_of(repo_path: str, root: str | None = None) -> str:
    """The base branch, or ``""`` when the repo records none (its reason: :func:`branches_of`)."""
    return read(repo_path, root)["base"]


def read_at(repo_path: str, ref: str) -> dict:
    """``{base, production, error}`` as ``stack.conf`` is at ``ref`` in the repo's git: a branch that writes it, a
    survey's before it merges (:func:`core.stack_conf.read_at`)."""
    found = stack_conf.read_at(repo_path, ref)
    return {"base": found["base"], "production": found["production"], "error": found["error"]}


def cache_fields(repo_path: str) -> dict:
    """The ``Project`` row's display copy of its branches (``default_base_branch``, ``production_branch``) and members
    (``members``, ``kind``): what ``stack.conf`` records now, empty when it records none. Nothing that acts reads these
    fields: it reads the file."""
    found = stack_conf.read(repo_path)
    return {"default_base_branch": found["base"], "production_branch": found["production"],
            "members": found["members"], "kind": "submodules" if found["members"] else "single"}
