"""Setup steps the app does for a human who confirmed them (``SetupAction``), run by Dagster.

Both reach past this machine, so the Setup tab asks first and the row records exactly what was
confirmed (``params``) and what happened (``results``, step by step).

**``base_branch``** (jst-install 2b): the skills need the base branch beside the production branch, locally and on
origin; both are the ones the project's ``stack.d/stack.conf`` records (JSW-148, ``core.stack_branches``: no document, no
action, and the refusal names /stack:survey). Unlike jst-install's ``git switch -c`` it never
touches the main checkout's working tree: a missing branch is made with ``git branch`` from the
production branch (or, when origin has it already, tracked from there), then pushed. The push is
a plain ``git push``: the repository's own pre-push hook runs, as it would for its developer, and
credentials are the machine's (no prompt: it fails instead).

**``workflow_trial``** (jst-install 3d): the four status names exist on the board, but only a real
issue shows that the workflow lets the executor reach them and that the assigner can create and
delete. One scratch issue is created as the assigner, moved to each configured status in turn as
the executor (a status the workflow doesn't offer from where the issue is is a finding, not an
error), deleted as the assigner, and the deletion verified (a 404). The issue's key is saved the
moment it exists, so a run that dies midway still says what it left on the board.

**Liveness** (JSW-19): a running action heartbeats through every git and ``jira.sh`` call it makes
(``worker_proc.beating``); one whose Dagster run died, or that Dagster never took, is lost by
``core.liveness``'s rule, when another is queued and in the sweep every minute.
"""

from __future__ import annotations

import json
import os
import subprocess

from django.db import transaction
from django.utils import timezone

from . import instance_guard, jst_config, liveness, registration, stack_branches, worker_proc
from .events import emit
from .git_fetch import fetch_again
from .jira_board import board_statuses
from .jira_sync import JiraError, run_jira
from .models import Project, SetupAction
from .safe_git import safe_git

KINDS = ("base_branch", "workflow_trial")
PUSH_TIMEOUT_S = 120
TRIAL_SUMMARY = "jira-sdlc-web workflow trial: safe to delete"
EX_NOTFOUND, EX_NOTRANSITION = 4, 8


class ActionRefused(ValueError):
    pass


# --- queueing ------------------------------------------------------------------------------------


def _local_branch(repo: str, name: str) -> bool:
    return safe_git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}").returncode == 0


def _tracked_on_origin(repo: str, name: str) -> bool:
    """As last fetched (no network): ``refs/remotes/origin/<name>`` exists."""
    return safe_git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{name}").returncode == 0


def remote_branches(repo: str) -> list[str]:
    result = safe_git(repo, "for-each-ref", "--format=%(refname:short)", "refs/remotes/origin")
    names = (line.removeprefix("origin/") for line in result.stdout.splitlines() if line.strip())
    return sorted(n for n in names if n and n != "HEAD" and n != "origin")


def _params(project: Project, kind: str) -> dict:
    """What the human confirms, as it is now, or ``ActionRefused``: the branches from ``stack.d/stack.conf``, the key
    and the statuses from the team file."""
    if kind == "base_branch":
        try:
            base, production = stack_branches.branches_of(project.repo_path)
        except stack_branches.BranchesError as exc:
            raise ActionRefused(str(exc)) from exc
        if not registration.origin(project.repo_path):
            raise ActionRefused("this repository has no origin remote to push to")
        has_local = _local_branch(project.repo_path, base)
        if has_local and _tracked_on_origin(project.repo_path, base):
            raise ActionRefused(f"{base} exists already, here and on origin")
        if not has_local and not _local_branch(project.repo_path, production) and not _tracked_on_origin(project.repo_path, base):
            raise ActionRefused(f"there is no local {production} to create {base} from")
        return {"base": base, "production": production, "remote": "origin"}
    team = jst_config.read_team_config(project.repo_path)
    if team is None:
        raise ActionRefused("save the team config first: it names the key and the statuses")
    missing = [k for k in ("PROJECT_KEY", *jst_config.STATUS_KEYS) if not team[k]]
    if missing:
        raise ActionRefused(f"the team config lacks {', '.join(missing)}")
    return {"key": team["PROJECT_KEY"], "statuses": [{"key": k, "name": team[k]} for k in jst_config.STATUS_KEYS]}


def queue_action(project: Project, kind: str, *, by: str) -> tuple[SetupAction, bool]:
    """A new queued action, or the one of that kind already queued or running (``created`` False)."""
    if kind not in KINDS:
        raise ActionRefused(f"kind must be one of {', '.join(KINDS)}")
    instance_guard.refuse("run a setup step", path=f"/projects/{project.slug}/setup")  # a push, a Jira trial
    params = _params(project, kind)
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()
        liveness.expire(project.setup_actions.filter(kind=kind))  # a lost one (core.liveness) may be replaced
        live = project.setup_actions.filter(kind=kind, status__in=liveness.LIVE).order_by("-created").first()
        if live is not None:
            return live, False
        action = SetupAction.objects.create(project=project, kind=kind, params=params, requested_by=by[:40])
        emit("setup_action.queued", action, {"kind": kind, "by": by, "params": params})
    return action, True


# --- running -------------------------------------------------------------------------------------


def _save_results(action: SetupAction) -> None:
    SetupAction.objects.filter(pk=action.pk).update(results=action.results)


def git_write(repo: str, *args: str) -> subprocess.CompletedProcess:
    """git that may change refs and reach origin: no terminal prompt, killed whole on a timeout;
    inside an action or a check it heartbeats the row while it waits."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    argv = ["git", "-C", repo, *args]
    try:
        return worker_proc.communicate(argv, timeout_s=PUSH_TIMEOUT_S, env=env, stdin=subprocess.DEVNULL, text=True)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 124, "", f"timed out after {PUSH_TIMEOUT_S} s")


def _tail(text: str) -> str:
    return text.strip()[-500:]


def run_base_branch(action: SetupAction) -> str | None:
    """The base branch here and on origin; the reason it stopped, or None."""
    repo, p = action.project.repo_path, action.params
    base, production, remote = p["base"], p["production"], p["remote"]
    steps = action.results.setdefault("steps", [])

    def step(sid: str, outcome: str, detail: str = "") -> None:
        steps.append({"id": sid, "outcome": outcome, "detail": detail})
        _save_results(action)

    probe = git_write(repo, "ls-remote", "--exit-code", "--heads", remote, f"refs/heads/{base}")
    if probe.returncode not in (0, 2):
        step("probe", "failed", _tail(probe.stderr) or f"git ls-remote exited {probe.returncode}")
        return f"could not ask {remote} whether it has {base}"
    on_remote, here = probe.returncode == 0, _local_branch(repo, base)
    step("probe", "done", f"{remote} {'has' if on_remote else 'lacks'} {base}; this checkout {'has' if here else 'lacks'} it")

    if not here and on_remote:
        fetched = fetch_again(lambda: git_write(repo, "fetch", remote,
                                                f"refs/heads/{base}:refs/remotes/{remote}/{base}"), lambda r: r.stderr)
        tracked = fetched if fetched.returncode else git_write(repo, "branch", "--track", base, f"{remote}/{base}")
        if tracked.returncode:
            step("track", "failed", _tail(tracked.stderr))
            return f"could not track {remote}/{base}"
        step("track", "done", f"{base} now tracks {remote}/{base}")
        return None
    if not here:
        made = git_write(repo, "branch", "--no-track", base, f"refs/heads/{production}")
        if made.returncode:
            step("create", "failed", _tail(made.stderr))
            return f"could not create {base} from {production}"
        step("create", "done", f"{base} created from {production} (the checkout stays on its branch)")
    if not on_remote:
        pushed = git_write(repo, "push", "--set-upstream", remote, f"refs/heads/{base}:refs/heads/{base}")
        if pushed.returncode:
            step("push", "failed", _tail(pushed.stderr))
            return f"could not push {base} to {remote}"
        step("push", "done", f"{base} pushed to {remote}")
    return None


def _jira(action: SetupAction, role: str, *args: str) -> subprocess.CompletedProcess:
    return run_jira(action.project, role, *args)


def _current_status(action: SetupAction, issue: str) -> str:
    out = _jira(action, "executor", "issue", "view", issue, "--fields", "status")
    if out.returncode:
        return ""
    try:
        return ((json.loads(out.stdout).get("fields") or {}).get("status") or {}).get("name", "")
    except (json.JSONDecodeError, AttributeError):
        return ""


def run_workflow_trial(action: SetupAction) -> str | None:
    """Create, walk, delete, verify; the reason it stopped (naming anything left behind), or None."""
    key, results = action.params["key"], action.results
    try:
        types = board_statuses(action.project, key)["issue_types"]
    except (JiraError, ValueError) as exc:
        return f"could not read {key}'s issue types: {exc}"
    issue_type = "Task" if "Task" in types else next(iter(types), "")
    if not issue_type:
        return f"{key} has no standard issue type to create a scratch issue with"
    results["issue_type"] = issue_type

    created = _jira(action, "assigner", "issue", "create", "--project", key, "--type", issue_type, "--summary", TRIAL_SUMMARY)
    issue = created.stdout.strip().splitlines()[-1] if created.returncode == 0 and created.stdout.strip() else ""
    if not issue:
        return f"the assigner could not create an issue in {key}: {_tail(created.stderr) or f'exit {created.returncode}'}"
    results["issue_key"] = issue
    results["steps"] = []
    _save_results(action)

    for status in action.params["statuses"]:
        name = status["name"]
        if _current_status(action, issue) == name:
            outcome, detail = "already", ""
        else:
            moved = _jira(action, "executor", "issue", "transition", issue, "--to", name)
            outcome = "moved" if moved.returncode == 0 else "not_offered" if moved.returncode == EX_NOTRANSITION else "error"
            detail = "" if moved.returncode == 0 else _tail(moved.stderr)
        results["steps"].append({"key": status["key"], "status": name, "outcome": outcome, "detail": detail})
        _save_results(action)

    deleted = _jira(action, "assigner", "issue", "delete", issue, "--with-subtasks")
    gone = _jira(action, "executor", "issue", "view", issue, "--fields", "summary").returncode == EX_NOTFOUND
    results["deleted"] = gone
    results["delete_detail"] = "" if gone else _tail(deleted.stderr) or "it still answers"
    _save_results(action)
    if not gone:
        return f"the scratch issue {issue} is still on the board: delete it by hand"
    return None


RUNNERS = {"base_branch": run_base_branch, "workflow_trial": run_workflow_trial}


def run_action(action_id: int) -> dict:
    """Run a queued action once (one no longer queued is left alone); its summary."""
    with transaction.atomic():
        action = SetupAction.objects.select_for_update().select_related("project").filter(pk=action_id).first()
        if action is None or action.status != "queued":
            return {"skipped": True}
        action.status, action.started = "running", timezone.now()
        action.heartbeat_at = action.started
        action.save(update_fields=["status", "started", "heartbeat_at"])
        emit("setup_action.started", action, {"kind": action.kind})
    action.results = {}
    try:
        with worker_proc.beating(liveness.beat(SetupAction, action.pk)):
            problem = (instance_guard.refusal("run a setup step", path=f"/projects/{action.project.slug}/setup")
                       or RUNNERS[action.kind](action))  # JSW-126
    except Exception as exc:  # the row must finish, saying how far it got (results so far are kept)
        problem = f"{type(exc).__name__}: {exc}"
        if action.results.get("issue_key") and not action.results.get("deleted"):
            problem += f"; the scratch issue {action.results['issue_key']} may still be on the board"
    if problem is None and not os.path.isdir(action.project.repo_path):
        problem = "the project's checkout is gone"
    with transaction.atomic():
        if SetupAction.objects.select_for_update().get(pk=action.pk).status != "running":
            return {"kind": action.kind, "skipped": True}  # core.liveness found it lost meanwhile: kept
        action.status = "failed" if problem else "done"
        action.error, action.finished = problem or "", timezone.now()
        action.save(update_fields=["status", "error", "finished", "results"])
        summary = {"kind": action.kind, "status": action.status}
        emit("setup_action.finished", action, summary)
    return summary


def action_payload(action: SetupAction | None) -> dict | None:
    if action is None:
        return None
    return {
        "id": action.pk, "kind": action.kind, "status": action.status, "requested_by": action.requested_by,
        "created": action.created, "started": action.started, "finished": action.finished,
        "params": action.params, "results": action.results, "error": action.error,
    }


def latest_actions(project: Project) -> dict:
    return {kind: action_payload(project.setup_actions.filter(kind=kind).order_by("-created").first()) for kind in KINDS}
