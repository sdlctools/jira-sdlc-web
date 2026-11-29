"""Merge by policy (JSW-44, A0a): an agent merges an issue into the base, through the landing queue only.

An agent with the ``merge`` scope asks ``POST issues/<KEY>/merge``; the project's setting (``core.grants``' ``merge``,
an issue's overriding it either way) says whether it may, and under what conditions:

| setting | an agent's merge |
| -- | -- |
| **You merge** (the default: no grant, or a deny) | refused: the user merges, with the Merge button |
| **Agents, when approved and checks are green** (``approved-green``) | the conditions below, and CI green on each PR's head |
| **Agents, when approved** (``approved``: a project without CI) | the conditions below |

``check`` reads each condition in this order and refuses with the first that fails, by name:

1. the setting;
2. the landing's own conditions (``landing.refusal``): the reviewer's latest verdict is APPROVED, no run since it, no
   push since it as last fetched, never paused by a merge conflict, not merged already, no sub-tasks;
3. the gate, read now (``repos.sh gate``, which fetches): never ``conflict``, and a phase that merges;
4. each open PR's base: the project's base branch, or the issue's parent branch (a sub-task); never the production
   branch, which is always the human's;
5. each open PR's head on GitHub is the one the approval's run ended on (``Run.heads``, ``landing.heads_refusal``);
6. with ``approved-green``, each PR's CI (``landing._checks``, JSW-28): at least one check, none failing, none pending;
7. with the issue's QA setting at "QA required" (JSW-51, ``core.qa``): the latest QA result for the heads the approval
   covers is ``QA PASSED`` or ``QA NOT NEEDED`` (or the executor said ``QA: none`` for them) (``qa.merge_refusal``).

Then it queues the landing the Merge button does (``landing.queue_landing``), which checks everything again under its
lock, with what was checked as its ``policy``. Before each merge the landing reads the setting again under its row's
lock (``setting_refusal``): one changed to "You merge" since, or to "approved and green" for a landing checked without
CI, stops it unmerged. The landing's event and a comment on each PR it merges name the agent
and the checks (``merged by manager-2 for admin under agents when approved and green: APPROVED at cd09f85, 3 checks
green``). The landing merges with ``JSW_LANDING`` set for its ``gh.sh pr merge`` only: the plugin's gh.sh refuses a
merge without it, so a run's own ``gh pr merge`` is refused (mistakes, not a hostile agent: the threat model).

A staff session's merge stays the Merge button's: this endpoint queues it the same way, under no setting (QA required
doesn't hold it either).
"""

from __future__ import annotations

import os

from django.db import transaction

from . import grants, instance_guard, jst_config, landing, qa
from .models import Instance, JiraIssue, Landing, Project
from .statuscheck import base_branch

PHASES = ("review", "land", "review-landing")


class MergeRefused(ValueError):
    """The merge isn't queued; the message names the condition that failed. ``status``: the HTTP answer."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def production_branch(project: Project) -> str:
    """The production branch as the team file names it now, else as the Project row last knew it, else ``main``."""
    team = jst_config.read_team_config(project.repo_path) or {}
    return team.get("PRODUCTION_BRANCH") or project.production_branch or "main"


def find_instance(project: Project, key: str, instance_id: int | None = None) -> Instance:
    """The issue's live instance (``instance_id`` picks one when it has several)."""
    rows = list(project.instances.filter(issue_key=key).exclude(state__in=Instance.RETIRED).order_by("-created", "-pk"))
    if instance_id is not None:
        rows = [row for row in rows if row.pk == instance_id]
    if not rows:
        raise MergeRefused(f"{key} has no live worktree in {project.slug}", status=404)
    if len(rows) > 1:
        raise MergeRefused(f"{key} has {len(rows)} live worktrees: name one with instance "
                           f"({', '.join(str(row.pk) for row in rows)})")
    return rows[0]


def _allowed_bases(project: Project, key: str) -> set[str]:
    bases = {base_branch(project) or "development"}
    parent = JiraIssue.objects.filter(project=project, key=key).values_list("parent_key", flat=True).first()
    if parent:  # a sub-task's base is its parent's branch (the plugin's naming, jira-api-reference §12)
        bases.update(name for name in project.branches.values_list("name", flat=True)
                     if name.startswith((f"feature/{parent}-", f"hotfix/{parent}-")))
    return bases


def _base_refusal(project: Project, key: str, rows: list[dict]) -> str:
    production, allowed = production_branch(project), _allowed_bases(project, key)
    for row in rows:
        if row["base"] == production:
            return (f"{row['slug']}#{row['number']} targets {production}: into {production} it is always the human, "
                    "never a merge by policy")
        if row["base"] not in allowed:
            return (f"{row['slug']}#{row['number']} targets {row['base']}: a merge by policy goes only into "
                    f"{' or '.join(sorted(allowed))}")
    return ""


def _ci(project: Project, rows: list[dict]) -> tuple[str, int]:
    """Why CI isn't green on each row's head ("" when it is), and how many checks passed."""
    green = 0
    for row in rows:
        pr = f"{row['slug']}#{row['number']}"
        checks = landing._checks(project, row["slug"], row["head"])
        if checks["error"]:
            return f"{pr}'s checks can't be read, so they aren't known green: {checks['error']}", 0
        counts = checks["counts"]
        if not checks["total"]:
            return (f"{pr} has no checks on {row['head'][:7]}: under \"when approved and checks are green\" a PR needs "
                    "green CI (\"when approved\" is the setting for a project without CI)"), 0
        if checks["failing"]:
            names = ", ".join(f["name"] for f in checks["failing"][:5])
            return f"{pr} has failing checks on {row['head'][:7]}: {names}", 0
        if counts["pending"]:
            return f"{pr} has {counts['pending']} check(s) still running on {row['head'][:7]}: ask again once they end", 0
        green += counts["pass"]
    return "", green


def check(instance: Instance, *, by: str) -> dict:
    """What an agent's merge of ``instance``'s issue was checked against (the landing's ``policy``), or
    :class:`MergeRefused` naming the first condition that failed (the module's table)."""
    project, key = instance.project, instance.issue_key
    policy, grant = grants.merge_policy(project, key)
    if policy == "you":
        where = f" ({'the issue' if grant.level == 'issue' else 'the project'}'s, set by {grant.set_by})" if grant else ""
        raise MergeRefused(f"the setting for {key} is \"You merge\"{where}: an agent's merge is refused, the user "
                           "merges it with the Merge button")
    if reason := landing.refusal(instance):
        raise MergeRefused(f"not merged: {reason}")
    if instance.retired or not instance.branch or not os.path.isdir(instance.worktree_path):
        raise MergeRefused("not merged: its worktree is gone")
    try:
        gate = landing.read_gate(instance.worktree_path, instance.branch)
    except landing.LandingError as exc:
        raise MergeRefused(f"not merged: the gate can't be read, so nothing is known about it: {exc}") from None
    landing.remember_gate(instance.pk, gate)
    instance.refresh_from_db()
    phase, said = gate["phase"], gate.get("reason", "")
    if phase == "conflict":
        raise MergeRefused(f"not merged: paused by a merge conflict ({said or 'repos.sh gate reads conflict'})")
    if reason := landing.refusal(instance):  # the gate's fetch may show a push since the approval
        raise MergeRefused(f"not merged: {reason}")
    if phase not in PHASES:
        raise MergeRefused(f"not merged: repos.sh gate reads {phase} ({said or 'no reason given'})")
    rows = [row for row in gate["rows"] if row["state"] == "OPEN" and row["number"] is not None]
    if phase == "review" and not rows:
        raise MergeRefused(f"not merged: repos.sh gate reads review, but no PR is open ({said})")
    if reason := _base_refusal(project, key, rows):
        raise MergeRefused(f"not merged: {reason}")
    rows = [{**row, "head": landing._view(project, row["slug"], row["number"])["head"]} for row in rows]
    review = landing.latest_review(instance)
    if reason := landing.heads_refusal(review, rows):
        raise MergeRefused(f"not merged: {reason}")
    green = 0
    if policy == "approved-green":
        reason, green = _ci(project, rows)
        if reason:
            raise MergeRefused(f"not merged: {reason}")
    qa_setting, _ = qa.mode(project, key)
    if reason := qa.merge_refusal(instance, review):
        raise MergeRefused(f"not merged: {reason}")
    heads = sorted({row["head"][:7] for row in rows if row["head"]}) or sorted(
        sha[:7] for sha in (review.heads or {}).values())
    checked = f"APPROVED at {', '.join(f'`{sha}`' for sha in heads) or 'its reviewed head'}"
    if policy == "approved-green":
        checked += f", {green} check{'' if green == 1 else 's'} green"
    if qa_setting == "required":
        checked += ", QA cleared"
    summary = f"merged by {by} under {grants.MERGE_LABELS[policy]}: {checked}"
    return {"by": by, "policy": policy, "grant": grant.pk if grant else None,
            "from": grant.level if grant else "", "review_run": review.pk, "phase": phase,
            "prs": [{"slug": row["slug"], "number": row["number"], "base": row["base"], "head": row["head"]}
                    for row in rows],
            "checks_green": green if policy == "approved-green" else None, "qa": qa_setting, "summary": summary}


def setting_refusal(landing_id: int) -> str:
    """Why a policy landing may no longer merge ("" when it may): the issue's (else the project's) merge setting, read
    again now under the landing row's lock, must still allow what was checked when it was asked for. "You merge" is a
    refusal; so is "when approved and checks are green" for a landing checked under "when approved" (no CI was read)."""
    with transaction.atomic():
        row = Landing.objects.select_for_update(of=("self",)).select_related("project").get(pk=landing_id)
        if not row.policy:
            return ""
        asked = row.policy.get("policy", "")
        now, _ = grants.merge_policy(row.project, row.issue_key)
    if now == "you":
        return (f"the setting for {row.issue_key} is now \"You merge\": the agent's merge isn't carried out, the user "
                "merges it with the Merge button")
    if now == "approved-green" and asked != "approved-green":
        return (f"the setting for {row.issue_key} is now \"{grants.MERGE_LABELS[now]}\", and this landing's checks "
                f"were \"{grants.MERGE_LABELS.get(asked, asked)}\" (no CI read): ask again")
    return ""


def merge(instance: Instance, *, by: str, agent: bool) -> Landing:
    """Queue ``instance``'s landing for ``by``: an agent's under the setting (``check``), a staff session's as its
    Merge button does. :class:`MergeRefused` says why not."""
    instance_guard.check(instance_guard.instance_refusal(instance))  # 403 (JSW-29), before any git or GitHub call
    policy = check(instance, by=by) if agent else None
    try:
        return landing.queue_landing(instance, by=by, policy=policy)
    except landing.LandingRefused as exc:
        raise MergeRefused(str(exc)) from None
