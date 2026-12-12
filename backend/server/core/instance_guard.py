"""An instance's app acts only on its own worktree (JSW-29).

An instance (``./stack start --instance N``) runs the app on a copy of the main database, so its Instances tab, issue
views and ``/active`` list this machine's real issue worktrees, and their paths are real: a Stop, a Wipe, a run, a
Merge or a review's save there would act on the real thing. On an instance every write that acts on a worktree, a
branch, a PR, a project's checkout or Jira is refused here, except on what is the instance's own:

| own | how it is matched |
| -- | -- |
| the checkout the app runs from | ``settings.REPO_DIR``'s repository: the workspace worktree that holds it when it is a member (``git rev-parse --show-superproject-working-tree``), else its own top level; the same real path (symlinks resolved) as a row records it, never a path inside it |
| anything under the instance's home | ``settings.JSW_INSTANCE_HOME`` (``$H``: its ``instances/``, ``runs/``): a throwaway worktree or project a check makes there |

**How the app knows it is an instance**: ``settings.JSW_INSTANCE``, which only ``./stack`` writes, into the
instance's own env file (``write_instance_env``); its main mode unsets it, and ``settings_local`` reads it before
``backend/.env.local`` loads, so the main app can't be mistaken for an instance. Absent: the main app, and nothing
here refuses anything. Present but the own checkout can't be determined: every such write is refused (fail closed).

**Where it is called**: by the ``core`` functions the writes go through, so the API and the instance's own Dagster
(its sensor, which would otherwise run work the copied database holds) are both held to it: ``instance_ops.refusal``
(queue and run an op), ``landing.refusal`` and ``cancel_landing``, ``setup_runs.queue_run`` (every skill run, a
revision too), ``run_setup`` and ``cancel_run``, ``asks`` (an answer), ``issue_review`` (save and approve),
``statuscheck`` (queue and run a check), ``setup_actions`` (queue and run an action), ``jst_config`` (the team config
and the secrets), ``registration.register_project``. The assigner is refused outright on an instance: it plans
from a project's main checkout and creates Jira issues and branches; so is its playground mode, Convert to issue
(JSW-123, ``core.convert``), which creates one.

The reads, the syncs (read-only on git, Jira and the transcripts; they write the instance's own database) and the
DB-only writes (worker profiles, signing in and out) stay allowed.
"""

from __future__ import annotations

import functools
import os
import subprocess
from pathlib import Path

from django.conf import settings
from rest_framework.exceptions import PermissionDenied

HINT = "act on it from the main app"


class InstanceRefused(PermissionDenied):
    """A write an instance's app doesn't do (403): ``{"error": <why>, "reason": "instance"}``."""

    def __init__(self, why: str):
        super().__init__({"error": why, "reason": "instance"})
        self.why = why

    def __str__(self) -> str:
        return self.why


def instance() -> str | None:
    """The instance this app is (``JSW_INSTANCE``), or None for the main app."""
    value = getattr(settings, "JSW_INSTANCE", None)
    if value is None:
        return None
    return str(value).strip() or None


def is_instance() -> bool:
    return instance() is not None


def payload() -> dict:
    """What the UI reads (the session, ``auth_views.session_payload``): ``{"instance": N | null, "own": path | null}``."""
    if not is_instance():
        return {"instance": None, "own": None}
    roots = own_roots()
    return {"instance": instance(), "own": roots[0] if roots else None}


@functools.cache
def _checkout_of(repo_dir: str) -> str | None:
    """The checkout a repository at ``repo_dir`` belongs to: its superproject's work tree when it is a member, else its
    own top level (real paths); None when git can't tell."""
    def ask(*args: str) -> str | None:
        try:
            done = subprocess.run(["git", "-C", repo_dir, "rev-parse", *args], capture_output=True, text=True,
                                  timeout=10, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return None
        return done.stdout.strip() if done.returncode == 0 else None

    found = ask("--show-superproject-working-tree")
    if found is None:
        return None
    found = found or ask("--show-toplevel")
    return os.path.realpath(found) if found else None


def own_checkout() -> str | None:
    """The checkout this app runs from (the level a ``Worktree`` / ``Instance`` row records), or None."""
    return _checkout_of(str(settings.REPO_DIR))


def own_roots() -> tuple[str, ...] | None:
    """``(own checkout, home?)`` as real paths; None on an instance whose own checkout can't be determined."""
    checkout = own_checkout()
    if checkout is None:
        return None
    home = getattr(settings, "JSW_INSTANCE_HOME", "") or ""
    return (checkout, os.path.realpath(home)) if home else (checkout,)


def is_own(path: str | None) -> bool:
    """Whether ``path`` is the instance's own: its checkout (the same real path), or under its home."""
    roots = own_roots()
    if not path or roots is None:
        return False
    real = os.path.realpath(path)
    if real == roots[0]:
        return True
    return len(roots) > 1 and Path(real).is_relative_to(roots[1])


def path_refusal(path: str | None, what: str = "worktree") -> str:
    """Why an instance doesn't act on ``path`` ("" when it may: the main app, or the instance's own)."""
    n = instance()
    if n is None:
        return ""
    if own_roots() is None:
        return f"instance {n} can't tell which checkout it runs from, so it acts on none: {HINT}"
    if is_own(path):
        return ""
    return f"instance {n} acts only on its own worktree, and this {what} isn't it ({path or 'unknown'}): {HINT}"


def instance_refusal(row) -> str:
    """Why an instance doesn't act on ``row`` (an ``Instance``): its worktree isn't the instance's own."""
    return path_refusal(row.worktree_path)


def op_refusal(row) -> str:
    """Why an instance doesn't start, stop, tear down or wipe ``row``: as ``instance_refusal``, and its N must be the
    instance's own, else ``./stack … --instance <its N>`` would act on another instance."""
    if reason := instance_refusal(row):
        return reason
    n = instance()
    if n is not None and row.n is None:
        return f"this worktree has no instance yet, and this is instance {n}: a start would make another instance"
    if n is not None and str(row.n) != n:
        return f"this worktree's N is {row.n}, but this is instance {n}: an op on N={row.n} would act on another instance"
    return ""


def run_refusal(run) -> str:
    """Why an instance doesn't run, cancel, revise or answer ``run`` (a ``Run``): where it runs isn't the instance's
    own (its worktree, else the project's main checkout); the assigner never."""
    if not is_instance():
        return ""
    if run.kind in ("assigner", "convert"):  # Convert to issue creates a Jira issue too (JSW-123)
        return assigner_refusal()
    return path_refusal(run.checkout_path or run.project.repo_path, "run's checkout")


def assigner_refusal() -> str:
    n = instance()
    if n is None:
        return ""
    return f"instance {n} doesn't run the assigner: it creates Jira issues and branches from the main checkout: {HINT}"


def project_refusal(project) -> str:
    """Why an instance doesn't write ``project``'s checkout (its ``.jst/``, a push, a statuscheck)."""
    return path_refusal(project.repo_path, "project's checkout")


def issue_refusal(project, key: str) -> str:
    """Why an instance doesn't write issue ``key`` in Jira: only its own worktree's issue may be written."""
    n = instance()
    if n is None:
        return ""
    if own_roots() is None:
        return path_refusal(None)
    for path in project.instances.filter(issue_key=key).values_list("worktree_path", flat=True):
        if is_own(path):
            return ""
    return f"instance {n} writes to Jira only for its own worktree's issue, and {key} isn't it: {HINT}"


def check(reason: str) -> None:
    """Raise :class:`InstanceRefused` when ``reason`` is set."""
    if reason:
        raise InstanceRefused(reason)
