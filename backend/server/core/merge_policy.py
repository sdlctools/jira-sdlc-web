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
2. the landing's own conditions (``landing.refusal``): no run or wipe holds the worktree, not merged already;
3. the machine, read now (``repos.sh next``, JSW-92): a state that merges (approved, merging, landing), else its reason;
4. each open PR's base: its repo's base branch, or the issue's parent branch (a sub-task); never its repo's production
   branch, which is always the human's. A repo's two branches are its own ``stack.d/stack.conf``'s (JSW-148,
   ``core.stack_branches``): a repo that records none is refused with the reader's reason, never given a default;
5. with ``approved-green``, each open PR's CI as the machine reads its declared gate (``ci`` green on each head). One
   other reading passes (JSW-178): the workspace's own PR reading ``after-land`` while a member PR of the set is open,
   its only checks not green being those the project declares only the merge can turn green (JST_CI_AFTER_LAND). The
   landing judges them on the lander's commit, before that PR merges, and the record on the PRs names them;
6. each open head's ``jsw/review`` approval names a reviewer run the app started for the issue (``records.app_approval``;
   review run 571, the user's decision: a session's or an executor run's approval is the user's Merge to take);
7. with the issue's QA setting at "QA required" (JSW-51, ``core.qa``): ``qa.merge_refusal``.

Then it queues the landing the Merge button does (``landing.queue_landing``), with what was checked as its ``policy``.
The landing runs ``repos.sh merge``, which reads it all again in full and merges only what an approval covers; before it
reads anything it asks the app to confirm its entry (``entries.confirm``), which reads the setting again
(``setting_refusal``): one changed to "You merge" since, or to "approved and green" for a landing checked without CI,
stops it unmerged. Before each merge call the landing also reads the bases and condition 6 again
(``landing.policy_check``, review run 573): a head approved outside the app while it waited, queued or on CI, stops it.
The landing's event and a comment on each PR it merges name the agent and the checks.

A staff session's merge stays the Merge button's: this endpoint queues it the same way, under no setting (QA required
doesn't hold it either).
"""

from __future__ import annotations

import os

from django.db import transaction

from . import grants, instance_guard, landing, qa, records
from .models import Instance, Landing, Project
from .stack_branches import Branches, BranchesError, branches_of


class MergeRefused(ValueError):
    """The merge isn't queued; the message names the condition that failed. ``status``: the HTTP answer."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def repo_branches(project: Project, repo: str = ".") -> Branches:
    """The base and production branch of the project's root (``.``) or of a member (its path), as the repo's own
    ``stack.d/stack.conf`` records them now, or :class:`BranchesError` naming /stack:survey (no fallback, JSW-148)."""
    path = project.repo_path if repo in ("", ".") else os.path.join(project.repo_path, repo)
    return branches_of(path, project.repo_path)


def production_branch(project: Project, repo: str = ".") -> str:
    """The repo's production branch (:func:`repo_branches`; :class:`BranchesError` when it records none)."""
    return repo_branches(project, repo).production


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


def _allowed_bases(project: Project, key: str, repo: str = ".") -> set[str]:
    """The bases a policy merges ``key``'s PR in ``repo`` into: the repo's base branch, and a sub-task's parent's
    branch. :class:`BranchesError` when the repo records no branches."""
    bases = {repo_branches(project, repo).base}
    from .stories import parent_of

    # A sub-task's base is its parent's branch (the plugin's naming, jira-api-reference §12); an Epic parent is the
    # issue's epic, never its base (JSW-75).
    if parent := parent_of(project, key):
        bases.update(name for name in project.branches.values_list("name", flat=True)
                     if name.startswith((f"feature/{parent}-", f"hotfix/{parent}-")))
    return bases


def _base_refusal(project: Project, key: str, rows: list[dict]) -> str:
    for row in rows:
        repo = row.get("repo") or "."
        try:
            production, allowed = production_branch(project, repo), _allowed_bases(project, key, repo)
        except BranchesError as exc:
            return (f"{row['slug']}#{row['number']}: its repo's base and production branch aren't known, so a merge by "
                    f"policy can't tell where it may merge: {exc}")
        if row["base"] == production:
            return (f"{row['slug']}#{row['number']} targets {production}: into {production} it is always the human, "
                    "never a merge by policy")
        if row["base"] not in allowed:
            return (f"{row['slug']}#{row['number']} targets {row['base']}: a merge by policy goes only into "
                    f"{' or '.join(sorted(allowed))}")
    return ""


def ci_refusal(row: dict, checks: dict) -> str:
    """Why CI isn't green on ``row``'s head (``landing._checks``' answer for it; "" when it is): a read error, no
    checks, a failing one, one still running."""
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
        return f"{said}: ask again once they end"
    return ""


def summary(policy: dict) -> str:
    """What a merge by policy's record says (its PR comments, ``policy["summary"]``): who asked, under which setting,
    what was checked on its ``prs``: with none, no word of an approval or a check (JSW-179)."""
    who = f"merged by {policy['by']} under {grants.MERGE_LABELS[policy['policy']]}"
    if not policy.get("prs"):
        return who
    heads = policy.get("heads") or sorted({pr["head"][:7] for pr in policy.get("prs", []) if pr.get("head")})
    checked = f"APPROVED at {', '.join(f'`{sha}`' for sha in heads) or 'its reviewed head'}"
    if policy["policy"] == "approved-green":
        if green := policy.get("checks_green") or 0:
            checked += f", CI green on {green} PR{'' if green == 1 else 's'}"
        checked += "".join(f"; {', '.join(pr['workflows'])} on {pr['slug']}#{pr['number']} judged later, once the members "
                           f"have merged and before {pr['slug']}#{pr['number']} does" for pr in policy.get("after_land") or [])
    if policy.get("qa") == "required":
        checked += ", QA cleared"
    return f"{who}: {checked}"


def check(instance: Instance, *, by: str) -> dict:
    """What an agent's merge of ``instance``'s issue was checked against (the landing's ``policy``), or
    :class:`MergeRefused` naming the first condition that failed (the module's table). Whether the PRs may merge is the
    machine's (``repos.sh next``, read now, JSW-92): the app adds only the setting, the bases a policy merges into, CI
    under "approved and green", and QA required."""
    from .machine import checks_named, read_next

    project, key = instance.project, instance.issue_key
    policy, grant = grants.merge_policy(project, key)
    if policy == "you":
        where = f" ({'the issue' if grant.level == 'issue' else 'the project'}'s, set by {grant.set_by})" if grant else ""
        raise MergeRefused(f"the setting for {key} is \"You merge\"{where}: an agent's merge is refused, the user "
                           "merges it with the Merge button")
    if reason := landing.refusal(instance):
        raise MergeRefused(f"not merged: {reason}")
    row = read_next(project, key, by=f"merge by policy ({by})")
    if row.error:
        raise MergeRefused(f"not merged: repos.sh next can't be read, so nothing is known about it: {row.error}")
    answer = row.answer or {}
    if answer.get("state") == "merged" or (reason := landing.machine_refusal(answer)):
        raise MergeRefused(f"not merged: {reason or 'repos.sh next reads merged'}")
    rows = [{"repo": r["repo"], "slug": r["slug"], "number": r["pr"], "base": r["base"], "head": r["head"],
             "ci": r["ci"]} for r in answer.get("repos") or [] if r["state"] == "OPEN" and r["pr"] is not None]
    if reason := _base_refusal(project, key, rows):
        raise MergeRefused(f"not merged: {reason}")
    after_land = []
    if policy == "approved-green":
        member_open = any(r["repo"] not in ("", ".") for r in rows)
        for r in rows:
            later = checks_named(answer, {**r, "pr": r["number"]}, "after-land")
            if r["ci"] == "after-land" and r["repo"] in ("", ".") and member_open and later:
                after_land.append({"slug": r["slug"], "number": r["number"], "workflows": later})
            elif r["ci"] != "green":
                said = "no CI gate is declared for it (JST_CI_REQUIRED)" if r["ci"] == "-" else f"its CI reads {r['ci']}"
                raise MergeRefused(f"not merged: {r['slug']}#{r['number']} on {r['head']}: {said}; under \"when approved "
                                   "and checks are green\" every PR needs its CI green (\"when approved\" is the setting "
                                   "for a project without CI)")
    why, approvals = records.app_approval(project, key, rows)
    if why:  # the user's decision on review run 571: a merge by policy needs the app's reviewer
        raise MergeRefused(f"not merged: {why}")
    review = landing.latest_review(instance)
    qa_setting, _ = qa.mode(project, key)
    if reason := qa.merge_refusal(instance, review):
        raise MergeRefused(f"not merged: {reason}")
    heads = sorted({r["head"][:7] for r in rows if r["head"]})
    policy_of = {"by": by, "policy": policy, "grant": grant.pk if grant else None,
                 "from": grant.level if grant else "", "review_run": approvals[-1] if approvals else None,
                 "phase": answer.get("state", ""), "prs": [{k: r[k] for k in ("slug", "number", "base", "head")}
                                                           for r in rows],
                 "heads": heads, "checks_green": len(rows) - len(after_land) if policy == "approved-green" else None,
                 "after_land": after_land, "qa": qa_setting}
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


def merge(instance: Instance, *, by: str, agent: bool, session=None) -> Landing:
    """Queue ``instance``'s landing for ``by``: an agent's under the setting (``check``), a staff session's as its
    Merge button does. ``session``: the agent session it is for (JSW-116, ``Landing.agent_session``), whose
    ``jsw wait --mine`` watches it. :class:`MergeRefused` says why not. The landing is the answer (``jsw merge`` prints
    its ``id``, which ``jsw wait --landing`` takes)."""
    instance_guard.refuse("merge", key=instance.issue_key)  # 403 (JSW-126), before any git or GitHub call
    policy = check(instance, by=by) if agent else None
    try:
        return landing.queue_landing(instance, by=by, policy=policy, agent=session)
    except landing.LandingRefused as exc:
        raise MergeRefused(str(exc)) from None
