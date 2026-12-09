"""Merging from the app, through a landing queue (JSW-21): one merge-and-land at a time per project.

With several issues in flight, two approvals merged by hand can land at once, the second on a base its
branch has never seen. Here a staff user's **Merge** on an approved issue queues a ``Landing``; Dagster
runs a project's landings one at a time, in the order they were queued (the ``landing`` job's
``jsw/project`` tag, ``pipeline/dagster.yaml``), and once one lands, the project's other worktrees show
whether their branch is behind the new base, with a refresh by an executor run.

**Queue** (``queue_landing``): only the app's own conditions (``refusal``): the worktree is the issue's and is there, no
skill run or wipe holds it, no landing of the issue is live, and the machine doesn't read it merged already. Whether its PRs
may merge is the plugin's, never a copy here (JSW-92): ``land`` checks the app's conditions again when it starts.

**Run** (``run_landing``, the ``landing`` job): ``repos.sh merge <KEY>`` (``--land`` for a story), the same merge,
lander and order as the user's ``user.sh merge`` headless (contracts/repos-merge.txt), through the app's confirmed
entry (``core.entries``, contracts/user-entry.txt: the one rule for every user command): each merge call gets a new
entry (command ``merge``, or ``land`` for a story), started by the user's Merge or by policy, its id and secret handed
to that call alone. Before reading anything repos.sh asks this app (``GET entries/<id>/confirm/``) that the entry is
that command's, for this issue, unused, and its landing still running (a merge by policy: the setting still allows
it); a session's or a run's call is refused, so an agent can't confirm one (D16). Then it reads the issue in full, merges only what a jsw/review success covers (each
PR pinned to its head), runs the lander with members and merges the landing PR last, under the landing lock (a story's
QA hold refuses it, naming the story: item 250), and runs advance once the set has merged (ready for Done at once).
What is the app's: the queue (one landing at a time per project), the grants (``core.merge_policy``) and the CI wait:
while merge stops on ``ci=pending`` (a field, never its words), it runs again every ``JSW_LANDING_CI_POLL_S`` up to
``JSW_LANDING_CI_WAIT_S``. Anything else it refuses fails the landing with merge's reason (``error``); ``steps``
records what it did. A landing never pauses (JSW-92): a conflict is merge's refusal, and Merge is asked again once it
is resolved (Resolution rows record the attempts). Once it has landed, ``tips`` holds each merged PR's base tip.

**The gate's last answer** (``remember_gate``) is still kept where ``repos.sh gate`` is read (the instances' sync, the
conflict check): how the app knows an issue merged outside it, until step 6 of the stories build deletes gate.

**Before merging** (``merge_check``, read on request when the row asks): the machine's answer, read now (``repos.sh
next``), then each open PR's CI (its head commit's GitHub Actions runs, then their jobs: ``gh.sh api
repos/<slug>/actions/runs?head_sha=…``, JSW-28), whether it changes a sensitive path (``SENSITIVE``), and its size,
information only: shown, never enforced here.

**Behind its base** (``behind``): another worktree of the project whose branch (its root, or a member
checked out on a branch) doesn't contain the latest landed tip of that repo on its own base (``base_of``: a story's
feature's base is the story's branch, JSW-73), read locally with
``git merge-base --is-ancestor`` (an unknown commit is behind too: the branch never fetched it).

**What runs, and with what.** ``gh.sh`` (the project's PAT per request, JST-331) and ``repos.sh`` run
in the project's checkouts with ``instances.stack_env`` (plus the proxy and SSH agent variables), never the app's own
secrets; each step heartbeats the row (``worker_proc.beating``), and ``core.liveness`` owns when a
landing is lost (the waits on the reviewer beat too). Every status change emits an event
(``landing.*``).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import entries, instance_guard, liveness, worker_proc
from .events import emit
from .instances import stack_env
from .models import Instance, Landing, Run, UserEntry
from .safe_git import safe_git

LIVE = liveness.LIVE
GH_TIMEOUT_S = 60
GATE_TIMEOUT_S = 180
# repos.sh merge reads, merges, runs the lander and merges the landing PR in one call (JSW-92): minutes with members.
MERGE_TIMEOUT_S = 900
WAIT_POLL_S = liveness.HEARTBEAT_S
PROXY_ENV = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy")
# git over SSH: repos.sh gate and conflicts fetch from the project's remotes (JSW-32), as a skill run does.
SSH_ENV = ("SSH_AUTH_SOCK", "SSH_AGENT_PID")
SENSITIVE_DIRS = (".jst/", "stack.d/", ".github/workflows/")
SENSITIVE_FILES = ("stack",)
GATE_HEADER = "repo\tslug\tpr\tstate\tbase\turl"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
CHECK_BUCKETS = ("pass", "fail", "pending", "skipping", "cancel")
# A completed job's conclusion → its bucket, as gh pr checks buckets one; an unknown conclusion stays pending.
CONCLUSION_BUCKET = {"success": "pass", "skipped": "skipping", "neutral": "skipping", "cancelled": "cancel",
                     "failure": "fail", "timed_out": "fail", "action_required": "fail", "startup_failure": "fail",
                     "stale": "fail"}


class LandingRefused(ValueError):
    pass


class LandingError(Exception):
    """The landing can't go on; the message is its reason."""


def sensitive(path: str) -> bool:
    return path in SENSITIVE_FILES or path.startswith(SENSITIVE_DIRS)


# --- running things -----------------------------------------------------------------------------


def _env() -> dict:
    env = stack_env()
    env.update({k: os.environ[k] for k in (*PROXY_ENV, *SSH_ENV) if os.environ.get(k)})
    return env


def _run(argv: list[str], cwd: str, timeout: int, extra_env: dict | None = None) -> tuple[int | None, str, str]:
    """``(exit code, stdout, stderr)``; None on a timeout. Beats the landing's row while it waits. ``extra_env``: for
    this one subprocess only (``JSW_LANDING`` for a landing's merge)."""
    env = _env()
    for key, value in (extra_env or {}).items():  # None: not handed to it at all
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    try:
        done = worker_proc.communicate(argv, timeout_s=timeout, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                       text=True, errors="replace")
    except OSError as exc:
        return 127, "", str(exc)
    except subprocess.TimeoutExpired as exc:
        return None, exc.output or "", exc.stderr or ""
    return done.returncode, done.stdout, done.stderr


def gh(project, *args: str, timeout: int = GH_TIMEOUT_S, env: dict | None = None) -> tuple[int | None, str, str]:
    """``gh.sh <args>`` in the project's main checkout (its ``.jst/`` holds the PAT gh.sh reads)."""
    return _run(["bash", str(settings.JSW_GH_SH), *args], project.repo_path, timeout, env)


def _said(code, out: str, err: str) -> str:
    first = next((ln.strip() for ln in (err or out or "").splitlines() if ln.strip()), "")
    return first[:300] or ("timed out" if code is None else f"exit {code}")


def parse_gate(out: str) -> dict:
    """``repos.sh gate``'s output: its ``key=value`` lines, and the PR rows after its header.

    The plugin's contract: ``contract: repos-gate`` in repos.sh, its cases in
    ``skills/_shared/contracts/repos-gate.txt`` (``core/tests/test_contracts.py``).
    """
    gate: dict = {"rows": []}
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line == GATE_HEADER:
            for row in lines[i + 1:]:
                parts = row.split("\t")
                if len(parts) != 6:
                    continue
                repo, slug, pr, state, base, url = parts
                gate["rows"].append({"repo": repo, "slug": slug, "number": int(pr) if pr.isdigit() else None,
                                     "state": state, "base": base, "url": url if url != "-" else ""})
            break
        key, sep, value = line.partition("=")
        if sep and key in ("phase", "reason", "root", "members", "unknown"):
            gate[key] = value
        elif sep and key == "sensitive":  # with phase=conflict (JSW-33): the files a human resolves, grant or not
            gate[key] = [part for part in value.split(" ") if part]
    return gate


def read_gate(worktree: str, branch: str) -> dict:
    code, out, err = _run(["bash", str(settings.JSW_REPOS_SH), "gate", "--branch", branch], worktree, GATE_TIMEOUT_S)
    gate = parse_gate(out)
    if code != 0 or "phase" not in gate:
        raise LandingError(f"repos.sh gate failed: {_said(code, out if 'phase' not in gate else '', err)}")
    return gate


def remember_gate(instance_id: int | None, gate: dict) -> None:
    """Keep the gate's answer on the instance (JSW-25): its phase, reason and when it was read, and with ``conflict``
    the files it marks sensitive (JSW-33).

    A ``stop`` the gate gives because it couldn't read the state (``unknown=``: a failed fetch, a ``gh`` error) never
    replaces a remembered ``conflict``: the issue is still paused as far as anyone knows, and its card stays. A pause
    that starts or lifts is ``core.resolutions``' to act on (``gate_moved``)."""
    if instance_id is None:
        return
    before = Instance.objects.filter(pk=instance_id).values("gate_phase", "gate_reason").first()
    if before is None:
        return
    phase = gate["phase"][:20]
    if phase == "stop" and gate.get("unknown") and before["gate_phase"] == "conflict":
        return
    fields = {"gate_phase": phase, "gate_reason": gate.get("reason", "")[:500], "gate_read_at": timezone.now(),
              "gate_sensitive": gate.get("sensitive", []) if phase == "conflict" else []}
    if phase != "merged":
        fields["merged_outside_at"] = None
    Instance.objects.filter(pk=instance_id).update(**fields)
    _read_machine(instance_id)  # the pause is the machine's conflict (JSW-92): read it wherever the gate is read
    if phase == "merged" and before["gate_phase"] != "merged":
        merged_outside(instance_id, fields["gate_reason"])
    if phase != before["gate_phase"]:
        from .resolutions import gate_moved

        gate_moved(instance_id, before["gate_phase"], before["gate_reason"], phase)


def _read_machine(instance_id: int) -> None:
    """``repos.sh next`` for the instance's issue, kept (``machine.read_next``): best effort, a failed read keeps the
    last answer."""
    from .machine import read_next

    row = Instance.objects.select_related("project").filter(pk=instance_id).first()
    if row is not None and row.issue_key:
        read_next(row.project, row.issue_key, by="gate")


def merged_outside(instance_id: int, reason: str) -> bool:
    """The gate has just started reading ``merged`` (JSW-44): when no landing of the issue merged anything, or is
    merging now, its PRs were merged outside the app (by hand on GitHub, or a session's own ``gh``): the instance says
    so (``merged_outside_at``, the card) and an event records it. True when it was."""
    with transaction.atomic():
        instance = Instance.objects.select_for_update().select_related("project").filter(pk=instance_id).first()
        if instance is None or not instance.issue_key or instance.merged_outside_at is not None:
            return False
        for status, merged in instance.project.landings.filter(issue_key=instance.issue_key) \
                .values_list("status", "merged"):
            if status in ("running", "done") or merged:  # a queued one hasn't merged anything yet
                return False
        instance.merged_outside_at = timezone.now()
        instance.save(update_fields=["merged_outside_at"])
        emit("instance.merged_outside", instance, {"key": instance.issue_key, "reason": reason})
    return True


def parse_merge(out: str) -> dict:
    """``repos.sh merge``'s answer (JSW-92): ``key`` (``story`` for a Land), ``entry`` ``{id, started}``, ``refreshed``,
    ``qa``, ``merged`` ``[{repo, slug, number, commit}]`` (the PRs this call merged), ``ci`` ``{state, slug, number,
    head}`` or None (the CI gate that stopped it: ``pending`` is waited for, ``red`` stops), ``landed`` ("" for ``-``),
    ``did`` and ``notices`` ``[{key, notice}]`` (advance's, run once the set merged), ``state``, ``reason``, ``error``.
    The error's words are shown, never read.

    The plugin's contract: ``contract: repos-merge`` in machine/merge.sh, its cases in
    ``skills/_shared/contracts/repos-merge.txt`` (``core/tests/test_contracts.py``); its refusals by the entry,
    ``user-entry.txt``.
    """
    found: dict = {"merged": [], "did": [], "notices": [], "ci": None, "entry": None}

    def pr(text: str) -> tuple[str, int | None]:
        slug, _, n = text.rpartition("#")
        return slug, int(n) if n.isdigit() else None

    for line in out.splitlines():
        key, sep, value = line.partition("=")
        if not sep:
            continue
        if key == "merged":
            repo, _, rest = value.partition(" ")
            ref, _, commit = rest.partition(" ")
            slug, number = pr(ref)
            found["merged"].append({"repo": repo, "slug": slug, "number": number, "commit": commit})
        elif key == "ci" and found["ci"] is None:
            state, _, rest = value.partition(" ")
            ref, _, head = rest.partition(" ")
            slug, number = pr(ref)
            found["ci"] = {"state": state, "slug": slug, "number": number, "head": head}
        elif key == "entry" and found["entry"] is None:  # contracts/user-entry.txt: the entry's line, first
            ident, _, started = value.partition(" ")
            found["entry"] = {"id": int(ident) if ident.isdigit() else None, "started": started}
        elif key == "did":
            found["did"].append(value)
        elif key == "notice":
            issue, _, notice = value.partition(" ")
            found["notices"].append({"key": issue, "notice": notice})
        elif key in ("key", "story", "refreshed", "qa", "landed", "state", "reason", "error") and key not in found:
            found[key] = "" if value == "-" and key == "landed" else value
    return found


def team_value(project, key: str) -> str:
    """A key of the project's committed ``.jst/jira-sdlc-tools.env`` ("" when unset): never the local env (secrets)."""
    from .jst_config import get_value, jst_dir

    try:
        text = (jst_dir(project.repo_path) / "jira-sdlc-tools.env").read_text(encoding="utf-8")
    except OSError:
        return ""
    return (get_value(text, key) or "").strip()


# --- what an issue allows -----------------------------------------------------------------------


def latest_worktree_run(instance: Instance) -> Run | None:
    """The worktree's latest executor or reviewer run: a QA run (JSW-51) never pushes, so it changes no approval."""
    from .setup_runs import CHANGE_KINDS

    return instance.own_runs().filter(kind__in=CHANGE_KINDS).order_by("-created", "-pk").first()


def merged_by_gate(instance: Instance, latest: Run | None = None) -> bool:
    """The gate or the story machine (``repos.sh next``) last read ``merged`` here, after the worktree's latest run (``latest``, read when not given): the
    issue's PRs landed, by a landing of the app or by hand. A read before that run is about earlier work."""
    from .machine import answer_of

    answer = answer_of(instance.project, instance.issue_key) if instance.issue_key else None
    reads = [at for phase, at in ((instance.gate_phase, instance.gate_read_at),
                                  (answer.state if answer else "", answer.read_at if answer else None))
             if phase == "merged" and at is not None]  # the gate's, or the machine's (JSW-92: the merge check's read)
    if not reads:
        return False
    latest = latest if latest is not None else latest_worktree_run(instance)
    return latest is None or max(reads) > latest.created


def machine_conflict(instance: Instance) -> str:
    """The machine's conflict for the issue ("" when the last ``repos.sh next`` read completely isn't ``conflict``):
    its reason (JSW-92: the pause is decided by the machine's state, never the app's copy of the gate's). An unknown
    read since keeps it (``MachineAnswer.known``): unknown is never "not conflict"."""
    from .machine import answer_of

    answer = answer_of(instance.project, instance.issue_key) if instance.issue_key else None
    if answer is None or answer.known != "conflict":
        return ""
    if answer.state == "unknown":
        return (f"repos.sh next last read conflict ({answer.known_reason or 'no reason given'}); its latest read is "
                f"unknown: {(answer.answer or {}).get('reason') or 'read again'}")
    return answer.known_reason or "repos.sh next reads conflict"


def paused(instance: Instance, *, review_of=None) -> str:
    """Why the issue is paused by a merge conflict ("" when it isn't): the machine reads it ``conflict`` (``repos.sh
    next``, kept per issue; JSW-92), or, once it no longer does, its resolution is under way (JSW-33,
    ``resolutions.blocking``: a failed one is a record only, the machine's state decides). ``review_of``:
    that resolution's own review may start. The plugin decides the conflict; this only reads what it said.

    Merged ends a pause (JSW-92, backlog item 150): once the story machine reads the issue ``merged`` (``repos.sh
    next``, kept per issue), nothing of it is paused, whatever a resolution of it last recorded."""
    from .machine import answer_of
    from .resolutions import blocking

    answer = answer_of(instance.project, instance.issue_key) if instance.issue_key else None
    if answer is not None and answer.state == "merged":
        return ""
    if conflict := machine_conflict(instance):
        why = blocking(instance)
        if why:  # the agent, or the merge screen (JSW-34), is resolving it
            return f"paused by a merge conflict: {conflict}; {why}"
        return (f"paused by a merge conflict: {conflict}. Let the agent "
                "resolve it, or resolve it yourself on the merge screen (or in its worktree: merge the base, resolve, push, "
                "then Refresh)")
    return blocking(instance, review_of=review_of)


def latest_review(instance: Instance) -> Run | None:
    return instance.own_runs().filter(kind="reviewer").order_by("-created", "-pk").first()


def live_landing(project, worktree_path: str) -> Landing | None:
    return project.landings.filter(worktree_path=worktree_path, status__in=LIVE).order_by("-created").first()


def refusal(instance: Instance) -> str:
    """Why the issue can't be queued for a landing now ("" when it can): only what is the app's own (JSW-92). Whether
    its PRs may merge (an approval covering each head, CI, a conflict, a story's QA hold) is ``repos.sh merge``'s,
    which reads it in full when the landing runs and refuses with its reason; the app keeps no copy of those rules."""
    from .machine import answer_of
    from .setup_runs import WORKTREE_KINDS

    if instance.retired:  # first: nothing below reads a kept row's (missing) worktree (JSW-26)
        return instance.retired_refusal
    if reason := instance_guard.instance_refusal(instance):  # an instance merges only its own (JSW-29)
        return reason
    if not instance.issue_key or not instance.branch:
        return "this worktree isn't on an issue branch"
    if instance.state == "stale" or not os.path.isdir(instance.worktree_path):
        return "its worktree is gone"
    busy = instance.project.runs.filter(status__in=LIVE, kind__in=WORKTREE_KINDS,
                                        checkout_path=instance.worktree_path).first()
    if busy is not None:
        return f"a {busy.get_kind_display()} run is {busy.status} in this worktree (run {busy.pk})"
    if instance.ops.filter(action="wipe", status__in=LIVE).exists():
        return "a wipe of this worktree is under way"
    from .resolutions import latest as latest_resolution

    res = latest_resolution(instance)
    if res is not None and res.status == "resolving" and res.by == "hand":  # the merge screen writes in the worktree
        return (f"{res.started_by or 'someone'} is resolving the merge conflict on the merge screen (resolution "
                f"{res.pk}): the worktree is busy until it is saved or abandoned")
    if merged_by_gate(instance):  # read merged since the worktree's latest run (by the machine, or the gate)
        answer = answer_of(instance.project, instance.issue_key)
        if answer is not None and answer.state == "merged":
            return f"already merged: repos.sh next reads merged ({(answer.answer or {}).get('reason') or 'no reason given'})"
        return f"already merged: repos.sh gate reads merged ({instance.gate_reason or 'no reason given'})"
    return ""


def note_held(landing_ids: list[int]) -> int:
    """The sensor found Dagster holding these landings' runs: their queued clock restarts."""
    return liveness.note_held(Landing, landing_ids)


def queue_landing(instance: Instance, *, by: str, policy: dict | None = None, agent=None) -> Landing:
    """A queued landing of ``instance``'s issue, or :class:`LandingRefused`. ``policy``: an agent's merge by policy,
    what ``core.merge_policy`` checked (JSW-44), kept on the row, named in its event and in a comment on each PR.
    ``agent``: the agent session that asked (JSW-116, ``actors.agent_session_of``): its ``jsw wait --mine`` watches the
    landing, and ``landing.queued``'s ``by_agent_session`` says it asked (its own queue doesn't wake it)."""
    with transaction.atomic():
        instance = Instance.objects.select_for_update().select_related("project").get(pk=instance.pk)
        project = instance.project
        instance_guard.check(instance_guard.instance_refusal(instance))  # 403 (JSW-29)
        liveness.expire(project.landings.all())  # a lost landing never blocks the next one
        if (live := live_landing(project, instance.worktree_path)) is not None:
            raise LandingRefused(f"a landing of {instance.issue_key} is already {live.status} (landing {live.pk})")
        if reason := refusal(instance):
            raise LandingRefused(reason)
        ahead = list(project.landings.filter(status__in=LIVE).order_by("created").values_list("issue_key", flat=True))
        landing = Landing.objects.create(project=project, instance=instance, issue_key=instance.issue_key,
                                         worktree_path=instance.worktree_path, branch=instance.branch,
                                         requested_by=by[:40], policy=policy or {}, agent_session=agent)
        queued = {"key": landing.issue_key, "by": by, "after": ahead,
                  "by_agent_session": agent.pk if agent is not None else None}
        if policy:
            queued["policy"] = policy
        emit("landing.queued", landing, queued)
    return landing


def cancel_landing(landing: Landing, *, by: str) -> Landing:
    """A queued landing is cancelled; one that has started merging runs to its end (half a landing is worse)."""
    instance_guard.check(instance_guard.path_refusal(landing.worktree_path))  # JSW-29
    with transaction.atomic():
        landing = Landing.objects.select_for_update().get(pk=landing.pk)
        if landing.status not in ("queued", "paused"):
            raise LandingRefused(f"landing {landing.pk} is {landing.status}: only a queued or paused one can be cancelled")
        landing.status, landing.finished, landing.error = "cancelled", timezone.now(), f"cancelled by {by}"
        landing.save(update_fields=["status", "finished", "error"])
        emit("landing.cancelled", landing, {"key": landing.issue_key, "by": by})
    return landing


# --- running it ---------------------------------------------------------------------------------


def _claim(landing_id: int) -> Landing | None:
    with transaction.atomic():
        # Only the landing's own row is locked: ``instance`` is nullable, so its join is a LEFT OUTER one,
        # and Postgres refuses to lock an outer join's nullable side (JSW-24; core/tests/pg_locking.py).
        landing = (Landing.objects.select_for_update(of=("self",)).select_related("project", "instance")
                   .filter(pk=landing_id).first())
        if landing is None or landing.status != "queued":
            return None
        landing.status = "running"
        landing.started = landing.heartbeat_at = timezone.now()
        landing.save(update_fields=["status", "started", "heartbeat_at"])
        emit("landing.started", landing, {"key": landing.issue_key})
    return landing


def _claim_failed(landing_id: int, error: str) -> dict | None:
    """The claim raised (its transaction rolled back, so the row is still queued): the landing fails with that
    error now, rather than with liveness's "Dagster hasn't held it" ten minutes later (JSW-24). None when the
    row is gone or no longer queued (another run claimed it, or liveness finished it)."""
    with transaction.atomic():
        row = Landing.objects.select_for_update().filter(pk=landing_id).first()
        if row is None or row.status != "queued":
            return None
        row.status, row.finished, row.error = "failed", timezone.now(), f"the claim failed: {error}"[:2000]
        row.save(update_fields=["status", "finished", "error"])
        summary = {"key": row.issue_key, "status": row.status, "error": row.error, "merged": row.merged}
        emit("landing.finished", row, summary)
    return {"landing": row.pk, **summary}


class _Progress:
    """What the landing did so far, saved on the row as it goes (the tab follows it)."""

    def __init__(self, landing: Landing):
        self.landing, self.steps, self.merged = landing, [], []
        self.rows: list[dict] = []  # every merge call's merged rows (parse_merge's), kept across the CI wait's calls

    def step(self, step: str, detail: str, ok: bool = True) -> None:
        self.steps.append({"step": step, "ok": ok, "detail": detail[:500], "at": timezone.now().isoformat()})
        with transaction.atomic():
            saved = Landing.objects.filter(pk=self.landing.pk, status="running").update(
                steps=self.steps, merged=self.merged, heartbeat_at=timezone.now())
            if saved:  # the tab follows it live (JSW-42)
                emit("landing.step", self.landing, {"key": self.landing.issue_key, "step": step, "ok": ok})


def merge_entry(landing: Landing, story: bool) -> UserEntry:
    """A new entry for one ``repos.sh merge`` call (JSW-92, ``core.entries``): command ``merge`` (``land`` for a
    story's Land), started by the user's Merge or by policy (``policy``), its landing the row that runs it."""
    return entries.mint(landing.project, landing.issue_key, "land" if story else "merge",
                        by=(landing.policy or {}).get("by") or landing.requested_by,
                        started="policy" if landing.policy else "user", landing=landing)


def is_land(landing: Landing) -> bool:
    """A story's merge is its Land (the machine's kind)."""
    from .machine import answer_of

    answer = answer_of(landing.project, landing.issue_key)
    return answer is not None and answer.kind == "story"


def merge_argv(landing: Landing, story: bool | None = None) -> list[str]:
    """``repos.sh merge <KEY>``, ``--land`` for a story."""
    land = ["--land"] if (is_land(landing) if story is None else story) else []
    return ["bash", str(settings.JSW_REPOS_SH), "merge", landing.issue_key, *land, "--role", settings.JSW_JIRA_ROLE]


def merge_cwd(landing: Landing) -> str:
    """Where it runs: the issue's worktree (the lander commits there, as before), else the project's main checkout."""
    return landing.worktree_path if landing.worktree_path and os.path.isdir(landing.worktree_path) \
        else landing.project.repo_path


def comment_policy(landing: Landing, merged: list[dict], progress: _Progress) -> None:
    """A merge by policy says on each PR it merged who asked and what was checked (JSW-44). The PR has merged: a comment
    that couldn't be posted is said, never a failed landing."""
    if not landing.policy.get("summary"):
        return
    body = f"{landing.policy['summary']} (landing {landing.pk}, jira-sdlc-web)"
    for row in merged:
        if row["number"] is None:
            continue
        code, out, err = gh(landing.project, "pr", "comment", str(row["number"]), "-R", row["slug"], "--body", body)
        progress.step("comment", f"{row['slug']}#{row['number']}: "
                                 f"{'the record posted' if code == 0 else _said(code, out, err)}", ok=code == 0)


def _parents(cwd: str, sha: str) -> list[str] | None:
    """A commit's parents (40 hex each), read in the checkout the landing's merge ran in (its lander made the commit
    there); None when git can't say."""
    try:
        done = safe_git(cwd, "rev-list", "--parents", "-n", "1", f"{sha}^{{commit}}")
    except (OSError, subprocess.TimeoutExpired):
        return None
    words = done.stdout.split()
    if done.returncode != 0 or not words or not words[0].startswith(sha.lower()) or \
            not all(SHA_RE.match(w) for w in words):
        return None
    return words[1:]


def lander_vouched(cwd: str, head: str, checked: set[str], base: str) -> bool:
    """Review run 575: the root head this landing's lander made carries no record of its own, and stands in for one
    only when each of its parents is a head this landing checked before (``checked``, 12 hex) or is already on the base
    (``origin/<base>``: a root branch with no commits of its own, or the base merged in). A commit pushed under the
    lander's, or one git can't read, vouches for nothing: the head is then checked as any other (no record: refused)."""
    parents = _parents(cwd, head)
    if not parents:
        return False
    for parent in parents:
        if parent[:12] in checked:
            continue
        if base in ("", "-") or safe_git(cwd, "merge-base", "--is-ancestor", parent,
                                         f"refs/remotes/origin/{base}").returncode != 0:
            return False
    return True


def policy_check(landing: Landing, progress: _Progress, landed: list[str] = (), checked: set[str] | None = None) -> None:
    """A merge by policy (JSW-44) checks again what is the app's before each merge call runs: the setting, read under
    the row's lock (the app's confirm reads it once more), and, from the machine read now (complete: an unknown read
    names only the repos it could read, review run 575), that no open PR targets the production branch or a base a
    policy doesn't merge into (always the human's), and that each open head carries an approval of an app reviewer run
    of the issue (``records.app_approval``, review run 573: a head approved outside the app while the landing waited,
    queued or on CI, is refused). A head this landing's lander made (``landed``, an earlier call's) carries no record
    of its own: it passes when it stands on what an earlier check passed (``checked``, which this one adds to) or the
    base (``lander_vouched``)."""
    from .machine import read_next
    from .merge_policy import _base_refusal, setting_refusal
    from .records import app_approval

    checked = set() if checked is None else checked
    if why := setting_refusal(landing.pk):
        progress.step("merge", why, ok=False)
        raise LandingError(f"not merged: {why}")
    row = read_next(landing.project, landing.issue_key, by=f"landing {landing.pk}")
    if row.error:
        raise LandingError(f"not merged: repos.sh next can't be read, so the bases aren't known: {row.error}")
    answer = row.answer or {}
    if answer.get("state") == "unknown":
        why = (f"repos.sh next reads unknown ({answer.get('reason') or 'no reason given'}), so not every open head "
               "is known")
        progress.step("merge", why, ok=False)
        raise LandingError(f"not merged: {why}")
    rows = [{"slug": r["slug"], "number": r["pr"], "base": r["base"], "head": r["head"]}
            for r in answer.get("repos") or [] if r["state"] == "OPEN" and r["pr"] is not None]
    if why := _base_refusal(landing.project, landing.issue_key, rows):
        progress.step("merge", why, ok=False)
        raise LandingError(f"not merged: {why}")
    own, cwd = {str(sha)[:12] for sha in landed}, merge_cwd(landing)
    lander = [r for r in rows if r["head"] and str(r["head"])[:12] in own
              and lander_vouched(cwd, str(r["head"]), checked, r["base"])]
    why, _ = app_approval(landing.project, landing.issue_key, [r for r in rows if r not in lander])
    if why:
        progress.step("merge", why, ok=False)
        raise LandingError(f"not merged: {why}")
    checked.update(str(r["head"])[:12] for r in rows if r["head"])


def land(landing: Landing, progress: _Progress, beat) -> dict:
    """The landing (JSW-92): ``repos.sh merge`` with a new entry per call (``merge_entry``), the same merge, lander and order
    as the user's ``user.sh merge``: it confirms the landing with the app, reads the issue in full, and merges what an
    approval covers or refuses with its reason. What is the app's: the queue (one landing at a time per project), the
    grants (``merge_policy``), and the CI wait: while merge stops on ``ci=pending`` (the field, never its words) it is
    run again every ``JSW_LANDING_CI_POLL_S``, up to ``JSW_LANDING_CI_WAIT_S``, beating meanwhile. Its answer, once
    merged, its ``merged`` every call's (``progress.rows``)."""
    instance = Instance.objects.filter(pk=landing.instance_id).select_related("project").first()
    if instance is None:
        raise LandingError("the worktree's instance row is gone: refresh the instances and merge again")
    if reason := refusal(instance):  # asked for a while ago, maybe: a run in the worktree since, a wipe
        raise LandingError(f"not merged: {reason}")
    wait_s, poll_s = max(0, settings.JSW_LANDING_CI_WAIT_S), max(1, settings.JSW_LANDING_CI_POLL_S)
    deadline, waiting, story = time.monotonic() + wait_s, False, is_land(landing)
    landed: list[str] = []  # the lander's commits this landing's calls made
    checked: set[str] = set()  # the heads a policy check passed (12 hex): what a lander's commit may stand on
    while True:
        if landing.policy:  # before every call: what waited (in the queue, on CI) is checked again
            policy_check(landing, progress, landed, checked)
        entry = merge_entry(landing, story)  # one per call: the confirm uses it
        code, out, err = _run(merge_argv(landing, story), merge_cwd(landing), MERGE_TIMEOUT_S, entries.entry_env(entry))
        answer = parse_merge(out)
        progress.rows.extend(answer["merged"])
        for row in answer["merged"]:
            progress.merged.append(f"{row['slug']}#{row['number']}")
            progress.step("merge", f"{row['slug']}#{row['number']} merged ({row['commit']})")
        if answer["merged"]:
            comment_policy(landing, answer["merged"], progress)
        if answer.get("landed"):
            landed.append(answer["landed"])
            progress.step("land", f"the lander's commit {answer['landed']}")
        for notice in answer["notices"]:
            progress.step("notice", f"{notice['key']} {notice['notice']}")
        if code == 0 and answer.get("state") == "merged":
            progress.step("merged", "repos.sh merge reads merged" + (f": {'; '.join(answer['did'])}" if answer["did"] else ""))
            return {**answer, "merged": list(progress.rows)}  # every call's: the members merged before a CI wait too
        if code == 0:  # a Land whose refresh asks QA again: nothing more merges now
            raise LandingError(f"not landed: repos.sh merge stopped at {answer.get('state') or '?'}: "
                               f"{answer.get('reason') or 'no reason given'}")
        ci = answer["ci"]
        if code == 1 and ci is not None and ci["state"] == "pending" and time.monotonic() < deadline:
            if not waiting:
                progress.step("ci", f"{ci['slug']}#{ci['number']}: waiting on its CI on {ci['head']}, up to "
                                    f"{max(1, wait_s // 60)} min")
                waiting = True
            until = min(time.monotonic() + poll_s, deadline)
            while (left := until - time.monotonic()) > 0:  # beats meanwhile: liveness loses a row quiet for 45 s
                if not beat():
                    raise LandingError("the landing ended elsewhere while it waited for CI")
                time.sleep(min(WAIT_POLL_S, left))
            continue
        why = answer.get("error") or _said(code, out, err)
        if ci is not None and ci["state"] == "pending":
            why = f"{ci['slug']}#{ci['number']}: no finished CI on {ci['head']} after {max(1, wait_s // 60)} min ({why})"
        progress.step("merge", why, ok=False)
        raise LandingError(f"not merged: {why}")


def base_tips(landing: Landing, merged: list[dict], progress: _Progress) -> list[dict]:
    """Each merged PR's base tip, as GitHub has it now. Its base is the machine's last read of the issue (``repos.sh
    next``'s rows), else the worktree's recorded base, else the project's default.

    The plugin's contract: ``contract: gh`` in gh.sh, its cases in ``skills/_shared/contracts/gh.txt``
    (``core/tests/test_contracts.py``).
    """
    from .machine import answer_of

    answer = answer_of(landing.project, landing.issue_key)
    bases = {r["slug"]: r["base"] for r in ((answer.answer or {}).get("repos") or [] if answer else [])
             if r.get("base") not in (None, "", "-")}
    def fallback() -> str:
        return (base_of(landing.instance) if landing.instance else "") or team_value(
            landing.project, "DEFAULT_BASE_BRANCH") or "development"

    tips, seen = [], set()
    for row in merged:
        base = bases.get(row["slug"]) or fallback()
        if (row["slug"], base) in seen:
            continue
        seen.add((row["slug"], base))
        code, out, err = gh(landing.project, "api", f"repos/{row['slug']}/branches/{base}", "--jq", ".commit.sha")
        sha = out.strip()
        if code == 0 and SHA_RE.match(sha):
            tips.append({"repo": row["repo"], "slug": row["slug"], "base": base, "sha": sha})
        else:
            progress.step("tip", f"{row['slug']} {base}: {_said(code, out, err)}", ok=False)
    return tips


def recheck(landing: Landing, progress: _Progress) -> None:
    """The base moved: the project's other live worktrees are checked for conflicts again (JSW-32), each against the
    new base and the others. What it finds is kept on their instances; it never fails the landing, which has landed."""
    from .conflicts import check_project

    try:
        done = check_project(landing.project, skip={landing.worktree_path})
    except Exception as exc:  # noqa: BLE001 - the landing is done; the next instance sync checks again
        progress.step("conflicts", f"{type(exc).__name__}: {exc}", ok=False)
        return
    progress.step("conflicts", f"{done['checked']} worktree(s) checked, {done['paused']} paused, "
                               f"{done['failed']} unreadable", ok=done["failed"] == 0)


def run_landing(landing_id: int) -> dict:
    """Dagster's op: claim the landing, land it, record how it ended. The row finishes whatever goes wrong,
    the claim included."""
    try:
        landing = _claim(landing_id)
    except Exception as exc:  # noqa: BLE001 - the row must finish, with the claim's own error
        failed = _claim_failed(landing_id, f"{type(exc).__name__}: {exc}")
        if failed is None:
            raise
        return failed
    if landing is None:
        return {"landing": landing_id, "skipped": "not queued"}
    beat = liveness.beat(Landing, landing.pk)
    progress, tips, error = _Progress(landing), [], ""
    with worker_proc.beating(beat):
        try:
            land(landing, progress, beat)
        except LandingError as exc:
            error = str(exc)
        except Exception as exc:  # noqa: BLE001 - the row must finish
            error = f"{type(exc).__name__}: {exc}"
        try:  # what every call merged, a landing that stopped after a merge included: those bases moved
            tips = base_tips(landing, progress.rows, progress)
            if progress.rows:
                read_after(landing)  # before the recheck: the landed issue is merged, it conflicts with nobody
                recheck(landing, progress)
        except Exception as exc:  # noqa: BLE001 - the row must finish
            error = error or f"{type(exc).__name__}: {exc}"
    with transaction.atomic():
        row = Landing.objects.select_for_update().get(pk=landing.pk)
        if row.status != "running":  # core.liveness found it lost meanwhile: kept as it finished it
            return {"landing": row.pk, "status": row.status, "skipped": "ended elsewhere"}
        row.status = "failed" if error else "done"
        row.finished, row.error = timezone.now(), error[:2000]
        row.steps, row.merged, row.tips = progress.steps, progress.merged, tips
        row.save()
        summary = {"key": row.issue_key, "status": row.status, "error": row.error, "merged": row.merged}
        emit("landing.finished", row, summary)
    if row.merged:  # a feature landed into its story's branch, or the story into its base: the story moved (JSW-73)
        from .stories import moved

        try:
            moved(row.project, row.issue_key, by=f"landing {row.pk}")
        except Exception:  # noqa: BLE001 - the landing has ended; the next sync reads it anyway
            pass
    return {"landing": row.pk, **summary}


def read_after(landing: Landing) -> None:
    """The issue read again once its landing merged (``repos.sh next``): merged is known at once, never a sync later."""
    from .machine import read_next

    try:
        read_next(landing.project, landing.issue_key, by=f"landing {landing.pk}")
    except Exception:  # noqa: BLE001 - the landing has merged; the next sync reads it anyway
        pass


# --- before merging: what the gate will check ---------------------------------------------------


def _api_json(project, path: str) -> tuple[dict | None, str]:
    """``gh.sh api <path>``'s JSON object, or None and why not (a non-zero exit, a 403 included, or no JSON)."""
    code, out, err = gh(project, "api", path)
    if code != 0:
        return None, _said(code, out, err)
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return None, "not JSON"
    return (data, "") if isinstance(data, dict) else (None, "not a JSON object")


def _bucket(status: str, conclusion: str) -> str:
    """A job's (or a run's) bucket, as ``gh pr checks`` buckets a check run: its conclusion once completed."""
    if status != "completed":
        return "pending"  # queued, in_progress, waiting, requested, pending
    return CONCLUSION_BUCKET.get(conclusion, "pending")


def _ci_rows(project, slug: str, sha: str) -> tuple[list[dict] | None, str]:
    """The PR head's CI from the Actions API (JSW-28): per workflow its latest run, then that run's jobs, each a
    ``gh pr checks``-shaped row. The PAT can't read check runs (a fine-grained PAT has no Checks permission), so
    ``gh pr checks`` is refused. A run without jobs (a workflow that failed to start) is a row of its own.

    The plugin's contract: ``contract: gh`` in gh.sh, its cases in ``skills/_shared/contracts/gh.txt``
    (``core/tests/test_contracts.py``).
    """
    runs, why = _api_json(project, f"repos/{slug}/actions/runs?head_sha={sha}&per_page=100")
    if runs is None:
        return None, f"actions runs: {why}"
    latest: dict = {}

    def order(run: dict) -> tuple:
        return run.get("run_number") or 0, run.get("run_attempt") or 0, run["id"]

    for run in runs.get("workflow_runs") or []:
        if isinstance(run, dict) and isinstance(run.get("id"), int):
            # Per workflow and event (item 162, as the plugin's mc_ci reads it): a workflow that runs on both push and
            # pull_request for one commit has two runs that count, and a failing one is never hidden by a passing one.
            # Newest by run number, then attempt: a re-run (same id, run_attempt up) is that run, pending again.
            key = (run.get("workflow_id") or run.get("name"), run.get("event") or "")
            if key not in latest or order(run) > order(latest[key]):
                latest[key] = run  # a re-trigger is a new run: the older one no longer counts, as on GitHub
    rows = []
    for run in sorted(latest.values(), key=lambda r: r["id"]):
        workflow = str(run.get("name") or "")
        jobs, why = _api_json(project, f"repos/{slug}/actions/runs/{run['id']}/jobs?per_page=100")
        if jobs is None:
            return None, f"actions jobs of {workflow or run['id']}: {why}"
        listed = [j for j in jobs.get("jobs") or [] if isinstance(j, dict)] or [run]
        for job in listed:
            status, conclusion = str(job.get("status") or ""), str(job.get("conclusion") or "")
            rows.append({"name": str(job.get("name") or workflow), "workflow": workflow,
                         "state": (conclusion if status == "completed" and conclusion else status).upper(),
                         "bucket": _bucket(status, conclusion), "link": str(job.get("html_url") or "")})
    return rows, ""


def _checks(project, slug: str, sha: str) -> dict:
    if not SHA_RE.match(sha or ""):
        return {"error": "CI: the PR's head commit is unknown", "counts": None, "failing": [], "pending": [],
                "total": None}
    listed, why = _ci_rows(project, slug, sha)
    if listed is None:
        return {"error": f"CI: {why}", "counts": None, "failing": [], "pending": [], "total": None}
    counts = {bucket: 0 for bucket in CHECK_BUCKETS}
    failing, pending = [], []
    for check in listed:
        bucket = check["bucket"]
        counts[bucket] += 1
        if bucket in ("fail", "cancel"):
            failing.append({"name": str(check.get("name") or ""), "workflow": str(check.get("workflow") or ""),
                            "link": str(check.get("link") or "")})
        elif bucket == "pending":  # by name: what a landing waiting on them says (JSW-60)
            pending.append(str(check.get("name") or ""))
    return {"error": "", "counts": counts, "failing": failing, "pending": pending, "total": sum(counts.values())}


def _view(project, slug: str, n: int) -> dict:
    """``gh.sh pr view``'s JSON for the merge check: the size, the sensitive paths, the head whose CI is read.

    The plugin's contract: ``contract: gh`` in gh.sh, its cases in ``skills/_shared/contracts/gh.txt``
    (``core/tests/test_contracts.py``).
    """
    code, out, err = gh(project, "pr", "view", str(n), "-R", slug, "--json",
                        "files,additions,deletions,changedFiles,mergeable,mergeStateStatus,headRefOid")
    try:
        data = json.loads(out) if code == 0 else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        return {"error": f"gh pr view: {_said(code, out, err)}", "head": ""}
    paths = [str(f.get("path") or "") for f in data.get("files") or [] if isinstance(f, dict)]
    changed = data.get("changedFiles")
    return {
        "error": "", "additions": data.get("additions"), "deletions": data.get("deletions"), "changed_files": changed,
        "sensitive": [p for p in paths if sensitive(p)],
        # GitHub lists the first 100 files: past that, a sensitive path could be among those it didn't.
        "files_listed": len(paths), "files_complete": isinstance(changed, int) and len(paths) >= changed,
        "mergeable": data.get("mergeable") or "", "merge_state": data.get("mergeStateStatus") or "",
        "head": str(data.get("headRefOid") or ""),
    }


MERGEABLE = {"approved", "merging", "landing"}


def machine_refusal(answer: dict) -> str:
    """Why the machine's answer (``repos.sh next``) doesn't merge now ("" when it does): its state, and its reason."""
    state = answer.get("state", "")
    if state in MERGEABLE or (state == "merged"):
        return ""
    return f"repos.sh next reads {state or 'nothing'}: {answer.get('reason') or answer.get('error') or 'no reason given'}"


def merge_check(instance: Instance) -> dict:
    """What the row shows before a merge (read on request): the machine's answer, read now (``repos.sh next``, JSW-92),
    then each open PR's checks, sensitive paths and size. Shown, never enforced here: ``repos.sh merge`` decides."""
    from .machine import read_next
    from .setup_runs import payload

    answer = {"refusal": "", "review": payload(latest_review(instance)), "phase": "", "reason": "", "prs": [], "error": ""}
    if instance.retired:  # never a read in a worktree that is gone (JSW-26)
        answer["refusal"] = answer["error"] = instance.retired_refusal
        return answer
    if not instance.issue_key or not instance.branch or not os.path.isdir(instance.worktree_path):
        answer["refusal"], answer["error"] = refusal(instance), "its worktree is gone"
        return answer
    row = read_next(instance.project, instance.issue_key, by="merge check")
    read = row.answer or {}
    answer["refusal"] = refusal(instance) or (row.error and f"repos.sh next can't be read: {row.error}") \
        or machine_refusal(read)
    answer["phase"], answer["reason"], answer["error"] = read.get("state", ""), read.get("reason", ""), row.error
    project = instance.project
    for repo in read.get("repos") or []:
        if repo["state"] != "OPEN" or repo["pr"] is None:
            continue
        view = _view(project, repo["slug"], repo["pr"])  # its head commit is what CI ran on
        answer["prs"].append({"repo": repo["repo"], "slug": repo["slug"], "number": repo["pr"], "base": repo["base"],
                              "url": f"https://github.com/{repo['slug']}/pull/{repo['pr']}", "review": repo["review"],
                              "ci": repo["ci"], "checks": _checks(project, repo["slug"], view["head"]), **view})
    return answer


# --- after landing: who is behind -----------------------------------------------------------------


def latest_tips(project) -> dict[str, dict]:
    """Per repo and base, the tip its latest landing left (``{"<repo> <base>": {repo, sha, base, key}}``): a story's
    features land into its branch (JSW-73), the rest into the base branch, and a worktree is behind only its own base's
    tips (``_behind``)."""
    tips: dict[str, dict] = {}
    for key, landed in project.landings.filter(status="done").order_by("-finished").values_list("issue_key", "tips"):
        for tip in landed or []:
            if isinstance(tip, dict) and tip.get("repo") and SHA_RE.match(str(tip.get("sha") or "")):
                tips.setdefault(f"{tip['repo']} {tip.get('base') or ''}", {**tip, "key": key})
    return tips


ISSUE_BRANCH_RE = re.compile(r"^(feature|hotfix)/[A-Za-z][A-Za-z0-9]*-[0-9]+(-|$)")


def base_of(instance: Instance) -> str:
    """The worktree branch's base as the plugin recorded it (``branch.<b>.parentbranch``, the root's): a story's branch
    for its feature (``repos.sh cut``), else the base branch, or "" when none is recorded."""
    out = safe_git(instance.worktree_path, "config", f"branch.{instance.branch}.parentbranch")
    return out.stdout.strip() if out.returncode == 0 else ""


def same_base(tip_base: str, base: str) -> bool:
    """A tip landed on ``tip_base`` counts for a worktree based on ``base``: the same branch, or (no base recorded) any
    base that isn't an issue branch (a story's)."""
    return tip_base == base if base else not ISSUE_BRANCH_RE.match(tip_base or "")


def _own_repo(path: str) -> bool:
    """``path`` is a checkout of its own, on a branch (an unpopulated member folder belongs to the root)."""
    top = safe_git(path, "rev-parse", "--show-toplevel")
    if top.returncode != 0 or os.path.realpath(top.stdout.strip()) != os.path.realpath(path):
        return False
    return safe_git(path, "symbolic-ref", "-q", "HEAD").returncode == 0


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except (OSError, UnicodeDecodeError):
        return None


def _git_dirs(checkout: str) -> tuple[str, str] | None:
    """``(git dir, common dir)`` of a checkout, from its ``.git`` (a directory, or a ``gitdir:`` file); None when it
    has none of its own (an unpopulated member folder)."""
    dot = os.path.join(checkout, ".git")
    if os.path.isdir(dot):
        return dot, dot
    text = _read(dot) if os.path.isfile(dot) else None
    if not text or not text.startswith("gitdir:"):
        return None
    gitdir = os.path.normpath(os.path.join(checkout, text[len("gitdir:"):].strip()))
    common = _read(os.path.join(gitdir, "commondir"))
    return gitdir, os.path.normpath(os.path.join(gitdir, common)) if common else gitdir


def head_state(checkout: str) -> tuple | None:
    """What a checkout's HEAD is, read from git's files, no git run (JSW-27): ``("ref", name, sha)``, ``("detached",
    sha)``, or ``("none",)`` when ``checkout`` isn't a checkout of its own. None when it can't be read so (a ref
    format this doesn't know): the caller then doesn't keep an answer."""
    dirs = _git_dirs(checkout)
    if dirs is None:
        return None if os.path.lexists(os.path.join(checkout, ".git")) else ("none",)
    gitdir, common = dirs
    head = _read(os.path.join(gitdir, "HEAD"))
    if head is None:
        return None
    if SHA_RE.match(head):
        return ("detached", head)
    if not head.startswith("ref: "):
        return None
    ref = head[len("ref: "):]
    for root in (gitdir, common):
        sha = _read(os.path.join(root, ref))
        if sha is not None:
            return ("ref", ref, sha) if SHA_RE.match(sha) else None
    packed = _read(os.path.join(common, "packed-refs")) or ""
    for line in packed.splitlines():
        sha, _, name = line.partition(" ")
        if name == ref and SHA_RE.match(sha):
            return ("ref", ref, sha)
    return ("ref", ref, "")  # a branch with no commit yet


def remote_tip(checkout: str, branch: str) -> str | None:
    """``refs/remotes/origin/<branch>`` in ``checkout``'s repo, read from git's files (no git run, as ``head_state``);
    None when it has no such ref."""
    dirs = _git_dirs(checkout)
    if dirs is None:
        return None
    gitdir, common = dirs
    ref = f"refs/remotes/origin/{branch}"
    for root in (common, gitdir):
        sha = _read(os.path.join(root, ref))
        if sha is not None:
            return sha if SHA_RE.match(sha) else None
    for line in (_read(os.path.join(common, "packed-refs")) or "").splitlines():
        sha, _, name = line.partition(" ")
        if name == ref and SHA_RE.match(sha):
            return sha
    return None


def submodule_paths(worktree: str) -> list[str]:
    """The member paths ``.gitmodules`` names in ``worktree`` (none for a single repo)."""
    text = _read(os.path.join(worktree, ".gitmodules")) or ""
    return [m.group(1).strip() for m in re.finditer(r"^\s*path\s*=\s*(.+)$", text, re.M)]


def branch_heads(worktree: str, branch: str) -> dict[str, str]:
    """Each repo's ``origin/<branch>`` tip as last fetched in ``worktree``: the root as ``.``, then each member that
    has the branch (a pinned member has none). What a reviewer run's verdict covers (``Run.heads``, JSW-33)."""
    heads = {}
    for repo in (".", *submodule_paths(worktree)):
        sha = remote_tip(worktree if repo == "." else os.path.join(worktree, repo), branch)
        if sha:
            heads[repo] = sha
    return heads


# The last answer of ``behind`` per instance, and what it was read at (JSW-27): the Instances tab and the issue view
# poll every 3 s, and ``behind`` ran git per repo of every listed instance on each poll. Kept per API process.
_BEHIND: dict[int, tuple[tuple, list[dict]]] = {}
BEHIND_KEPT_MAX = 1000


def _behind_key(instance: Instance, tips: dict[str, dict]) -> tuple | None:
    """What ``behind``'s answer depends on, read without git: the landed tips, the worktree's HEAD and each tip's
    member's, and ``checked_at`` (a Refresh, the instances' sync, moves it). None when a HEAD can't be read so."""
    heads = []
    for repo in sorted({tip.get("repo", ".") for tip in tips.values()}):
        state = head_state(instance.worktree_path if repo == "." else os.path.join(instance.worktree_path, repo))
        if state is None:
            return None
        heads.append((repo, state))
    landed = tuple(sorted((where, tip["sha"], tip["key"], tip["base"]) for where, tip in tips.items()))
    return instance.worktree_path, instance.issue_key, instance.checked_at, landed, tuple(heads)


def behind(instance: Instance, tips: dict[str, dict] | None = None, landed: set[str] | None = None) -> list[dict]:
    """The landed tips ``instance``'s branch doesn't contain: ``[{repo, base, key, sha}]``. Its own issue's
    landings don't count, nor does a worktree whose issue has landed, or whose PRs ``repos.sh gate`` last read as
    merged (JSW-27: being behind is noise once the issue is merged). Git runs only when something it depends on moved
    (``_behind_key``): a landing (a new tip), the worktree's HEAD (a refresh), or the instance read again."""
    project = instance.project
    if not instance.issue_key or instance.state == "stale" or instance.retired or not os.path.isdir(instance.worktree_path):
        return []
    landed = landed if landed is not None else set(
        project.landings.filter(status="done").values_list("issue_key", flat=True))
    if instance.issue_key in landed or merged_by_gate(instance):
        return []
    tips = tips if tips is not None else latest_tips(project)
    key = _behind_key(instance, tips)
    kept = _BEHIND.get(instance.pk)
    if key is not None and kept is not None and kept[0] == key:
        return [dict(tip) for tip in kept[1]]
    found = _behind(instance, tips)
    if key is not None:
        if len(_BEHIND) >= BEHIND_KEPT_MAX:
            _BEHIND.clear()
        _BEHIND[instance.pk] = (key, [dict(tip) for tip in found])
    return found


def _behind(instance: Instance, tips: dict[str, dict]) -> list[dict]:
    found = []
    base = base_of(instance) if instance.branch else ""
    for tip in tips.values():
        repo = tip.get("repo", ".")
        if tip["key"] == instance.issue_key or not same_base(tip.get("base", ""), base):
            continue
        path = instance.worktree_path if repo == "." else os.path.join(instance.worktree_path, repo)
        if repo != "." and not (os.path.isdir(path) and _own_repo(path)):
            continue  # a pinned member follows the root's gitlink: the root's tip covers it
        if safe_git(path, "merge-base", "--is-ancestor", tip["sha"], "HEAD").returncode != 0:
            found.append({"repo": repo, "base": tip["base"], "key": tip["key"], "sha": tip["sha"]})
    return found


# --- reading ------------------------------------------------------------------------------------


def landing_payload(landing: Landing | None) -> dict | None:
    if landing is None:
        return None
    after = []
    if landing.status == "queued":
        after = list(landing.project.landings.filter(status__in=LIVE, created__lt=landing.created)
                     .order_by("created").values_list("issue_key", flat=True))
    return {
        "id": landing.pk, "issue_key": landing.issue_key, "status": landing.status,
        "requested_by": landing.requested_by, "created": landing.created, "started": landing.started,
        "finished": landing.finished, "steps": landing.steps, "merged": landing.merged, "tips": landing.tips,
        "error": landing.error,
        # A paused landing's resume (JSW-33): the one it carries on, and the one that carries it on.
        "resumes": landing.resumes_id,
        "resumed_by": landing.resumed_by.values_list("pk", flat=True).first() if landing.status == "resumed" else None,
        # The landings of the project it waits for (queued only): they run first, one at a time.
        "after": after,
        # JSW-116: its project, and the agent session that asked for it (null: a staff session's Merge).
        "project": landing.project.slug,
        "agent_session": ({"id": landing.agent_session_id, "label": landing.agent_session.label}
                          if landing.agent_session_id else None),
    }


AGENT_LANDINGS_MAX = 50


def agent_landings(session, *, live: bool = False, after: int | None = None) -> list[dict]:
    """The landings ``GET agent/runs/`` answers beside the runs (JSW-116, ``jsw wait --mine``): the ones ``session``
    asked for (``Landing.agent_session``; a lead's: every lead session's, the seat, as its runs, JSW-115), and the ones
    anybody else started (the user's Merge) on an issue it watches, an issue one of its own runs worked. ``live`` and
    ``after`` as ``agent_runs``: queued or running, or with an event after the cursor; neither: every one, newest first.
    A paused landing is no longer live: its end (``landing.finished``, status paused) is the event that says so."""
    from .models import Event
    from .setup_runs import _mine

    rows = Landing.objects.select_related("project", "agent_session")
    since = Q(pk__in=Event.objects.filter(subject_type="Landing", id__gt=after).values("subject_id")) \
        if after is not None else None
    if live:
        rows = rows.filter(Q(status__in=LIVE) | since if since is not None else Q(status__in=LIVE))
    elif since is not None:
        rows = rows.filter(since)
    lead = session.role == "lead"
    asked = Q(agent_session__role="lead") if lead else Q(agent_session=session)
    watched = set(Run.objects.filter(_mine(session)).exclude(issue_key="").values_list("project_id", "issue_key"))
    rows = rows.filter(asked | Q(issue_key__in={key for _, key in watched}))
    found = []
    for row in rows.order_by("-pk"):
        mine = row.agent_session is not None and (row.agent_session.role == "lead" if lead
                                                  else row.agent_session_id == session.pk)
        if not mine and (row.project_id, row.issue_key) not in watched:  # the same key in another project
            continue
        found.append({"id": row.pk, "issue_key": row.issue_key, "project": row.project.slug, "status": row.status,
                      "requested_by": row.requested_by, "asked": mine, "created": row.created,
                      "finished": row.finished, "error": row.error})
        if len(found) >= AGENT_LANDINGS_MAX:
            break
    return found
