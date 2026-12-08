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
the warning shows on both issues. **Only single issues are compared** (JSW-92, the plugin's ``stories-spec.md`` D10): a
story's features get no early warning from each other, the machine refreshes each open sibling after each landing
instead; which issues are features or stories is the machine's (``core.machine``), never read here from Jira.
"""

from __future__ import annotations

import os

from django.utils import timezone

from . import instance_guard, machine
from .instances import issue_key_of
from .landing import (GATE_TIMEOUT_S, LIVE, LandingError, LandingRefused, _run, _said, merged_by_gate, read_gate,
                      remember_gate)
from .models import Instance

HEADER = "repo\tagainst\tresult\tfiles\tsensitive\trecipe"
OLD_HEADER = "repo\tagainst\tresult\tfiles"  # the plugin before JSW-33: no sensitive or recipe columns
RESULTS = ("clean", "behind", "conflict", "gitlink", "error")
ERROR_MAX = 500


def _words(cell: str) -> list[str]:
    return [] if cell in ("", "-") else [w for w in cell.split(" ") if w]


def parse_conflicts(out: str) -> list[dict] | None:
    """``repos.sh conflicts``'s table: ``[{repo, against, result, files, sensitive, recipes, reason, base}]``; None
    without its header. ``base``: the row is against the repo's base (``origin/<base>``), not another issue's branch.
    An ``error`` row's ``files`` column is its reason. ``sensitive`` (JSW-33): the conflicted files a human resolves,
    grant or not; ``recipes``: ``<recipe>:<path>``, the files a mechanical recipe resolves (the plugin's reading).

    The plugin's contract: ``contract: repos-conflicts`` in repos.sh, its cases in
    ``skills/_shared/contracts/repos-conflicts.txt`` (``core/tests/test_contracts.py``).
    """
    lines = out.splitlines()
    header = HEADER if HEADER in lines else OLD_HEADER if OLD_HEADER in lines else None
    if header is None:
        return None
    width = header.count("\t") + 1
    rows = []
    for line in lines[lines.index(header) + 1:]:
        parts = line.split("\t", width - 1)
        if len(parts) != width or parts[2] not in RESULTS:
            continue
        repo, against, result, files = parts[:4]
        sensitive, recipes = (parts[4], parts[5]) if width == 6 else ("-", "-")
        error = result == "error"
        rows.append({"repo": repo, "against": against, "result": result,
                     "files": [] if error else _words(files), "reason": files if error else "",
                     "sensitive": [] if error else _words(sensitive), "recipes": [] if error else _words(recipes),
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
    from .landing import machine_conflict

    read = gate if gate is not None else (conflicting or instance.gate_phase == "conflict"
                                          or bool(machine_conflict(instance)))
    phase = ""
    if read and not instance.project.landings.filter(worktree_path=instance.worktree_path, status__in=LIVE).exists():
        try:
            answer = read_gate(instance.worktree_path, instance.branch)
        except LandingError as exc:
            return {"rows": rows, "error": error, "gate": "", "gate_error": str(exc)}
        remember_gate(instance.pk, answer)
        phase = answer["phase"]
    return {"rows": rows, "error": error, "gate": phase, "gate_error": ""}


def pairwise(project, instances: list[Instance]) -> list[Instance]:
    """The instances a pairwise check compares: those the machine reads as single issues, or hasn't read yet. A story's
    feature, or the story itself, is compared with nobody (D10)."""
    kinds = machine.kinds(project, [i.issue_key for i in instances])
    return [i for i in instances if kinds.get(i.issue_key, "single") == "single"]


def _others(instance: Instance, among: list[Instance]) -> list[Instance]:
    """What ``instance`` is compared with: the other single issues, or none when it is a story's or a feature."""
    if instance not in among:
        return []
    return [o for o in among if o.pk != instance.pk]


def check_project(project, *, skip: set[str] = frozenset()) -> dict:
    """Every live issue worktree of ``project`` (but ``skip``'s paths), each against its base and the others:
    ``{checked, paused, failed}``."""
    rows = live_instances(project)
    # An issue that landed (or merged by hand) has nothing left to conflict with: its last rows would be a stale badge.
    for row in Instance.objects.filter(project=project, kind="issue").exclude(pk__in=[r.pk for r in rows]):
        if row.merge_conflicts or row.merge_error:
            Instance.objects.filter(pk=row.pk).update(merge_conflicts=[], merge_error="")
    done = {"checked": 0, "paused": 0, "failed": 0}
    singles = pairwise(project, rows)
    for instance in rows:
        if instance.worktree_path in skip:
            continue
        found = check_instance(instance, _others(instance, singles))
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
    found = check_instance(instance, _others(instance, pairwise(instance.project, live_instances(instance.project))),
                           gate=True)
    if found["gate_error"]:
        raise LandingRefused(found["gate_error"])
    from .merge_screen import lift_pushed

    lift_pushed(instance)  # a screen session pushed while the gate had already lifted: its review runs now (JSW-34)
    instance.refresh_from_db()
    return instance


def summary(instance: Instance) -> dict:
    """What the card and the badges show: the pause (the gate's, or a resolution not approved yet: JSW-33), the base
    rows that conflict, the pairwise warnings, and the way out: the latest resolution, the grant that answers the
    question, the files that always ask."""
    from . import grants, resolutions
    from .landing import paused

    rows = instance.merge_conflicts or []
    conflict = instance.gate_phase == "conflict"
    latest = resolutions.latest(instance) if not instance.retired else None
    grant = grants.resolve(instance.project, resolutions.SCOPE, instance.issue_key) if instance.issue_key else None
    held = "" if conflict or latest is None else paused(instance)
    return {
        "paused": conflict or bool(held),
        "conflict": conflict,  # the gate reads conflict now: the question is open
        "reason": instance.gate_reason if conflict else held,
        "sensitive": list(instance.gate_sensitive or []) if conflict else [],
        "resolution": resolutions.payload(latest),
        "grant": grants.payload(grant),
        "base": [{"repo": r["repo"], "against": r["against"], "files": r["files"],
                  "sensitive": r.get("sensitive", []), "recipes": r.get("recipes", [])}
                 for r in rows if r.get("base") and r.get("result") == "conflict"],
        "pairs": [{"repo": r["repo"], "key": r.get("key", ""), "branch": r["against"], "files": r["files"]}
                  for r in rows if not r.get("base") and r.get("result") == "conflict"],
        "errors": [{"repo": r["repo"], "against": r["against"], "reason": r["reason"]}
                   for r in rows if r.get("result") == "error"],
        "error": instance.merge_error,
        "checked_at": instance.merge_checked_at,
        "worktree": instance.worktree_path,
    }
