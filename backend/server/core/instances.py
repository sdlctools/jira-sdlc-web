"""A project's instances, read from its issue worktrees (docs/onboarding.md §5, §6.2; slice 5a, JSW-6).

The worktrees come from the git sync (``Worktree`` rows); everything about an instance comes from
the plugin and the project's own stack, never decided here:

| fact | from |
| -- | -- |
| the issue key | the worktree's branch (``feature/<KEY>-…``), else its directory name |
| ``n`` | ``instance.sh lookup --checkout <worktree>``: the N the worktree claimed (the executor's or a start's ``assign``), none before that; never the key's hash, which two keys can share (JSW-31) |
| ``owner``, ``home`` | ``instance.sh owner <N>`` |
| stale claims | ``instance.sh list``, in the main checkout: an owner that no longer exists |
| ``state`` | the exit code of ``./stack status --instance N`` in the worktree (stack contract v1: 0 only when every service answers), then whether the instance home holds more than logs |

``instance.sh`` reads the worktree's ``stack.d/resources.conf``, else the main checkout's, so a
worktree whose branch predates the stack still gets its claim read (and the state ``no_stack``). A worktree with no
claim has no N (``absent``: "no instance yet"); one holding two (``claims=``) is an ``error`` until a human releases
one.

**What runs, and with what.** ``./stack status`` is the project's own code: it gets an environment
built from an allow-list (``stack_env``), never the Dagster process's (its database credentials,
Django secrets and tokens), in its own session so a timeout kills what it started. The stack
contract's optional ``CF_INSTANCE_HOME``/``CF_MAIN_CHECKOUT`` are not set: the stack, the executor
and ``instance.sh`` then agree on the home (``~/.local/state/<NAME_PREFIX>/i<N>``).

**When.** ``sync_project_instances`` (then ``resources.sync_project_resources``, slice 5c) runs every 15 minutes after the git sync (``pipeline/sync.py``)
and when a human asks from the Instances tab (``request_refresh``: the ``setup_queue`` sensor
launches ``sync_instances_project``, which syncs git first). Never on a page request: ``status``
waits for services to answer.

The rows are replaced in one transaction; a new instance or a changed state emits
``instance.state``, a worktree gone emits ``instance.gone``. A gone worktree's row is kept, as ``gone`` (JSW-26), and
the sync never reads a wiped or gone row again; a new worktree at its path gets a row of its own. A row whose wipe is
queued or running is the wipe's to retire: the sync leaves it alone. A wipe that finishes while the sync reads the
worktrees (before its transaction) leaves its row as the wipe made it, and no second row for its path (JSW-27).

After the rows, the sync reads ``repos.sh gate`` for the approved instances not known merged (``read_approved_gates``,
JSW-27), so an issue merged by hand on GitHub shows merged without anyone opening its merge row. Then it checks every
live issue worktree for merge conflicts (``core.conflicts.check_project``, JSW-32), each against its base and the
others, reading the gate again where one conflicts with its base or is already paused. Those two stay here (JSW-68):
each reads external state (GitHub, the members' git) and records what it found, as the instance read does, at the
sync's pace; a minute's sweep would call GitHub sixty times as often. What only moves the app's own rows on is the
liveness sweep's, each minute: a resolution's review waiting to start (``resolutions.advance``), and a refresh request
never run (``liveness.refresh_lost``).
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import worker_proc
from .events import emit
from .models import Instance, InstanceOp, Project

# Process basics passed through to a stack when set; nothing else is (ControlFreak's
# pipeline/instance_ops.py PASSTHROUGH_ENV, controlfreak@6c535e6).
PASSTHROUGH_ENV = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TZ", "SHELL", "XDG_RUNTIME_DIR", "DOCKER_HOST")
DEFAULT_PATH = "/usr/local/bin:/usr/bin:/bin"
STATUS_TIMEOUT_S = 60
SCRIPT_TIMEOUT_S = 30
STATUS_TEXT_MAX = 4000
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class InstanceSyncError(RuntimeError):
    pass


@dataclass
class Seen:
    """One instance as read, before it becomes a row."""

    worktree_path: str
    branch: str = ""
    issue_key: str = ""
    n: int | None = None
    state: str = "error"
    owner: str = ""
    home: str = ""
    status_exit: int | None = None
    status_text: str = ""
    conflicts: list = field(default_factory=list)


# --- running things -----------------------------------------------------------------------------


def stack_env(base=None) -> dict[str, str]:
    """The environment a stack (or instance.sh) gets: the allow-list from ``base``, nothing else."""
    base = os.environ if base is None else base
    env = {key: base[key] for key in PASSTHROUGH_ENV if base.get(key)}
    env.setdefault("PATH", DEFAULT_PATH)
    return env


def _run(argv: list[str], cwd: str, timeout: int) -> tuple[int | None, str, str]:
    """``(exit code, stdout, stderr)``; the exit code is None on a timeout (the group is killed).
    Inside an op it heartbeats the op's row while it waits (``worker_proc.beating``, JSW-19)."""
    try:
        done = worker_proc.communicate(argv, timeout_s=timeout, cwd=cwd, env=stack_env(), stdin=subprocess.DEVNULL,
                                       text=True, errors="replace")
    except OSError as exc:
        return 127, "", str(exc)
    except subprocess.TimeoutExpired as exc:
        return None, exc.output or "", exc.stderr or ""
    return done.returncode, done.stdout, done.stderr


def instance_sh(cwd: str, *args: str) -> tuple[int | None, dict[str, str], str]:
    """``instance.sh <args>``: its exit code, its ``key=value`` lines, its stderr.

    The plugin's contract: ``contract: instance`` in instance.sh, its cases in
    ``skills/_shared/contracts/instance.txt`` (``core/tests/test_contracts.py``).
    """
    code, out, err = _run(["bash", str(settings.JSW_INSTANCE_SH), *args], cwd, SCRIPT_TIMEOUT_S)
    values = {}
    for line in out.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip()] = value.strip()
    return code, values, err.strip()


def _clean(text: str) -> str:
    text = ANSI_RE.sub("", text).strip()
    return text if len(text) <= STATUS_TEXT_MAX else "…" + text[-STATUS_TEXT_MAX:]


# --- the facts ----------------------------------------------------------------------------------


def issue_key_of(project: Project, branch: str, path: str) -> str:
    """The project's issue key a worktree is for, by the plugin's names (jira-api-reference.md, branch
    naming): its branch is ``feature/<KEY>-<slug>`` or ``hotfix/<KEY>-<slug>``. Only a worktree
    without a branch (a stale claim's owner) is read by its directory, ``worktree-<KEY>``. Another
    tool's worktree of the same project (ControlFreak's ``cf/<KEY>``) is not an issue worktree."""
    if not project.jira_key:
        return ""
    key = rf"({re.escape(project.jira_key)}-\d+)"
    m = re.match(rf"(?:feature|hotfix)/{key}(?:-|$)", branch) if branch else re.fullmatch(rf"worktree-{key}", Path(path).name)
    return m.group(1) if m else ""


def resources_conf(checkout: str, main: str) -> str:
    """The ``resources.conf`` instance.sh reads for ``checkout``: its own, else the main checkout's."""
    for root in (checkout, main):
        conf = Path(root) / "stack.d" / "resources.conf"
        if conf.is_file():
            return str(conf)
    return ""


def has_stack(checkout: str) -> bool:
    stack = Path(checkout) / "stack"
    return stack.is_file() and os.access(stack, os.X_OK)


def home_in_use(home: str) -> bool:
    """Whether an instance home holds more than its logs and its claim (``owner``): ``instance.sh``'s own test, which
    reads a home only when it has no owner."""
    try:
        return any(entry.name not in ("logs", "owner") for entry in os.scandir(home))
    except OSError:
        return False


def read_instance(project: Project, path: str, branch: str, key: str) -> Seen:
    seen = Seen(worktree_path=path, branch=branch, issue_key=key)
    conf = resources_conf(path, project.repo_path)
    if not conf:
        seen.state = "no_stack"
        return seen
    code, values, err = instance_sh(path, "lookup", "--checkout", path, "--conf", conf)
    if code == 0 and values.get("instance") == "none":
        seen.state = "absent" if has_stack(path) else "no_stack"  # no instance yet: a start assigns one
        return seen
    if code != 0 or not values.get("instance", "").isdigit():
        seen.status_text = _clean(err or f"instance.sh lookup exited {code}")
        return seen
    seen.n = int(values["instance"])
    code, values, err = instance_sh(path, "owner", str(seen.n), "--conf", conf)
    if code == 0:
        seen.owner = "" if values.get("owner") in (None, "none") else values["owner"]
        seen.home = values.get("home", "")
    if not has_stack(path):
        seen.state = "no_stack"
        return seen
    code, out, err = _run([str(Path(path) / "stack"), "status", "--instance", str(seen.n)], path, STATUS_TIMEOUT_S)
    seen.status_exit = code
    seen.status_text = _clean("\n".join(part for part in (out.strip(), err.strip()) if part))
    if code is None:
        seen.state = "error"
        seen.status_text = _clean(f"./stack status timed out after {STATUS_TIMEOUT_S} s\n{seen.status_text}")
    elif code == 0:
        seen.state = "running"
    elif code == 2:
        seen.state = "error"
    else:
        seen.state = "stopped" if seen.home and home_in_use(seen.home) else "absent"
    return seen


def stale_claims(project: Project, known: set[str]) -> list[Seen]:
    """Claims ``instance.sh list`` reports stale (owner gone) that no worktree accounts for."""
    conf = resources_conf(project.repo_path, project.repo_path)
    if not conf:
        return []
    code, out, _ = _run(["bash", str(settings.JSW_INSTANCE_SH), "list", "--conf", conf], project.repo_path,
                        SCRIPT_TIMEOUT_S)
    if code != 0:
        return []
    stale = []
    for line in out.splitlines():
        parts = line.split(" ", 2)
        if len(parts) != 3 or not parts[0].isdigit() or parts[1] != "stale":
            continue
        owner = parts[2].strip()
        if os.path.realpath(owner) in known:
            continue
        stale.append(Seen(worktree_path=owner, issue_key=issue_key_of(project, "", owner), n=int(parts[0]),
                          state="stale", owner=owner))
    return stale


def add_conflicts(seen: list[Seen]) -> None:
    """A claim whose owner isn't the row's worktree (``held``). Two rows can't share an N: each is its own claim."""
    for s in seen:
        if s.owner and s.state != "stale" and os.path.realpath(s.owner) != os.path.realpath(s.worktree_path):
            s.conflicts.append({"kind": "held", "with": s.owner})


def read_project_instances(project: Project) -> list[Seen]:
    """Every instance of the project's issue worktrees, plus the stale claims. Runs scripts; writes nothing."""
    if not os.path.isdir(project.repo_path):
        raise InstanceSyncError(f"no checkout at {project.repo_path}")
    main = os.path.realpath(project.repo_path)
    seen, known = [], set()
    for wt in project.worktrees.all():
        path = os.path.realpath(wt.path)
        if path == main or wt.prunable or not os.path.isdir(path):
            continue
        key = issue_key_of(project, wt.branch, wt.path)
        if not key:
            continue
        known.add(path)
        seen.append(read_instance(project, wt.path, wt.branch, key))
    seen.extend(stale_claims(project, known))
    add_conflicts(seen)
    return seen


# --- the rows -----------------------------------------------------------------------------------


FIELDS = ("branch", "issue_key", "n", "state", "owner", "home", "status_exit", "status_text", "conflicts")
GATE_FIELDS = ("gate_phase", "gate_reason", "gate_read_at", "gate_sensitive")


def sync_project_instances(project: Project) -> dict:
    """Read the project's instances and replace its rows: ``{instances, running, changed}``."""
    reading_from = timezone.now()
    seen = read_project_instances(project)
    now = timezone.now()
    events = []
    with transaction.atomic():
        locked = Project.objects.select_for_update().filter(pk=project.pk).first()
        # A refresh staff asked for (request_refresh) that this read answers: said once it is all read (JSW-42).
        answered = locked is not None and refreshing(locked)
        # The live rows only: a wiped or gone one is kept as it was, never read again (JSW-26). Locked, so a wipe
        # finishing now (it locks its row) waits for this transaction, or has retired the row before it is read here.
        rows = {row.worktree_path: row for row in Instance.objects.select_for_update().filter(project=project, kind="issue")
                .exclude(state__in=Instance.RETIRED)}
        # A row being wiped is the wipe's: it retires it (wiped, by whom), the sync neither reads nor marks it gone.
        wiping = set(InstanceOp.objects.filter(instance__project=project, action="wipe", status__in=("queued", "running"))
                     .values_list("instance_id", flat=True))
        # A row retired while the worktrees were read (JSW-27: a wipe that finished then): what was read of its path
        # was its worktree before the wipe, not a new one, so it makes no row (a new worktree there gets one next time).
        retired_meanwhile = set(Instance.objects.filter(project=project, kind="issue", state__in=Instance.RETIRED,
                                                        retired_at__gte=reading_from)
                                .values_list("worktree_path", flat=True))
        for s in seen:
            row = rows.pop(s.worktree_path, None)
            if row is not None and row.pk in wiping:
                continue
            if row is None and s.worktree_path in retired_meanwhile:
                continue
            before = row.state if row is not None else None
            moved = False
            if row is None:
                row = Instance(project=project, kind="issue", worktree_path=s.worktree_path)
            elif row.branch != s.branch:
                # Another branch in the same worktree: the gate's last answer was about the old one (JSW-25).
                row.gate_phase, row.gate_reason, row.gate_read_at, row.gate_sensitive, moved = "", "", None, [], True
            for name in FIELDS:
                setattr(row, name, getattr(s, name))
            if row.state != "running":
                row.urls = {}  # a start's URLs hold only while it runs
            row.checked_at = now
            # Only what the sync owns: a gate read (the merge check, a landing) may land meanwhile, and is kept.
            owned = [*FIELDS, "urls", "checked_at", *(GATE_FIELDS if moved else ())]
            row.save(update_fields=None if row.pk is None else owned)
            if before != row.state:
                events.append(("instance.state", row, {"key": row.issue_key, "n": row.n, "from": before, "to": row.state}))
        for row in rows.values():
            if row.pk in wiping:
                continue
            # Kept as gone (JSW-26): its runs, landings and ops stay with it, read-only.
            row.state, row.retired_at, row.urls, row.conflicts = "gone", now, {}, []
            row.save(update_fields=["state", "retired_at", "urls", "conflicts"])
            events.append(("instance.gone", row, {"key": row.issue_key, "n": row.n, "path": row.worktree_path}))
        project.instances_synced_at = now
        project.save(update_fields=["instances_synced_at"])
        for type_, subject, payload in events:
            emit(type_, subject, payload)
    gates = read_approved_gates(project)
    from .conflicts import check_project
    from .resources import sync_project_resources  # its check compares against every project's conf

    merge = check_project(project)
    resources = sync_project_resources(project)
    if answered:
        with transaction.atomic():
            emit("instances.refreshed", project, {"instances": len(seen), "changed": len(events)})
    return {"instances": len(seen), "running": sum(s.state == "running" for s in seen), "changed": len(events),
            "gates": gates, "merge": merge, "resource_fails": resources["fails"]}


def read_approved_gates(project: Project) -> dict:
    """``repos.sh gate`` for each live instance whose issue is approved and not known merged (JSW-27), kept on it as
    the merge check keeps it (``landing.remember_gate``): an issue merged by hand on GitHub then shows merged after the
    next sync, without anyone opening its merge row. Approved: the machine's kept answer asks the user to merge
    (``machine.waits_for_merge``; JSW-92, review run 571: never the app's own rule from its runs). Only those, because
    the gate calls GitHub; never one a live landing is reading itself. ``{read, failed}``."""
    from .landing import LIVE, LandingError, merged_by_gate, read_gate, remember_gate
    from .machine import answer_of, waits_for_merge

    done = {"read": 0, "failed": 0}
    landing = set(project.landings.filter(status__in=LIVE).values_list("worktree_path", flat=True))
    for row in (Instance.objects.filter(project=project, kind="issue").exclude(state__in=(*Instance.RETIRED, "stale"))
                .exclude(branch="")):
        if row.worktree_path in landing or not os.path.isdir(row.worktree_path):
            continue
        if not row.issue_key or not waits_for_merge(answer_of(project, row.issue_key)) or merged_by_gate(row):
            continue
        try:
            gate = read_gate(row.worktree_path, row.branch)
        except LandingError:
            done["failed"] += 1  # read again at the next sync; the merge check says why when the row is opened
            continue
        remember_gate(row.pk, gate)
        done["read"] += 1
    return done


def request_refresh(project: Project, *, by: str) -> bool:
    """Ask for the project's instances to be read again; False when a refresh is already waiting."""
    with transaction.atomic():
        row = Project.objects.select_for_update().get(pk=project.pk)
        if refreshing(row):
            return False
        row.instances_requested_at = timezone.now()
        row.save(update_fields=["instances_requested_at"])
        emit("instances.refresh_requested", row, {"by": by})
    project.instances_requested_at = row.instances_requested_at
    return True


def refreshing(project: Project) -> bool:
    """A refresh was asked for and hasn't been done since. One never run is liveness's to give up
    (``liveness.refresh_lost``, JSW-68): it drops the request, and a new one may be asked."""
    asked = project.instances_requested_at
    return asked is not None and (project.instances_synced_at is None or project.instances_synced_at < asked)
