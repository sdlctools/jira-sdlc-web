"""The Setup tab's checklist is the plugin's statuscheck (docs/architecture.md §8, slice 1 step 4).

``statuscheck.sh --role <role>`` runs in the project's main checkout, once per role (auth is
role-scoped: only the ``jira_*`` rows differ between roles), from the plugin at
``JSW_PLUGIN_ROOT``. The app parses its markdown table and its remedies and groups the rows into
``jst-install``'s four sections by that skill's row map; it never decides a check itself.

- **Which statuscheck.** One from JST-331 on, where GitHub auth is per request through ``gh.sh``:
  before it, every run logged the machine's ``gh`` out and in with the project's PAT. The marker is
  ``gh.sh`` beside the script; an installed copy under ``~/.claude/plugins/cache/`` is refused
  outright (it lags the checkout).
- **What is kept.** The rows and remedies (statuscheck prints no secret: it reports
  ``JIRA_ACCOUNT_URL`` and ``WORKTREES_DIR`` so nobody has to open the local file), and stderr's
  tail only when a role printed no table.
- **Where it runs.** ``queue_check`` makes a ``StatusCheck`` row; the ``setup_queue`` sensor
  (``pipeline/setup.py``) launches a run that calls ``run_check``. Nothing here waits for a human.
  The check heartbeats while each role runs, and one that stopped (its Dagster run died) or that
  Dagster never took is lost by ``core.liveness``'s rule (JSW-19): queueing finishes it, and so does
  the sweep every minute. Whatever goes wrong after the claim, the row finishes (R-H4).
- **The checkout as against origin.** statuscheck reads the main checkout as it is, so a PR merged
  on GitHub but not pulled doesn't show (JSW-1). A check first fetches origin's base branch into
  ``refs/remotes/origin/<base>`` (best effort: offline keeps the last fetch), and the payload's
  ``base_sync`` says how far the local base branch is behind it. Plain git state, not a skill's
  decision; the fetch writes only that remote-tracking ref.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import instance_guard, liveness, stack_branches, worker_proc
from .events import emit
from .git_fetch import fetch_again
from .models import Project, StatusCheck
from .safe_git import safe_git
from .setup_actions import git_write

# executor first: its run supplies every row that doesn't depend on the role.
ROLES = ("executor", "assigner", "reviewer")
ROLE_ROWS = {"jira_auth", "jira_project"}
TIMEOUT_S = 180
# Remedies end with "…then <this>." (statuscheck's STATUSCHECK_RERUN): the app's own way to rerun.
RERUN_HINT = "run the checks again from the Setup tab"

# jst-install's row map (skills/jst-install/SKILL.md, "Verification: statuscheck, read backwards"):
# the rows each of its first three sections settles. Section 4 is every row, for all three roles.
SECTIONS = (
    ("tooling", ("jst_dir", "env_local", "env_local_ignored", "credentials", "platform")),
    # base_branch FAILs, naming /stack:survey, when stack.d/stack.conf records no branches (JSW-148: no branch_pair row).
    ("github", ("git_repo", "gh_auth", "gh_repo_access", "base_branch", "production_branch", "worktrees_dir",
                "repo_strategy", "member_repo")),
    ("jira", ("env_config", "jira_account_url", "jira_auth", "jira_project")),
)
# Rows about running an issue, not installing: right as INFO/WARN in a main checkout on the base branch.
ISSUE_ROWS = ("worktree", "branch", "branch_project", "issue_key", "parent_branch", "current_pr", "working_tree",
              "bootstrap", "stack_doc", "stack", "instance")

ROW_RE = re.compile(r"^\| (.+?) \| (OK|FAIL|WARN|INFO) \| (.*) \|$")
REMEDY_RE = re.compile(r"^- `([^`]+)`: (.*)$")
TITLE_RE = re.compile(r"^## (jira-sdlc statuscheck.*)$")


class PluginError(RuntimeError):
    pass


# --- the plugin ---------------------------------------------------------------------------------


def script_path() -> Path:
    return Path(settings.JSW_STATUSCHECK_SH)


def plugin_problem() -> str | None:
    """Why the configured statuscheck can't be run, or None."""
    script = script_path()
    if ".claude/plugins/cache" in str(script.resolve()):
        return f"{script} is an installed copy of the plugin: point JSW_PLUGIN_ROOT at the plugin checkout"
    if not script.is_file():
        return f"statuscheck.sh not found at {script} (set JSW_PLUGIN_ROOT)"
    if not (script.parent / "gh.sh").is_file():
        return (f"the plugin at {script.parent} predates JST-331 (no gh.sh): its statuscheck logs the machine's gh "
                "out and in; update the checkout to development at f8f30ed or later")
    return None


def plugin_sha() -> str:
    result = safe_git(str(script_path().parent), "rev-parse", "HEAD")
    return result.stdout.strip() if result.returncode == 0 else ""


# --- one role -----------------------------------------------------------------------------------


def parse_output(stdout: str) -> dict:
    """statuscheck's report: its title, its rows in order, each FAIL row's remedy.

    The plugin's contract: ``contract: statuscheck`` in statuscheck.sh, its cases in
    ``skills/_shared/contracts/statuscheck.txt`` (``core/tests/test_contracts.py``).
    """
    title, rows, remedies = "", [], {}
    for line in stdout.splitlines():
        line = line.rstrip()
        if m := TITLE_RE.match(line):
            title = m.group(1)
        elif m := ROW_RE.match(line):
            name, status, detail = m.groups()
            rows.append({"name": name.strip(), "status": status, "detail": "" if detail.strip() == "—" else detail.strip()})
        elif m := REMEDY_RE.match(line):
            remedies[m.group(1)] = m.group(2).strip()
    for row in rows:
        row["remedy"] = remedies.get(row["name"], "") if row["status"] == "FAIL" else ""
    return {"title": title, "rows": rows}


def _env() -> dict:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("GIT_") and k not in ("GH_TOKEN", "GITHUB_TOKEN", "JIRA_ROLE")}
    env["STATUSCHECK_RERUN"] = RERUN_HINT
    return env


def run_role(repo: str, role: str) -> dict:
    """One ``statuscheck.sh --role <role>`` in ``repo``: ``{exit_code, title, rows}`` or ``{exit_code, error}``."""
    # Its own session, so a timeout kills gh and curl too, not only bash (their pipes would hold us).
    try:
        done = worker_proc.communicate(["bash", str(script_path()), "--role", role], timeout_s=TIMEOUT_S, cwd=repo,
                                       env=_env(), stdin=subprocess.DEVNULL, text=True)
    except subprocess.TimeoutExpired:
        return {"exit_code": None, "error": f"statuscheck --role {role} timed out after {TIMEOUT_S} s"}
    report = parse_output(done.stdout)
    if not report["rows"]:
        tail = done.stderr.strip()[-600:] or "no output"
        return {"exit_code": done.returncode,
                "error": f"statuscheck --role {role} printed no table (exit {done.returncode}): {tail}"}
    return {"exit_code": done.returncode, **report}


# --- the checkout against origin ---------------------------------------------------------------


def base_branch(project: Project) -> str:
    """The base branch as the project's ``stack.d/stack.conf`` records it now (JSW-148, JSW-151), or "" when it records none
    (``stack_branches.branches_of`` says why): never a default name."""
    return stack_branches.base_of(project.repo_path)


def fetch_base(project: Project) -> None:
    """Refresh ``refs/remotes/origin/<base>`` from origin; a failure keeps the last fetch."""
    repo, base = project.repo_path, base_branch(project)
    if base and safe_git(repo, "remote", "get-url", "origin").returncode == 0:
        fetch_again(lambda: git_write(repo, "fetch", "--no-tags", "origin",
                                      f"+refs/heads/{base}:refs/remotes/origin/{base}"), lambda r: r.stderr)


def base_sync(project: Project) -> dict | None:
    """``{base, ahead, behind}``: the local base branch against origin's, as last fetched; None
    when either is missing."""
    base = base_branch(project)
    if not base or not os.path.isdir(project.repo_path):
        return None
    result = safe_git(project.repo_path, "rev-list", "--left-right", "--count",
                      f"refs/heads/{base}...refs/remotes/origin/{base}")
    if result.returncode != 0:
        return None
    ahead, behind = (int(n) for n in result.stdout.split())
    return {"base": base, "ahead": ahead, "behind": behind}


# --- the check ----------------------------------------------------------------------------------


def queue_check(project: Project, *, by: str) -> tuple[StatusCheck, bool]:
    """A new queued check, or the one already queued or running (``created`` False)."""
    instance_guard.refuse("run a statuscheck", path=f"/projects/{project.slug}/setup")  # it fetches (JSW-126)
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()
        liveness.expire(project.status_checks.all())  # a lost one (core.liveness) may be replaced
        live = project.status_checks.filter(status__in=liveness.LIVE).order_by("-created").first()
        if live is not None:
            return live, False
        check = StatusCheck.objects.create(project=project, requested_by=by[:40])
        emit("statuscheck.queued", check, {"by": by})
    return check, True


def _account_url(results: dict) -> str | None:
    for row in (results.get("executor") or {}).get("rows", []):
        if row["name"] == "jira_account_url":
            m = re.match(r"JIRA_ACCOUNT_URL=(\S+)", row["detail"])
            if m and m.group(1) != "unset":
                return m.group(1).removeprefix("https://").removeprefix("http://").rstrip("/")
    return None


# statuscheck's credentials row (JSW-37): the source, never a value.
CRED_PROFILE_RE = re.compile(r"^profile (\S+) \((.+?)\) · via (.+?) · owners match \((.*)\)$")
CRED_NAME_RES = (re.compile(r"profile '([^']+)'"), re.compile(r"profiles/([^/\s]+)\.env"))


def credential_source(results: dict) -> dict | None:
    """Where the project's credentials come from, as its check read them; None when no table had the row.

    ``{"source": "project"}``, ``{"source": "profile", "profile", "path", "via", "owners"}``, or
    ``{"source": "error", "profile"?, "detail", "remedy"}`` (the row FAILed: a partial set, a missing or open profile,
    an owner mismatch, no credentials).

    The plugin's contract: ``contract: statuscheck`` in statuscheck.sh, its cases in
    ``skills/_shared/contracts/statuscheck.txt`` (``core/tests/test_contracts.py``).
    """
    for role in ROLES:
        rows = (results.get(role) or {}).get("rows") or []
        row = next((r for r in rows if r["name"] == "credentials"), None)
        if row is None:
            continue
        detail = row["detail"]
        if row["status"] == "OK" and detail.startswith("project .jst/"):
            return {"source": "project", "profile": None, "detail": detail}
        if row["status"] == "OK" and (m := CRED_PROFILE_RE.match(detail)):
            return {"source": "profile", "profile": m.group(1), "path": m.group(2), "via": m.group(3),
                    "owners": m.group(4).split(), "detail": detail}
        name = next((m.group(1) for r in CRED_NAME_RES if (m := r.search(detail))), None)
        return {"source": "error", "profile": name, "detail": detail, "remedy": row.get("remedy", "")}
    return None


def run_check(check_id: int) -> dict:
    """Run a queued check (once: a check no longer queued is left alone); its summary."""
    with transaction.atomic():
        check = StatusCheck.objects.select_for_update().select_related("project").filter(pk=check_id).first()
        if check is None or check.status != "queued":
            return {"skipped": True}
        check.status, check.started = "running", timezone.now()
        check.heartbeat_at = check.started
        check.plugin_root = str(script_path().parent)
        check.save(update_fields=["status", "started", "heartbeat_at", "plugin_root"])
        emit("statuscheck.started", check)
    project = check.project

    problem = None
    results: dict = {}
    sha = ""
    try:
        with worker_proc.beating(liveness.beat(StatusCheck, check.pk)):
            problem = (instance_guard.refusal("run a statuscheck", path=f"/projects/{project.slug}/setup")
                       or plugin_problem())  # JSW-126
            if problem is None:
                sha = plugin_sha()
                if not os.path.isdir(project.repo_path):
                    problem = f"the project's checkout is gone: {project.repo_path}"
                else:
                    fetch_base(project)
                    for role in ROLES:
                        results[role] = run_role(project.repo_path, role)
        if problem is None and all("error" in r for r in results.values()):
            problem = next(iter(results.values()))["error"]
        url = _account_url(results)
    except Exception as exc:  # noqa: BLE001 - the row must finish (R-H4), with what it read so far
        problem, url = f"{type(exc).__name__}: {exc}", None

    fails = sum(r["status"] == "FAIL" for result in results.values() for r in result.get("rows", []))
    with transaction.atomic():
        check = StatusCheck.objects.select_for_update().select_related("project").get(pk=check.pk)
        if check.status != "running":  # core.liveness found it lost meanwhile: kept as it is
            return {"status": check.status, "skipped": True}
        check.results, check.plugin_sha, check.finished = results, sha, timezone.now()
        check.status = "failed" if problem else "done"
        check.error = problem or ""
        check.save(update_fields=["results", "plugin_sha", "finished", "status", "error"])
        if url and url != project.jira_url:
            project.jira_url = url
            project.save(update_fields=["jira_url", "updated"])
        summary = {"status": check.status, "fail_rows": fails}
        emit("statuscheck.finished", check, summary)
    return summary


# --- the checklist ------------------------------------------------------------------------------


def _section_of(name: str) -> str:
    base = name.split("[", 1)[0]
    for section, names in SECTIONS:
        if base in names:
            return section
    return "issue" if base in ISSUE_ROWS else "other"


def _state(rows: list[dict]) -> str:
    statuses = {r["status"] for r in rows}
    if not rows:
        return "unchecked"
    return "fail" if "FAIL" in statuses else "warn" if "WARN" in statuses else "ok"


def checklist(results: dict) -> list[dict]:
    """The rows grouped into jst-install's sections (+ ``issue`` and ``other``), each with its state.

    Role-independent rows come from the first role that printed a table; ``jira_auth`` and
    ``jira_project`` once per role. Section 4, the healthcheck, is each role's own outcome.
    """
    tables = {role: results[role] for role in ROLES if role in results and "rows" in results[role]}
    rows: list[dict] = []
    if tables:
        # In the script's order; a role-scoped row stands where it is printed, once per role.
        for row in next(iter(tables.values()))["rows"]:
            if row["name"] not in ROLE_ROWS:
                rows.append({**row, "role": None})
                continue
            for role, table in tables.items():
                rows += [{**r, "role": role} for r in table["rows"] if r["name"] == row["name"]]
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(_section_of(row["name"]), []).append(row)

    health = []
    for role in ROLES:
        result = results.get(role)
        if result is None:
            continue
        if "error" in result:
            health.append({"name": role, "status": "FAIL", "detail": result["error"], "remedy": "", "role": role})
            continue
        counts = {s: sum(r["status"] == s for r in result["rows"]) for s in ("FAIL", "WARN")}
        status = "FAIL" if counts["FAIL"] or result["exit_code"] not in (0, 1) else "OK"
        health.append({"name": role, "status": status, "role": role, "remedy": "",
                       "detail": f"exit {result['exit_code']}: {counts['FAIL']} FAIL, {counts['WARN']} WARN"})

    sections = [{"id": sid, "state": _state(grouped.get(sid, [])), "rows": grouped.get(sid, [])} for sid, _ in SECTIONS]
    healthy = len(health) == len(ROLES) and all(h["status"] == "OK" for h in health)
    sections.append({"id": "healthcheck", "state": "unchecked" if not health else "ok" if healthy else "fail", "rows": health})
    for extra in ("issue", "other"):
        if grouped.get(extra):
            sections.append({"id": extra, "state": "info", "rows": grouped[extra]})
    return sections


def check_payload(check: StatusCheck | None) -> dict | None:
    if check is None:
        return None
    return {
        "id": check.pk,
        "status": check.status,
        "requested_by": check.requested_by,
        "created": check.created,
        "started": check.started,
        "finished": check.finished,
        "plugin_root": check.plugin_root,
        "plugin_sha": check.plugin_sha,
        "error": check.error,
        "titles": {role: r.get("title", "") for role, r in check.results.items()},
        "sections": checklist(check.results) if check.results else [],
        "credentials": credential_source(check.results) if check.results else None,
        "base_sync": base_sync(check.project),
    }
