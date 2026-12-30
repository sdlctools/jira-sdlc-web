"""Start, stop, tear down and wipe an instance from the Instances tab (docs/onboarding.md §6.2; slice 5b, JSW-7; wipe JSW-14).

Adapted from ControlFreak's ``pipeline/instance_ops.py`` (controlfreak@6c535e6): one op per run, an
environment built from an allow-list, the op's own log, the URLs from the last line.

| action | runs, in the instance's checkout |
| -- | -- |
| ``start`` | ``./stack start --instance auto --kind issue`` (``--kind job`` for a job's environment; a playground's own N, ``--instance N``): the N the worktree holds, or the lowest free one of its kind's range, which ./stack records (stack contract 4, JSW-133; a refusal is the op's reason: a full range, several Ns held) |
| ``stop`` | ``./stack stop --instance N`` |
| ``teardown`` | ``./stack teardown --instance N`` (the contract refuses, exit 3, while a service runs); it frees N |
| ``wipe`` | ``repos.sh remove-check`` in the worktree, which must read ``safe=yes`` (else nothing is touched); the teardown (when the worktree has a stack and holds N); ``git worktree remove --force`` and ``git branch -D <issue branch>`` in the main checkout; the instance home removed. Never the remote branch |
| ``make`` | a job's dedicated environment (JSW-101, ``core.jobs``): ``git worktree add -b job/<id> <worktree> origin/<base>`` in the main checkout (the branch alone when it exists: a make again after a failure), ``git submodule update --init --recursive`` in it when it has members, and for an ``instance`` environment ``./stack start --instance auto --kind job``; or a playground (JSW-122, ``make_playground``): ``repos.sh playground <name>`` in the main checkout, which runs ``./stack clone`` and starts the instance |

**A playground** (an ``Instance`` of kind ``playground``, JSW-122, ``core.playgrounds``): made by New playground, started
and stopped as any instance, and discarded by a wipe that runs no ``remove-check`` (nothing of a playground is pushed, so
it would refuse always): the API asks for ``confirm: true`` instead, once the UI has shown what goes. When the project's
``./stack`` follows the stack contract 4, the main checkout's ``./stack discard <name> --confirm`` does the
removal (its instance stopped and torn down, the worktree, ``playground/<name>`` in every repo), and the wipe then removes
the home; otherwise it stops every service first (a Discard works on a running playground), then tears down,
removes the worktree and deletes ``playground/<name>`` in the main checkout: only for a project with no ``./stack``;
one under an older contract is refused (regenerate it with the stack plugin's /stack:build). The confirm alone holds only while every repo is still on
``playground/<name>``, else ``remove-check`` runs as for any worktree (``repos.sh to-issue`` renamed it: an issue's work).
A make cut off leaves the row pending: its Discard takes the worktree it left (``adopt_leftover``) and removes it in
full. A playground never made (its make refused, or nothing left) is retired by ``wipe_unmade``.

**A job's environment** (an ``Instance`` of kind ``job``, JSW-101): made by ``make`` at the job's start, stopped when the
job ends (``core.jobs.release_environment``), wiped once it has ended, by the user or the lead under its away Wipe box or
the user's wipe grant (``core.jobs.refusal``, on this tab's endpoint too). Its wipe runs ``remove-check`` as any
worktree's, so uncommitted or unpushed work is never removed; it stops every service before the teardown (a partly
started instance), deletes its own branch, ``job/<id>``, and retires a row whose worktree was never made
(``wipe_unmade``). Its make's end moves the job on (``core.jobs.env_op_ended``). The instances sync never reads it (it
reads issue worktrees): the op's own read after it keeps its row current.

**N is the worktree's own** (JSW-31): the row's ``n`` is what ``./stack status --instance auto`` read, and a stop,
teardown or wipe first checks that N's ``owner`` file (./stack's record, stack contract 4) still names the row's
worktree, refusing otherwise; nothing here computes N from the issue key, which two keys can share.

**A landed issue's stop** (backlog item 181, ``core.landed_stops``) is asked for by the app itself (``LANDED_BY``): the
op's ``reason`` is ``landed``, and it doesn't run when the worktree got busy since it was queued.

The checkout is the worktree; a stale instance's (its worktree gone) is the main checkout, whose
stack acts on N alike. Which actions an instance allows is ``refusal``; the human confirms a
teardown or a wipe in the UI (D3: teardown stays a human decision).

**A wipe** removes the instance for good, once its issue is done. ``remove-check`` (the plugin's
own test, JSW-14) is its gate: nothing uncommitted, and every commit on a branch the removal loses
is on a remote or covered by a merged PR, so the branch can go too; it runs first, so a refused
wipe has changed nothing. A wipe is refused while a service runs or a skill run holds the
worktree, and no skill run starts in it while a wipe is live. Its log is in the app's data dir
(``<JSW_DATA_ROOT>/instance-ops/``), since the home goes with it; a step after the worktree's
removal that can't finish (the branch, the home) is logged and named in the op's ``left``, and the
row is kept, ``wiped`` (JSW-26): its ops, runs and landings stay with it, read-only, and every action on it is
refused (``Instance.retired_refusal``), as on a ``gone`` one.

**What runs, and with what.** The stack gets ``instances.stack_env`` only (never the Dagster
process's database credentials, Django secrets or tokens), in its own process group, killed on
its action's timeout. Services the stack starts detach themselves (the contract), so they outlive
the op. No ``STACK_INSTANCE_HOME``/``STACK_MAIN_CHECKOUT``: the contract's default home, which the executor uses too.

**Committed scripts only** (ControlFreak's SEC-016): a start is refused while ``stack`` or
``stack.d/`` differ from the worktree's commit, so what runs is what a PR would show.

**The log.** ``<home>/logs/jsw-<action>-<YYYYmmdd-HHMMSS>Z.log`` (the time in UTC, hence the
``Z``; ``-2``, ``-3``, … after it on a clash), created ``0600`` (never through a symlink), stdout
and stderr together. Afterwards the values of secret-named keys
(``*PASSWORD*``, ``*SECRET*``, ``*TOKEN*``, ``*_KEY``) in the env files the stack keeps in the home
are replaced with ``***``. The app never reads the project's ``.jst/…local.env``.

After the commands, the instance is read again (``instances.read_instance``) so the tab shows
what ``./stack status`` says now. Every status change emits an event (``instance_op.*``).

**Heartbeats** (JSW-19): a running op beats every ``HEARTBEAT_S`` through every step, the
``./stack`` action, the git and ``rm -r <home>`` steps (``worker_proc.beating``) and the read after
it, so ``core.liveness`` takes one that stopped beating for lost (its rule, also swept every
minute) and the instance's buttons come back.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import instance_guard, instances, liveness
from .events import emit
from .git_fetch import fetch_again
from .instances import (contract_stack, has_stack, held_by, home_of, issue_key_of, owner_of, read_instance,
                        request_refresh, resources_conf, stack_env)
from .models import Instance, InstanceOp
from .worker_proc import beating, run_in_group

ACTIONS = ("make", "start", "stop", "teardown", "wipe")
UI_ACTIONS = ("start", "stop", "teardown", "wipe")  # what the Instances tab asks for: a make is its job's (JSW-101)
TIMEOUT_S = {"start": 900, "stop": 300, "teardown": 600, "wipe": 600, "make": 900}
# A make's git steps: the fetch and the members' first clone (over SSH) can take a while; each beats while it waits.
MAKE_STEP_TIMEOUT_S = 600
GIT_ENV_EXTRA = ("SSH_AUTH_SOCK", "SSH_AGENT_PID")  # git over SSH (the members' remotes), nothing else of the worker's
# Each git or repos.sh step of a wipe (it beats while it waits, like every step of an op).
WIPE_STEP_TIMEOUT_S = 90
# The wipe's last step, ``rm -r <home>`` (the home is the contract's own, an absolute path): a
# subprocess, so it beats while it runs (JSW-22); what it can't remove is named in ``left``.
REMOVE_HOME = ("rm", "-r")
REMOVE_HOME_TIMEOUT_S = 300
HEARTBEAT_S = liveness.HEARTBEAT_S
LANDED_BY = "app: landed"  # who asked for a landed issue's stop (core.landed_stops): no user's name has a space
TAIL_BYTES = 256 * 1024
LOG_READ_BYTES = 64 * 1024
STEP_FAILED_RE = re.compile(r"^::step-failed::(.+?)(?: \(exit \d+\))?\s*$", re.M)
OLD_STACK = "this project's ./stack isn't under the stack contract 4: move it with the stack plugin's /stack:survey (contract 3), or regenerate it with /stack:build"
# ./stack discard's last stdout line (stack contract 4, the contract stack-main-verbs).
DISCARDED_RE = re.compile(r'^\{"discarded": \{.*\}\}\s*$', re.M)
SECRET_KEY_RE = re.compile(r"PASSWORD|SECRET|TOKEN|_KEY$|^KEY$|CREDENTIAL|PRIVATE", re.I)
ENV_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


class OpRefused(Exception):
    pass


class OpError(Exception):
    """The op can't go on; the message is its reason."""

    def __init__(self, message, **fields):
        super().__init__(message)
        self.fields = fields


# --- what an instance allows ---------------------------------------------------------------------


def checkout_for(instance: Instance) -> str:
    """Where the stack runs for ``instance``: its worktree, else (stale) the main checkout; "" when neither has one."""
    if os.path.isdir(instance.worktree_path) and has_stack(instance.worktree_path):
        return instance.worktree_path
    if instance.state == "stale" and has_stack(instance.project.repo_path):
        return instance.project.repo_path
    return ""


def _guard_refusal(instance: Instance, action: str) -> str:
    return instance_guard.refusal(f"{action} an instance", key=instance.issue_key,
                                  path=f"/projects/{instance.project.slug}/instances")


def refusal(instance: Instance, action: str) -> str:
    """Why ``action`` can't be asked for now ("" when it can)."""
    if action not in ACTIONS:
        return f"unknown action {action!r}"
    if instance.retired:  # first: nothing below reads a kept row's (missing) worktree
        return instance.retired_refusal
    if reason := _guard_refusal(instance, action):  # an instance runs no ./stack (JSW-126)
        return reason
    if action == "make":
        if instance.kind == "playground":  # JSW-122: New playground's, once
            from .playgrounds import made

            return "its worktree is made already" if made(instance) else ""
        return "" if instance.kind == "job" else "only a job's environment or a playground is made here (JSW-101)"
    if action == "wipe":
        return wipe_refusal(instance)
    if instance.kind == "playground" and instance.worktree_path.startswith("pending:"):
        return "its worktree isn't made yet"
    if instance.n is None and action != "start":
        return "no instance yet: start takes one"
    if not checkout_for(instance):
        return "this worktree has no ./stack (its branch predates the project's stack)"
    if action == "start" and not contract_stack(checkout_for(instance)):
        return "this worktree's ./stack isn't under the stack contract 4: move it with the stack plugin's /stack:survey (contract 3), or regenerate it with /stack:build"
    if action == "start" and instance.kind == "playground" and instance.n is None:
        return "this playground holds no instance: discard it and make it again"
    if action == "start" and instance.state == "stale":
        return "its worktree is gone: tear it down"
    if action == "teardown" and instance.state == "running":
        return "stop it first: teardown refuses while a service runs"
    return ""


def wipe_refusal(instance: Instance) -> str:
    from .setup_runs import HOLDS_WORKTREE, JOB_KINDS

    if instance.retired:
        return instance.retired_refusal
    if instance.kind == "job":  # JSW-101: a job's environment goes once its job has ended
        from .jobs import ENDED_STATES
        from .models import Job

        job = Job.objects.filter(env=instance).first()
        if job is not None and job.state not in ENDED_STATES:
            return f"job {job.pk} is {job.state}: its environment is wiped once it has ended"
        if not os.path.isdir(instance.worktree_path):
            return ""  # never made (a make that failed early): the wipe retires the row, and a branch with nothing in it
    if instance.kind == "playground" and not os.path.isdir(instance.worktree_path):
        if (live := live_op(instance)) is not None and live.action == "make":
            return "it is being made: discard it once its make has ended"
        return ""  # never made (repos.sh playground refused, nothing made), or removed outside the app: the row retires
    if instance.state == "stale":
        return "its worktree is gone: tear it down"
    if instance.state == "running" and instance.kind != "playground":  # a Discard stops every service itself
        return "stop it first: a wipe tears the instance down"
    if not os.path.isdir(instance.worktree_path):
        return "its worktree is gone"
    if os.path.realpath(instance.worktree_path) == os.path.realpath(instance.project.repo_path):
        return "this is the main checkout"
    busy = instance.project.runs.filter(liveness.BUSY, kind__in=(*HOLDS_WORKTREE, *JOB_KINDS),
                                        checkout_path=instance.worktree_path).first()
    if busy is not None:
        return f"a {busy.get_kind_display()} run is {liveness.standing(busy)} in this worktree (run {busy.pk})"
    from .merge_screen import open_session_refusal

    return open_session_refusal(instance)  # a merge open on the merge screen (JSW-34)


def live_op(instance: Instance) -> InstanceOp | None:
    return instance.ops.filter(status__in=["queued", "running"]).order_by("-created").first()


def reason_of(op: InstanceOp) -> str:
    """Why the app itself asked for the op: ``landed`` (``core.landed_stops``), "" for anybody else's."""
    return "landed" if op.requested_by == LANDED_BY else ""


def note_held(op_ids: list[int]) -> int:
    """The sensor found Dagster holding these ops' runs (JSW-18): their queued clock restarts."""
    return liveness.note_held(InstanceOp, op_ids)


def queue_op(instance: Instance, action: str, *, by: str, anyway: bool = False) -> InstanceOp:
    """A new queued op, or :class:`OpRefused` (the action not allowed now, another op live; a playground's Discard while
    a lead's linked subagent works in it, unless ``anyway``: ``core.playground_agents``)."""
    held = ""
    if action == "wipe" and instance.kind == "playground" and anyway is not True:
        from .playground_agents import refusal as agents_refusal

        held = agents_refusal(instance)  # it reads files: before the transaction
    with transaction.atomic():
        instance = Instance.objects.select_for_update(of=("self",)).select_related("project").get(pk=instance.pk)
        liveness.expire(instance.ops.all())  # a lost op (core.liveness) never blocks the next one
        if action in ACTIONS:  # 403 (JSW-126); refusal() says it too
            instance_guard.refuse(f"{action} an instance", key=instance.issue_key,
                                  path=f"/projects/{instance.project.slug}/instances")
        if (live := live_op(instance)) is not None:
            raise OpRefused(f"a {live.action} is already {live.status}")
        if reason := refusal(instance, action) or held:
            raise OpRefused(reason)
        op = InstanceOp.objects.create(instance=instance, action=action, requested_by=by[:40],
                                       prior_state=instance.state)
        emit("instance_op.queued", op, {"action": action, "key": instance.issue_key, "n": instance.n, "by": by,
                                        **({"reason": reason_of(op)} if reason_of(op) else {})})
    return op


# --- running it --------------------------------------------------------------------------------


def stack_changes(checkout: str) -> list[str] | None:
    """Files of ``stack`` and ``stack.d/`` that differ from the checkout's commit (changed, staged,
    deleted or new); ``None`` when git can't tell. Read-only: no external diff or textconv runs."""
    result = subprocess.run(
        ["git", "--literal-pathspecs", "-C", checkout, "status", "--porcelain", "-z", "--untracked-files=all",
         "--", "stack", "stack.d"],
        capture_output=True, text=True, env={**stack_env(), "GIT_CONFIG_NOSYSTEM": "1", "GIT_OPTIONAL_LOCKS": "0"},
    )
    if result.returncode != 0:
        return None
    return [entry[3:] for entry in result.stdout.split("\0") if len(entry) > 3]


def _private_dir(path: Path, what: str) -> None:
    """Create ``path`` ``0700`` when missing; refuse a symlink or a non-directory (``lstat``, never followed)."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
        mode = os.lstat(path).st_mode
    if stat.S_ISLNK(mode):
        raise OpError(f"{what} is a symlink: {path}")
    if not stat.S_ISDIR(mode):
        raise OpError(f"{what} is not a directory: {path}")


def open_log(home: str, action: str) -> tuple[int, Path]:
    if not home:
        raise OpError("the instance has no home (no NAME_PREFIX in its resources.conf)")
    logs = Path(home) / "logs"
    _private_dir(Path(home), "the instance home")
    return _new_log(logs, f"jsw-{action}")


def _new_log(logs: Path, name: str) -> tuple[int, Path]:
    _private_dir(logs, "the logs directory")
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%SZ")  # UTC, and says so: never the process TZ
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    for n in range(1, 100):
        path = logs / f"{name}-{stamp}{'' if n == 1 else f'-{n}'}.log"
        try:
            return os.open(path, flags, 0o600), path
        except FileExistsError:
            continue
    raise OpError(f"no free log file name in {logs}")


def secret_values(home: str) -> list[str]:
    """Values of secret-named keys in the env files the stack keeps in the instance home."""
    values = set()
    try:
        entries = [e for e in os.scandir(home) if e.is_file(follow_symlinks=False)
                   and (e.name.endswith(".env") or e.name in ("env", ".env") or e.name.startswith(".env."))]
    except OSError:
        return []
    for entry in entries:
        try:
            text = Path(entry.path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if (m := ENV_LINE_RE.match(line)) and SECRET_KEY_RE.search(m.group(1)):
                value = m.group(2).strip().strip("'\"")
                if len(value) >= 6:
                    values.add(value)
    return sorted(values, key=len, reverse=True)


def scrub_log(path: Path, home: str, secrets: list[str] | None = None) -> None:
    secrets = secret_values(home) if secrets is None else secrets
    if not secrets:
        return
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    scrubbed = text
    for secret in secrets:
        scrubbed = scrubbed.replace(secret, "***")
    if scrubbed != text:
        path.write_text(scrubbed, encoding="utf-8")


def read_tail(path: Path, size: int = TAIL_BYTES) -> str:
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        fh.seek(max(0, fh.tell() - size))
        return fh.read().decode("utf-8", errors="replace")


def parse_urls(output: str) -> dict:
    """The ``urls`` of the last line that parses as ``{"instance": N, "urls": {...}}`` (a start's, stack contract 4; a
    project hook's ``{"urls": …}`` too): only label → http(s) URL pairs.

    The plugin's contract: ``contract: stack-verbs`` in the stack plugin's contract.md, its cases in
    ``skills/_shared/contracts/stack-verbs.txt`` (``core/tests/test_contracts.py``).
    """
    for line in reversed(output.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("urls"), dict):
            return {str(k): v for k, v in data["urls"].items()
                    if isinstance(v, str) and re.match(r"^https?://[^\s]+$", v)}
    return {}


def parse_start_instance(output: str) -> int | None:
    """The N of a start's last ``{"instance": N, "urls": {...}}`` line (stack contract 4: ``--instance auto`` names the N
    it took there), None when there is none.

    The plugin's contract: ``contract: stack-verbs`` in the stack plugin's contract.md, its cases in
    ``skills/_shared/contracts/stack-verbs.txt`` (``core/tests/test_contracts.py``).
    """
    for line in reversed(output.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("urls"), dict):
            n = data.get("instance")
            return n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else None
    return None


def unsafe_rows(out: str) -> list[str]:
    """``repos.sh remove-check``'s rows that aren't ``ok`` (TSV ``repo result detail`` after its header), each as one
    line: the wipe's refusal. Its ``safe=yes`` is exit 0. The plugin's contract: ``contract: repos-remove-check`` in
    ``repos.sh``, its cases in ``skills/_shared/contracts/repos-remove-check.txt``."""
    return [line.replace("\t", " ") for line in out.splitlines()[1:]
            if line.count("\t") == 2 and line.split("\t")[1] != "ok"]


def failed_step(output: str) -> str:
    """The step a failed ``./stack`` op stopped at: its last ``::step-failed::<step> (exit N)`` line.

    The plugin's contract: ``contract: stack-verbs`` in stack/contract.md, its cases in
    ``skills/_shared/contracts/stack-verbs.txt`` (``core/tests/test_contracts.py``).
    """
    found = STEP_FAILED_RE.findall(output)
    return found[-1].strip()[:300] if found else ""


def not_done(output: str) -> str:
    """Why the step a failed ``./stack`` op stopped at did: its own ``NOT DONE: <what>: <recipe>`` lines (an earlier
    step's are only notices), on one line; "" when it printed none. The plugin's contract: ``stack-verbs``, as
    ``failed_step``'s."""
    said: list[str] = []
    for line in map(str.strip, output.splitlines()):
        if line.startswith("::step::"):
            said = []
        elif line.startswith("NOT DONE:"):
            said.append(line)
    return "; ".join(said)[:600]


def claim_refusal(instance: Instance, checkout: str, conf: str, n: int) -> str:
    """Why N isn't the row's own now ("" when it is): its ``owner`` file must name the row's worktree (JSW-31; stack
    contract 3: the file is ./stack's one record)."""
    owner, problem = owner_of(conf, n)
    if problem:
        return f"can't read N={n}'s owner: {problem}"
    if not owner:
        return f"N={n} isn't held any more: refresh the instances"
    if os.path.realpath(owner) != os.path.realpath(instance.worktree_path):
        return f"N={n} is held by {owner}, not by this worktree: nothing was done"
    return ""


def start_target(instance: Instance) -> list[str]:
    """``./stack start``'s instance arguments for ``instance`` (stack contract 4): a playground's own N (``./stack
    clone`` recorded it); any other worktree ``--instance auto`` with its kind, so ./stack takes the lowest free N of
    the kind's range, or the one the worktree holds already."""
    if instance.kind == "playground":
        return ["--instance", str(instance.n)]
    return ["--instance", "auto", "--kind", "job" if instance.kind == "job" else "issue"]


def execute(op: InstanceOp) -> dict:
    """Run the op's commands; its finish fields, or :class:`OpError`."""
    instance, action = op.instance, op.action
    if reason := refusal(instance, action):
        raise OpError(reason)
    if reason_of(op) == "landed":  # queued a moment ago: a run may have taken the worktree since
        from .landed_stops import busy

        if used := busy(instance):
            raise OpError(f"left running: {used}. The app asks again once that has ended")
    if action == "wipe":
        return wipe(op)
    if action == "make":
        return make_playground(op) if instance.kind == "playground" else make(op)
    checkout = checkout_for(instance)
    conf = resources_conf(checkout, instance.project.repo_path)
    target = ["--instance", str(instance.n)]
    home = instance.home
    if action != "start" and (reason := claim_refusal(instance, checkout, conf, instance.n)):
        raise OpError(reason)
    if action == "start":
        changed = stack_changes(checkout)
        if changed is None:
            raise OpError(f"can't read the worktree's state: {checkout}")
        if changed:
            shown = ", ".join(changed[:5]) + (f" and {len(changed) - 5} more" if len(changed) > 5 else "")
            raise OpError(f"the stack's files differ from the worktree's commit ({shown}): only committed scripts run; "
                          f"commit them, or discard with git -C {checkout} restore --staged --worktree -- stack stack.d")
        target = start_target(instance)
        # The N the worktree holds now, if any (./stack's record): its home holds the log; a first start's N is
        # ./stack's to take, so its log goes in the app's data dir.
        held = held_by(conf, instance.worktree_path)
        home = home_of(conf, held[0]) if len(held) == 1 else ""
    if home:
        fd, log_path = open_log(home, action)
    else:
        label = instance.issue_key or f"instance-{instance.pk}"
        fd, log_path = _new_log(Path(settings.JSW_DATA_ROOT) / "instance-ops",
                                f"{instance.project.slug}-{label}-{action}")

    with os.fdopen(fd, "wb") as log:
        result = run_in_group(
            [str(Path(checkout) / "stack"), action, *target],
            timeout_s=TIMEOUT_S[action], heartbeat=_heartbeat(op), heartbeat_s=HEARTBEAT_S,
            cwd=checkout, env=stack_env(), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        )
    output = read_tail(log_path)  # the URLs are read before scrubbing: they are what the stack shows
    if action == "start" and not home and (taken := parse_start_instance(output)) is not None:
        home = home_of(conf, taken)
    scrub_log(log_path, home)
    fields = {"log_path": str(log_path), "exit_code": result.exit_code, "failed_step": failed_step(output)}
    if result.timed_out:
        raise OpError(f"./stack {action} timed out after {TIMEOUT_S[action]} s", **fields)
    if result.stopped:
        raise OpError(f"./stack {action} stopped: the op ended elsewhere", **fields)
    if result.exit_code != 0:
        why = {3: " (a service still runs, or N is another checkout's)",
               2: " (refused: a full range, a bad --instance or environment)"}.get(result.exit_code, "")
        step = f" at “{fields['failed_step']}”" if fields["failed_step"] else ""
        said = ([line[len("refused: "):].strip() for line in output.splitlines() if line.startswith("refused: ")]
                or [not_done(output)])[-1]
        raise OpError(f"./stack {action} exited {result.exit_code}{why}{step}{': ' + said[:600] if said else ''}",
                      **fields)
    return {**fields, "urls": parse_urls(output) if action == "start" else {}}


def _heartbeat(op: InstanceOp):
    return liveness.beat(InstanceOp, op.pk)


def op_label(instance: Instance) -> str:
    """A log's name for ``instance``: the issue's key, a job environment's ``job-<id>``, a playground's
    ``playground-<name>``."""
    if instance.issue_key:
        return instance.issue_key
    if instance.kind == "playground":
        from .playgrounds import name_of

        return f"playground-{name_of(instance)}"
    from .models import Job

    job = Job.objects.filter(env=instance).first()
    return f"job-{job.pk}" if job is not None else f"instance-{instance.pk}"


def _git_env() -> dict:
    env = {**stack_env(), **{k: os.environ[k] for k in GIT_ENV_EXTRA if os.environ.get(k)}}
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def make(op: InstanceOp) -> dict:
    """A job's dedicated environment (JSW-101): its worktree on ``job/<id>`` from the project's base, the members
    checked out at their recorded commits, and for an ``instance`` environment the start (the module's table). A
    worktree already there (a make again) is checked to be this branch's worktree of the main checkout, and kept."""
    from .models import Job
    from .stack_branches import BranchesError, branches_of
    from .worker_proc import communicate

    instance = op.instance
    project, wt, branch, main = instance.project, instance.worktree_path, instance.branch, instance.project.repo_path
    job = Job.objects.filter(env=instance).first()
    if job is None:
        raise OpError("no job holds this environment")
    beat = _heartbeat(op)
    fd, log_path = _new_log(Path(settings.JSW_DATA_ROOT) / "instance-ops", f"{project.slug}-job-{job.pk}-make")
    fields: dict = {"log_path": str(log_path)}
    with os.fdopen(fd, "wb") as log:
        def say(text: str) -> None:
            log.write(text.encode("utf-8", errors="replace"))
            log.flush()

        def git(*args: str, cwd: str = main, timeout: int = MAKE_STEP_TIMEOUT_S) -> tuple[int | None, str]:
            argv = ["git", "-c", "core.fsmonitor=false", "-C", cwd, *args]
            say(f"$ {' '.join(argv)}\n")
            try:
                done = communicate(argv, timeout_s=timeout, cwd=cwd, env=_git_env(), stdin=subprocess.DEVNULL,
                                   text=True, errors="replace")
                code, out = done.returncode, (done.stdout or "") + (done.stderr or "")
            except subprocess.TimeoutExpired:
                code, out = None, f"(timed out after {timeout} s)\n"
            except OSError as exc:
                code, out = 127, f"{exc}\n"
            say(out)
            beat()
            return code, out.strip()

        if os.path.isdir(wt):
            code, out = git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=wt)
            if code != 0 or os.path.realpath(out) != os.path.realpath(Path(main) / ".git"):
                raise OpError(f"{wt} exists and isn't a worktree of the main checkout {main}", **fields)
            code, out = git("branch", "--show-current", cwd=wt)
            if out != branch:
                raise OpError(f"{wt} is on {out or 'no branch'}, not {branch}", **fields)
            say(f"{wt} is made already: kept\n")
        else:
            try:
                base = branches_of(main).base  # the project's stack.d/stack.conf (JSW-148, JSW-151): no default
            except BranchesError as exc:
                raise OpError(f"the project has no base branch: {exc}", **fields) from exc
            fetched, _ = fetch_again(lambda: git("fetch", "--no-tags", "origin",
                                                 f"+refs/heads/{base}:refs/remotes/origin/{base}"), lambda r: r[1])
            start = f"origin/{base}" if git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{base}")[0] == 0 \
                else base
            if fetched != 0:
                say(f"the fetch failed: {start} as last fetched\n")
            Path(wt).parent.mkdir(parents=True, exist_ok=True)
            exists = git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")[0] == 0
            code, out = git("worktree", "add", wt, branch) if exists else git("worktree", "add", "-b", branch, wt, start)
            if code != 0:
                raise OpError(f"git worktree add failed: {out[-300:] or f'exit {code}'}", **fields)
        if (Path(wt) / ".gitmodules").is_file():
            code, out = git("submodule", "update", "--init", "--recursive", cwd=wt)
            if code != 0:
                raise OpError(f"git submodule update failed: {out[-300:] or f'exit {code}'}", **fields)
        if job.environment != "instance":
            say("made: a worktree\n")
            return fields
        if not has_stack(wt):
            raise OpError(f"{wt} has no ./stack: an instance needs one", **fields)
        if not contract_stack(wt):
            raise OpError(f"{wt}'s ./stack isn't under the stack contract 4: move it with the stack plugin's "
                          f"/stack:survey (contract 3), or regenerate it with /stack:build", **fields)
        conf = resources_conf(wt, main)
        # ./stack takes the job's N itself (stack contract 4): the lowest free one of JOB_RANGE, or the one it holds.
        say("$ ./stack start --instance auto --kind job\n")
        result = run_in_group(
            [str(Path(wt) / "stack"), "start", "--instance", "auto", "--kind", "job"],
            timeout_s=TIMEOUT_S["start"], heartbeat=beat, heartbeat_s=HEARTBEAT_S,
            cwd=wt, env=stack_env(), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        )
    output = read_tail(log_path)
    taken = parse_start_instance(output)
    held = held_by(conf, wt)
    n = taken if taken is not None else (held[0] if len(held) == 1 else None)
    scrub_log(log_path, home_of(conf, n) if n is not None else "")
    fields.update(exit_code=result.exit_code, failed_step=failed_step(output))
    if result.timed_out or result.stopped or result.exit_code != 0:
        why = ("timed out" if result.timed_out else "stopped: the op ended elsewhere" if result.stopped
               else f"exited {result.exit_code}")
        step = f" at “{fields['failed_step']}”" if fields["failed_step"] else ""
        said = not_done(output)
        raise OpError(f"./stack start {why}{step}{': ' + said if said else ''}", **fields)
    return {**fields, "urls": parse_urls(output)}


def make_playground(op: InstanceOp) -> dict:
    """A playground (JSW-122, ``core.playgrounds``): ``repos.sh playground <name>`` in the main checkout (with a stack
    under the contract 4: ``./stack clone``, which makes the worktree and ``playground/<name>`` in every repo and records
    its instance, then ``./stack start --instance N``, JSW-133; a project with no stack: git, then its bootstrap), the
    row's path then the one it printed, the start's URLs the op's. A refusal (exit 1) made nothing; a make that isn't
    ready (exit 3: the start failed) leaves its worktree, which Discard removes, and Start tries again. One cut off (a
    timeout, an exit the contract doesn't name) may have left a worktree before it could say where: the row takes it
    (``leftover_worktree``), so the sync reads it and a Discard removes it in full. Whatever the end, the log is
    scrubbed with the instance's home, the start's output in it."""
    from .playgrounds import PLAYGROUND_TIMEOUT_S, leftover_worktree, name_of, parse_playground
    from .worker_proc import communicate

    instance = op.instance
    project, main, name = instance.project, instance.project.repo_path, name_of(instance)
    beat = _heartbeat(op)
    fd, log_path = _new_log(Path(settings.JSW_DATA_ROOT) / "instance-ops", f"{project.slug}-playground-{name}-make")
    fields: dict = {"log_path": str(log_path)}
    home = ""
    try:
        with os.fdopen(fd, "wb") as log:
            def say(text: str) -> None:
                log.write(text.encode("utf-8", errors="replace"))
                log.flush()

            argv = ["bash", str(settings.JSW_REPOS_SH), "playground", name]
            say(f"$ {' '.join(argv)}\n")
            try:
                done = communicate(argv, timeout_s=PLAYGROUND_TIMEOUT_S, cwd=main, env=_git_env(),
                                   stdin=subprocess.DEVNULL, text=True, errors="replace")
                code, out, err = done.returncode, done.stdout or "", done.stderr or ""
            except subprocess.TimeoutExpired:
                code, out, err = None, "", f"(timed out after {PLAYGROUND_TIMEOUT_S} s)\n"
            except OSError as exc:
                code, out, err = 127, "", f"{exc}\n"
            say(err + out)
            beat()
            got = parse_playground(out)
            fields["exit_code"] = code
            if got["worktree"] and code in (0, 3):  # made: the row is where the plugin put it
                instance.worktree_path = got["worktree"]
                instance.save(update_fields=["worktree_path"])
            elif code != 1:  # cut off, or an end the contract doesn't name: whatever it made before stays the row's
                left, error = leftover_worktree(instance)
                say(f"a worktree on {instance.branch}: {left or error or 'none'}\n")
                if left:
                    instance.worktree_path = left
                    instance.save(update_fields=["worktree_path"])
            if code is None:
                raise OpError(f"repos.sh playground timed out after {PLAYGROUND_TIMEOUT_S} s", **fields)
            if code == 1:
                raise OpError(f"repos.sh playground refused, nothing was made: {got['error'] or 'no reason given'}",
                              **fields)
            if code == 3:
                raise OpError(f"made, but not ready: {got['reason'] or 'no reason given'} (Discard removes it)",
                              **fields)
            if code != 0 or not got["worktree"]:
                said = (err.strip().splitlines() or [f"exit {code}"])[-1][:300]
                raise OpError(f"repos.sh playground failed: {said}", **fields)
            # repos.sh playground started the instance itself (stack contract 4: ./stack clone, then ./stack start
            # --instance N, JSW-133); its start's last line is its urls=.
            if got["instance"] is None:
                say("made: a worktree with no instance\n")
            return {**fields, "urls": got["urls"]}
    finally:
        # A failed make's log too (exit 3, a timeout): the bootstrap's output is in it, and the log endpoint serves it.
        if not home and os.path.isdir(instance.worktree_path):
            try:
                home = claimed_home(instance.worktree_path, main)
            except Exception:  # noqa: BLE001 - the op's own outcome is kept; the log is scrubbed with what is known
                home = ""
        if home:
            scrub_log(log_path, home)


def claimed_home(wt: str, main: str) -> str:
    """The home of the one instance ``wt`` holds (its ``owner`` file names it: ./stack's record, stack contract 4), ""
    when it holds none, several, or they can't be read."""
    conf = resources_conf(wt, main)
    held = held_by(conf, wt)
    return home_of(conf, held[0]) if len(held) == 1 else ""


def adopt_leftover(instance: Instance) -> bool:
    """A playground whose make never said where its worktree is (cut off: a lost op, a killed worker) takes the one it
    left (``playgrounds.leftover_worktree``), with its claim, so its Discard removes it in full; False when there is
    none. Never after a make the plugin refused (exit 1): that made nothing, and a worktree on that branch is someone
    else's (it is why the make refused). :class:`OpError` when git can't tell."""
    from .playgrounds import leftover_worktree

    make_op = instance.ops.filter(action="make").order_by("-created", "-pk").first()
    if make_op is not None and make_op.exit_code == 1:
        return False
    path, error = leftover_worktree(instance)
    if error:
        raise OpError(f"can't look for a worktree its make left: {error}; nothing was removed")
    if not path:
        return False
    seen = read_instance(instance.project, path, instance.branch, "")
    instance.worktree_path = path
    for name in ("n", "state", "owner", "home", "status_exit", "status_text"):
        setattr(instance, name, getattr(seen, name))
    instance.save(update_fields=["worktree_path", "n", "state", "owner", "home", "status_exit", "status_text"])
    return True


def removable_home(home: str, n: int | None) -> str:
    """Why ``home`` can't be removed ("" when it can): it must be the contract's own home for N,
    ``~/.local/state/<prefix>/i<N>``, a real directory (never through a symlink)."""
    if not home or n is None:
        return "no home"
    path = Path(home)
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return ""
    if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
        return f"{home} is not a directory"
    state = Path(os.path.expanduser("~")) / ".local" / "state"
    if path.name != f"i{n}" or os.path.realpath(path.parent.parent) != os.path.realpath(state):
        return f"{home} is not the contract's home for N={n} (~/.local/state/<prefix>/i{n})"
    return ""


def wipe(op: InstanceOp) -> dict:
    """Check, tear down (which frees N), then remove the worktree, its branch and the home (the module's table)."""
    instance = op.instance
    if instance.kind == "playground" and instance.worktree_path.startswith("pending:") and not adopt_leftover(instance):
        return wipe_unmade(op)
    project, wt, n = instance.project, instance.worktree_path, instance.n
    main = project.repo_path
    if instance.kind in ("job", "playground") and not os.path.isdir(wt):
        return wipe_unmade(op)
    code, out, err = instances._run(["git", "-C", wt, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                    wt, WIPE_STEP_TIMEOUT_S)
    if code != 0 or os.path.realpath(out.strip()) != os.path.realpath(Path(main) / ".git"):
        raise OpError(f"{wt} is not a worktree of the main checkout {main}: {(err or out).strip()[:300]}")
    code, out, _ = instances._run(["git", "-C", wt, "branch", "--show-current"], wt, WIPE_STEP_TIMEOUT_S)
    branch = out.strip() if code == 0 else ""
    home = instance.home
    secrets = secret_values(home) if home else []  # read before the teardown removes the env files
    beat = _heartbeat(op)
    label = op_label(instance) if instance.kind in ("job", "playground") else instance.issue_key or f"i{n}"
    fd, log_path = _new_log(Path(settings.JSW_DATA_ROOT) / "instance-ops", f"{project.slug}-{label}-wipe")
    fields: dict = {"log_path": str(log_path)}
    left: list[str] = []
    try:
        with os.fdopen(fd, "wb") as log:
            def say(text: str) -> None:
                log.write(text.encode("utf-8", errors="replace"))
                log.flush()

            def step(argv: list[str], cwd: str, timeout: int = WIPE_STEP_TIMEOUT_S) -> tuple[int | None, str, str]:
                say(f"$ {' '.join(argv)}\n")
                code, out, err = instances._run(argv, cwd, timeout)
                say(out + err + ("" if code is not None else f"(timed out after {timeout} s)\n"))
                beat()
                return code, out, err

            # Every worktree, a job's environment's too (the user's decision on JSW-101): nothing uncommitted or unpushed
            # is ever removed, the wipe refuses and says why. Not a playground's Discard (JSW-122): nothing of it is
            # ever pushed, so remove-check refuses it always; its gate is the confirm the API asks for, after the UI
            # has shown what goes (core.playgrounds.changes). Only while it is one: a repo that left playground/<name>
            # (repos.sh to-issue renamed it) holds an issue's work, which remove-check guards as any worktree's.
            moved: list[str] = []
            if instance.kind == "playground":
                from .playgrounds import left_repos

                moved, error = left_repos(instance)
                if error:
                    raise OpError(f"can't read which branch each repo is on, nothing was removed: {error}")
            # A playground's Discard, when the project's stack follows the stack contract 4: its own
            # ./stack discard --confirm in the main checkout stops and tears its instance down, removes the worktree and
            # playground/<name> in every repo (the confirm is the asker's, given after the UI showed what goes). A
            # ./stack under an older contract has no discard: refused, nothing removed (the project regenerates its
            # stack); the steps below are only for a project with no ./stack at all.
            if instance.kind == "playground" and not moved and has_stack(main) and not contract_stack(main):
                raise OpError(f"{OLD_STACK}, nothing was removed")
            if instance.kind == "playground" and not moved and contract_stack(main):
                from .playgrounds import name_of

                name = name_of(instance)
                say(f"a playground's discard: confirmed by its asker, remove-check not run\n"
                    f"$ ./stack discard {name} --confirm (the main checkout's)\n")
                log.flush()
                result = run_in_group(
                    [str(Path(main) / "stack"), "discard", name, "--confirm"],
                    timeout_s=TIMEOUT_S["stop"] + TIMEOUT_S["teardown"], heartbeat=beat, heartbeat_s=HEARTBEAT_S,
                    cwd=main, env={**stack_env(), "STACK_WORKTREES_DIR": os.path.dirname(wt)}, stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT,
                )
                output = read_tail(log_path)
                fields.update(exit_code=result.exit_code, failed_step=failed_step(output))
                if result.timed_out or result.stopped or result.exit_code != 0 or not DISCARDED_RE.search(output):
                    why = ("timed out" if result.timed_out else "stopped: the op ended elsewhere" if result.stopped
                           else f"exited {result.exit_code}")
                    said = ([line[len("refused: "):] for line in output.splitlines() if line.startswith("refused: ")]
                            or [""])[-1]
                    at = f" at “{fields['failed_step']}”" if fields["failed_step"] else ""
                    raise OpError(f"./stack discard {why}{at}{': ' + said if said else ''} (Discard tries again)")
            else:
                if instance.kind == "playground" and not moved:
                    code, out, err = 0, "", ""
                    say("a playground's discard: confirmed by its asker, remove-check not run\n")
                else:
                    if moved:
                        say(f"no longer only a playground ({'; '.join(moved)}): remove-check runs, as for any worktree\n")
                    code, out, err = step(["bash", str(settings.JSW_REPOS_SH), "remove-check"], wt)
                if code != 0:
                    said = ("; ".join(unsafe_rows(out)) or err.strip()[:300]
                            or ("timed out" if code is None else f"exit {code}"))
                    raise OpError(f"repos.sh remove-check: not safe to remove the worktree, nothing was removed: {said}")
                own = n  # the N this wipe tears down: the worktree's own only (JSW-31)
                # An N the worktree holds that the row doesn't name (a read that predates it, several held): never
                # removed under it. The owner files are ./stack's record; the row learns N at the next read.
                if n is None and (holds := held_by(resources_conf(wt, main), wt)):
                    raise OpError(f"the worktree holds N={', '.join(map(str, holds))}, which this row doesn't name: "
                                  f"refresh the instances, then stop and tear it down; nothing was removed")
                if n is not None and (reason := claim_refusal(instance, wt, resources_conf(wt, main), n)):
                    if "isn't held" not in reason:  # another checkout's N: never torn down from here
                        raise OpError(f"{reason} (wipe)")
                    say(f"N={n} isn't held any more: no teardown\n")
                    own = None
                if own is not None and has_stack(wt) and instance.kind in ("job", "playground"):
                    # A job's or a playground's instance may have started partly (a failed make, a service that died):
                    # every service is stopped first, or the teardown refuses (exit 3) while one still runs (JSW-101).
                    say(f"$ ./stack stop --instance {own}\n")
                    run_in_group([str(Path(wt) / "stack"), "stop", "--instance", str(own)], timeout_s=TIMEOUT_S["stop"],
                                 heartbeat=beat, heartbeat_s=HEARTBEAT_S, cwd=wt, env=stack_env(), stdin=subprocess.DEVNULL,
                                 stdout=log, stderr=subprocess.STDOUT)
                if own is not None and has_stack(wt):
                    say(f"$ ./stack teardown --instance {own}\n")
                    result = run_in_group(
                        [str(Path(wt) / "stack"), "teardown", "--instance", str(own)],
                        timeout_s=TIMEOUT_S["teardown"], heartbeat=beat, heartbeat_s=HEARTBEAT_S,
                        cwd=wt, env=stack_env(), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    )
                    fields["exit_code"] = result.exit_code
                    if result.timed_out or result.stopped or result.exit_code != 0:
                        why = ("timed out" if result.timed_out else "stopped: the op ended elsewhere" if result.stopped
                               else f"exited {result.exit_code}" + (" (a service still runs)" if result.exit_code == 3 else ""))
                        raise OpError(f"./stack teardown {why}: nothing was removed")
                code, _, err = step(["git", "-C", main, "worktree", "remove", "--force", wt], main)
                if code != 0:
                    raise OpError(f"git worktree remove failed: {err.strip()[:300] or f'exit {code}'}")
                own_branch = (instance.kind in ("job", "playground") and branch == instance.branch) or (
                    bool(instance.issue_key) and issue_key_of(project, branch, wt) == instance.issue_key)
                if branch and own_branch:
                    code, _, err = step(["git", "-C", main, "branch", "-D", branch], main)
                    if code != 0:
                        left.append(f"the branch {branch}: {err.strip()[:200] or f'exit {code}'}")
                elif branch:
                    left.append(f"the branch {branch}: not the issue's own, kept")
            if home:
                owner, unread = owner_of(resources_conf(main, main), n) if n is not None else ("", "")
                problem = removable_home(home, n) or unread or (f"N={n} is held again by {owner}" if owner else "")
                if problem:
                    left.append(f"the home {home}: {problem}")
                elif os.path.isdir(home):
                    # A step like the others (JSW-22): a large home takes a while, and the op beats meanwhile.
                    step([*REMOVE_HOME, home], main, REMOVE_HOME_TIMEOUT_S)
                    if os.path.exists(home):
                        left.append(f"the home {home}: could not be removed")
            say("".join(f"left: {item}\n" for item in left) + "wiped\n")
    except OpError as exc:
        exc.fields = {**fields, **exc.fields}
        raise
    finally:
        scrub_log(log_path, home, secrets)
    return {**fields, "left": left}


def wipe_unmade(op: InstanceOp) -> dict:
    """A job's environment whose worktree was never made (its make failed early, JSW-101), or a playground's (its make
    refused or never ran, JSW-122): its branch removed when it
    exists and holds nothing that isn't on a remote, then the row retired as any wipe's. Refused, nothing removed, when
    the branch holds a commit of its own."""
    instance = op.instance
    main, branch = instance.project.repo_path, instance.branch
    fd, log_path = _new_log(Path(settings.JSW_DATA_ROOT) / "instance-ops",
                            f"{instance.project.slug}-{op_label(instance)}-wipe")
    with os.fdopen(fd, "wb") as log:
        log.write(f"{instance.worktree_path} was never made\n".encode())
        if instance.kind == "playground":
            # No worktree of it (adopt_leftover found none): repos.sh playground refused before making anything, or
            # took back what it made. A branch of its name is never removed here: after a refusal it is someone else's
            # (it is why the make refused), and after a make cut off it may be; it is named, since it keeps the name.
            code, _, _ = instances._run(["git", "-C", main, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
                                        main, WIPE_STEP_TIMEOUT_S)
            make_op = instance.ops.filter(action="make").order_by("-created", "-pk").first()
            whose = ("the make refused: not this playground's" if make_op is not None and make_op.exit_code == 1
                     else "no worktree holds it")
            left = [f"the branch {branch}: {whose}, kept (it keeps the name taken)"] if code == 0 else []
            log.write(b"a playground never made: nothing to remove\n" + b"".join(f"left: {item}\n".encode() for item in left)
                      + b"wiped\n")
            return {"log_path": str(log_path), "left": left}
        code, _, _ = instances._run(["git", "-C", main, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], main,
                                    WIPE_STEP_TIMEOUT_S)
        if code == 0:
            code, out, err = instances._run(["git", "-C", main, "rev-list", f"refs/heads/{branch}", "--not", "--remotes"],
                                            main, WIPE_STEP_TIMEOUT_S)
            if code != 0 or out.strip():
                raise OpError(f"the branch {branch} holds commits on no remote: nothing was removed",
                              log_path=str(log_path))
            code, _, err = instances._run(["git", "-C", main, "branch", "-D", branch], main, WIPE_STEP_TIMEOUT_S)
            log.write(f"$ git branch -D {branch}: exit {code} {err}\n".encode())
        log.write(b"wiped\n")
    return {"log_path": str(log_path), "left": []}


def run_op(op_id: int) -> dict:
    """Run a queued op once (one no longer queued is left alone); its summary."""
    with transaction.atomic():
        op = InstanceOp.objects.select_for_update(of=("self",)).select_related("instance__project").filter(pk=op_id).first()
        if op is None or op.status != "queued":
            return {"skipped": True}
        op.status, op.started = "running", timezone.now()
        op.heartbeat_at = op.started
        op.save(update_fields=["status", "started", "heartbeat_at"])
        emit("instance_op.started", op, {"action": op.action})
    with beating(_heartbeat(op)):  # every step's subprocess beats the row while it waits (I-M7)
        try:
            fields, error = execute(op), ""
        except OpError as exc:
            fields, error = exc.fields, str(exc)
        except Exception as exc:  # the row must finish
            fields, error = {}, f"{type(exc).__name__}: {exc}"
        instance = op.instance
        wiped = op.action == "wipe" and not error and not os.path.isdir(instance.worktree_path)
        seen = None
        try:
            seen = read_instance(instance.project, instance.worktree_path, instance.branch, instance.issue_key) \
                if instance.state != "stale" and not wiped and os.path.isdir(instance.worktree_path) else None
        except Exception:  # noqa: BLE001 - the op's outcome is kept even when the read fails
            seen = None
    with transaction.atomic():
        # The op's row, then the worktree's: never the project's, which its order joins (JSW-177).
        op = InstanceOp.objects.select_for_update(of=("self",)).filter(pk=op.pk).first()
        if op is None or op.status != "running":  # ended elsewhere (core.liveness)
            return {"skipped": True}
        op.status, op.error, op.finished = ("failed" if error else "done"), error[:2000], timezone.now()
        for name in ("log_path", "exit_code", "failed_step", "urls", "left"):
            if name in fields:
                setattr(op, name, fields[name])
        op.save()
        row = Instance.objects.select_for_update().get(pk=instance.pk)
        # The sync may have found the worktree gone while the op ran (JSW-26): the row is kept then, never live again.
        before = row.state
        if wiped:  # the row is kept, wiped (JSW-26): its ops, runs and landings stay with it, read-only
            row.state, row.retired_at, row.retired_by = "wiped", op.finished, op.requested_by
            row.urls, row.conflicts = {}, []
            row.save()
            summary = {"action": op.action, "status": op.status, "error": op.error, "left": fields.get("left", [])}
            emit("instance_op.finished", op, summary)
            if before in Instance.RETIRED:  # the sync said it went already: once is the record, the wipe says by whom
                emit("instance.state", row, {"key": row.issue_key, "n": row.n, "from": before, "to": row.state})
            else:
                emit("instance.gone", row, {"key": row.issue_key, "n": row.n, "path": row.worktree_path,
                                            "wiped_by": op.requested_by})
        elif before in Instance.RETIRED:  # a start, stop or teardown (or a failed wipe) ending on a kept row: the op only
            summary = {"action": op.action, "status": op.status, "error": op.error}
            emit("instance_op.finished", op, summary)
        else:
            if seen is not None:
                for name in instances.FIELDS:
                    if name != "conflicts":
                        setattr(row, name, getattr(seen, name))
                row.checked_at = timezone.now()
            elif op.action == "teardown" and not error:
                row.state = "absent"
            if op.action in ("start", "make") and not error and op.urls:
                row.urls = op.urls
            elif row.state != "running":
                row.urls = {}
            row.save()
            summary = {"action": op.action, "status": op.status, "error": op.error}
            emit("instance_op.finished", op, summary)
            if row.state != before:
                emit("instance.state", row, {"key": row.issue_key, "n": row.n, "from": before, "to": row.state})
    if wiped and instance.kind != "job":
        request_refresh(instance.project, by=op.requested_by or "wipe")  # the git sync drops the worktree's row
    if instance.kind == "job":  # JSW-101: the job moves on (its runs start once made; an ended job's is stopped)
        from .jobs import env_op_ended

        env_op_ended(instance, op)
    return summary


# --- reading ------------------------------------------------------------------------------------


def op_payload(op: InstanceOp | None) -> dict | None:
    if op is None:
        return None
    return {
        "id": op.pk, "action": op.action, "status": op.status, "requested_by": op.requested_by,
        "reason": reason_of(op), "prior_state": op.prior_state, "created": op.created, "started": op.started, "finished": op.finished,
        "exit_code": op.exit_code, "failed_step": op.failed_step, "error": op.error, "urls": op.urls,
        "left": op.left, "has_log": bool(op.log_path),
    }


def ops_payload(instance: Instance) -> list[dict]:
    """A kept (wiped or gone) instance's ops, newest first (JSW-26): its record, the wipe's among them."""
    return [op_payload(op) for op in instance.ops.order_by("-created", "-pk")]


def read_log(op: InstanceOp) -> dict:
    """The op's log (its last ``LOG_READ_BYTES``), as scrubbed on disk. A start's, stop's or teardown's log was in the
    instance home, which a wipe removes: that is said rather than failed (JSW-26)."""
    if not op.log_path:
        return {"text": "", "truncated": False}
    path = Path(op.log_path)
    try:
        size = os.lstat(path).st_size
        if stat.S_ISLNK(os.lstat(path).st_mode):
            return {"text": "", "truncated": False, "error": "the log is a symlink"}
        return {"text": read_tail(path, LOG_READ_BYTES), "truncated": size > LOG_READ_BYTES}
    except OSError:
        instance = op.instance
        home = instance.home.rstrip("/")
        if instance.retired and home and op.log_path.startswith(home + "/"):
            return {"text": "", "truncated": False, "error": "its log was removed with the instance home",
                    "removed": True}
        return {"text": "", "truncated": False, "error": "the log is gone"}
