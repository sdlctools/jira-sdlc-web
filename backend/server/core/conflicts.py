"""Merge conflicts, detected and paused on (JSW-32, part A of three; ``docs/architecture.md``).

A merge conflict is a state of the issue's flow that pauses it: nothing after it (a review, a landing, Merge) runs until
it is resolved. The plugin decides it, never this module: ``repos.sh gate`` reads ``phase=conflict`` when the issue's
branch conflicts with its base in a repo whose merge is still ahead, and the app pauses because the gate says so
(``core.landing.paused``). What this module adds is *when* to look, and what to show:

| what | from | kept on the instance |
| -- | -- | -- |
| each live issue branch against its base, and against the project's other live issue branches | ``repos.sh conflicts --branch <b> --against <others>`` in its worktree: only git (an ``ls-remote`` and a fetch per repo), no GitHub API | ``merge_conflicts`` (the rows), ``merge_error`` (why they couldn't be read), ``merge_checked_at`` |
| the pause | ``repos.sh gate``, read only where ``conflicts`` found a base conflict or the instance is already paused, since the gate calls GitHub | ``gate_*`` (``landing.remember_gate``) |

**When.** After every landing, for the project's other live worktrees (``landing.recheck``: the base moved), in the
instance sync (``instances.sync_project_instances``), and on the card's **Refresh** (``refresh``), which re-reads both
for one worktree and so lifts a pause the gate no longer reads. A worktree a live landing is reading is left to it.

**What shows** (``summary``): ``paused`` with the gate's reason and the base rows that conflict, and the pairwise
warnings: another live issue's branch this one conflicts with, by its key ("conflicts with JSW-29 in ``stack``"). A
pairwise conflict is never a pause: neither base has moved yet (P9). Each worktree is read against all the others, so
the warning shows on both issues.
"""

from __future__ import annotations

import os

from django.utils import timezone

from . import instance_guard
from .instances import issue_key_of
from .landing import (GATE_TIMEOUT_S, LIVE, LandingError, LandingRefused, _run, _said, merged_by_gate, read_gate,
                      remember_gate)
from .models import Instance

HEADER = "repo\tagainst\tresult\tfiles"
RESULTS = ("clean", "behind", "conflict", "gitlink", "error")
ERROR_MAX = 500


def parse_conflicts(out: str) -> list[dict] | None:
    """``repos.sh conflicts``'s table: ``[{repo, against, result, files, reason, base}]``; None without its header.
    ``base``: the row is against the repo's base (``origin/<base>``), not another issue's branch. An ``error`` row's
    last column is its reason, not files."""
    lines = out.splitlines()
    if HEADER not in lines:
        return None
    rows = []
    for line in lines[lines.index(HEADER) + 1:]:
        parts = line.split("\t", 3)
        if len(parts) != 4 or parts[2] not in RESULTS:
            continue
        repo, against, result, last = parts
        error = result == "error"
        rows.append({"repo": repo, "against": against, "result": result,
                     "files": [] if error or last == "-" else last.split(" "), "reason": last if error else "",
                     "base": against.startswith("origin/"), "key": ""})
    return rows


def read_conflicts(worktree: str, branch: str, against: list[str]) -> tuple[list[dict] | None, str]:
    """The rows, or None and why not. Exit 4 is a table with ``error`` rows in it: rows, kept as they are."""
    argv = ["bash", str(_repos_sh()), "conflicts", "--branch", branch]
    for other in against:
        argv += ["--against", other]
    code, out, err = _run(argv, worktree, GATE_TIMEOUT_S)
    rows = parse_conflicts(out)
    if rows is None or code not in (0, 4):
        return None, f"repos.sh conflicts failed: {_said(code, '' if rows is not None else out, err)}"[:ERROR_MAX]
    return rows, ""


def _repos_sh():
    from django.conf import settings

    return settings.JSW_REPOS_SH


def live_instances(project) -> list[Instance]:
    """The project's issue worktrees whose branch can still land: live (not wiped, gone or stale), on an issue branch,
    present on disk, not landed by the app and not read as merged by the gate."""
    landed = set(project.landings.filter(status="done").values_list("issue_key", flat=True))
    rows = (Instance.objects.filter(project=project, kind="issue").exclude(state__in=(*Instance.RETIRED, "stale"))
            .exclude(branch="").exclude(issue_key="").select_related("project").order_by("pk"))
    return [row for row in rows if os.path.isdir(row.worktree_path) and row.issue_key not in landed
            and not merged_by_gate(row)]


def check_instance(instance: Instance, others: list[Instance], *, gate: bool | None = None) -> dict:
    """Read ``conflicts`` for ``instance`` against its base and ``others``' branches, keep it, then read the gate when
    it found a base conflict or the instance is paused (``gate=True``: always, the card's Refresh). ``{rows, error,
    gate}``; ``gate`` is the phase read, "" when it wasn't, or the reason it couldn't be."""
    branches = {o.branch: o.issue_key for o in others if o.branch and o.branch != instance.branch}
    rows, error = read_conflicts(instance.worktree_path, instance.branch, list(branches))
    for row in rows or []:
        if not row["base"]:
            row["key"] = branches.get(row["against"]) or issue_key_of(instance.project, row["against"], "")
    Instance.objects.filter(pk=instance.pk).update(merge_conflicts=rows or [], merge_error=error,
                                                   merge_checked_at=timezone.now())
    instance.merge_conflicts, instance.merge_error = rows or [], error
    conflicting = any(row["base"] and row["result"] == "conflict" for row in rows or [])
    read = gate if gate is not None else (conflicting or instance.gate_phase == "conflict")
    phase = ""
    if read and not instance.project.landings.filter(worktree_path=instance.worktree_path, status__in=LIVE).exists():
        try:
            answer = read_gate(instance.worktree_path, instance.branch)
        except LandingError as exc:
            return {"rows": rows, "error": error, "gate": "", "gate_error": str(exc)}
        remember_gate(instance.pk, answer)
        phase = answer["phase"]
    return {"rows": rows, "error": error, "gate": phase, "gate_error": ""}


def check_project(project, *, skip: set[str] = frozenset()) -> dict:
    """Every live issue worktree of ``project`` (but ``skip``'s paths), each against its base and the others:
    ``{checked, paused, failed}``."""
    rows = live_instances(project)
    # An issue that landed (or merged by hand) has nothing left to conflict with: its last rows would be a stale badge.
    for row in Instance.objects.filter(project=project, kind="issue").exclude(pk__in=[r.pk for r in rows]):
        if row.merge_conflicts or row.merge_error:
            Instance.objects.filter(pk=row.pk).update(merge_conflicts=[], merge_error="")
    done = {"checked": 0, "paused": 0, "failed": 0}
    for instance in rows:
        if instance.worktree_path in skip:
            continue
        found = check_instance(instance, [o for o in rows if o.pk != instance.pk])
        done["checked"] += 1
        done["failed"] += bool(found["error"] or found["gate_error"])
        instance.refresh_from_db(fields=["gate_phase"])
        done["paused"] += instance.gate_phase == "conflict"
    return done


def refresh(instance: Instance) -> Instance:
    """The card's Refresh: ``conflicts`` and the gate, read again for this worktree now. A gate that no longer reads
    ``conflict`` lifts the pause. :class:`landing.LandingRefused` when the worktree can't be read."""
    instance_guard.check(instance_guard.instance_refusal(instance))  # an instance acts only on its own (JSW-29)
    if instance.retired:
        raise LandingRefused(instance.retired_refusal)
    if not instance.branch or instance.state == "stale" or not os.path.isdir(instance.worktree_path):
        raise LandingRefused("its worktree is gone")
    if instance.project.landings.filter(worktree_path=instance.worktree_path, status__in=LIVE).exists():
        raise LandingRefused("a landing of this issue is reading it now")
    found = check_instance(instance, [o for o in live_instances(instance.project) if o.pk != instance.pk], gate=True)
    if found["gate_error"]:
        raise LandingRefused(found["gate_error"])
    instance.refresh_from_db()
    return instance


def summary(instance: Instance) -> dict:
    """What the card and the badges show: the pause (the gate's), the base rows that conflict, the pairwise warnings."""
    rows = instance.merge_conflicts or []
    return {
        "paused": instance.gate_phase == "conflict",
        "reason": instance.gate_reason if instance.gate_phase == "conflict" else "",
        "base": [{"repo": r["repo"], "against": r["against"], "files": r["files"]}
                 for r in rows if r.get("base") and r.get("result") == "conflict"],
        "pairs": [{"repo": r["repo"], "key": r.get("key", ""), "branch": r["against"], "files": r["files"]}
                  for r in rows if not r.get("base") and r.get("result") == "conflict"],
        "errors": [{"repo": r["repo"], "against": r["against"], "reason": r["reason"]}
                   for r in rows if r.get("result") == "error"],
        "error": instance.merge_error,
        "checked_at": instance.merge_checked_at,
        "worktree": instance.worktree_path,
    }
