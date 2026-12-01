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
CI, stops it unmerged. With member repos the workspace's landing PR opens during the landing, after this check: under
``approved-green`` the landing reads its CI before merging it (``landing.landing_ci``, JSW-60), waiting while it runs up
to ``JSW_LANDING_CI_WAIT_S``, and stops unmerged on a failing check, none, one still running past that, or a read
error, worded as ``ci_refusal``; the landing PR's comment counts its checks too. The landing's event and a comment on
each PR it merges name the agent and the checks (``merged by manager-2 for admin under agents when approved and green:
APPROVED at cd09f85, 3 checks green``). The landing merges with ``JSW_LANDING`` set for its ``gh.sh pr merge`` only:
the plugin's gh.sh refuses a merge without it, so a run's own ``gh pr merge`` is refused (mistakes, not a hostile
agent: the threat model).

A staff session's merge stays the Merge button's: this endpoint queues it the same way, under no setting (QA required
doesn't hold it either).
"""

from __future__ import annotations

import os

from django.db import transaction

from . import grants, instance_guard, jst_config, landing, qa
from .models import Instance, Landing, Project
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
    from .stories import parent_of

    # A sub-task's base is its parent's branch (the plugin's naming, jira-api-reference §12); an Epic parent is the
    # issue's epic, never its base (JSW-75).
    if parent := parent_of(project, key):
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


def ci_refusal(row: dict, checks: dict, *, waited_s: int | None = None) -> str:
    """Why CI isn't green on ``row``'s head (``landing._checks``' answer for it; "" when it is): a read error, no
    checks, a failing one, one still running. ``waited_s``: the landing waited that long for the running ones (its
    landing PR's checks, JSW-60)."""
    pr, head = f"{row['slug']}#{row['number']}", str(row.get("head") or "")[:7]
    if checks["error"]:
        return f"{pr}'s checks can't be read, so they aren't known green: {checks['error']}"
    if not checks["total"]:
        return (f"{pr} has no checks on {head}: under \"when approved and checks are green\" a PR needs green CI "
                "(\"when approved\" is the setting for a project without CI)")
    if checks["failing"]:
        return f"{pr} has failing checks on {head}: {', '.join(f['name'] for f in checks['failing'][:5])}"
    if pending := checks["counts"]["pending"]:
        names = ", ".join(checks.get("pending", [])[:5])
        said = f"{pr} has {pending} check(s) still running on {head}" + (f" ({names})" if names else "")
        if waited_s is not None:
            said += f" after {duration(waited_s)} (the landing's bound, JSW_LANDING_CI_WAIT_S)"
        return f"{said}: ask again once they end"
    return ""


def duration(seconds: int) -> str:
    """A bound as a refusal says it: whole minutes, else seconds."""
    return f"{seconds // 60} min" if seconds >= 60 else f"{seconds} s"


def _ci(project: Project, rows: list[dict]) -> tuple[str, int]:
    """Why CI isn't green on each row's head ("" when it is), and how many checks passed."""
    green = 0
    for row in rows:
        checks = landing._checks(project, row["slug"], row["head"])
        if reason := ci_refusal(row, checks):
            return reason, 0
        green += checks["counts"]["pass"]
    return "", green


def summary(policy: dict, *, landing_green: int | None = None) -> str:
    """What a merge by policy's record says (its PR comments, ``policy["summary"]``): who asked, under which setting,
    what was checked. ``landing_green``: the landing PR's green checks, read by the landing before it merges it
    (JSW-60), counted with the rest."""
    heads = policy.get("heads") or sorted({pr["head"][:7] for pr in policy.get("prs", []) if pr.get("head")})
    checked = f"APPROVED at {', '.join(f'`{sha}`' for sha in heads) or 'its reviewed head'}"
    if policy["policy"] == "approved-green":
        green = (policy.get("checks_green") or 0) + (landing_green or 0)
        checked += f", {green} check{'' if green == 1 else 's'} green"
        if landing_green is not None:
            checked += f" ({landing_green} on the landing PR)"
    if policy.get("qa") == "required":
        checked += ", QA cleared"
    return f"merged by {policy['by']} under {grants.MERGE_LABELS[policy['policy']]}: {checked}"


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
    policy_of = {"by": by, "policy": policy, "grant": grant.pk if grant else None,
                 "from": grant.level if grant else "", "review_run": review.pk, "phase": phase,
                 "prs": [{"slug": row["slug"], "number": row["number"], "base": row["base"], "head": row["head"]}
                         for row in rows],
                 "heads": heads, "checks_green": green if policy == "approved-green" else None, "qa": qa_setting}
    return {**policy_of, "summary": summary(policy_of)}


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
