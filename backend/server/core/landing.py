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
``JSW_LANDING_CI_WAIT_S``. A required check that has no run at all on the head (``unstarted=``, JSW-178) for
``JSW_LANDING_CI_START_S`` is told once, with what to do, and is the reason when it still hasn't started at the end. Anything else it refuses fails the landing with merge's reason (``error``); ``steps``
records what it did.

**No answer from GitHub** (JSW-179): a call that ends unknown (exit 4: a read that wasn't complete, or no answer to a merge,
a lock or a push in time) is no refusal. The same landing asks again after each of ``JSW_LANDING_RETRY_S``'s growing pauses,
beating meanwhile, each time with a new entry and a step saying why, when and which try (``again``); so does
``policy_check``'s own read. An answered call starts the pauses anew; after the last one the landing ends with the reason
and how often it asked. Asking again is safe because nothing is carried over: each call reads the approval, the checks and
the setting anew and pins its merge to the head it read, so what merged meanwhile isn't merged twice and what moved is
refused. A refusal (exit 1) is never asked again, nor is a call killed after ``MERGE_TIMEOUT_S``. A merge whose answer didn't
come (``unanswered=merge``) is looked up on GitHub after the next call (``late_merges``). The landing hands the plugin its name
(``holder``), by which a lock its earlier call left is its own.

**Whose a merge is.** GitHub's own record of the pull request says it (``merged_pr``: on which commit, by which account, this
app's account beside it), never the end of a call, and never the time alone. The landing's are: what the plugin says a call merged
(``merged=``: it asks that record itself); a merge that got no answer, once it shows merged on a commit the landing asked for,
since it asked, by this app's account (``whose``); and, only after a call that never said how it ended (killed, or its worker
lost), what this app's account has merged since that call began (``_since_call``). Everything else is somebody else's: said with
GitHub's name for who it was, never in ``merged``, with no policy's record on it. Where the app's account is also a person's own,
the commit and the time are all there is to tell the two apart.

**What a step and an ending say** (``_Progress.known``): each call of the plugin speaks of itself alone, and a read that failed
can't see what an earlier call merged. So every ``again`` step, and every ending, says what the landing itself knows of all its
calls: what merged, whose, which merge was asked for and not answered, or that it has merged nothing.

**How it ends** (item 1018: "not merged: … nothing done" was once told of two merged PRs; ``stopped``):

| when it stopped | status | ``error`` |
| -- | -- | -- |
| the set merged, some of it by this landing, nothing failed | ``done`` | "" |
| the same, and something after it failed (the read, advance, the tips, the recheck, its worker) | ``done`` | "": a failed ``notice`` step tells it, no new merge is needed |
| the set merged, none of it by this landing as far as is known | ``failed`` | "this landing merged nothing: the set has merged without it: …" and who merged what: it isn't this landing's ``done`` |
| some merged, some not | ``failed`` | "partly merged: … merged; still open: …": Merge again lands the rest |
| nothing merged, a merge asked for and not answered | ``failed`` | "not known to have merged: the merge of … asked for, …; still open: …" |
| nothing merged | ``failed`` | "not merged: …" |
| no answer to the last try either | ``failed`` | as the rows above, the reason ending "(asked 6 times)" |
| its merge call never said, and the read after it fails too | ``failed`` | "nothing is known to have merged (…)" |
| its worker was lost (``lost_end``, by ``core.liveness``) | as the rows above | "lost: …", then which merged, as above |

A PR merged by hand is never counted as the landing's (``outcome``): only named.

**Its last step**, once it has ended ``done``: the issue's instance is stopped (``landed_stops.stop_landed``, backlog item
181), an instance op of its own; whatever comes of it, the landing stays as it ended.

What reads a landing goes by ``done`` (``landed`` where the machine's kept answer is from before the merge), and by
``merged`` and ``tips``, whatever the status, for what merged. A landing never pauses (JSW-92): a conflict is merge's refusal, and Merge is asked again once it
is resolved (Resolution rows record the attempts). Once it has landed, ``tips`` holds each merged PR's base tip.

**Merged outside the app** (``merged_outside``): the machine's kept answer (``machine.read_next``, read by the instances'
sync, the conflict check, the merge check and a landing) starts reading ``merged`` with no landing of the app's behind
it (JSW-93: ``repos.sh gate``, which told it before, is deleted).

**Before merging** (``merge_check``, read on request when the row asks): the machine's answer, read now (``repos.sh
next``), then each open PR's CI (its head commit's GitHub Actions runs, then their jobs: ``head_runs``, JSW-28,
JSW-178), which of the workspace's checks are judged after the members merge, whether it changes a sensitive path (``SENSITIVE``), and its size,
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
import socket
import subprocess
import time
from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import entries, instance_guard, liveness, worker_proc
from .events import emit
from .instances import stack_env
from .models import Instance, Landing, Run, UserEntry
from .safe_git import safe_git
from .stack_branches import BranchesError, branches_of

LIVE = liveness.LIVE
GH_TIMEOUT_S = 60
# repos.sh merge reads, merges, runs the lander and merges the landing PR in one call (JSW-92): minutes with members.
MERGE_TIMEOUT_S = 900
WAIT_POLL_S = liveness.HEARTBEAT_S
PROXY_ENV = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy")
# git over SSH: repos.sh next and conflicts fetch from the project's remotes (JSW-32), as a skill run does.
SSH_ENV = ("SSH_AUTH_SOCK", "SSH_AGENT_PID")
SENSITIVE_DIRS = (".jst/", "stack.d/", ".github/workflows/")
SENSITIVE_FILES = ("stack",)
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


class NotMerged(LandingError):
    """It stopped before a merge, ``why`` its reason: told as "not merged: …" only while nothing of the set has merged
    (``stopped`` decides, with what merged before)."""

    def __init__(self, why: str):
        super().__init__(f"not merged: {why}")
        self.why = why


class MergedElsewhere(LandingError):
    """The set has merged, and none of its merges is known to be this landing's: ``stopped`` says whose they are."""


class Unread(NotMerged):
    """A read before a merge call wasn't complete (JSW-179): asked again, as a merge call that ends unknown is."""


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


def merged_outside(instance_id: int, reason: str) -> bool:
    """The machine has just started reading ``merged`` (JSW-44; ``repos.sh next`` since JSW-93): when no landing of the issue merged anything, or is
    merging now, its PRs were merged outside the app (by hand on GitHub, or a session's own ``gh``): the instance says
    so (``merged_outside_at``, the card) and an event records it. True when it was."""
    with transaction.atomic():
        instance = Instance.objects.select_for_update(of=("self",)).select_related("project").filter(pk=instance_id).first()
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
    ``qa``, ``after`` (what failed once the set had merged: it needs no new merge), ``merged`` ``[{repo, slug, number, commit}]`` (the PRs this call merged), ``others`` ``[{repo, slug,
    number, commit, by}]`` (JSW-179: those it asked to merge and somebody else merged, on the head ``commit``), ``ci`` ``{state, slug, number,
    head}`` or None (the CI gate that stopped it: ``pending`` is waited for, ``red`` stops), ``unstarted`` ``{slug, number,
    workflows}`` or None (the required workflows with no run on that head at all, JSW-178), ``unanswered`` ``[{what,
    slug, number, commit}]`` (JSW-179: what GitHub didn't answer about and may have done, ``what`` ``merge``, its PR and
    head, or ``land``, the lander's commit), ``landed`` ("" for ``-``),
    ``did`` and ``notices`` ``[{key, notice}]`` (advance's, run once the set merged), ``state``, ``reason``, ``error``.
    The error's words are shown, never read.

    The plugin's contract: ``contract: repos-merge`` in machine/merge.sh, its cases in
    ``skills/_shared/contracts/repos-merge.txt`` (``core/tests/test_contracts.py``); its refusals by the entry,
    ``user-entry.txt``.
    """
    found: dict = {"merged": [], "did": [], "notices": [], "ci": None, "unstarted": None, "entry": None,
                   "unanswered": [], "others": []}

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
        elif key == "other":
            repo, ref, commit, by = (value.split() + ["", "", "", ""])[:4]
            slug, number = pr(ref)
            found["others"].append({"repo": repo, "slug": slug, "number": number, "commit": commit,
                                    "by": "" if by == "-" else by})
        elif key == "ci" and found["ci"] is None:
            state, _, rest = value.partition(" ")
            ref, _, head = rest.partition(" ")
            slug, number = pr(ref)
            found["ci"] = {"state": state, "slug": slug, "number": number, "head": head}
        elif key == "unstarted" and found["unstarted"] is None:
            ref, _, names = value.partition(" ")
            slug, number = pr(ref)
            found["unstarted"] = {"slug": slug, "number": number, "workflows": names.split()}
        elif key == "unanswered":
            what, _, rest = value.partition(" ")
            ref, _, commit = rest.partition(" ")
            slug, number = pr(ref) if what == "merge" else (ref, None)
            found["unanswered"].append({"what": what, "slug": slug, "number": number, "commit": commit})
        elif key == "entry" and found["entry"] is None:  # contracts/user-entry.txt: the entry's line, first
            ident, _, started = value.partition(" ")
            found["entry"] = {"id": int(ident) if ident.isdigit() else None, "started": started}
        elif key == "did":
            found["did"].append(value)
        elif key == "notice":
            issue, _, notice = value.partition(" ")
            found["notices"].append({"key": issue, "notice": notice})
        elif key in ("key", "story", "refreshed", "qa", "landed", "after", "state", "reason", "error") and key not in found:
            found[key] = "" if value == "-" and key == "landed" else value
    return found


# --- what an issue allows -----------------------------------------------------------------------


def latest_worktree_run(instance: Instance) -> Run | None:
    """The worktree's latest executor or reviewer run: a QA run (JSW-51) never pushes, so it changes no approval."""
    from .setup_runs import CHANGE_KINDS

    return instance.own_runs().filter(kind__in=CHANGE_KINDS).order_by("-created", "-pk").first()


def merged_by_machine(instance: Instance, latest: Run | None = None) -> bool:
    """The story machine (``repos.sh next``, kept per issue) last read ``merged`` here, after the worktree's latest run
    (``latest``, read when not given): the issue's PRs landed, by a landing of the app or by hand. A read before that
    run is about earlier work."""
    from .machine import answer_of

    answer = answer_of(instance.project, instance.issue_key) if instance.issue_key else None
    if answer is None or answer.state != "merged" or answer.read_at is None:
        return False
    latest = latest if latest is not None else latest_worktree_run(instance)
    return latest is None or answer.read_at > latest.created


def landed(project, key: str) -> Landing | None:
    """The issue's landing that merged its set, while that still is the last word on it: its latest landing, ``done``,
    no executor or reviewer run since, and no complete read of the machine since (which then decides). It answers for
    the machine when the read after the merge failed: the answer kept is then from before it."""
    from .machine import answer_of
    from .setup_runs import CHANGE_KINDS

    latest = project.landings.filter(issue_key=key).order_by("-created", "-pk").first()
    if latest is None or latest.status != "done" or latest.finished is None:
        return None
    if project.runs.filter(issue_key=key, kind__in=CHANGE_KINDS, created__gt=latest.finished).exists():
        return None
    answer = answer_of(project, key)
    read = answer is not None and answer.read_at is not None and not answer.error and answer.state != "unknown"
    return None if read and answer.read_at > latest.finished else latest


def machine_conflict(instance: Instance) -> str:
    """The machine's conflict for the issue ("" when the last ``repos.sh next`` read completely isn't ``conflict``):
    its reason (JSW-92: the pause is decided by the machine's state). An unknown read since keeps it
    (``MachineAnswer.known``): unknown is never "not conflict"."""
    from .machine import answer_of

    answer = answer_of(instance.project, instance.issue_key) if instance.issue_key else None
    if answer is None or answer.known != "conflict":
        return ""
    if answer.state == "unknown":
        return (f"repos.sh next last read conflict ({answer.known_reason or 'no reason given'}); its latest read is "
                f"unknown: {(answer.answer or {}).get('reason') or 'read again'}")
    return answer.known_reason or "repos.sh next reads conflict"


def conflict_sensitive(instance: Instance) -> list[str]:
    """The files of the issue's base conflict a human resolves, grant or not (JSW-33), as ``<repo>:<path>``: the
    ``sensitive`` column of ``repos.sh conflicts``' base rows that conflict, as last read here (``core.conflicts``).
    ``repos.sh next`` names no files (contracts/repos-next.txt); the deleted gate's ``sensitive=`` was these same rows
    (JSW-93). Empty while the machine doesn't read ``conflict``."""
    if not machine_conflict(instance):
        return []
    return [f"{row['repo']}:{path}" for row in instance.merge_conflicts or []
            if row.get("base") and row.get("result") == "conflict" for path in row.get("sensitive") or []]


def fresh_sensitive(instance: Instance) -> list[str] | None:
    """``conflict_sensitive``, from the base rows read now (``conflicts.read_base``), never from stored ones: what a
    grant decides on before it starts the resolver without asking (JSW-93 review, finding 2: the rows kept by the last
    conflict check can predate the conflict the machine now reads, and their empty ``sensitive`` let a grant resolve a
    sensitive file). None when the read can't say: it failed, a base row is an ``error``, or no base row conflicts
    while the machine reads ``conflict`` (one of the two isn't current). Unknown is never "none": the card asks."""
    from .conflicts import read_base

    rows = read_base(instance)
    if rows is None or any(row["result"] == "error" for row in rows) \
            or not any(row["result"] == "conflict" for row in rows):
        return None
    return [f"{row['repo']}:{path}" for row in rows if row["result"] == "conflict" for path in row["sensitive"]]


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
    from .setup_runs import HOLDS_WORKTREE

    if instance.retired:  # first: nothing below reads a kept row's (missing) worktree (JSW-26)
        return instance.retired_refusal
    if reason := instance_guard.refusal("merge", key=instance.issue_key):  # an instance merges nothing (JSW-126)
        return reason
    if not instance.issue_key or not instance.branch:
        return "this worktree isn't on an issue branch"
    if instance.state == "stale" or not os.path.isdir(instance.worktree_path):
        return "its worktree is gone"
    busy = instance.project.runs.filter(liveness.BUSY, kind__in=HOLDS_WORKTREE,
                                        checkout_path=instance.worktree_path).first()
    if busy is not None:
        return f"a {busy.get_kind_display()} run is {liveness.standing(busy)} in this worktree (run {busy.pk})"
    if instance.ops.filter(action="wipe", status__in=LIVE).exists():
        return "a wipe of this worktree is under way"
    from .resolutions import latest as latest_resolution

    res = latest_resolution(instance)
    if res is not None and res.status == "resolving" and res.by == "hand":  # the merge screen writes in the worktree
        return (f"{res.started_by or 'someone'} is resolving the merge conflict on the merge screen (resolution "
                f"{res.pk}): the worktree is busy until it is saved or abandoned")
    if merged_by_machine(instance):  # read merged since the worktree's latest run
        answer = answer_of(instance.project, instance.issue_key)
        return f"already merged: repos.sh next reads merged ({(answer.answer or {}).get('reason') or 'no reason given'})"
    if (merged := landed(instance.project, instance.issue_key)) is not None:
        return f"already merged by landing {merged.pk}" if merged.merged else \
            f"already merged, as landing {merged.pk} found it"  # a row from before JSW-179: done, and none of it its own
    return ""


def note_held(landing_ids: list[int]) -> int:
    """The sensor found Dagster holding these landings' runs: their queued clock restarts."""
    return liveness.note_held(Landing, landing_ids)


def queue_landing(instance: Instance, *, by: str, policy: dict | None = None, agent=None) -> Landing:
    """A queued landing of ``instance``'s issue, or :class:`LandingRefused`. ``policy``: an agent's merge by policy,
    what ``core.merge_policy`` checked (JSW-44), kept on the row, named in its event and in a comment on each PR.
    ``agent``: the agent session that asked (JSW-116, ``actors.agent_session_of``): its ``jsw wait --mine`` watches the
    landing, and ``landing.queued``'s ``by_agent_session`` says it asked (its own queue doesn't wake it)."""
    instance_guard.refuse("merge", key=instance.issue_key)  # 403 (JSW-126)
    # A lost landing never blocks the next one. Before the transaction: it reads what the lost one merged (``lost_end``).
    liveness.expire(instance.project.landings.all())
    with transaction.atomic():
        instance = Instance.objects.select_for_update(of=("self",)).select_related("project").get(pk=instance.pk)
        project = instance.project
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
    instance_guard.refuse("cancel a landing", key=landing.issue_key)  # JSW-126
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
        self.unsure = False  # a merge call ended without saying whether it merged (killed on its timeout, or broken)
        self.unread = False  # the last one ended unknown (exit 4): it said what it did, never what became of the set
        # PRs whose merge a call asked for and GitHub didn't answer in time (JSW-179): {ref: [{slug, number, commit, since}]},
        # a row for each commit asked for, since when the first call that did began (ISO). Merged on one of them after that, it
        # is this landing's (whose). Kept on its step too: a lost landing's end reads it there (lost_end).
        self.late: dict[str, list[dict]] = {}
        self.others: dict[str, str] = {}  # by ref, whose merge it was, in words: not this landing's
        self.landers: dict[str, bool] = {}  # the lander's commits its calls pushed, and whether GitHub answered the push
        # The entry of the last merge call whose whole answer is on the row (``heard``), on every step since: a lost landing's end
        # knows by it whether a call was still running (lost_end).
        self.call = 0

    def heard(self, entry: UserEntry) -> None:
        """That call has ended, and what it said is on the row, the merges asked for and not answered too (after the last try no
        pause follows to keep them): kept with the last step there is, no step of its own."""
        self.call = entry.pk
        if self.steps:
            self.steps[-1].update(call=entry.pk, **self.unanswered())
            Landing.objects.filter(pk=self.landing.pk, status="running").update(steps=self.steps, heartbeat_at=timezone.now())

    def theirs(self, ref: str, said: str, *, live: bool = True) -> None:
        """Somebody else merged it: said once, on a step."""
        self.late.pop(ref, None)
        self.others[ref] = said
        (self.step if live else self.add)("merge", said)

    def ask(self, row: dict) -> None:
        """A merge asked for and not answered: counted from the first call that asked for that commit."""
        rows = self.late.setdefault(f"{row['slug']}#{row['number']}", [])
        if not any(r.get("commit") == row.get("commit") for r in rows):
            rows.append(row)

    def unanswered(self) -> dict:
        """What a step keeps of ``late`` for a restart: every commit asked for."""
        rows = [row for rows in self.late.values() for row in rows]
        return {"unanswered": rows} if rows else {}

    def asked(self) -> str:
        """What was asked for and not answered, in words ("" for nothing). Of a merge only that GitHub hasn't confirmed it: its
        call may have been answered, and the read after it not (contracts/repos-merge.txt, ``unanswered=merge``)."""
        said = [f"the merge of {', '.join(self.late)} asked for, not confirmed by GitHub yet: it may still go through"] if self.late else []
        if self.landers and not list(self.landers.values())[-1]:
            said.append(f"the lander's commit {list(self.landers)[-1]} pushed, no answer from GitHub")
        return "; ".join(said)

    def known(self) -> str:
        """What this landing knows of all its calls so far, in one sentence."""
        said = [f"{', '.join(self.merged)} merged"] if self.merged else []
        said += [*self.others.values(), *([self.asked()] if self.asked() else [])]
        if self.landers and list(self.landers.values())[-1]:
            said.append(f"the lander's commit {list(self.landers)[-1]} pushed")
        return f"So far: {'; '.join(said)}" if said else "So far this landing has merged nothing"

    def add(self, step: str, detail: str, ok: bool = True, **more) -> None:
        """A step on the row's next save."""
        self.steps.append({"step": step, "ok": ok, "detail": detail[:500], "at": timezone.now().isoformat(),
                           **({"call": self.call} if self.call else {}), **more})

    def after(self, why: str) -> None:
        """What failed once every PR had merged: told, and never a failed landing."""
        self.add("notice", f"every PR has merged, no new merge is needed; what failed after it: {why}", ok=False)

    def begun(self, detail: str) -> None:
        """The last step's pause is over, in other words: the try it waited for has begun (``begun``, at its ``next_at``)."""
        self.steps[-1].update(detail=detail[:500], begun=True)
        self._save(self.steps[-1]["step"], True)

    def step(self, step: str, detail: str, ok: bool = True, **more) -> None:
        self.add(step, detail, ok, **more)
        self._save(step, ok)

    def _save(self, step: str, ok: bool) -> None:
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


def holder(landing: Landing) -> str:
    """The landing's name in the plugin's locks (``JSW_HOLDER``, contracts/repos-merge.txt): "landing <id> …", the app and
    the machine in it, so no other app's landing has it. A lock under this very name is taken over at once, which is right
    only because a landing never has two calls at a time."""
    from .jobs import app_url

    return f"landing {landing.pk} ({app_url()}, {socket.gethostname()})"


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
    """A merge by policy says on each PR it merged who asked and what was checked (JSW-44), with the approved commit of that PR
    alone (JSW-179): another PR of the set may have been merged by somebody else, on a commit nobody approved. On a PR the
    policy didn't list (the landing PR its lander opened later): the approved commits of the PRs this landing merged itself, or
    none, never the whole set's (``policy["summary"]``). The PR has merged: a comment that couldn't be posted is said, never a
    failed landing."""
    from .merge_policy import summary

    if not landing.policy.get("summary"):
        return
    listed = {f"{pr['slug']}#{pr['number']}": pr for pr in landing.policy.get("prs") or []}
    for row in merged:
        if row["number"] is None:
            continue
        ref = f"{row['slug']}#{row['number']}"
        own = [listed[ref]] if ref in listed else [pr for name, pr in listed.items() if name in progress.merged]
        later = {f"{pr['slug']}#{pr['number']}" for pr in landing.policy.get("after_land") or []}  # not green yet when checked
        green = sum(f"{pr['slug']}#{pr['number']}" not in later for pr in own)
        said = summary({**landing.policy, "prs": own, "heads": None, "checks_green": green})
        body = f"{said} (landing {landing.pk}, jira-sdlc-web)"
        code, out, err = gh(landing.project, "pr", "comment", str(row["number"]), "-R", row["slug"], "--body", body)
        progress.step("comment", f"{ref}: {'the record posted' if code == 0 else _said(code, out, err)}", ok=code == 0)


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
        raise NotMerged(f"{why}")
    row = read_next(landing.project, landing.issue_key, by=f"landing {landing.pk}")
    if row.error:
        raise Unread(f"repos.sh next can't be read, so the bases aren't known: {row.error}")
    answer = row.answer or {}
    if answer.get("state") == "unknown":
        raise Unread(f"repos.sh next reads unknown ({answer.get('reason') or 'no reason given'}), so not every open head "
                     "is known")
    rows = [{"repo": r.get("repo") or ".", "slug": r["slug"], "number": r["pr"], "base": r["base"], "head": r["head"]}
            for r in answer.get("repos") or [] if r["state"] == "OPEN" and r["pr"] is not None]
    if why := _base_refusal(landing.project, landing.issue_key, rows):
        progress.step("merge", why, ok=False)
        raise NotMerged(f"{why}")
    own, cwd = {str(sha)[:12] for sha in landed}, merge_cwd(landing)
    lander = [r for r in rows if r["head"] and str(r["head"])[:12] in own
              and lander_vouched(cwd, str(r["head"]), checked, r["base"])]
    why, _ = app_approval(landing.project, landing.issue_key, [r for r in rows if r not in lander])
    if why:
        progress.step("merge", why, ok=False)
        raise NotMerged(f"{why}")
    checked.update(str(r["head"])[:12] for r in rows if r["head"])


def _not_started(answer: dict, said: str) -> str:
    """A required check with no run at all on the head (``parse_merge``'s ``unstarted``), and the way on."""
    never = answer["unstarted"]
    return (f"{never['slug']}#{never['number']}: {', '.join(never['workflows'])} {said}: close the pull request on GitHub "
            "and open it again (this starts the check, and the approval stays on the commit), then Merge again")


class _Unstarted:
    """The required checks a landing's calls find with no run at all, by PR and head: how long on the same head, and
    whether it was said. On 25 December GitHub started a check only once its PR was closed and opened again (JSW-178)."""

    def __init__(self):
        self.since: dict[tuple, float] = {}
        self.told: set[tuple] = set()

    def seen(self, answer: dict) -> str:
        """What to say after this call: once per head, when its checks haven't started for ``JSW_LANDING_CI_START_S``."""
        ci = answer["ci"]
        head = (ci["slug"], ci["number"], ci["head"])
        if not answer["unstarted"]:
            self.since.pop(head, None)
            return ""
        lasted = time.monotonic() - self.since.setdefault(head, time.monotonic())
        if head in self.told or lasted < settings.JSW_LANDING_CI_START_S:
            return ""
        self.told.add(head)
        return _not_started(answer, f"not started on {ci['head']} after {int(lasted // 60)} min") \
            + " if this landing has stopped meanwhile"


def _pause(beat, until: float, waiting_for: str) -> None:
    """Waits until ``until`` (``time.monotonic``), beating: liveness loses a row quiet for 45 s."""
    while (left := until - time.monotonic()) > 0:
        if not beat():
            raise LandingError(f"the landing ended elsewhere while it waited for {waiting_for}")
        time.sleep(min(WAIT_POLL_S, left))


# What the plugin tells a person of its one call ("…: this call merged nothing, run it again", "…: it may still go through, run it
# again"): the landing asks again by itself, and says what all its calls did, and what may still go through while it may
# (_Progress.known).
_ONE_CALLS = re.compile(r"(: (this call merged nothing|nothing (more )?done|it may still go through))?[:,]? run it again$")


class _Again:
    """The tries that got no answer, or no whole one, in a row (JSW-179): each waits longer than the one before."""

    def __init__(self, progress: _Progress, beat):
        self.progress, self.beat, self.tries = progress, beat, 0

    def answered(self) -> None:
        self.tries = 0

    def wait(self, why: str) -> bool:
        """Says it, with what is known so far and when it goes on (``next_at``), and waits; or False: the last pause is over.
        Once the pause is over the step says that the next try has begun: it may take a minute itself."""
        pauses = settings.JSW_LANDING_RETRY_S
        if self.tries >= len(pauses):
            return False
        pause, self.tries = pauses[self.tries], self.tries + 1
        turn = f"try {self.tries + 1} of {len(pauses) + 1}"
        why = _ONE_CALLS.sub("", why)
        # the reason gives way, never what is known: a step's detail is cut at 500
        said = f"{why if len(why) <= 200 else why[:199] + '…'}. {self.progress.known()}"
        self.progress.step("again", f"asking again in {pause} s, {turn}: {said}",
                           next_at=(timezone.now() + timedelta(seconds=pause)).isoformat(), **self.progress.unanswered())
        _pause(self.beat, time.monotonic() + pause, "an answer")
        self.progress.begun(f"waited {pause} s, {turn} has begun: {said}")
        return True

    def told(self, why: str) -> str:
        return f"{why} (asked {self.tries + 1} times)" if self.tries else why


def late_merges(landing: Landing, progress: _Progress) -> list[dict]:
    """The PRs whose merge got no answer in time (``progress.late``) and that GitHub has merged as this landing asked
    (``whose``): the landing's own, told once. Merged otherwise it is somebody else's: said, in ``progress.others``, and not
    answered here, so no policy's record goes on it. One it can't be asked about, or that isn't merged, stays: the next call,
    or the landing's end, asks again; not once its head has moved, since a merge is pinned to the commit it asked for."""
    found = []
    for ref, asked in list(progress.late.items()):
        if ref in progress.merged:  # a later call merged it, or found it merged and said so
            del progress.late[ref]
            continue
        merge, _ = merged_pr(landing.project, asked[0]["slug"], asked[0]["number"])
        if merge is None:
            continue
        if merge["at"] is None:
            if not _may_still(asked, merge["head"]):
                del progress.late[ref]
                progress.step("merge", f"{ref}: the merge asked for on {_commits(asked)} didn't go through, and can't any more: "
                                       f"its head is {merge['head'][:12]} now")
            continue
        del progress.late[ref]
        if other := whose(ref, asked, merge):
            progress.theirs(ref, other)
            continue
        slug, number = asked[0]["slug"], asked[0]["number"]
        found.append({"repo": _repo_of(landing, slug), "slug": slug, "number": number, "commit": ""})
        progress.merged.append(ref)
        progress.step("merge", f"{ref} merged (GitHub confirmed it late)")
    progress.rows.extend(found)
    return found


def whose(ref: str, asked: list[dict], merge: dict) -> str:
    """"" when ``merge`` (``merged_pr``) is what this landing asked for (``asked``, ``progress.late``'s rows): on that commit,
    since it asked, by this app's account. Else whose it is, as far as GitHub says: while the landing waited, a person may have
    pushed another commit and merged it, or merged the very commit asked for."""
    mine = [row for row in asked if row.get("commit") and merge["head"].startswith(row["commit"])]
    if not mine:
        return _by_other(ref, merge["by"], merge["head"], f", which had asked for {_commits(asked)}")
    if merge["at"] < min(_since(row["since"]) for row in mine):
        return _before(ref, merge)
    if _somebody_else(merge):
        return _by_other(ref, merge["by"], merge["head"], ", which had asked for that commit too")
    return ""


def _since_call(ref: str, since: datetime, merge: dict) -> str | None:
    """As ``whose``, for a merge call that never said what it did (killed, or its worker lost): "" when this app's account has
    merged it since the call began (no other call of the app's runs meanwhile: the landing lock). None when GitHub names nobody,
    or its own account isn't known: whose it is can't be told."""
    if merge["at"] < since:
        return _before(ref, merge)
    if not merge["by"] or not merge["me"]:
        return None
    return _by_other(ref, merge["by"], merge["head"]) if _somebody_else(merge) else ""


def _somebody_else(merge: dict) -> bool:
    """GitHub names who merged it, and it isn't this app's account."""
    return bool(merge["by"] and merge["me"]) and merge["by"] != merge["me"]


def _by_other(ref: str, by: str, head: str, asked: str = "") -> str:
    return f"{ref} was merged{f' by {by}' if by else ''} on {head[:12]}, not by this landing{asked}"


def _before(ref: str, merge: dict) -> str:
    return f"{ref} was merged{f' by {merge["by"]}' if merge['by'] else ''} earlier, not by this landing"


def _commits(asked: list[dict]) -> str:
    return ", ".join(row["commit"] for row in asked if row.get("commit")) or "a commit it can't name"


def _may_still(asked: list[dict], head: str) -> bool:
    """Whether one of the merges asked for may still go through on an open PR whose head is ``head`` (12 hex or more; not known:
    it may): each is pinned to its commit."""
    return len(head) < 12 or any(not row.get("commit") or head.startswith(row["commit"]) for row in asked)


def _since(iso: str) -> datetime:
    return datetime.fromisoformat(iso).replace(microsecond=0)  # GitHub's merged_at has whole seconds


def _repo_of(landing: Landing, slug: str) -> str:
    """The repo of the set (``.`` or a member's path) that ``slug`` is, as the machine last read the issue."""
    from .machine import answer_of

    answer = answer_of(landing.project, landing.issue_key)
    return next((r.get("repo") or "." for r in ((answer.answer or {}).get("repos") or [] if answer else [])
                 if r.get("slug") == slug), ".")


def land(landing: Landing, progress: _Progress, beat) -> dict:
    """The landing (JSW-92): ``repos.sh merge`` with a new entry per call (``merge_entry``), the same merge, lander and order
    as the user's ``user.sh merge``: it confirms the landing with the app, reads the issue in full, and merges what an
    approval covers or refuses with its reason. What is the app's: the queue (one landing at a time per project), the
    grants (``merge_policy``), and the CI wait: while merge stops on ``ci=pending`` (the field, never its words) it is
    run again every ``JSW_LANDING_CI_POLL_S``, up to ``JSW_LANDING_CI_WAIT_S``, beating meanwhile (``_Unstarted`` watches a
    check that never starts); and while it ends unknown (exit 4), again after growing pauses (``_Again``). Nothing read is kept past this call: a landing asked again reads all of it anew. Its answer, once
    merged, its ``merged`` every call's (``progress.rows``)."""
    instance = Instance.objects.filter(pk=landing.instance_id).select_related("project").first()
    if instance is None:
        raise LandingError("the worktree's instance row is gone: refresh the instances and merge again")
    if merged_by_machine(instance):  # merged by hand while it was queued: nothing is left to merge
        raise MergedElsewhere(MERGED_WITHOUT)
    if reason := refusal(instance):  # asked for a while ago, maybe: a run in the worktree since, a wipe
        raise NotMerged(f"{reason}")
    wait_s, poll_s = max(0, settings.JSW_LANDING_CI_WAIT_S), max(1, settings.JSW_LANDING_CI_POLL_S)
    deadline, waiting, story = time.monotonic() + wait_s, False, is_land(landing)
    checked: set[str] = set()  # the heads a policy check passed (12 hex): what a lander's commit may stand on
    never, again = _Unstarted(), _Again(progress, beat)
    while True:
        if landing.policy:  # before every call: what waited (in the queue, on CI, for an answer) is checked again
            try:
                policy_check(landing, progress, list(progress.landers), checked)
            except Unread as exc:  # it says nothing of the merge calls: only an answered one starts the pauses anew
                if again.wait(exc.why):
                    continue
                progress.unread = True
                progress.step("merge", again.told(exc.why), ok=False)
                raise NotMerged(again.told(exc.why)) from None
        entry = merge_entry(landing, story)  # one per call: the confirm uses it
        code, out, err = _run(merge_argv(landing, story), merge_cwd(landing), MERGE_TIMEOUT_S,
                              {**entries.entry_env(entry), "JSW_HOLDER": holder(landing)})
        answer = parse_merge(out)
        progress.rows.extend(answer["merged"])
        for row in answer["merged"]:
            progress.merged.append(f"{row['slug']}#{row['number']}")
            progress.step("merge", f"{row['slug']}#{row['number']} merged ({row['commit']})")
        merged = [*answer["merged"], *late_merges(landing, progress)]  # and what an earlier call merged, unanswered
        for row in answer["others"]:  # asked for, and merged by somebody else; one an earlier call asked for is late_merges' to tell
            ref = f"{row['slug']}#{row['number']}"
            if ref not in progress.merged and ref not in progress.others and ref not in progress.late:
                progress.theirs(ref, _by_other(ref, row["by"], row["commit"]))
        if merged:
            comment_policy(landing, merged, progress)
        if answer.get("landed"):
            progress.landers.pop(answer["landed"], None)  # the last one named is the one there is
            progress.landers[answer["landed"]] = True
            progress.step("land", f"the lander's commit {answer['landed']}")
        for row in answer["unanswered"]:
            if row["what"] == "merge" and row["number"] is not None:
                progress.ask({"slug": row["slug"], "number": row["number"], "commit": row["commit"],
                              "since": entry.created.isoformat()})
            elif row["what"] == "land":  # its own commit, if the next read finds it on the branch
                progress.landers[row["commit"]] = False
                progress.step("land", f"the lander's commit {row['commit']}: pushed, and GitHub hasn't answered")
        for notice in answer["notices"]:
            progress.step("notice", f"{notice['key']} {notice['notice']}")
        if code in (0, 1, 4):  # it said how it ended; any other end says nothing of its merges
            progress.heard(entry)
        if code == 0 and answer.get("state") == "merged" and not progress.merged:
            raise MergedElsewhere(MERGED_WITHOUT)
        if code == 0 and answer.get("state") == "merged":
            progress.step("merged", "repos.sh merge reads merged" + (f": {'; '.join(answer['did'])}" if answer["did"] else ""))
            if answer.get("after"):
                progress.after(answer["after"])
            for ref in progress.late:  # the set has merged, and GitHub can't say when this one did
                progress.add("merge", f"{ref} has merged; whether this landing merged it isn't known", ok=False)
            return {**answer, "merged": list(progress.rows)}  # every call's: the members merged before a CI wait too
        if code == 0:  # a Land whose refresh asks QA again: nothing more merges now
            raise LandingError(f"not landed: repos.sh merge stopped at {answer.get('state') or '?'}: "
                               f"{answer.get('reason') or 'no reason given'}")
        if code == 4:
            if again.wait(answer.get("error") or _said(code, out, err)):
                continue
        else:
            again.answered()
        ci = answer["ci"]
        if code == 1 and ci is not None and ci["state"] == "pending" and time.monotonic() < deadline:
            if not waiting:
                progress.step("ci", f"{ci['slug']}#{ci['number']}: waiting on its CI on {ci['head']}, up to "
                                    f"{max(1, wait_s // 60)} min")
                waiting = True
            if said := never.seen(answer):
                progress.step("ci", said)
            _pause(beat, min(time.monotonic() + poll_s, deadline), "CI")
            continue
        progress.unread, progress.unsure = code == 4, code not in (1, 4)
        why = answer.get("error") or (f"repos.sh merge timed out after {MERGE_TIMEOUT_S // 60} min" if code is None
                                      else _said(code, out, err))
        if ci is not None and ci["state"] == "pending" and answer["unstarted"]:
            why = _not_started(answer, f"still not started on {ci['head']} after {max(1, wait_s // 60)} min")
        elif ci is not None and ci["state"] == "pending":
            why = f"{ci['slug']}#{ci['number']}: no finished CI on {ci['head']} after {max(1, wait_s // 60)} min ({why})"
        why = again.told(_ONE_CALLS.sub("", why) if code == 4 else why)
        progress.step("merge", why, ok=False)
        raise NotMerged(f"{why}")


def base_tips(landing: Landing, merged: list[dict], progress: _Progress) -> list[dict]:
    """Each merged PR's base tip, as GitHub has it now. Its base is the machine's last read of the issue (``repos.sh
    next``'s rows), else the worktree's recorded base, else its repo's base branch (its own ``stack.d/stack.conf``,
    JSW-148); a repo with none of them is a failed step naming why, never a default name.

    The plugin's contract: ``contract: gh`` in gh.sh, its cases in ``skills/_shared/contracts/gh.txt``
    (``core/tests/test_contracts.py``).
    """
    from .machine import answer_of

    answer = answer_of(landing.project, landing.issue_key)
    bases = {r["slug"]: r["base"] for r in ((answer.answer or {}).get("repos") or [] if answer else [])
             if r.get("base") not in (None, "", "-")}
    def fallback(repo: str) -> str:
        if recorded := (base_of(landing.instance) if landing.instance else ""):
            return recorded
        path = landing.project.repo_path if repo in ("", ".") else os.path.join(landing.project.repo_path, repo)
        try:
            return branches_of(path, landing.project.repo_path).base
        except BranchesError as exc:
            progress.step("tip", f"{row['slug']}: its base isn't known: {exc}", ok=False)
            return ""

    tips, seen = [], set()
    for row in merged:
        base = bases.get(row["slug"]) or fallback(row["repo"])
        if not base:
            continue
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


def merge_called(landing: Landing) -> UserEntry | None:
    """The entry of the landing's latest ``repos.sh merge`` call (one per call, made as it begins); None when it made none."""
    return landing.entries.order_by("-created", "-pk").first()


MERGED_QUERY = ('query {{ viewer {{ login }} repository(owner: "{owner}", name: "{name}") {{ pullRequest(number: {number}) '
                '{{ mergedAt headRefOid mergedBy {{ login }} }} }} }}')
MERGED_JQ = ("[.data.repository.pullRequest.mergedAt, .data.repository.pullRequest.headRefOid, "
             ".data.repository.pullRequest.mergedBy.login, .data.viewer.login] | @tsv")


def merged_pr(project, slug: str, number: int) -> tuple[dict | None, str]:
    """``({at, head, by, me}, "")``: when the PR merged (None: it hasn't), its head (a merged PR's stays the commit that merged),
    who merged it ("" when GitHub names nobody) and this app's own account (the PAT's), in one answer of GitHub's; or
    ``(None, why)`` when it can't be told.

    The plugin's contract: ``contract: gh`` in gh.sh, the ``pr-merged`` case of ``skills/_shared/contracts/gh.txt``
    (``core/tests/test_contracts.py``).
    """
    owner, _, name = slug.partition("/")
    code, out, err = gh(project, "api", "graphql", "-f",
                        f"query={MERGED_QUERY.format(owner=owner, name=name, number=number)}", "--jq", MERGED_JQ)
    at, head, by, me = (out.strip("\r\n").split("\t") + ["", "", "", ""])[:4]
    if code == 0 and not at and SHA_RE.match(head):
        return {"at": None, "head": head, "by": "", "me": me}, ""
    try:
        when = parse_datetime(at) if code == 0 else None
    except ValueError:
        when = None
    if when is None or when.tzinfo is None or not SHA_RE.match(head):
        return None, _said(code, out, err)
    return {"at": when, "head": head, "by": by, "me": me}, ""


def outcome(landing: Landing, progress: _Progress) -> tuple[str, str]:
    """What the issue's set reads once the landing stopped, read again now (``read_after``): ``("merged", "")``;
    ``("elsewhere", whose merges they are)`` when it has merged and none of it is known to be this landing's; ``("partly",
    which merged, which merge got no answer, which are still open)``; ``("nothing", "", or what somebody else merged and, after
    a call that ended unknown, which are still open)``; ``("unknown", why it can't be read)`` when nothing is known to have
    merged.

    A PR that reads merged, and that no landing on record merged, is looked up on GitHub (``merged_pr``). One whose own merge got
    no answer (``progress.late``, JSW-179) is judged by ``whose``. While a merge call never said what it merged
    (``progress.unsure``), another one is judged by ``_since_call``. Else each of the landing's calls did say what it merged
    and what it asked for, so what else has merged isn't the landing's. One that can't be read, or that GitHub names nobody for,
    is told as merged, not whose. Only the landing's own are in ``merged``."""
    row = read_after(landing)
    answer = (row.answer or {}) if row is not None and not row.error else {}
    state = answer.get("state") or "unknown"
    prs = [r for r in answer.get("repos") or [] if r["pr"] is not None]
    unsaid = []
    told = {url for urls in landing.project.landings.filter(issue_key=landing.issue_key)
            .values_list("merged", flat=True) for url in urls or []} | set(progress.merged)
    called = merge_called(landing)
    since = (called.created if called else landing.started or landing.created).replace(microsecond=0)  # GitHub's times: whole seconds
    for r in prs:
        ref = f"{r['slug']}#{r['pr']}"
        if ref in progress.late and (r["state"] == "CLOSED" or r["state"] == "OPEN" and not
                                     _may_still(progress.late[ref], str(r["head"] or ""))):
            del progress.late[ref]  # what was asked for can't go through any more: it is still open, no more
        if r["state"] != "MERGED" or ref in told or ref in progress.others:
            continue
        rows = progress.late.pop(ref, None)
        merge, why = merged_pr(landing.project, r["slug"], r["pr"])
        if merge is not None and merge["at"] is None:
            merge, why = None, "GitHub doesn't show it merged yet"
        if rows is None and not progress.unsure:  # its calls named what they merged and asked for: not this one
            progress.theirs(ref, _by_other(ref, merge["by"], merge["head"]) if merge else
                            f"{ref} has merged, not by this landing", live=False)
            continue
        other = None if merge is None else whose(ref, rows, merge) if rows is not None else _since_call(ref, since, merge)
        if other is None:
            unsaid.append(ref)
            progress.add("merge", f"{ref} has merged; whether this landing merged it isn't known: "
                                  f"{why or 'GitHub does not say who merged it'}", ok=False)
        elif other:
            progress.theirs(ref, other, live=False)
        else:
            progress.rows.append({"repo": r["repo"], "slug": r["slug"], "number": r["pr"], "commit": ""})
            progress.merged.append(ref)
            progress.add("merge", f"{ref} merged (repos.sh next reads it)")
    if state == "merged" and progress.merged:
        progress.add("merged", "repos.sh next reads merged")
        return "merged", ""
    if state == "merged":
        whole = f"the set has merged, and whether this landing merged {', '.join(unsaid)} isn't known" if unsaid else MERGED_WITHOUT
        return "elsewhere", "; ".join([whole, *progress.others.values()])
    unread = (row.error if row is not None else "") or answer.get("reason") or "no answer"
    names = [*progress.merged, *(f"{ref} (by this landing or not isn't known)" for ref in unsaid)]
    asked, others = progress.asked(), "; ".join(progress.others.values())
    # what was never asked for: one whose merge may still go through is said as that, not as still open
    still = ", ".join(ref for r in prs if r["state"] == "OPEN" and (ref := f"{r['slug']}#{r['pr']}") not in progress.late)
    if not names and not progress.late:
        if state == "unknown" and progress.unsure:
            return "unknown", "; ".join(filter(None, [unread, asked, others]))
        return "nothing", "; ".join(filter(None, [asked, others, still and progress.unread and f"still open: {still}"]))
    rest = [asked, f"still open: {still}" if still else f"whether anything is left isn't known: {unread}" if state == "unknown"
            else "" if progress.late else f"the rest is still to land: repos.sh next reads {state}", others]
    said = f"partly merged: {', '.join(names)} merged" if names else "not known to have merged"
    return "partly", said + ("; " if names else ": ") + "; ".join(filter(None, rest))


MERGED_WITHOUT = "this landing merged nothing: the set has merged without it"
NO_NEW_MERGE = "no new merge is needed"


def stopped(landing: Landing, progress: _Progress, exc: Exception) -> str:
    """The landing's error once ``exc`` stopped it, "" when the issue's set has merged all the same: what failed is then
    a step (``_Progress.after``). A landing that merged something, or whose merge call didn't say, reads the issue again
    and that decides (``outcome``). Never "not merged" once something merged."""
    text = str(exc) if isinstance(exc, LandingError) else f"{type(exc).__name__}: {exc}"
    why, elsewhere = exc.why if isinstance(exc, NotMerged) else text, isinstance(exc, MergedElsewhere)
    if not (elsewhere or progress.merged or progress.unsure or progress.unread or progress.late or progress.others):
        return text
    end, said = outcome(landing, progress)
    if end == "merged":
        if not elsewhere:
            progress.after(why)
        return ""
    if end == "elsewhere":
        return "; ".join([*([] if elsewhere else [text]), said, NO_NEW_MERGE])
    if elsewhere:  # the read after it says otherwise, or nothing
        return "; ".join(filter(None, [text, said]))
    if end == "partly":
        return f"{said}. It stopped on: {why}"
    if end == "unknown":
        return f"nothing is known to have merged ({why}); reading it again: {said}"
    if progress.unread:  # each of its calls said what it did, and none merged anything
        return "; ".join(filter(None, [text, "this landing merged nothing", said]))
    return f"{text} ({said})" if said else text


def lost_end(landing: Landing, reason: str) -> dict:
    """How a lost landing ends (``core.liveness``, ``reason`` its): the row's ``status``, ``error``, ``steps`` and
    ``merged``. Its worker died without a word, maybe right after a merge its call hadn't handed over yet, so what the
    row says it merged is a lower bound: once it called ``repos.sh merge``, the issue is read again (``outcome``) before
    anything is said. Only a call still running can have merged something without a word (``unsure``): its entry is newer than
    the last call the steps have heard out (``_Progress.heard``). In a pause, while it waits for a check, or before the next
    call, none is, and what the steps say of its merges is all of them (JSW-179). ``done`` when the set has merged, some of it
    by this landing; else ``failed``, ``reason`` first, then what merged. Writes nothing on the row; it runs the plugin and gh,
    so never call it in a transaction."""
    progress = _Progress(landing)
    progress.steps, progress.merged = [dict(s) for s in landing.steps or []], list(landing.merged or [])
    for row in (r for s in progress.steps for r in s.get("unanswered") or []):  # merges a call asked for, unanswered
        if f"{row['slug']}#{row['number']}" not in progress.merged:
            progress.ask(row)
    if progress.steps and progress.steps[-1].get("step") == "again" and not progress.steps[-1].get("begun"):
        _never_asked_again(progress.steps[-1])
    called, heard = merge_called(landing), max((s.get("call") or 0 for s in progress.steps), default=0)
    all_merged = any(s.get("step") == "merged" and s.get("ok") for s in progress.steps)
    if all_merged and progress.merged:  # what was lost is what follows a merge
        end, said = "merged", ""
    elif progress.merged or called is not None or all_merged:
        progress.unsure = called is not None and called.pk != heard
        progress.unread = not progress.unsure
        end, said = outcome(landing, progress)
        if end == "nothing" and said and progress.unread:
            said = f"this landing merged nothing; {said}"
    else:  # queued, or it stopped before its first merge call
        end, said = "nothing", ""
    if end == "merged":
        progress.after(reason)
    elif end == "elsewhere":
        said = f"{said}; {NO_NEW_MERGE}"
    elif end == "unknown":
        said = f"nothing is known to have merged; reading it again: {said}"
    error = "" if end == "merged" else f"{reason}; {said}" if said else reason
    return {"status": "done" if end == "merged" else "failed", "error": error[:2000], "steps": progress.steps,
            "merged": progress.merged}


def _never_asked_again(step: dict) -> None:
    """The landing ended in this pause: its step says so, and names no time of a next try."""
    step["detail"] = re.sub(r"^asking again in (\d+) s, (try \d+ of \d+):", r"it ended before it asked again (after \1 s, \2):",
                            str(step.get("detail") or ""))
    step.pop("next_at", None)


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
    progress, tips, error, read = _Progress(landing), [], "", False
    with worker_proc.beating(beat):
        try:
            land(landing, progress, beat)
        except Exception as exc:  # noqa: BLE001 - the row must finish
            error, read = stopped(landing, progress, exc), True
        try:  # what every call merged, a landing that stopped after a merge included: those bases moved
            tips = base_tips(landing, progress.rows, progress)
            if progress.rows:
                if not read:
                    read_after(landing)  # before the recheck: the landed issue is merged, it conflicts with nobody
                recheck(landing, progress)
        except Exception as exc:  # noqa: BLE001 - the row must finish, as it ended: the merges are done
            if not error:
                progress.after(f"{type(exc).__name__}: {exc}")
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
    if row.status == "done":  # its last step: nobody needs the landed issue's instance (never raises)
        from .landed_stops import stop_landed

        stop_landed(row.project, row.issue_key)
    return {"landing": row.pk, **summary}


def read_after(landing: Landing):
    """The issue read again once its landing merged (``repos.sh next``): merged is known at once, never a sync later.
    Its ``MachineAnswer``, None when the read raised."""
    from .machine import read_next

    try:
        return read_next(landing.project, landing.issue_key, by=f"landing {landing.pk}")
    except Exception:  # noqa: BLE001 - the landing has merged; the next sync reads it anyway
        return None


# --- before merging: what the merge will check ---------------------------------------------------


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


def _order(run: dict) -> tuple:
    return run.get("run_number") or 0, run.get("run_attempt") or 0, run["id"]


def _named(run: dict, workflow: str) -> bool:
    """``workflow`` names it: its file name, or its name."""
    return workflow in (run.get("name"), str(run.get("path") or "").rsplit("/", 1)[-1])


def head_runs(project, slug: str, sha: str, want=()) -> tuple[list[dict] | None, dict[str, list[str]], str]:
    """What a head's checks read (JSW-178), one way, the plugin's machine's too (``mc_ci``): the newest run of each
    workflow and event on ``sha``, and what is still open, ``{"unstarted": […], "untold": […]}``; ``(None, {}, why)`` when
    it can't be read.

    GitHub's list filtered by the commit can answer a count and no run for many minutes (25 December), so what it leaves
    open (a count above its runs, no run at all, a workflow of ``want`` without one) is looked up once in the repo's
    newest 100 runs, by exactly this commit. A workflow of ``want`` with no run in either list hasn't started; while the
    count is still above the runs of both, GitHub can't tell yet: any workflow of ``want`` may have one more run (with
    ``want`` empty, ``untold`` says how many runs). A full page whose count is higher is unknown.

    The plugin's contract: ``contract: gh`` in gh.sh and machine/collect.sh, the ``ci-*`` cases in
    ``skills/_shared/contracts/gh.txt`` (``core/tests/test_contracts.py``).
    """
    def listed(path: str) -> tuple[list[dict] | None, int, str]:
        data, why = _api_json(project, f"repos/{slug}/actions/runs?{path}per_page=100")
        if data is not None and not isinstance(data.get("workflow_runs"), list):
            data, why = None, "no list of runs"
        if data is None:
            return None, 0, f"actions runs: {why}"
        runs = [r for r in data["workflow_runs"] if isinstance(r, dict) and isinstance(r.get("id"), int)]
        count = data.get("total_count")
        return runs, count if isinstance(count, int) else 0, ""

    runs, count, why = listed(f"head_sha={sha}&")
    if runs is None:
        return None, {}, why
    if count > len(runs) >= 100:
        return None, {}, f"actions runs: {count} runs, more than one page"
    found = [r for r in runs if (r.get("head_sha") or sha) == sha]
    if not runs or count > len(runs) or any(not any(_named(r, w) for r in runs) for w in want):
        newest, _, why = listed("")
        if newest is None:
            return None, {}, why
        found += [r for r in newest if r.get("head_sha") == sha]
    once: dict[int, dict] = {}  # a run in both lists counts once: its newest attempt, updated last, completed
    for run in found:
        def state(r: dict) -> tuple:
            return r.get("run_attempt") or 0, str(r.get("updated_at") or ""), r.get("status") == "completed"
        if run["id"] not in once or state(run) > state(once[run["id"]]):
            once[run["id"]] = run
    latest: dict = {}
    for run in once.values():
        # Per workflow and event (item 162, as the plugin's mc_ci reads it): a workflow that runs on both push and
        # pull_request for one commit has two runs that count, and a failing one is never hidden by a passing one.
        # Newest by run number, then attempt: a re-run (same id, run_attempt up) is that run, pending again.
        key = (run.get("workflow_id") or run.get("path") or run.get("name"), run.get("event") or "")
        if key not in latest or _order(run) > _order(latest[key]):
            latest[key] = run  # a re-trigger is a new run: the older one no longer counts, as on GitHub
    current = sorted(latest.values(), key=lambda r: r["id"])

    def red(workflow: str) -> bool:
        return any(_named(r, workflow) and _bucket(str(r.get("status") or ""), str(r.get("conclusion") or ""))
                   in ("fail", "cancel") for r in current)
    missing: dict[str, list[str]] = {}
    if (short := count - len(once)) > 0:
        missing["untold"] = [w for w in want if not red(w)] if want else \
            [f"{short} run{'' if short == 1 else 's'} GitHub counts and doesn't list yet"]
    elif gone := [w for w in want if not any(_named(r, w) for r in current)]:
        missing["unstarted"] = gone
    return current, {k: v for k, v in missing.items() if v}, ""


def _ci_rows(project, slug: str, sha: str, want=(), after=()) -> tuple[list[dict] | None, str]:
    """The PR head's CI from the Actions API (JSW-28): the runs that count (``head_runs``), then each one's jobs, each a
    ``gh pr checks``-shaped row. The PAT can't read check runs (a fine-grained PAT has no Checks permission), so
    ``gh pr checks`` is refused. A run without jobs (a workflow that failed to start) is a row of its own, and so is
    what is still open: a workflow of ``want`` that hasn't started, or that GitHub can't tell yet, pending. A row of a
    workflow named in ``after`` (judged after the members merge) says so (``after_land``).

    The plugin's contract: ``contract: gh`` in gh.sh, its cases in ``skills/_shared/contracts/gh.txt``
    (``core/tests/test_contracts.py``).
    """
    runs, missing, why = head_runs(project, slug, sha, want)
    if runs is None:
        return None, why
    rows = []
    for run in runs:
        workflow = str(run.get("name") or "")
        jobs, why = _api_json(project, f"repos/{slug}/actions/runs/{run['id']}/jobs?per_page=100")
        if jobs is None:
            return None, f"actions jobs of {workflow or run['id']}: {why}"
        listed = [j for j in jobs.get("jobs") or [] if isinstance(j, dict)] or [run]
        for job in listed:
            status, conclusion = str(job.get("status") or ""), str(job.get("conclusion") or "")
            rows.append({"name": str(job.get("name") or workflow), "workflow": workflow,
                         "state": (conclusion if status == "completed" and conclusion else status).upper(),
                         "bucket": _bucket(status, conclusion), "link": str(job.get("html_url") or ""),
                         "after_land": any(_named(run, w) for w in after)})
    for kind, said in (("unstarted", ": not started yet"), ("untold", ": GitHub can't tell yet" if want else "")):
        rows.extend({"name": f"{name}{said}", "workflow": name if want else "", "state": kind.upper(), "bucket": "pending",
                     "link": ""} for name in missing.get(kind, []))
    return rows, ""


def _checks(project, slug: str, sha: str, want=(), after=()) -> dict:
    """A head's checks counted by bucket (``_ci_rows``); ``want``: the workflows a gate waits for that the machine
    found open (``merge_check``); ``after``: those judged after the members merge, whose failing rows carry
    ``after_land``."""
    if not SHA_RE.match(sha or ""):
        return {"error": "CI: the PR's head commit is unknown", "counts": None, "failing": [], "pending": [],
                "total": None}
    listed, why = _ci_rows(project, slug, sha, want, after)
    if listed is None:
        return {"error": f"CI: {why}", "counts": None, "failing": [], "pending": [], "total": None}
    counts = {bucket: 0 for bucket in CHECK_BUCKETS}
    failing, pending = [], []
    for check in listed:
        bucket = check["bucket"]
        counts[bucket] += 1
        if bucket in ("fail", "cancel"):
            failing.append({"name": str(check.get("name") or ""), "workflow": str(check.get("workflow") or ""),
                            "link": str(check.get("link") or ""),
                            **({"after_land": True} if check.get("after_land") else {})})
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
    from .machine import checks_named, read_next
    from .setup_runs import payload

    answer = {"refusal": "", "review": payload(latest_review(instance)), "phase": "", "reason": "", "prs": [], "error": ""}
    if instance.retired:  # never a read in a worktree that is gone (JSW-26)
        answer["refusal"] = answer["error"] = instance.retired_refusal
        return answer
    if not instance.issue_key or not instance.branch:  # a job's environment, a playground (JSW-122): no issue to read
        answer["refusal"] = answer["error"] = refusal(instance)
        return answer
    if not os.path.isdir(instance.worktree_path):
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
        # What the machine read of its checks is the head's it read: of a head that moved since, it says nothing.
        same = bool(repo["head"]) and view["head"].startswith(repo["head"])
        open_ = [w for why in ("unstarted", "untold") for w in checks_named(read, repo, why)] if same else []
        later = checks_named(read, repo, "after-land") if same else []
        answer["prs"].append({"repo": repo["repo"], "slug": repo["slug"], "number": repo["pr"], "base": repo["base"],
                              "url": f"https://github.com/{repo['slug']}/pull/{repo['pr']}", "review": repo["review"],
                              "ci": repo["ci"] if same else "-",
                              # The workspace's checks judged only once the members have merged (JSW-178), by name.
                              "after_land": later,
                              "checks": _checks(project, repo["slug"], view["head"], open_, later), **view})
    return answer


# --- after landing: who is behind -----------------------------------------------------------------


def latest_tips(project) -> dict[str, dict]:
    """Per repo and base, the tip its latest landing left (``{"<repo> <base>": {repo, sha, base, key}}``): a story's
    features land into its branch (JSW-73), the rest into the base branch, and a worktree is behind only its own base's
    tips (``_behind``)."""
    tips: dict[str, dict] = {}
    # Whatever its status: a landing that stopped after a merge moved the bases of what it merged.
    for key, landed in project.landings.filter(finished__isnull=False).order_by("-finished") \
            .values_list("issue_key", "tips"):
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
    landings don't count, nor does a worktree whose issue has landed, or that the machine (``repos.sh next``) last read
    as merged (JSW-27: being behind is noise once the issue is merged). Git runs only when something it depends on moved
    (``_behind_key``): a landing (a new tip), the worktree's HEAD (a refresh), or the instance read again."""
    project = instance.project
    if not instance.issue_key or instance.state == "stale" or instance.retired or not os.path.isdir(instance.worktree_path):
        return []
    landed = landed if landed is not None else set(
        project.landings.filter(status="done").values_list("issue_key", flat=True))
    if instance.issue_key in landed or merged_by_machine(instance):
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
    asked = _mine(session)  # its conversation's earlier sessions' too (core.login_requests)
    watched = set(Run.objects.filter(_mine(session)).exclude(issue_key="").values_list("project_id", "issue_key"))
    rows = rows.filter(asked | Q(issue_key__in={key for _, key in watched}))
    found = []
    for row in rows.order_by("-pk"):
        by = row.agent_session
        mine = by is not None and (by.role == "lead" if lead else by.pk == session.pk or (
            by.role == session.role and by.conversation_id == session.conversation_id != ""))
        if not mine and (row.project_id, row.issue_key) not in watched:  # the same key in another project
            continue
        found.append({"id": row.pk, "issue_key": row.issue_key, "project": row.project.slug, "status": row.status,
                      "requested_by": row.requested_by, "asked": mine, "created": row.created,
                      "finished": row.finished, "error": row.error})
        if len(found) >= AGENT_LANDINGS_MAX:
            break
    return found
