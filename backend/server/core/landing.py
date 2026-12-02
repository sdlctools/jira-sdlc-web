"""Merging from the app, through a landing queue (JSW-21): one merge-and-land at a time per project.

With several issues in flight, two approvals merged by hand can land at once, the second on a base its
branch has never seen. Here a staff user's **Merge** on an approved issue queues a ``Landing``; Dagster
runs a project's landings one at a time, in the order they were queued (the ``landing`` job's
``jsw/project`` tag, ``pipeline/dagster.yaml``), and once one lands, the project's other worktrees show
whether their branch is behind the new base, with a refresh by an executor run.

**Queue** (``queue_landing``): never for an issue ``repos.sh gate`` last read as ``merged`` since the worktree's latest
run (JSW-25: its PRs were merged by hand on GitHub, or by an earlier landing), and only while the worktree's latest
reviewer run is approved
(``Run.outcome``) and no executor run came after it (it may have pushed code the reviewer didn't see),
no skill run or wipe holds the worktree, no landing of the issue is live, and the issue has no sub-tasks unless it is a
story (JSW-73: a Jira Story lands once, from its own worktree, its features having landed into its branch; another
issue with sub-tasks, an old multistep parent, isn't landed from the app; the sub-tasks are read from the Jira read
model, ``JiraIssue``). A story's feature lands as any issue: ``repos.sh gate`` reads its base, the story's branch, from
its worktree's ``parentbranch``.
``land`` checks all of it again when the landing starts, so a refresh while it was queued is caught too.

**Run** (``run_landing``, the ``landing`` job). What to merge is the plugin's decision, not ours: each
round reads ``repos.sh gate --branch <issue branch>`` in the worktree and acts on its phase:

| phase | the landing |
| -- | -- |
| ``review`` | merges every OPEN PR of the set, ``gh.sh pr merge N -R <slug> --merge`` (a merge commit), each pinned to the head the approval covers: the issue's PR, or with member repos each OPEN member PR (the root's own PR, open beside them, merges last: JSW-88, item 168) |
| ``land`` | (member repos) runs the plugin's lander, ``repos.sh land <KEY>`` (``run_lander``, JSW-88): it moves the workspace's member pointers onto the root's branch (the landing PR, opened when there is none), or re-lands a landing PR another landing overtook. No reviewer run lands (JSW-87) |
| ``review-landing`` | (member repos) merges the landing PR, last: first waits for its checks (``landing_ci``: the workspace's contracts gate on the pair it records, JSW-88), then merges it pinned to its head, which the approval covers directly or through the lander's commits (``land_check``: ``repos.sh land --check``; its ``unknown``, GitHub not caught up with a merge seconds old, is read again for a while, ``lander_wait``, JSW-102) |
| ``merged`` | done: the set has landed |
| ``conflict`` | pauses, merging nothing more: the issue is paused (JSW-32), the base moved under it. The row is ``paused``, not ``failed`` (JSW-33): once the conflict's resolution review approves, a new landing carries it on (``core.resolutions.resume``) |
| ``none``, ``stop`` | stops, with gate's reason |

It stops at the first failure, with its reason (``error``); ``steps`` records each one. A claim that raises
fails the row at once with its error (JSW-24), rather than leaving it queued for liveness. Once it has landed,
``tips`` holds each merged PR's base tip (``gh.sh api repos/<slug>/branches/<base>``).

**The gate's last answer** (``remember_gate``) is kept on the instance wherever the gate is read anyway (the merge
check, each round of a landing), never on a poll (it calls GitHub). It is how the app knows an issue merged outside it.

**The merge-conflict pause** (JSW-32, ``paused``): while the gate's last answer is ``conflict``, Merge is refused (here,
in ``refusal``, so ``queue_landing``, ``land`` and the merge check all say it), a landing round that reads it stops, and
so does every reviewer run (``setup_runs.queue_run``, and ``run_setup`` for one queued before the pause). Executor runs aren't: they are the way out. After a landing, the
project's other live worktrees are checked again (``core.conflicts.check_project``): its base moved. The pause outlives
the gate's ``conflict`` until the resolution review approves (JSW-33, ``core.resolutions``): only that review runs.

**An approval covers what its reviewer saw** (JSW-33): no executor run after it, and no commit pushed without one (a
merge resolved by hand): the review's run keeps each repo's ``origin/<branch>`` tip (``Run.heads``, ``branch_heads``)
and ``refusal`` compares them with the tips as last fetched.

**Before merging** (``merge_check``, read on request when the row asks): what the manager's gate (S4) will
check, shown, never enforced here: the reviewer's verdict, each open PR's CI (its head commit's
GitHub Actions runs, then their jobs: ``gh.sh api repos/<slug>/actions/runs?head_sha=…``, JSW-28; a
fine-grained PAT can't read check runs, so ``gh pr checks`` is refused), whether it changes a sensitive
path (``SENSITIVE``: ``.jst/``, ``stack``, ``stack.d/``, ``.github/workflows/``, from ``gh.sh pr view
--json files``), and its size as GitHub shows it (additions, deletions, files), information only.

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
from django.utils import timezone

from . import instance_guard, liveness, worker_proc
from .events import emit
from .instances import stack_env
from .models import Instance, JiraIssue, Landing, Run
from .safe_git import safe_git

LIVE = liveness.LIVE
GH_TIMEOUT_S = 60
GATE_TIMEOUT_S = 180
# A landing reads gate again after each step: review → merged; with members review → land → review-landing → merged,
# a re-land (another landing moved a pointer meanwhile) one more.
MAX_ROUNDS = 6
LAND_TIMEOUT_S = 300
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


class LandingPaused(LandingError):
    """The landing met the merge-conflict pause (JSW-33): it waits for the resolution, as ``paused``, not ``failed``."""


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
    env.update(extra_env or {})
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
    if phase == "merged" and before["gate_phase"] != "merged":
        merged_outside(instance_id, fields["gate_reason"])
    if phase != before["gate_phase"]:
        from .resolutions import gate_moved

        gate_moved(instance_id, before["gate_phase"], before["gate_reason"], phase)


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


LAND_KEYS = ("result", "key", "branch", "commit", "members", "pr", "record", "reason", "covers", "check")


def parse_land(out: str) -> dict:
    """``repos.sh land <KEY>``'s output, or ``land --check``'s: its ``key=value`` lines (``result``, ``key``, ``branch``,
    ``commit``, ``members``, ``pr``, ``record``, ``reason``; ``covers`` and ``check`` for ``--check``), ``-`` read as "".

    The plugin's contract: ``contract: repos-land`` in repos.sh, its cases in ``skills/_shared/contracts/repos-land.txt``
    (``core/tests/test_contracts.py``).
    """
    found: dict = {}
    for line in out.splitlines():
        key, sep, value = line.partition("=")
        if sep and key in LAND_KEYS and key not in found:
            found[key] = "" if value == "-" else value
    return found


def run_lander(landing: Landing, progress: "_Progress") -> dict:
    """The plugin's lander for the landing's issue (JSW-88): ``repos.sh land <KEY> --role <JSW_JIRA_ROLE>`` in its
    worktree. Landed, or nothing to do, carries on (the next gate read says where the set is); anything else stops the
    landing with the lander's reason."""
    code, out, err = _run(["bash", str(settings.JSW_REPOS_SH), "land", landing.issue_key, "--role", settings.JSW_JIRA_ROLE],
                          landing.worktree_path, LAND_TIMEOUT_S)
    answer = parse_land(out)
    result, reason = answer.get("result", ""), answer.get("reason", "")
    if code == 0 and result in ("landed", "nothing"):
        detail = (f"{answer.get('members') or 'the pointers'} on {answer.get('branch')} ({answer.get('commit', '')[:12]}), "
                  f"landing PR {answer.get('pr') or '-'}" if result == "landed" else f"nothing to land: {reason}")
        progress.step("land", detail)
        return answer
    progress.step("land", reason or _said(code, out, err), ok=False)
    raise LandingError(f"not landed: the lander {'refused' if result == 'refused' else 'failed'}: "
                       f"{reason or _said(code, out, err)}")


def land_check(worktree: str, head: str, base: str = "") -> tuple[str | None, str]:
    """The plugin's rule on ``head`` (``repos.sh land --check``, JSW-88): ``(covers, why)``. ``covers`` is the commit a
    review must cover when ``head`` is a lander commit (or a chain of them): its sha, or ``base`` when nothing of the
    root's own is under them; "" when ``head`` isn't one (exit 1, ``check=not-lander``: a complete read said so); None
    when the rule couldn't tell (exit 4, ``check=unknown``, or anything else: a read that failed or that GitHub hasn't
    filled yet, JSW-102). Unknown is never not-lander: read again. ``why``: the check line's reason."""
    args = ["bash", str(settings.JSW_REPOS_SH), "land", "--check", "--commit", head, *(["--base", base] if base else [])]
    code, out, err = _run(args, worktree, GATE_TIMEOUT_S)
    found = parse_land(out)
    why = found.get("check", "").partition(": ")[2]
    # Only a proof is "yes": exit 0 with its check=lander line and what it covers. Any other answer is unknown.
    if code == 0 and found.get("check", "").startswith("lander") and found.get("covers"):
        return found["covers"], why
    if code == 1 and found.get("check", "").startswith("not-lander"):
        return "", why
    return None, why or _said(code, out, err)


def lander_covers(worktree: str, head: str, base: str = "") -> str | None:
    """``land_check``'s ``covers``: the sha or ``base``, "" when ``head`` isn't a lander commit, None when unknown."""
    return land_check(worktree, head, base)[0]


def team_value(project, key: str) -> str:
    """A key of the project's committed ``.jst/jira-sdlc-tools.env`` ("" when unset): never the local env (secrets)."""
    from .jst_config import get_value, jst_dir

    try:
        text = (jst_dir(project.repo_path) / "jira-sdlc-tools.env").read_text(encoding="utf-8")
    except OSError:
        return ""
    return (get_value(text, key) or "").strip()


def root_base(instance: Instance) -> str:
    """The root's base for the issue: its recorded ``parentbranch`` (a story's branch for a feature), else the
    project's ``DEFAULT_BASE_BRANCH``."""
    return base_of(instance) or team_value(instance.project, "DEFAULT_BASE_BRANCH") or "development"


def covered_head(instance: Instance, approved: str, head: str) -> bool | None:
    """``head`` (the root's, as fetched now) is the approved tip, or lander commits on top of it: the approval still
    covers it (invariant 4). With nothing of the root's own under the lander's commits (``covers=base``), it is
    covered when the approval named no root tip, or named one that is on the base itself: the issue branch the
    assigner pushed with no commits of its own, the common case (JSW-88 review, finding 5). ``land --check`` proves the
    chain, its second parents on the base included (finding 1), so this widens nothing a hand-made merge could use.

    None when ``land --check`` can't tell yet (``check=unknown``, JSW-102: GitHub hasn't caught up with a merge seconds
    old): "can't tell yet", never "not covered"; ``head_cover`` gives its reason too."""
    return head_cover(instance, approved, head)[0]


def head_cover(instance: Instance, approved: str, head: str) -> tuple[bool | None, str]:
    """``covered_head``'s answer, and ``land --check``'s reason when it is None (unknown) or False (not a lander
    commit)."""
    if not head or head == approved:
        return bool(head), ""
    base = root_base(instance)
    covers, why = land_check(instance.worktree_path, head, base)
    if covers is None:
        return None, why
    if not covers:
        return False, why
    if covers == approved:
        return True, ""
    return covers == "base" and (not approved or safe_git(
        instance.worktree_path, "merge-base", "--is-ancestor", approved, f"refs/remotes/origin/{base}").returncode == 0), ""



# --- what an issue allows -----------------------------------------------------------------------


def latest_worktree_run(instance: Instance) -> Run | None:
    """The worktree's latest executor or reviewer run: a QA run (JSW-51) never pushes, so it changes no approval."""
    from .setup_runs import CHANGE_KINDS

    return instance.own_runs().filter(kind__in=CHANGE_KINDS).order_by("-created", "-pk").first()


def merged_by_gate(instance: Instance, latest: Run | None = None) -> bool:
    """The gate last read ``merged`` here, after the worktree's latest run (``latest``, read when not given): the
    issue's PRs landed, by a landing of the app or by hand. A read before that run is about earlier work."""
    if instance.gate_phase != "merged" or instance.gate_read_at is None:
        return False
    latest = latest if latest is not None else latest_worktree_run(instance)
    return latest is None or instance.gate_read_at > latest.created


def paused(instance: Instance, *, review_of=None) -> str:
    """Why the issue is paused by a merge conflict ("" when it isn't): the gate's last answer is ``conflict`` (JSW-32),
    or, once it no longer is, its resolution is under way or wasn't approved (JSW-33, ``resolutions.blocking``):
    nothing reviews, lands or merges before the resolution review approves. ``review_of``: that resolution's own
    review may start. The plugin decides the conflict; this only reads what the gate said."""
    from .resolutions import blocking

    if instance.gate_phase == "conflict":
        why = blocking(instance)
        if why:  # the agent, or the merge screen (JSW-34), is resolving it
            return f"paused by a merge conflict: {instance.gate_reason or 'repos.sh gate reads conflict'}; {why}"
        return (f"paused by a merge conflict: {instance.gate_reason or 'repos.sh gate reads conflict'}. Let the agent "
                "resolve it, or resolve it yourself on the merge screen (or in its worktree: merge the base, resolve, push, "
                "then Refresh)")
    return blocking(instance, review_of=review_of)


def latest_review(instance: Instance) -> Run | None:
    return instance.own_runs().filter(kind="reviewer").order_by("-created", "-pk").first()


def live_landing(project, worktree_path: str) -> Landing | None:
    return project.landings.filter(worktree_path=worktree_path, status__in=LIVE).order_by("-created").first()


def refusal(instance: Instance) -> str:
    """Why the issue can't be queued for a landing now ("" when it can)."""
    return refusal_detail(instance)[0]


def refusal_detail(instance: Instance) -> tuple[str, bool]:
    """``refusal``'s reason, and whether it is only that ``land --check`` can't tell yet whether the root's new tip is
    the lander's commit (JSW-102): a landing reads that again for a while (``until_known``), never takes it as moved."""
    reason = _refusal(instance)
    return reason, isinstance(reason, _Unsure)


class _Unsure(str):
    """A refusal that is only an unknown ``land --check`` (``refusal_detail``)."""


def _refusal(instance: Instance) -> str:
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
    if JiraIssue.objects.filter(project=instance.project, parent_key=instance.issue_key).exists():
        from .stories import is_story

        if not is_story(instance.project, instance.issue_key):  # a story lands once, from its own worktree (JSW-73)
            return (f"{instance.issue_key} has sub-tasks but isn't a story: landing a multistep issue from the app "
                    "isn't designed (a story is a Jira Story whose features are its sub-tasks)")
    if reason := paused(instance):  # before the verdict: an approval doesn't make a conflicting branch mergeable
        return reason
    latest = latest_worktree_run(instance)
    if merged_by_gate(instance, latest):
        return f"already merged: repos.sh gate reads merged ({instance.gate_reason or 'no reason given'})"
    review = latest_review(instance)
    if review is None:
        return "the reviewer hasn't run in this worktree"
    if review.outcome != "approved":
        verdict = review.get_outcome_display() if review.outcome else f"no verdict, {review.status}"
        return f"the reviewer's latest verdict isn't APPROVED ({verdict}, run {review.pk})"
    # The approval covers the code the reviewer saw: any executor run after it (a refresh, a fix) may have
    # pushed commits it didn't, whatever that run's outcome.
    if latest is not None and latest.pk != review.pk:
        return (f"an executor run since the approval (run {latest.pk}, after reviewer run {review.pk}): "
                "re-run the reviewer")
    # Nor does it cover commits pushed without a run (JSW-33): a merge resolved by hand, a push from elsewhere. Its
    # run kept each repo's branch tip as it ended; a tip that moved since (as last fetched here) is code it never saw.
    unsure: list[str] = []
    if moved := moved_since(review, instance, unsure):
        return (f"the branch moved since the approval (reviewer run {review.pk}): {', '.join(moved)}. Re-run the "
                "reviewer (a conflict-resolving merge gets the resolution review)")
    if unsure:
        return _Unsure(unsure_refusal(unsure))
    return ""


UNKNOWN_ADVICE = ("If it stays unknown, check the new tip on GitHub: a lander commit's subject is `<KEY>: land "
                  "<members>`, and each pointer it moves is the merge commit of the merged member PR its body names (or, "
                  "in a re-land, the base's own pointer). If it is, GitHub hasn't caught up or a fetch is failing: merge "
                  "again once `repos.sh land --check --commit <sha>` answers in the worktree. If it isn't, the approval "
                  "doesn't cover it: re-run the reviewer")


def unsure_refusal(unsure: list[str]) -> str:
    """A root tip past the approval that ``land --check`` can't tell yet is a lander commit (JSW-102): not refused as
    moved (it may well be covered), nor taken as covered. Asked again shortly, GitHub will have caught up; if it never
    does, what to look at instead (``UNKNOWN_ADVICE``)."""
    return (f"can't tell yet whether the root's new tip is the lander's commit on the approved one: {', '.join(unsure)}. "
            f"Try again in a minute (repos.sh land --check reads unknown until GitHub has caught up with the merge). "
            f"{UNKNOWN_ADVICE}")


def moved_since(review: Run, instance: Instance, unsure: list[str] | None = None) -> list[str]:
    """The repos whose ``origin/<branch>`` tip, as last fetched in the worktree, isn't the one ``review`` ended on:
    ``["<repo> <old>→<new>"]``. Empty for a run from before tips were kept, and for a tip that can't be read now (a
    branch deleted on its origin once its PR merged). A root tip ``land --check`` can't tell about yet goes into
    ``unsure`` (``"<old>→<new> (<why>)"``) when given; without it, it counts as moved, the safe reading."""
    if not review.heads or not instance.branch:
        return []
    now = branch_heads(instance.worktree_path, instance.branch)
    moved = []
    for repo, old in sorted(review.heads.items()):
        if not now.get(repo) or now[repo] == old:
            continue
        if repo == ".":  # the lander's commit on the root (JSW-88) is covered by the review of the commit under it
            covered, why = head_cover(instance, old, now[repo])
            if covered:
                continue
            if covered is None and unsure is not None:
                unsure.append(f"{old[:7]}→{now[repo][:7]} ({why})")
                continue
        moved.append(f"{'the root' if repo == '.' else repo} {old[:7]}→{now[repo][:7]}")
    return moved


def heads_refusal(review: Run | None, prs: list[dict], instance: Instance | None = None) -> str:
    """Why ``prs`` (rows with each PR's ``head`` on GitHub, its ``headRefOid``) can't merge on ``review``'s approval
    (JSW-33): a PR whose head isn't the tip the review ended on, a push the worktree may not have fetched yet. "" when
    each matches, and for a run from before tips were kept. A head that couldn't be read is unknown, never a match. A
    root head ``land --check`` can't tell about yet (JSW-102) is said as such: try again, not re-run the reviewer."""
    if review is None or review.outcome != "approved" or not review.heads:
        return ""
    moved, unsure = [], []
    for row in prs:
        old, now = review.heads.get(row["repo"]), str(row.get("head") or "")
        if row["repo"] == "." and instance is not None and old != now and now:
            covered, why = head_cover(instance, old or "", now)
            if covered:
                continue  # the lander's commit on the landing PR (JSW-88): covered by the review of the commit under it
            if covered is None:
                unsure.append(f"{row['slug']}#{row['number']} {(old or 'not reviewed')[:12]}→{now[:12]} ({why})")
                continue
        if old != now:
            moved.append(f"{row['slug']}#{row['number']} {(old or 'not reviewed')[:12]}→{(now or 'unreadable')[:12]}")
    if moved:
        return (f"the PR moved since the approval (reviewer run {review.pk}): {', '.join(moved)}. Re-run the reviewer "
                "(a conflict-resolving merge gets the resolution review)")
    return unsure_refusal(unsure) if unsure else ""


def _pr_heads(instance: Instance) -> list[dict]:
    """The gate's open PRs (the gate has just fetched each repo's branch, and is kept), each with its head on GitHub."""
    gate = read_gate(instance.worktree_path, instance.branch)
    remember_gate(instance.pk, gate)
    return [{**row, "head": _view(instance.project, row["slug"], row["number"])["head"]}
            for row in gate["rows"] if row["state"] == "OPEN" and row["number"] is not None]


def note_held(landing_ids: list[int]) -> int:
    """The sensor found Dagster holding these landings' runs: their queued clock restarts."""
    return liveness.note_held(Landing, landing_ids)


def queue_landing(instance: Instance, *, by: str, policy: dict | None = None) -> Landing:
    """A queued landing of ``instance``'s issue, or :class:`LandingRefused`. ``policy``: an agent's merge by policy,
    what ``core.merge_policy`` checked (JSW-44), kept on the row, named in its event and in a comment on each PR."""
    moved = ""
    review = latest_review(instance)
    if review is not None and review.outcome == "approved" and review.heads and not instance.retired \
            and instance.branch and os.path.isdir(instance.worktree_path):
        # Outside the lock (gh and git): the PRs' heads on GitHub, and the gate's fetch, so ``refusal`` below compares
        # the approval with the branch as it is, not as it was last fetched (JSW-33).
        try:
            moved = heads_refusal(review, _pr_heads(instance), instance)
        except LandingError as exc:
            raise LandingRefused(f"the PRs' heads can't be read, so the approval can't be checked: {exc}") from None
    with transaction.atomic():
        instance = Instance.objects.select_for_update().select_related("project").get(pk=instance.pk)
        project = instance.project
        instance_guard.check(instance_guard.instance_refusal(instance))  # 403 (JSW-29)
        liveness.expire(project.landings.all())  # a lost landing never blocks the next one
        if (live := live_landing(project, instance.worktree_path)) is not None:
            raise LandingRefused(f"a landing of {instance.issue_key} is already {live.status} (landing {live.pk})")
        if (held := project.landings.filter(worktree_path=instance.worktree_path, status="paused").first()) is not None:
            raise LandingRefused(f"a landing of {instance.issue_key} is paused on its merge conflict (landing {held.pk}): "
                                 "it carries on once the resolution review approves")
        if reason := refusal(instance) or moved:
            raise LandingRefused(reason)
        ahead = list(project.landings.filter(status__in=LIVE).order_by("created").values_list("issue_key", flat=True))
        landing = Landing.objects.create(project=project, instance=instance, issue_key=instance.issue_key,
                                         worktree_path=instance.worktree_path, branch=instance.branch,
                                         requested_by=by[:40], policy=policy or {})
        queued = {"key": landing.issue_key, "by": by, "after": ahead}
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

    def step(self, step: str, detail: str, ok: bool = True) -> None:
        self.steps.append({"step": step, "ok": ok, "detail": detail[:500], "at": timezone.now().isoformat()})
        with transaction.atomic():
            saved = Landing.objects.filter(pk=self.landing.pk, status="running").update(
                steps=self.steps, merged=self.merged, heartbeat_at=timezone.now())
            if saved:  # the tab follows it live (JSW-42)
                emit("landing.step", self.landing, {"key": self.landing.issue_key, "step": step, "ok": ok})


def merge(landing: Landing, row: dict, progress: _Progress, head: str = "") -> None:
    """Merge the PR of ``row``; with ``head``, only while the PR's head is that commit (the one reviewed, JSW-33).

    ``JSW_LANDING`` is set for this one subprocess (JSW-44): the plugin's ``gh.sh`` refuses ``pr merge`` without it, so
    only the landing queue merges. A merge by policy (``landing.policy``) merges only while the merge setting still
    allows it (read again under the row's lock), never into the production branch, and says on the PR who asked and
    what was checked.

    The plugin's contract: ``contract: gh-merge`` in gh.sh, its cases in
    ``skills/_shared/contracts/gh-merge.txt`` (``core/tests/test_contracts.py``).
    """
    slug, n = row["slug"], row["number"]
    if landing.policy:
        from .merge_policy import production_branch, setting_refusal

        if why := setting_refusal(landing.pk):  # the setting, read again under the row's lock: it may have changed
            progress.step("merge", f"{slug}#{n}: {why}", ok=False)
            raise LandingError(f"not merged: {why}")
        if row["base"] == production_branch(landing.project):
            progress.step("merge", f"{slug}#{n}: its base is {row['base']}", ok=False)
            raise LandingError(f"not merged: {slug}#{n} targets {row['base']}, and into {row['base']} it is always "
                               "the human, never a merge by policy")
    pin = ["--match-head-commit", head] if head else []
    code, out, err = gh(landing.project, "pr", "merge", str(n), "-R", slug, "--merge", *pin,
                        env={"JSW_LANDING": str(landing.pk)})
    if code != 0:
        progress.step("merge", f"{slug}#{n}: {_said(code, out, err)}", ok=False)
        raise LandingError(f"gh pr merge {slug}#{n} failed: {_said(code, out, err)}")
    progress.merged.append(row["url"] or f"{slug}#{n}")
    progress.step("merge", f"{slug}#{n} merged into {row['base']}")
    if landing.policy.get("summary"):
        body = f"{landing.policy['summary']} (landing {landing.pk}, jira-sdlc-web)"
        code, out, err = gh(landing.project, "pr", "comment", str(n), "-R", slug, "--body", body)
        # The PR has merged: a comment that couldn't be posted is said, never a failed landing.
        progress.step("comment", f"{slug}#{n}: {'the record posted' if code == 0 else _said(code, out, err)}",
                      ok=code == 0)


def declared_workflows(project, base: str) -> list[str]:
    """The workflows the project's root declares a PR into ``base`` must pass, in its committed ``.jst/`` (stories-spec
    §10, D13): ``JST_CI_REQUIRED`` into the base branch (an issue's or a story's landing PR),
    ``JST_CI_REQUIRED_FEATURES`` into a story's branch (a feature's), as the plugin's ``mc_ci_for`` reads them. Its
    items with no repo, or ``.``; the members' (``<repo>:<workflow>``) aren't the landing PR's. Empty: no gate."""
    key = "JST_CI_REQUIRED_FEATURES" if ISSUE_BRANCH_RE.match(base or "") else "JST_CI_REQUIRED"
    out = []
    for item in team_value(project, key).split():
        repo, sep, name = item.rpartition(":")
        if not sep or repo == ".":
            out.append(name)
    return out


def workflow_states(project, slug: str, sha: str, names: list[str]) -> tuple[dict[str, str] | None, str]:
    """Each declared workflow's state on ``sha``, by its file name or its name: ``green``, ``red``, ``pending`` (running,
    or no run yet: never "no gate", stories-spec §10), as the plugin's ``mc_ci`` reads it; None and why on a read that
    failed. The newest run per event counts; ``skipped`` and ``neutral`` pass."""
    runs, why = _api_json(project, f"repos/{slug}/actions/runs?head_sha={sha}&per_page=100")
    if runs is None:
        return None, f"actions runs: {why}"
    listed = [r for r in runs.get("workflow_runs") or [] if isinstance(r, dict)]
    states = {}
    for name in names:
        mine = [r for r in listed if r.get("name") == name or str(r.get("path") or "").rsplit("/", 1)[-1] == name]
        newest: dict = {}
        for run in mine:
            key = run.get("event")
            if key not in newest or (run.get("run_number") or 0, run.get("run_attempt") or 0, run.get("id") or 0) > \
                    (newest[key].get("run_number") or 0, newest[key].get("run_attempt") or 0, newest[key].get("id") or 0):
                newest[key] = run
        each = ["pending" if r.get("status") != "completed" else
                "green" if r.get("conclusion") in ("success", "skipped", "neutral") else "red" for r in newest.values()]
        states[name] = "red" if "red" in each else "pending" if "pending" in each or not each else "green"
    return states, ""


def landing_ci(landing: Landing, row: dict, progress: _Progress, beat) -> None:
    """The landing PR's checks on ``row["head"]`` before it merges (JSW-88): the workspace's contracts gate runs there on
    the pair of member commits the PR records, so the pointers reach the base only once it is green.

    The workflows the root declares (``JST_CI_REQUIRED``) must each have a run on the head, and pass: one with no run
    yet is pending (GitHub creates it seconds after the lander's push), never read as no gate (JSW-88 review, finding
    7). Every other check must not fail. Waits while anything is pending (re-reading every ``JSW_LANDING_CI_POLL_S``,
    up to ``JSW_LANDING_CI_WAIT_S``, beating meanwhile); a failing check, a declared workflow red, still running or
    never started past the bound, or checks that can't be read stop the landing unmerged (:class:`LandingError`). With
    nothing declared and no checks at all, there is no gate, except under a merge by policy "when approved and checks
    are green" (``merge_policy.ci_refusal``)."""
    from . import merge_policy

    project, slug, n, head = landing.project, row["slug"], row["number"], row["head"]
    declared = declared_workflows(project, row.get("base", ""))
    wait_s, poll_s = max(0, settings.JSW_LANDING_CI_WAIT_S), max(1, settings.JSW_LANDING_CI_POLL_S)
    deadline, waiting = time.monotonic() + wait_s, False
    while True:
        checks = _checks(project, slug, head)
        states, why = workflow_states(project, slug, head, declared) if declared else ({}, "")
        if states is None:
            progress.step("ci", f"{slug}#{n}: {why}", ok=False)
            raise LandingError(f"not merged: {slug}#{n}'s declared checks can't be read: {why}")
        waiting_on = [name for name, state in states.items() if state == "pending"]
        pending = (checks["counts"] or {}).get("pending", 0)
        red = [name for name, state in states.items() if state == "red"]
        if checks["error"] or checks["failing"] or red or not (pending or waiting_on) or time.monotonic() >= deadline:
            break
        if not waiting:
            progress.step("ci", f"{slug}#{n}: waiting on {', '.join(waiting_on) or f'{pending} check(s)'} on {head[:7]}, "
                                f"up to {max(1, wait_s // 60)} min")
            waiting = True
        until = min(time.monotonic() + poll_s, deadline)
        while (left := until - time.monotonic()) > 0:  # beats meanwhile: liveness loses a row quiet for 45 s
            if not beat():
                raise LandingError("the landing ended elsewhere while it waited for the landing PR's checks")
            time.sleep(min(WAIT_POLL_S, left))
    # What stopped the wait, in that order: a declared workflow red, another check failing (named at once, never a
    # timeout on the declared one still running), a declared workflow with no finished run past the bound.
    why = ""
    if red:
        why = f"{slug}#{n}: {', '.join(red)} failed on {head[:7]}"
    elif checks["failing"] and not checks["error"]:
        why = merge_policy.ci_refusal(row, {**checks, "counts": {**(checks["counts"] or {}), "pending": 0}})
    elif waiting_on:
        why = f"{slug}#{n}: no finished run of {', '.join(waiting_on)} on {head[:7]} after {max(1, wait_s // 60)} min"
    if why:
        progress.step("ci", why, ok=False)
        raise LandingError(f"not merged: {why}")
    if not declared and not checks["error"] and not checks["total"] and landing.policy.get("policy") != "approved-green":
        progress.step("ci", f"{slug}#{n}: no checks on {head[:7]}, none declared")
        return
    if why := merge_policy.ci_refusal(row, checks):
        progress.step("ci", why, ok=False)
        raise LandingError(f"not merged: {why}")
    progress.step("ci", f"{slug}#{n}: {checks['counts']['pass']} check(s) green on {head[:7]}"
                        + (f" ({', '.join(declared)} among them)" if declared else ""))


def until_known(read, what: str, progress: _Progress, beat):
    """``read()`` (``(answer, unknown, why)``) again while it is unknown (JSW-102): right after the queue merges the
    member PRs and lands, GitHub may not have caught up, and ``land --check`` says ``check=unknown`` rather than a
    verdict. Re-read every ``JSW_LANDING_CHECK_POLL_S`` up to ``JSW_LANDING_CHECK_WAIT_S``, beating meanwhile; an
    answer ends the wait at once. Its last ``(answer, unknown, why)``: still unknown past the bound."""
    wait_s, poll_s = max(0, settings.JSW_LANDING_CHECK_WAIT_S), max(0, settings.JSW_LANDING_CHECK_POLL_S)
    deadline, waiting = time.monotonic() + wait_s, False
    while True:
        answer, unknown, why = read()
        if not unknown or time.monotonic() >= deadline:
            if waiting:
                progress.step("check", f"{what}: " + (f"still unknown: {why}" if unknown else "answered"), ok=not unknown)
            return answer, unknown, why
        if not waiting:
            progress.step("check", f"{what} reads unknown ({why}): reading it again, up to {max(1, wait_s // 60)} min")
            waiting = True
        until = min(time.monotonic() + poll_s, deadline)
        while (left := until - time.monotonic()) > 0:  # beats meanwhile: liveness loses a row quiet for 45 s
            if not beat():
                raise LandingError("the landing ended elsewhere while it waited for land --check")
            time.sleep(min(WAIT_POLL_S, left))


def lander_wait(instance: Instance, root: dict, approved: str, head: str, progress: _Progress,
                beat) -> tuple[bool | None, str]:
    """``head_cover`` for the landing PR's head, read ``until_known``: None past the bound."""
    def read():
        covered, why = head_cover(instance, approved, head)
        return covered, covered is None, why

    covered, _unknown, why = until_known(read, f"{root['slug']}#{root['number']}: land --check on {head[:7]}",
                                         progress, beat)
    return covered, why


def refusal_waiting(instance: Instance, progress: _Progress, beat) -> str:
    """``refusal`` inside a landing, an unknown ``land --check`` on the root's new tip read ``until_known`` (JSW-102:
    a landing queued again right after a lander whose check had not answered yet), never failed on at once."""
    def read():
        instance.refresh_from_db()
        reason, unsure = refusal_detail(instance)
        return reason, unsure, reason

    reason, _unknown, _why = until_known(read, "the approval's check of the root's tip", progress, beat)
    return reason


def land(landing: Landing, progress: _Progress, beat) -> dict:
    """The rounds of the module's table; the last gate read (phase ``merged``)."""
    # Asked for a while ago, maybe: what held then must hold now (a new verdict, a run in the worktree).
    instance = Instance.objects.filter(pk=landing.instance_id).select_related("project").first()
    if instance is None:
        raise LandingError("the worktree's instance row is gone: refresh the instances and merge again")
    if reason := paused(instance):  # it waits for the resolution rather than failing (JSW-33)
        raise LandingPaused(reason)
    if reason := refusal_waiting(instance, progress, beat):
        raise LandingError(f"not merged: {reason}")
    nothing = ""  # the lander's reason when it last had nothing to land
    for _ in range(MAX_ROUNDS):
        gate = read_gate(landing.worktree_path, landing.branch)
        remember_gate(landing.instance_id, gate)
        phase, reason = gate["phase"], gate.get("reason", "")
        progress.step("gate", f"{phase}: {reason}")
        if phase == "land" and nothing:  # the gate hasn't moved since the lander had nothing to do: say why, stop
            raise LandingError(f"not landed: repos.sh gate still reads land, but the lander has nothing to land: {nothing}")
        opens = [row for row in gate["rows"] if row["state"] == "OPEN" and row["number"] is not None]
        if phase == "merged":
            return gate
        if phase == "conflict":  # the base moved under the landing (a hand merge on GitHub, say): nothing more merges
            raise LandingPaused(f"paused: repos.sh gate reads conflict ({reason}); it carries on once the conflict's "
                                "resolution is reviewed")
        if phase == "review":
            if not opens:
                raise LandingError(f"repos.sh gate reads {phase}, but no PR is open: {reason}")
            # The gate has just fetched each branch: what held before it read the refs as last fetched, and a push
            # since shows only now (JSW-33). Then each merge is pinned to the tip the approval ended on.
            if why := refusal_waiting(instance, progress, beat):
                raise LandingError(f"not merged: {why}")
            approval = latest_review(instance)
            heads = approval.heads if approval is not None and approval.heads else {}
            # With member repos, the member PRs merge here; the root's own PR merges last, after the lander (JSW-88).
            members = [row for row in opens if row["repo"] != "."]
            for row in members or opens:
                if heads and row["repo"] not in heads:
                    raise LandingError(f"not merged: reviewer run {approval.pk} kept no tip for {row['slug']}#"
                                       f"{row['number']}, so its approval doesn't cover it: re-run the reviewer")
                merge(landing, row, progress, heads.get(row["repo"], ""))
        elif phase == "land":
            answer = run_lander(landing, progress)
            nothing = answer.get("reason", "") or "no reason given" if answer.get("result") == "nothing" else ""
        elif phase == "review-landing":
            root = next((row for row in opens if row["repo"] == "."), None)
            if root is None:
                raise LandingError(f"repos.sh gate reads {phase}, but the landing PR isn't open: {reason}")
            approval = latest_review(instance)
            approved = (approval.heads or {}).get(".", "") if approval is not None else ""
            head = _view(landing.project, root["slug"], root["number"])["head"]
            covered, why = lander_wait(instance, root, approved, head, progress, beat)
            if covered is None:
                raise LandingError(f"not merged: whether the landing PR {root['slug']}#{root['number']}'s head "
                                   f"{head[:12]} is a lander commit on the approved {approved[:12] or 'root'} stayed "
                                   f"unknown for {max(1, settings.JSW_LANDING_CHECK_WAIT_S // 60)} min "
                                   f"(repos.sh land --check: {why}). {UNKNOWN_ADVICE}")
            if not covered:
                raise LandingError(f"not merged: the landing PR {root['slug']}#{root['number']}'s head {head[:12]} isn't "
                                   f"the approved {approved[:12] or 'root'} nor a lander commit on it: re-run the reviewer")
            landing_ci(landing, {**root, "head": head}, progress, beat)
            merge(landing, root, progress, head)
        else:
            raise LandingError(f"repos.sh gate stops the landing ({phase}): {reason}")
    raise LandingError(f"not landed after {MAX_ROUNDS} rounds of repos.sh gate")


def base_tips(landing: Landing, gate: dict, progress: _Progress) -> list[dict]:
    """Each merged PR's base tip, as GitHub has it now.

    The plugin's contract: ``contract: gh`` in gh.sh, its cases in ``skills/_shared/contracts/gh.txt``
    (``core/tests/test_contracts.py``).
    """
    tips = []
    for row in gate["rows"]:
        if row["state"] != "MERGED" or not row["base"] or row["base"] == "-":
            continue
        code, out, err = gh(landing.project, "api", f"repos/{row['slug']}/branches/{row['base']}", "--jq", ".commit.sha")
        sha = out.strip()
        if code == 0 and SHA_RE.match(sha):
            tips.append({"repo": row["repo"], "slug": row["slug"], "base": row["base"], "sha": sha})
        else:
            progress.step("tip", f"{row['slug']} {row['base']}: {_said(code, out, err)}", ok=False)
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
    progress, tips, error, held = _Progress(landing), [], "", False
    with worker_proc.beating(beat):
        try:
            gate = land(landing, progress, beat)
            tips = base_tips(landing, gate, progress)
            recheck(landing, progress)
        except LandingPaused as exc:
            error, held = str(exc), True
            progress.step("paused", error, ok=False)
        except LandingError as exc:
            error = str(exc)
        except Exception as exc:  # noqa: BLE001 - the row must finish
            error = f"{type(exc).__name__}: {exc}"
    with transaction.atomic():
        row = Landing.objects.select_for_update().get(pk=landing.pk)
        if row.status != "running":  # core.liveness found it lost meanwhile: kept as it finished it
            return {"landing": row.pk, "status": row.status, "skipped": "ended elsewhere"}
        row.status = "paused" if held else "failed" if error else "done"
        row.finished, row.error = (None if held else timezone.now()), error[:2000]
        row.steps, row.merged, row.tips = progress.steps, progress.merged, tips
        row.save()
        summary = {"key": row.issue_key, "status": row.status, "error": row.error, "merged": row.merged}
        emit("landing.paused" if held else "landing.finished", row, summary)
    if row.merged:  # a feature landed into its story's branch, or the story into its base: the plan moved (JSW-73)
        from .stories import moved

        try:
            moved(row.project, row.issue_key, by=f"landing {row.pk}")
        except Exception:  # noqa: BLE001 - the landing has ended; the next sync reads the plan anyway
            pass
    return {"landing": row.pk, **summary}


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
    for run in runs.get("workflow_runs") or []:
        if isinstance(run, dict) and isinstance(run.get("id"), int):
            key = run.get("workflow_id") or run.get("name")
            if key not in latest or run["id"] > latest[key]["id"]:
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


def merge_check(instance: Instance) -> dict:
    """What the row shows before a merge: the verdict, then each open PR's checks, sensitive paths and size."""
    from .setup_runs import payload

    review_run = latest_review(instance)
    answer = {"refusal": "", "review": payload(review_run), "phase": "", "reason": "", "prs": [], "error": ""}
    if instance.retired:  # never repos.sh gate in a worktree that is gone (JSW-26)
        answer["refusal"] = answer["error"] = instance.retired_refusal
        return answer
    if not instance.branch or not os.path.isdir(instance.worktree_path):
        answer["refusal"], answer["error"] = refusal(instance), "its worktree is gone"
        return answer
    try:
        gate = read_gate(instance.worktree_path, instance.branch)
    except LandingError as exc:
        answer["refusal"], answer["error"] = refusal(instance), str(exc)
        return answer
    # Kept (JSW-25): a ``merged`` here is how the app learns the issue merged outside it, and the refusal says so.
    remember_gate(instance.pk, gate)
    instance.refresh_from_db(fields=["gate_phase", "gate_reason", "gate_read_at"])
    answer["refusal"] = refusal(instance)
    answer["phase"], answer["reason"] = gate["phase"], gate.get("reason", "")
    for row in gate["rows"]:
        if row["state"] != "OPEN" or row["number"] is None:
            continue
        project = instance.project
        view = _view(project, row["slug"], row["number"])  # its head commit is what CI ran on
        answer["prs"].append({"repo": row["repo"], "slug": row["slug"], "number": row["number"], "url": row["url"],
                              "base": row["base"], "checks": _checks(project, row["slug"], view["head"]), **view})
    if not answer["refusal"]:  # the PRs' heads on GitHub, past the worktree's fetch (JSW-33)
        answer["refusal"] = heads_refusal(review_run, answer["prs"], instance)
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
    if instance.issue_key in landed or (instance.gate_phase == "merged" and merged_by_gate(instance)):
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
    }
