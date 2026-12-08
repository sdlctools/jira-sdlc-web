"""Stories (JSW-72, JSW-73): a story's page, its edges edited here, its features started as they become ready, its QA
and its landing.

A story is a Jira ``Story`` (under an Epic or not: an Epic parent is its epic, JSW-75) whose features are its Sub-tasks
(at least one: a Story with none is ordinary single-issue work, ``stories_among``), ordered by Jira's "Blocks" links ("B depends
on A": A blocks B; the plugin's ``_shared/stories.md``). **The plugin computes everything about it** in ``repos.sh
plan`` (readiness, each feature's state, the story's: ``parse_plan``), and cuts what is due with ``repos.sh cut``; the
app reads the one and runs the other, never the graph's process itself (AGENTS.md: the plugin holds the process logic).

| what | where |
| -- | -- |
| the edges | Jira's "Blocks" links, read by the Jira sync into ``JiraIssue.blocks`` / ``blocked_by`` |
| the plan | ``repos.sh plan <KEY>``, kept on the ``Story`` row as last read (``read_plan``): by a sync of the instances (every 15 min), a ``read`` step (Read again, an edge edited, a run or a landing of the story's ended), never on a page's GET |
| a step | a ``StoryAction`` (``read``, ``start``, ``cut``), queued here and run by Dagster (``run_action``) |

**Editing an edge** (``edit_edge``, the story page; the ``plan`` scope: the user's, or the lead's): "B depends on A" is
``jira.sh issue link add <B> --blocked-by <A>`` (``remove`` deletes it), as ``JSW_REVIEW_ROLE`` (the assigner, who
made the story). Refused: an issue that isn't one of the story's features, a feature depending on itself, an edge that
exists already (or, to remove, doesn't), an edge that would close a cycle (read from the read model's links), and a
new dependency of a feature already started (the plan reads it past ``ready``: its branch was cut from code that lacks
what it would wait for). Each change is an event (``story.edge_added`` / ``story.edge_removed``, with its actor), the
read model follows at once, and the plan is read again.

**A ready feature starts** (``start``): ``repos.sh cut <FEATURE>`` cuts its branch from the latest story branch and adds
its worktree, the instances are read, and its executor run is queued in its own instance (its hook assigns it N).
Who starts it: the user's **Start** (or an agent with ``run``), or the project's ``start-features`` grant (the issue's
overriding the project's, ``core.grants``): with it allowed, each plan read that finds a feature ``ready`` with no start
of it yet queues one (``after_plan``). The manager's sensor that starts ready features up to a cap is later work.

**The story's QA** (``cut``): once the plan reads ``qa`` (every feature merged), ``repos.sh cut <STORY>`` adds the
story's worktree on its branch, its instance is read, and its QA runs there: one QA run per feature's QA plan
(``docs/qa/<FEATURE>.md``, at the worktree's root or in a member), one after another (``next_qa``), each told which
feature's criteria its plan covers (the note's ``issue=``), under the project's QA setting as for an issue
(``core.qa``). Under "QA required" every plan must pass on the story's heads (``qa.clearance``).

**Landing** (``core.landing``): a feature's PRs target the story's branch (its worktree's ``parentbranch``, set by
``cut``), so the landing queue lands it as any issue (``repos.sh gate`` reads that base), and the story lands once,
into its base, from its own worktree: **Land into development** is the story instance's landing
(``POST issues/<KEY>/merge/``), the user's; an agent's only under its grant (the ``land-story`` scope: the merge scope,
the lead's away box of that name, and the project's merge setting, ``core.merge_policy``).
"""

from __future__ import annotations

import json
import os
import re

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import instance_guard, liveness, worker_proc
from .events import emit
from .models import Instance, JiraIssue, Project, Run, Story, StoryAction

FEATURE_STATES = ("blocked", "ready", "in-progress", "in-review", "approved", "merged", "unknown")
STORY_STATES = ("collecting", "qa", "landing", "merged", "unknown")
STORY_TYPE = "story"
EPIC_TYPE = "epic"
# A feature a new dependency may still go onto: its branch isn't cut yet.
NOT_STARTED = ("blocked", "ready")
PLAN_TIMEOUT_S = 240
CUT_TIMEOUT_S = 300
START_SCOPE = "start-features"
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-[0-9]+$")
ACTIONS_SHOWN = 10


class StoryRefused(ValueError):
    """Not done; the message says why. ``status``: the HTTP answer."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


# --- the plugin's answers --------------------------------------------------------------------------------------------


def parse_plan(out: str) -> dict:
    """``repos.sh plan <STORY> --role <role>``'s output.

    ``story=`` and ``branch=`` (``-`` when the story has no branch on origin: ``""`` here), one
    ``<KEY> <state> <reason>`` line per feature in dependency order, then the story's own line, its key the
    ``story=`` one. ``error=<reason>`` instead when the key is a feature or Jira couldn't read the story. A line this
    can't read is left out rather than guessed at.

    The plugin's contract: ``contract: repos-plan`` in repos.sh, its cases in
    ``skills/_shared/contracts/repos-plan.txt`` (``core/tests/test_contracts.py``).
    """
    plan: dict = {"story": "", "branch": "", "features": [], "state": "", "reason": "", "error": ""}
    nodes = []
    for line in out.splitlines():
        key, sep, value = line.partition("=")
        if sep and key in ("story", "branch", "error") and " " not in key:
            plan[key] = "" if (key == "branch" and value == "-") else value
            continue
        parts = line.split(" ", 2)
        if len(parts) >= 2 and parts[0]:
            nodes.append({"key": parts[0], "state": parts[1], "reason": parts[2] if len(parts) == 3 else ""})
    for node in nodes:
        if node["key"] == plan["story"]:
            plan["state"], plan["reason"] = node["state"], node["reason"]
        elif node["state"] in FEATURE_STATES:
            plan["features"].append(node)
    return plan


def parse_links(out: str) -> dict:
    """``jira.sh issue link list <KEY>``: ``{key, blocks, blocked_by}``, the issue's "Blocks" links.

    ``blocks``: the issues that depend on KEY; ``blocked_by``: the ones KEY depends on (each sorted).

    The plugin's contract: ``contract: jira-links`` in jira.sh, its cases in
    ``skills/_shared/contracts/jira-links.txt`` (``core/tests/test_contracts.py``).
    """
    data = json.loads(out)
    return {"key": data["key"], "blocks": list(data.get("blocks", [])), "blocked_by": list(data.get("blocked_by", []))}


def _said(code, out: str, err: str) -> str:
    """What a refused ``repos.sh`` step says: its ``error=`` line, else stderr's first line, else its exit."""
    for line in (out or "").splitlines():
        if line.startswith("error="):
            return line[len("error="):][:500]
    first = next((ln.strip() for ln in (err or out or "").splitlines() if ln.strip()), "")
    return first[:500] or ("timed out" if code is None else f"exit {code}")


def repos(project: Project, *args: str, timeout: int) -> tuple[int | None, str, str]:
    """``repos.sh <args> --role <JSW_JIRA_ROLE>`` in the project's main checkout, with the landing's environment
    (``stack_env``, the proxy and SSH agent: ``cut`` pushes), beating the row it runs for."""
    from .landing import _run

    return _run(["bash", str(settings.JSW_REPOS_SH), *args, "--role", settings.JSW_JIRA_ROLE], project.repo_path,
                timeout)


# --- what the read model knows ---------------------------------------------------------------------------------------


def stories_among(project: Project | int, keys=None) -> set[str]:
    """The stories among ``keys`` (every issue of the project when None): a Jira Story that has at least one sub-task
    (a feature) in the read model. The one place this rule lives: everything asks ``is_story``, ``story_of`` or this.

    A Story with no sub-tasks is an ordinary single-issue piece of work (JSW-52…65 were planned so), never a story:
    the QA gate holds it like a Task, it has no plan to read and no story page.

    **An Epic parent is never a story** (JSW-75): a Story, Task or Bug filed under an Epic has the epic as its Jira
    parent, which is its epic, never its story or its PR base. So a Story under an Epic is still a story, and a Task
    under one is single-issue work (``story_of`` is "": an Epic isn't a Story). Only a Story's own parent rules it out,
    a sub-task Jira would never type Story."""
    every_story = JiraIssue.objects.filter(project=project, type__iexact=STORY_TYPE)
    typed = every_story.exclude(parent_key__in=every_story.values("key"))
    if keys is not None:
        typed = typed.filter(key__in=list(keys))
    candidates = set(typed.values_list("key", flat=True))
    if not candidates:
        return set()
    return set(JiraIssue.objects.filter(project=project, parent_key__in=candidates)
               .values_list("parent_key", flat=True).distinct())


def is_story(project: Project, key: str) -> bool:
    return key in stories_among(project, [key])


def kinds_of(issues) -> dict[int, str]:
    """Each issue's kind, by its row's pk: ``"epic"`` (a Jira Epic, its page ``/epics/<KEY>``), ``"story"``
    (``stories_among``, ``/stories/<KEY>``) or ``"issue"`` (``/issues/<KEY>``), the page every link to it opens
    (JSW-96). One ``stories_among`` read per project among ``issues``."""
    issues = list(issues)
    keys: dict[int, list[str]] = {}
    for issue in issues:
        keys.setdefault(issue.project_id, []).append(issue.key)
    stories = {(pid, key) for pid, among in keys.items() for key in stories_among(pid, among)}
    return {issue.pk: ("epic" if issue.type.lower() == EPIC_TYPE else
                       "story" if (issue.project_id, issue.key) in stories else "issue") for issue in issues}


def kind_of(project: Project, key: str) -> str:
    """``key``'s kind as ``kinds_of`` gives it; ``"issue"`` for a key the read model hasn't seen."""
    issue = JiraIssue.objects.filter(project=project, key=key).first()
    return kinds_of([issue])[issue.pk] if issue is not None else "issue"


def not_a_story(key: str) -> str:
    return f"{key} isn't a story here (a Jira Story with sub-tasks, as the Jira sync last read it)"


def story_issue(project: Project, key: str) -> JiraIssue | None:
    """``key``'s issue when it is a story (``is_story``)."""
    return JiraIssue.objects.filter(project=project, key=key).first() if is_story(project, key) else None


def parent_of(project: Project, key: str) -> str:
    """``key``'s parent as a sub-task has one (its story's, or an older multistep parent's): "" when it has none, or
    when the parent is an Epic, which is the issue's epic, never its story or its PR base (JSW-75). What an issue's
    parent means anywhere in the app goes through here or ``story_of``, never ``parent_key`` read raw."""
    parent = JiraIssue.objects.filter(project=project, key=key).values_list("parent_key", flat=True).first()
    if not parent or JiraIssue.objects.filter(project=project, key=parent, type__iexact=EPIC_TYPE).exists():
        return ""
    return parent


def story_of(project: Project, key: str) -> str:
    """The story ``key`` is a feature of ("" when it isn't one: no parent, an Epic's, ``stories_among``)."""
    parent = parent_of(project, key)
    return parent if parent and is_story(project, parent) else ""


def features(project: Project, key: str) -> list[JiraIssue]:
    return list(JiraIssue.objects.filter(project=project, parent_key=key).order_by("key"))


def kept(project: Project, key: str) -> Story | None:
    return Story.objects.filter(project=project, issue_key=key).first()


def feature_state(story: Story | None, key: str) -> str:
    """The feature's state as the kept plan reads it ("" when it isn't read yet, or isn't in it)."""
    for node in ((story.plan or {}).get("features") or []) if story is not None else []:
        if node.get("key") == key:
            return node.get("state", "")
    return ""


def live_instance(project: Project, key: str) -> Instance | None:
    """The issue's live instance, the newest when it has several."""
    return (project.instances.filter(issue_key=key).exclude(state__in=Instance.RETIRED)
            .order_by("-created", "-pk").first())


# --- the plan --------------------------------------------------------------------------------------------------------


def _states(plan: dict) -> dict:
    return {"state": plan.get("state", ""), "features": {n["key"]: n["state"] for n in plan.get("features") or []},
            "branch": plan.get("branch", "")}


def read_plan(project: Project, key: str, *, by: str = "") -> Story:
    """``repos.sh plan <KEY>``, kept on the story's row. An event (``story.plan``) when what it reads moved: the story's
    state, a feature's, its branch, or a read that now fails or reads again. Then what the plan makes due
    (``after_plan``)."""
    code, out, err = repos(project, "plan", key, timeout=PLAN_TIMEOUT_S)
    plan = parse_plan(out)
    error = ""
    if plan["error"]:
        error = plan["error"]
    elif not plan["story"]:
        error = f"repos.sh plan printed no plan: {_said(code, out, err)}"
    with transaction.atomic():
        story, _ = Story.objects.select_for_update().get_or_create(project=project, issue_key=key)
        before = (_states(story.plan or {}), bool(story.plan_error))
        if not error:
            story.plan = plan
        story.plan_exit, story.plan_error, story.plan_read_at = code, error[:2000], timezone.now()
        story.save()
        if (_states(story.plan or {}), bool(story.plan_error)) != before:
            emit("story.plan", story, {"key": key, **_states(story.plan or {}), "exit": code, "error": error[:300],
                                       "by": by})
    if not error:
        after_plan(project, story)
    return story


def read_live_plans(project: Project) -> dict:
    """Every story of the project not merged yet, its plan read again (the instances' sync, every 15 minutes): how the
    app learns a PR opened, a verdict, a merge done by hand."""
    read, failed = [], []
    keys = stories_among(project)
    done = set(Story.objects.filter(project=project, plan__state="merged").values_list("issue_key", flat=True))
    for key in sorted(keys - done):
        story = read_plan(project, key, by="sync")
        (failed if story.plan_error else read).append(key)
    return {"read": read, "failed": failed}


def after_plan(project: Project, story: Story) -> list[StoryAction]:
    """What a plan read makes due, queued: each ``ready`` feature with no start of it yet, when the ``start-features``
    grant allows (the story's, else the project's); the story's worktree once the plan reads ``qa`` or ``landing`` and
    it has none (and no cut of it is live or done)."""
    from . import grants

    queued = []
    plan = story.plan or {}
    found = grants.resolve(project, START_SCOPE, story.issue_key)
    if found is not None and found.allow:
        for node in plan.get("features") or []:
            if node.get("state") == "ready" and not StoryAction.objects.filter(
                    project=project, kind="start", target=node["key"]).exists():
                queued.append(_queue(project, story.issue_key, "start", node["key"],
                                     by=f"{START_SCOPE} grant ({found.set_by})")[0])
    if plan.get("state") in ("qa", "landing") and live_instance(project, story.issue_key) is None \
            and not StoryAction.objects.filter(project=project, issue_key=story.issue_key, kind="cut",
                                               status__in=(*liveness.LIVE, "done")).exists():
        queued.append(_queue(project, story.issue_key, "cut", story.issue_key, by="plan")[0])
    return queued


# --- steps -----------------------------------------------------------------------------------------------------------


def _queue(project: Project, key: str, kind: str, target: str, *, by: str, agent=None) -> tuple[StoryAction, bool]:
    """A queued step, or the one already queued or running for the same target and kind (``created`` False)."""
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()
        liveness.expire(project.story_actions.filter(issue_key=key))  # a lost one never blocks the next
        live = project.story_actions.filter(kind=kind, target=target, status__in=liveness.LIVE).first()
        if live is not None:
            return live, False
        action = StoryAction.objects.create(project=project, issue_key=key, kind=kind, target=target,
                                            requested_by=by[:40], agent_session=agent)
        emit("story_action.queued", action, {"key": key, "kind": kind, "target": target, "by": by})
    return action, True


def queue_action(project: Project, key: str, kind: str, target: str = "", *, by: str,
                 agent=None) -> tuple[StoryAction, bool]:
    """A step on story ``key`` asked for (Read again, Start), or :class:`StoryRefused`. ``agent``: the agent session
    asking, whose run a start's executor is (JSW-111)."""
    instance_guard.check(instance_guard.project_refusal(project))  # a cut pushes from the main checkout (JSW-29)
    if not is_story(project, key):
        raise StoryRefused(not_a_story(key), status=404)
    target = target or key
    if kind == "read":
        return _queue(project, key, "read", key, by=by)
    if kind == "start":
        if target not in {f.key for f in features(project, key)}:
            raise StoryRefused(f"{target} isn't a feature of {key}", status=404)
        state = feature_state(kept(project, key), target)
        if state and state != "ready":
            raise StoryRefused(f"{target} is {state} as the plan last read it: only a ready feature starts (Read "
                               "again if that has changed)")
        return _queue(project, key, "start", target, by=by, agent=agent)
    if kind == "cut":
        story = kept(project, key)
        state = (story.plan or {}).get("state", "") if story is not None else ""
        if state not in ("qa", "landing"):
            raise StoryRefused(f"{key} is {state or 'not read yet'}: its worktree comes once every feature merged")
        return _queue(project, key, "cut", key, by=by)
    raise StoryRefused(f"kind must be read, start or cut, not {kind}", status=400)


def note_held(action_ids: list[int]) -> int:
    """The sensor found Dagster holding these steps' runs: their queued clock restarts."""
    return liveness.note_held(StoryAction, action_ids)


def _claim(action_id: int) -> StoryAction | None:
    with transaction.atomic():
        action = StoryAction.objects.select_for_update(of=("self",)).select_related("project").filter(
            pk=action_id).first()
        if action is None or action.status != "queued":
            return None
        action.status, action.started = "running", timezone.now()
        action.heartbeat_at = action.started
        action.save(update_fields=["status", "started", "heartbeat_at"])
        emit("story_action.started", action, {"key": action.issue_key, "kind": action.kind, "target": action.target})
    return action


class _Steps:
    def __init__(self, action: StoryAction):
        self.action, self.steps = action, []

    def step(self, step: str, detail: str, ok: bool = True) -> None:
        self.steps.append({"step": step, "ok": ok, "detail": detail[:500], "at": timezone.now().isoformat()})
        StoryAction.objects.filter(pk=self.action.pk, status="running").update(
            results={"steps": self.steps}, heartbeat_at=timezone.now())


class StepFailed(Exception):
    pass


def _cut(action: StoryAction, steps: _Steps) -> None:
    code, out, err = repos(action.project, "cut", action.target, timeout=CUT_TIMEOUT_S)
    if code != 0:
        steps.step("cut", _said(code, out, err), ok=False)
        raise StepFailed(f"repos.sh cut {action.target}: {_said(code, out, err)}")
    worktree = next((ln[len("worktree="):] for ln in out.splitlines() if ln.startswith("worktree=")), "")
    steps.step("cut", f"{action.target}: {worktree or 'cut'}")


def _instance(action: StoryAction, steps: _Steps) -> Instance:
    """The target's instance, after the git and instance syncs read its new worktree."""
    from .git_sync import sync_project_git
    from .instances import sync_project_instances

    project = action.project
    sync_project_git(project)
    sync_project_instances(project)
    instance = live_instance(project, action.target)
    if instance is None:
        steps.step("instance", f"no instance reads {action.target}'s worktree", ok=False)
        raise StepFailed(f"{action.target}'s worktree was cut, but no instance reads it yet: refresh the instances")
    steps.step("instance", f"instance {instance.pk} ({instance.worktree_path})")
    return instance


def _start(action: StoryAction, steps: _Steps) -> Run:
    from .setup_runs import RunRefused, queue_executor

    _cut(action, steps)
    instance = _instance(action, steps)
    try:
        run = queue_executor(instance, by=f"story {action.issue_key} for {action.requested_by}"[:40],
                             agent=action.agent_session)
    except (RunRefused, instance_guard.InstanceRefused) as exc:
        steps.step("executor", str(exc), ok=False)
        raise StepFailed(f"the executor couldn't be queued: {exc}") from None
    steps.step("executor", f"run {run.pk} queued")
    return run


def _story_cut(action: StoryAction, steps: _Steps) -> Run | None:
    _cut(action, steps)
    instance = _instance(action, steps)
    run, why = queue_qa(instance, by=f"story {action.issue_key}")
    steps.step("qa", f"run {run.pk} queued" if run is not None else why, ok=run is not None or not why.startswith("!"))
    return run


def run_action(action_id: int) -> dict:
    """Dagster's op: claim the step, do it, record how it ended; the row finishes whatever goes wrong."""
    action = _claim(action_id)
    if action is None:
        return {"action": action_id, "skipped": "not queued"}
    beat = liveness.beat(StoryAction, action.pk)
    steps, run, error = _Steps(action), None, ""
    with worker_proc.beating(beat):
        try:
            if action.kind == "start":
                run = _start(action, steps)
            elif action.kind == "cut":
                run = _story_cut(action, steps)
            if action.kind == "read" or action.kind in ("start", "cut"):
                story = read_plan(action.project, action.issue_key, by=action.requested_by)
                steps.step("plan", story.plan_error or f"{(story.plan or {}).get('state', '?')}: "
                                                       f"{(story.plan or {}).get('reason', '')}", ok=not story.plan_error)
                if action.kind == "read" and story.plan_error:
                    error = story.plan_error
        except StepFailed as exc:
            error = str(exc)
        except Exception as exc:  # noqa: BLE001 - the row must finish
            error = f"{type(exc).__name__}: {exc}"
    with transaction.atomic():
        row = StoryAction.objects.select_for_update().get(pk=action.pk)
        if row.status != "running":  # core.liveness found it lost meanwhile
            return {"action": row.pk, "status": row.status, "skipped": "ended elsewhere"}
        row.status, row.finished, row.error = ("failed" if error else "done"), timezone.now(), error[:2000]
        row.results, row.run = {"steps": steps.steps}, run
        row.save()
        summary = {"key": row.issue_key, "kind": row.kind, "target": row.target, "status": row.status,
                   "error": row.error, "run": run.pk if run is not None else None}
        emit("story_action.finished", row, summary)
    return {"action": row.pk, **summary}


# --- what moves a story ----------------------------------------------------------------------------------------------


def moved(project: Project, key: str, *, by: str) -> StoryAction | None:
    """Something of ``key`` moved (a run of it ended, a landing of it finished): when it is a story or one of its
    features, the story's plan is read again. Best effort: a refusal is no error."""
    story = key if is_story(project, key) else story_of(project, key)
    if not story or instance_guard.project_refusal(project):
        return None
    return _queue(project, story, "read", story, by=by)[0]


def run_ended(run: Run) -> None:
    """A worktree run ended (``setup_runs.after_run``): its story's plan is read again, and in a story's own worktree
    a QA run that ended queues the next feature's QA."""
    if not run.issue_key:
        return
    moved(run.project, run.issue_key, by=f"run {run.pk}")
    if run.kind == "qa" and run.status == "done" and run.instance_id is not None \
            and is_story(run.project, run.issue_key):
        instance = Instance.objects.filter(pk=run.instance_id).select_related("project").first()
        if instance is not None and not instance.retired:
            queue_qa(instance, by=f"run {run.pk}")


def assigner_ended(run: Run) -> None:
    """An assigner run kept the issues it made: each story among them gets its plan read."""
    for key in run.issue_keys or []:
        if is_story(run.project, key):
            moved(run.project, key, by=f"run {run.pk}")


# --- the story's QA --------------------------------------------------------------------------------------------------


def _qa_owed(instance: Instance, runs: list[Run]) -> dict | None:
    """The ``QA: owed`` word still standing among a feature's executor runs (``runs``: those whose QA line was read,
    newest first), or None. Owed QA is never skipped QA (JSW-115): only a later run that said ``QA: none``, or named a
    plan that is in the story's worktree, clears it; a run that named nothing, or a plan the story doesn't have yet,
    leaves it standing."""
    from .qa import plan_refusal

    for run in runs:
        said = run.qa
        if said["state"] == "none" or (said.get("plan") and not plan_refusal(instance.worktree_path, said["plan"])):
            return None
        if said["state"] == "no_plan" and said.get("reason", "").startswith("QA owed:"):
            return said
    return None


def _qa_features(instance: Instance) -> list[dict]:
    """The story's features in the plan's order: ``{feature, plan, owed, runs}``: its QA plan
    (``docs/qa/<FEATURE>.md``) in the story's worktree, at its root or in a member ("" when none); the ``QA: owed`` word
    still standing (``_qa_owed``); its executor runs whose QA line was read (``Run.qa`` with a state), newest first,
    and how many runs it has at all (``ran``). A run that didn't end done (queued, running, failed, cancelled, stopped
    at a limit) had nothing read, so it says nothing either way."""
    from .landing import submodule_paths
    from .resolutions import is_resolver

    story = kept(instance.project, instance.issue_key)
    order = [n["key"] for n in ((story.plan or {}).get("features") or [])] if story is not None else []
    keys = order + [f.key for f in features(instance.project, instance.issue_key) if f.key not in order]
    rows = []
    for key in keys:
        plan = ""
        for repo in ("", *submodule_paths(instance.worktree_path)):
            path = f"{repo}/docs/qa/{key}.md" if repo else f"docs/qa/{key}.md"
            if os.path.isfile(os.path.join(instance.worktree_path, path)):
                plan = path
                break
        ran = [r for r in instance.project.runs.filter(issue_key=key, kind="executor").order_by("-created", "-pk")
               if not is_resolver(r)]
        runs = [r for r in ran if (r.qa or {}).get("state")]
        rows.append({"feature": key, "plan": plan, "owed": _qa_owed(instance, runs), "runs": runs, "ran": ran})
    return rows


def qa_plans(instance: Instance) -> list[tuple[str, str]]:
    """``[(feature, plan path from the worktree root)]``: each feature's QA plan (``docs/qa/<FEATURE>.md``) in the
    story's worktree, at its root or in a member, in the plan's order; never a plan its feature's later ``QA: owed``
    made stale (JSW-115: that one is untested, ``qa_untested``)."""
    return [(row["feature"], row["plan"]) for row in _qa_features(instance) if row["plan"] and row["owed"] is None]


def qa_untested(instance: Instance) -> list[dict]:
    """``[{feature, why, owed}]`` (JSW-115): each feature the story's QA doesn't test, and why: no QA plan in the
    story's worktree (why from its latest executor run whose QA line was read, ``Run.qa``), or a plan from before its
    ``QA: owed``; ``owed``: a ``QA: owed`` still stands (``_qa_owed``), which holds the story (``story_clearance``)."""
    untested = []
    for row in _qa_features(instance):
        key, plan, owed, runs = row["feature"], row["plan"], row["owed"], row["runs"]
        if owed is not None:
            why = owed["reason"] + (f"; its plan {plan} in the story's worktree is from before that" if plan else "")
        elif plan:
            continue
        elif not runs:
            why = (f"its executor's QA line wasn't read (run {row['ran'][0].pk})" if row["ran"]
                   else "no executor run here said what its QA is")
        elif (said := runs[0].qa)["state"] == "none":
            why = f"QA: none, because {said.get('reason', '')}"
        elif said["state"] == "no_plan":
            why = said.get("reason") or "its executor named no QA plan"
        else:
            why = f"its plan {said.get('plan', '')} isn't in the story's worktree"
        untested.append({"feature": key, "why": why, "owed": owed is not None})
    return untested


def plan_of(run: Run) -> str:
    """The ``plan=`` line of a QA run's note."""
    return next((ln[len("plan="):].strip() for ln in (run.note or "").splitlines() if ln.startswith("plan=")), "")


def next_qa(instance: Instance, *, again: bool = False) -> tuple[str, str] | None:
    """The first feature plan with no QA run done on the story's current heads, ``(feature, plan)``; None when each has
    one (or there is none). ``again`` (a QA run asked for by hand): when each has one, the first whose run didn't pass,
    else the first plan."""
    from .landing import branch_heads
    from .qa import PASSING, covers

    heads = branch_heads(instance.worktree_path, instance.branch) if instance.branch else {}
    done = [r for r in instance.own_runs().filter(kind="qa", status="done").order_by("-created", "-pk")[:50]]
    plans = qa_plans(instance)
    for feature, path in plans:
        if not any(plan_of(r) == path and covers(r.heads, heads) for r in done):
            return feature, path
    if not again or not plans:
        return None
    for feature, path in plans:
        latest = next((r for r in done if plan_of(r) == path and covers(r.heads, heads)), None)
        if latest is not None and latest.outcome not in PASSING:
            return feature, path
    return plans[0]


def qa_note(feature: str, path: str) -> str:
    """A story QA run's note: the plan, and the feature whose criteria it covers (the QA skill's ``issue=``)."""
    return f"plan={path}\nissue={feature}"


def queue_qa(instance: Instance, *, by: str) -> tuple[Run | None, str]:
    """The story's next QA run in its worktree, when the project's QA setting is on and this station runs QA: ``(run,
    "")``, or ``(None, why not)``; a why starting ``!`` is a refusal, the others say there was nothing to do."""
    from .qa import mode, station_setting
    from .setup_runs import LIVE, RunRefused, queue_executor

    setting, _ = mode(instance.project, instance.issue_key)
    if setting == "off":
        return None, "QA is off for the story"
    if not station_setting().enabled:
        return None, "this station doesn't run QA (Settings → QA)"
    if instance.own_runs().filter(kind="qa", status__in=LIVE).exists():
        return None, "a QA run is live in the story's worktree"
    found = next_qa(instance)
    if found is None:
        return None, "every feature's QA plan has a QA run on the story's heads (or none has a plan)"
    try:
        return queue_executor(instance, by=by[:40], kind="qa", note=qa_note(*found)), ""
    except (RunRefused, instance_guard.InstanceRefused) as exc:
        return None, f"!{exc}"


def story_clearance(instance: Instance, heads: dict) -> str | None:
    """For a story's own worktree (None for any other): why QA doesn't clear ``heads`` ("" when it does): every feature
    plan's latest QA run done on them passed, and no feature owes its QA (JSW-115: ``QA: owed`` never becomes a skipped
    QA, ``_qa_owed``; the refusal says how to clear it). A feature whose executor said ``QA: none`` has nothing to QA."""
    from .qa import PASSING, covers

    if not is_story(instance.project, instance.issue_key):
        return None
    if not heads:
        return "the branch's heads can't be read, so no QA result can be matched to them"
    for row in qa_untested(instance):  # first: no QA run of the story's can clear it
        if row["owed"]:
            return f"{row['feature']}'s QA is owed ({row['why']}): nothing has tested its latest revision. To clear " \
                   f"it, run {row['feature']}'s executor again: one that writes its QA plan and ends `QA plan: " \
                   f"<path>` (then the story's QA runs it, once it is merged into the story), or ends `QA: none, " \
                   "because …` when nothing a browser shows changed"
    runs = list(instance.own_runs().filter(kind="qa", status="done").order_by("-created", "-pk")[:50])
    for feature, path in qa_plans(instance):
        matched = next((r for r in runs if plan_of(r) == path and covers(r.heads, heads)), None)
        if matched is None:
            return f"{feature}'s QA plan ({path}) has no QA run on these heads yet"
        if matched.outcome not in PASSING:
            return f"{feature}'s QA: {matched.marker or matched.outcome or 'no marker'} (run {matched.pk})"
    return ""


# --- the edges -------------------------------------------------------------------------------------------------------


def _depends(graph: dict[str, set[str]], start: str, goal: str) -> list[str]:
    """A path ``start → … → goal`` following "depends on" (``graph[k]``: what k depends on), or []."""
    seen, stack = {start}, [[start]]
    while stack:
        path = stack.pop()
        for nxt in sorted(graph.get(path[-1], ())):
            if nxt == goal:
                return [*path, nxt]
            if nxt not in seen:
                seen.add(nxt)
                stack.append([*path, nxt])
    return []


def _jira_link(project: Project, verb: str, feature: str, depends_on: str) -> None:
    from .jira_sync import JiraError, run_jira

    try:
        out = run_jira(project, settings.JSW_REVIEW_ROLE, "issue", "link", verb, feature, "--blocked-by", depends_on)
    except JiraError as exc:
        raise StoryRefused(str(exc), status=502) from None
    if out.returncode != 0:
        said = next((ln.strip() for ln in (out.stderr or "").splitlines() if ln.strip()), f"exit {out.returncode}")
        raise StoryRefused(f"jira.sh issue link {verb}: {said[:400]}", status=404 if out.returncode == 4 else 502)


def edit_edge(project: Project, key: str, *, feature: str, depends_on: str, add: bool, by: str) -> dict:
    """``feature`` depends on ``depends_on`` (``add``), or no longer does: written to Jira, then the read model, an
    event and a plan read. :class:`StoryRefused` says why not (the module's list)."""
    instance_guard.check(instance_guard.project_refusal(project))
    for k in (feature, depends_on):
        if not KEY_RE.match(k or ""):
            raise StoryRefused(f"{k or 'an empty key'} isn't an issue key", status=400)
    if not is_story(project, key):
        raise StoryRefused(f"{key} isn't a story here", status=404)
    mine = {f.key: f for f in features(project, key)}
    for k in (feature, depends_on):
        if k not in mine:
            raise StoryRefused(f"{k} isn't a feature of {key}", status=404)
    if feature == depends_on:
        raise StoryRefused(f"{feature} can't depend on itself", status=400)
    exists = depends_on in (mine[feature].blocked_by or [])
    if add:
        if exists:
            raise StoryRefused(f"{feature} depends on {depends_on} already")
        state = feature_state(kept(project, key), feature)
        if state and state not in NOT_STARTED:
            raise StoryRefused(f"{feature} has started ({state}): its branch was cut without {depends_on}'s code, so "
                               "a new dependency can't hold it any more")
        if not state and project.branches.filter(name__startswith=f"feature/{feature}-").exists():
            raise StoryRefused(f"{feature} has started (its branch exists): a new dependency can't hold it any more")
        graph = {k: set(f.blocked_by or []) & set(mine) for k, f in mine.items()}
        if cycle := _depends(graph, depends_on, feature):
            raise StoryRefused(f"{feature} can't depend on {depends_on}: that closes a cycle "
                               f"({' → '.join([feature, *cycle])}, each depending on the next)")
    elif not exists:
        raise StoryRefused(f"{feature} doesn't depend on {depends_on} (as the Jira sync last read it)", status=404)
    _jira_link(project, "add" if add else "remove", feature, depends_on)
    with transaction.atomic():
        rows = {r.key: r for r in JiraIssue.objects.select_for_update().filter(key__in=(feature, depends_on))}
        a, b = rows[feature], rows[depends_on]
        if add:
            a.blocked_by, b.blocks = sorted({*a.blocked_by, depends_on}), sorted({*b.blocks, feature})
        else:
            a.blocked_by = [k for k in a.blocked_by if k != depends_on]
            b.blocks = [k for k in b.blocks if k != feature]
        a.save(update_fields=["blocked_by"])
        b.save(update_fields=["blocks"])
        story_row, _ = Story.objects.get_or_create(project=project, issue_key=key)
        emit("story.edge_added" if add else "story.edge_removed", story_row,
             {"key": key, "feature": feature, "depends_on": depends_on, "by": by})
    read, _ = _queue(project, key, "read", key, by=by)
    return {"key": key, "feature": feature, "depends_on": depends_on, "added": add, "read": read.pk}


# --- reading ---------------------------------------------------------------------------------------------------------


def _run_brief(run: Run | None) -> dict | None:
    if run is None:
        return None
    return {"id": run.pk, "kind": run.kind, "status": run.status, "outcome": run.outcome, "marker": run.marker[:300],
            "created": run.created, "finished": run.finished}


def action_payload(action: StoryAction | None) -> dict | None:
    if action is None:
        return None
    return {"id": action.pk, "kind": action.kind, "target": action.target, "status": action.status,
            "requested_by": action.requested_by, "created": action.created, "started": action.started,
            "finished": action.finished, "steps": (action.results or {}).get("steps", []), "error": action.error,
            "run": action.run_id}


def _instance_brief(instance: Instance | None) -> dict | None:
    if instance is None:
        return None
    return {"id": instance.pk, "worktree_path": instance.worktree_path, "branch": instance.branch,
            "state": instance.state, "n": instance.n}


def story_payload(project: Project, key: str) -> dict | None:
    """The story page's read: the story, its plan as last read, each feature (its Jira row, its edges, its state and
    reason from the plan, its instance, latest run and landing, a live start), the edges, the story's own worktree and
    landing, the steps. Never runs the plugin (a GET only reads)."""
    from . import grants
    from .landing import landing_payload
    from .landing import refusal as landing_refusal

    issue = story_issue(project, key)
    if issue is None:
        return None
    story = kept(project, key)
    plan = (story.plan or {}) if story is not None else {}
    nodes = {n["key"]: n for n in plan.get("features") or []}
    mine = features(project, key)
    keys = {f.key for f in mine}
    order = [k for k in nodes if k in keys] + sorted(keys - set(nodes))
    by_key = {f.key: f for f in mine}
    actions = list(project.story_actions.filter(issue_key=key).order_by("-created", "-pk")[:50])
    live = {(a.kind, a.target): a for a in reversed(actions) if a.status in liveness.LIVE}
    rows = []
    for k in order:
        f, node = by_key[k], nodes.get(k, {})
        instance = live_instance(project, k)
        run = project.runs.filter(issue_key=k).exclude(kind="assigner").order_by("-created", "-pk").first()
        rows.append({
            "key": k, "summary": f.summary, "status": f.status,
            "depends_on": [d for d in f.blocked_by or [] if d in keys],
            "state": node.get("state", ""), "reason": node.get("reason", ""),
            "instance": _instance_brief(instance), "run": _run_brief(run),
            "landing": landing_payload(project.landings.filter(issue_key=k).order_by("-created").first()),
            "starting": action_payload(live.get(("start", k))),
        })
    own = live_instance(project, key)
    found = grants.resolve(project, START_SCOPE, key)
    return {
        "key": key, "summary": issue.summary, "status": issue.status, "project": project.slug,
        "branch": plan.get("branch", ""), "state": plan.get("state", ""), "reason": plan.get("reason", ""),
        "read_at": story.plan_read_at if story is not None else None,
        "plan_error": story.plan_error if story is not None else "",
        "plan_exit": story.plan_exit if story is not None else None,
        "features": rows,
        "edges": [{"from": d, "to": r["key"]} for r in rows for d in r["depends_on"]],
        "instance": _instance_brief(own),
        "landing": landing_payload(project.landings.filter(issue_key=key).order_by("-created").first()),
        "land_refusal": landing_refusal(own) if own is not None else "the story has no worktree yet",
        "qa_plans": [{"feature": f, "plan": p} for f, p in qa_plans(own)] if own is not None else [],
        # JSW-115: the features the story's QA doesn't test (no plan in its worktree), and why.
        "qa_untested": qa_untested(own) if own is not None else [],
        "start_policy": "auto" if found is not None and found.allow else "button",
        "reading": action_payload(live.get(("read", key))),
        "cutting": action_payload(live.get(("cut", key))),
        "actions": [action_payload(a) for a in actions[:ACTIONS_SHOWN]],
        "request": _request(project, key),
    }


def _request(project: Project, key: str) -> dict | None:
    """The backlog request the story was planned from, its text kept beside the story (the why beside the what)."""
    from .issue_work import request_brief
    from .models import BacklogRequest

    brief = request_brief(project, key)
    if brief is None:
        return None
    return {**brief, "text": BacklogRequest.objects.filter(pk=brief["id"]).values_list("text", flat=True).first() or ""}


def stories_of(project: Project, keys: list[str]) -> list[str]:
    """The stories among ``keys`` (a planned request's issues)."""
    found = stories_among(project, keys)
    return [k for k in keys if k in found]
