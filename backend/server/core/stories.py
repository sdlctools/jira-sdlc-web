"""Stories (JSW-72, JSW-73): a story's page, its edges edited here, its features started as they become ready, its QA
and its landing.

**The plugin's story machine decides everything about a story** (JSW-92, the plugin's ``stories-spec.md`` §5, §9): what is
a story (``repos.sh next``'s ``kind``, kept per issue by ``core.machine``), each feature's state and next action, the
story's state, what it waits for, its QA. The app reads ``repos.sh story <KEY>`` and acts on its actions (cuts what it
says to cut with ``repos.sh cut``), never computes any of it from the read model.

| what | where |
| -- | -- |
| the edges | Jira's "Blocks" links, read by the Jira sync into ``JiraIssue.blocks`` / ``blocked_by`` |
| the story's answer | ``repos.sh story <KEY>``, kept on the ``Story`` row as last read (``read_plan``, ``machine.read_story``): by the instances' sync (every 15 min, ``machine.read_project``), a ``read`` step (Read again, an edge edited, a run or a landing of the story's ended), never on a page's GET |
| a step | a ``StoryAction`` (``read``, ``start``, ``cut``, ``advance``, and the user's commands), queued here and run by Dagster (``run_action``) |

**The user's commands** (JSW-92, the user's decision "Same app-confirmed entry"; D12, D16): dismiss a finding (with a
reason), confirm the failed round's fixes feature, Land without passing QA (the override, with a reason), release a
landing hold (with a reason), and a dependency added or dropped ("B depends on A": ``relink``) are the plugin's
(``repos.sh``), never written here. The story page's click (``queue_command``: staff only, never an agent's session or a
run) queues a step with the command's arguments; its job makes the app's confirmed entry (``core.entries``) and runs
the command with it, so the plugin confirms the click with the app before it reads anything. What the command says is
the step's result; the story is read again after it.

**The lead edits a dependency** (``edit_edge``, the ``plan`` scope; the user's decision "Lead can edit": dependencies are
planning): the app writes Jira's "Blocks" link itself, then the read model, an event and a story read. Refused before
Jira (``_edge_refused``, which the user's ``relink`` is checked by too): an issue not one of the story's features, an
edge that closes a cycle, and a new dependency of a feature the machine reads started (past ``ready``) or hasn't read.

**A ready feature starts** (``start``): ``repos.sh cut <FEATURE>`` cuts its branch from the latest story branch and adds
its worktree, the instances are read, and its executor run is queued in its own instance (its hook assigns it N).
Who starts it: the user's **Start** (or an agent with ``run``), or the project's ``start-features`` grant (the issue's
overriding the project's, ``core.grants``): with it allowed, each story read whose answer has a feature to start
(``startable``: ``action=cut``, or one merge or advance already cut, ``action=execute`` with no executor run yet) with no
start of it yet queues one (``after_read``); a feature cut already gets its executor run only. The manager's sensor that
starts ready features up to a cap is later work.

**The machine's script steps** (``advance``, review run 571): the story's own ``who=script`` action (``cut``: its branch,
or its QA worktree, the answer ``qa / cut / script`` while it has none; ``refresh``) and a feature's refresh by the
script are run by ``repos.sh advance <STORY>`` on the read's answer (``script_due``), once per answer (again once a
read of another answer came between, ``_moved_on``), never on a state list of the app's.

**The story's QA**: once the machine asks for it (``action=qa``, its worktree cut by advance; a model run on the story
with no worktree is cut by ``repos.sh cut <STORY>``, ``needs_worktree``), its QA runs there: one QA run per plan of the round the
machine names left (``repos.sh story``'s ``plan=`` lines: a feature's ``docs/qa/<FEATURE>.md``, or the open
``findings``), one after another (``next_qa``: each read after a run ends queues the next), each told which feature's
criteria its plan covers (the note's ``issue=``), under the project's QA setting as for an issue (``core.qa``). Each
run records its plan's result with the machine (``repos.sh record qa … --plan``). Under "QA required" the machine's
``jsw/qa`` result on the story's heads must be passed (``qa_result``, ``story_clearance``), and a feature whose
executor said ``QA: owed`` holds the story (JSW-115): the app keeps that word, which the machine can't see.

**Landing** (``core.landing``): a feature's PRs target the story's branch (its worktree's ``parentbranch``, set by
``cut``), so the landing queue lands it as any issue (``repos.sh next`` reads that base), and the story lands once,
into its base, from its own worktree: **Land into development** is the story instance's landing
(``POST issues/<KEY>/merge/``), the user's; an agent's only under its grant (the ``land-story`` scope: the merge scope,
the lead's away box of that name, and the project's merge setting, ``core.merge_policy``).
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import instance_guard, liveness, machine, worker_proc
from .convert import MAKER_KINDS
from .events import emit
from .models import Instance, JiraIssue, Project, Run, Story, StoryAction

log = logging.getLogger(__name__)

STORY_TYPE = "story"
EPIC_TYPE = "epic"
PLAN_TIMEOUT_S = 240
CUT_TIMEOUT_S = 300
COMMAND_TIMEOUT_S = 300
START_SCOPE = "start-features"
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-[0-9]+$")
ACTIONS_SHOWN = 10


class StoryRefused(ValueError):
    """Not done; the message says why. ``status``: the HTTP answer."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


# --- the plugin's answers --------------------------------------------------------------------------------------------


def parse_links(out: str) -> dict:
    """``jira.sh issue link list <KEY>``: ``{key, blocks, blocked_by}``, the issue's "Blocks" links.

    ``blocks``: the issues that depend on KEY; ``blocked_by``: the ones KEY depends on (each sorted).

    The plugin's contract: ``contract: jira-links`` in jira.sh, its cases in
    ``skills/_shared/contracts/jira-links.txt`` (``core/tests/test_contracts.py``).
    """
    data = json.loads(out)
    return {"key": data["key"], "blocks": list(data.get("blocks", [])), "blocked_by": list(data.get("blocked_by", []))}


def _said(code, out: str, err: str) -> str:
    return machine.said(code, out, err)


def repos(project: Project, *args: str, timeout: int) -> tuple[int | None, str, str]:
    """``repos.sh <args> --role <JSW_JIRA_ROLE>`` in the project's main checkout (``machine.repos``)."""
    return machine.repos(project, *args, timeout=timeout)


# --- what the read model knows ---------------------------------------------------------------------------------------


def stories_among(project: Project | int, keys=None) -> set[str]:
    """The stories among ``keys`` (every one the app knows when None), as the plugin's machine last read them
    (``repos.sh next``'s ``kind=story``, ``core.machine``, JSW-92). The app keeps no rule of its own for what a story is:
    an issue the machine hasn't read yet is no story here until it has."""
    return machine.stories(project, keys)


def is_story(project: Project, key: str) -> bool:
    return key in stories_among(project, [key])


def kinds_of(issues) -> dict[int, str]:
    """Each issue's kind, by its row's pk: ``"epic"`` (a Jira Epic, its page ``/epics/<KEY>``), ``"story"`` (the
    machine read it a story, ``stories_among``: ``/stories/<KEY>``) or ``"issue"`` (``/issues/<KEY>``), the page every
    link to it opens (JSW-96). One read per project among ``issues``."""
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
    return f"{key} isn't a story here (as the story machine last read it: repos.sh next's kind)"


def story_issue(project: Project, key: str) -> JiraIssue | None:
    """``key``'s issue when it is a story (``is_story``)."""
    return JiraIssue.objects.filter(project=project, key=key).first() if is_story(project, key) else None


def parent_of(project: Project, key: str) -> str:
    """``key``'s parent as a sub-task has one (its story's, or a pre-story parent Task's): "" when it has none, or
    when the parent is an Epic, which is the issue's epic, never its story or its PR base (JSW-75). What an issue's
    parent means anywhere in the app goes through here or ``story_of``, never ``parent_key`` read raw."""
    parent = JiraIssue.objects.filter(project=project, key=key).values_list("parent_key", flat=True).first()
    if not parent or JiraIssue.objects.filter(project=project, key=parent, type__iexact=EPIC_TYPE).exists():
        return ""
    return parent


def story_of(project: Project, key: str) -> str:
    """The story ``key`` is a feature of, as the machine last read it ("" when it isn't one)."""
    return machine.story_of(project, key)


def features(project: Project, key: str) -> list[JiraIssue]:
    return list(JiraIssue.objects.filter(project=project, parent_key=key).order_by("key"))


def kept(project: Project, key: str) -> Story | None:
    return Story.objects.filter(project=project, issue_key=key).first()


def feature_node(story: Story | None, key: str) -> dict:
    """The feature's row as the machine last read the story (``{key, kind, state, action, who, code, by, reason}``),
    {} when it isn't read yet, or isn't in it."""
    for node in ((story.plan or {}).get("features") or []) if story is not None else []:
        if node.get("key") == key:
            return node
    return {}


def feature_state(story: Story | None, key: str) -> str:
    """The feature's state as the machine last read the story ("" when it isn't read yet, or isn't in it)."""
    return feature_node(story, key).get("state", "")


def live_instance(project: Project, key: str) -> Instance | None:
    """The issue's live instance, the newest when it has several."""
    return (project.instances.filter(issue_key=key).exclude(state__in=Instance.RETIRED)
            .order_by("-created", "-pk").first())


# --- the plan --------------------------------------------------------------------------------------------------------


def read_plan(project: Project, key: str, *, by: str = "") -> Story:
    """The story read again (``machine.read_story``: ``repos.sh story <KEY>``, kept on its row), then what its answer
    asks for (``after_read``)."""
    story = machine.read_story(project, key, by=by)
    if not story.plan_error:
        after_read(project, story)
    return story


def needs_worktree(answer: dict) -> bool:
    """The machine asks for a model run on the story's own branch (``who=model``: its QA, its review, a resolve), which
    runs in the story's worktree. Its QA worktree before the QA round is the script's (``action=cut``, ``script_due``)."""
    return answer.get("who") == "model"


SCRIPT_ACTIONS = ("cut", "refresh")
ADVANCE_ATTEMPTS = 3
ADVANCE_TIMEOUT_S = 600


def script_due(answer: dict) -> str:
    """What the machine asks its script to do on the story now, which the caller runs (``repos.sh advance``, the
    plugin's stories-spec §12): the story's own ``who=script`` action (``cut``: its branch, or its QA worktree;
    ``refresh``) and each feature's ``refresh`` by the script (R1, R2). "" when nothing. A feature's ``cut`` is its
    Start's (``repos.sh cut``, under the ``start-features`` grant or the user's click), never this."""
    asks = []
    if answer.get("who") == "script" and answer.get("action") in SCRIPT_ACTIONS:
        asks.append(f"{answer.get('story') or 'story'} {answer['action']}")
    asks += [f"{n['key']} refresh" for n in answer.get("features") or []
             if n.get("who") == "script" and n.get("action") == "refresh"]
    return ", ".join(asks)


def _seen(answer: dict) -> str:
    """The answer an advance acted on: the story's state and action and each feature's (what moves once it worked)."""
    return " ".join([f"{answer.get('state', '')}/{answer.get('action', '')}",
                     *(f"{n.get('key')}:{n.get('state')}/{n.get('action')}" for n in answer.get("features") or [])])


def _moved_on(project: Project, key: str, seen: str) -> None:
    """A read whose answer differs from what the latest ended steps acted on marks them ``moved``: the story moved on
    since, so the same ask read again later is a new one (review run 573: ``development`` moving again during QA asks
    ``refresh`` again; a wiped QA worktree, ``qa / cut`` again)."""
    for step in (StoryAction.objects.filter(project=project, kind="advance", issue_key=key)
                 .exclude(status__in=liveness.LIVE).order_by("-pk")[:ADVANCE_ATTEMPTS]):
        if (step.args or {}).get("moved"):
            break
        if (step.args or {}).get("seen") != seen:
            step.args = {**(step.args or {}), "moved": True}
            step.save(update_fields=["args"])


def _queue_advance(project: Project, key: str, answer: dict, *, by: str = "machine") -> StoryAction | None:
    """The machine's script step on the story (``script_due``), queued once per answer: not again while the answer it
    acted on is still the one read, after one that ended done on it or ``ADVANCE_ATTEMPTS`` that failed on it (then it
    is the user's: the story's cut, ``POST stories/<KEY>/cut/``, or ``repos.sh advance``). A read of another answer
    since (``_moved_on``; an unknown read isn't one) frees the same ask again. The user's click (``by`` not the
    machine) always queues it."""
    seen = _seen(answer)
    if answer.get("state") != "unknown":
        _moved_on(project, key, seen)
    due = script_due(answer)
    if not due:
        return None
    if by == "machine":
        tried = (StoryAction.objects.filter(project=project, kind="advance", issue_key=key)
                 .exclude(status__in=liveness.LIVE).order_by("-pk")[:ADVANCE_ATTEMPTS])
        same = []
        for step in tried:
            if (step.args or {}).get("seen") != seen or (step.args or {}).get("moved"):
                break
            same.append(step)
        if any(s.status == "done" for s in same) or len(same) >= ADVANCE_ATTEMPTS:
            return None
    return _queue(project, key, "advance", key, by=by, args={"due": due, "seen": seen})[0]


def startable(project: Project, story_key: str, node: dict) -> bool:
    """A feature its Start (the ``start-features`` grant, or the user's click) may start, as the machine reads it: one it
    would cut (``action=cut``), or one already cut with its executor run due (``action=execute`` by the model: merge's
    and advance's cuts, JSW-92) that no executor run of the app has run yet. A feature with runs is past its start."""
    if node.get("action") == "cut":
        return True
    return (node.get("action") == "execute" and node.get("who") == "model"
            and not project.runs.filter(kind="executor", issue_key=node.get("key", "")).exists())


def after_read(project: Project, story: Story) -> list[StoryAction]:
    """What the machine's answer asks for, queued (JSW-92: who=script and who=model; who=user stays the story page's
    buttons): the story's script step (``script_due``: its cut, its refresh, a feature's refresh) as one ``repos.sh
    advance`` (``_queue_advance``); each feature its Start may start (``startable``: one it would cut, or one cut with
    its executor due) with no start of it yet, when the ``start-features`` grant allows (the story's, else the
    project's), and a start that failed again while it still may (``_retry_start``); the story's worktree when the
    machine asks for a model run on it (``needs_worktree``) and it has none (and no cut of it is live or done); then in
    that worktree its QA (``action=qa``: the next plan left, ``queue_qa``) and its review (``action=review`` by the
    model: ``queue_review``). A model run the machine asks for again after one that didn't end done is the user's to
    run again, never queued here in a loop."""
    from . import grants

    queued = []
    answer = story.plan or {}
    if (step := _queue_advance(project, story.issue_key, answer)) is not None:
        queued.append(step)
    found = grants.resolve(project, START_SCOPE, story.issue_key)
    for node in answer.get("features") or []:
        if not startable(project, story.issue_key, node):
            continue
        starts = list(StoryAction.objects.filter(project=project, kind="start", target=node["key"]).order_by("pk"))
        if not starts:
            if found is not None and found.allow:
                queued.append(_queue(project, story.issue_key, "start", node["key"],
                                     by=f"{START_SCOPE} grant ({found.set_by})")[0])
        elif (retry := _retry_start(project, story.issue_key, node["key"], starts)) is not None:
            queued.append(retry)
    own = live_instance(project, story.issue_key)
    if needs_worktree(answer) and own is None \
            and not StoryAction.objects.filter(project=project, issue_key=story.issue_key, kind="cut",
                                               status__in=(*liveness.LIVE, "done")).exists():
        queued.append(_queue(project, story.issue_key, "cut", story.issue_key, by="machine")[0])
    if own is None or own.retired:
        return queued
    if answer.get("action") == "qa" and _ended_done(own, "qa"):
        queue_qa(own, by="machine")
    if answer.get("action") == "review" and answer.get("who") == "model":
        queue_review(own)
    return queued


START_ATTEMPTS = 3


def _retry_start(project: Project, key: str, feature: str, starts: list[StoryAction]) -> StoryAction | None:
    """A feature's start that failed, queued again (JSW-92): only while none is live or done (a stale read after a
    start that worked asks for nothing), up to ``START_ATTEMPTS`` in all; it keeps the first asker's name."""
    if any(a.status in (*liveness.LIVE, "done") for a in starts) or len(starts) >= START_ATTEMPTS:
        return None
    return _queue(project, key, "start", feature, agent=starts[0].agent_session,
                  by=f"retry {len(starts) + 1} of {START_ATTEMPTS} ({starts[0].requested_by})")[0]


def _ended_done(instance: Instance, kind: str) -> bool:
    """The worktree's latest ``kind`` run ended done, or there is none: the machine's next ask of that kind is queued.
    One that failed, was cancelled or stopped leaves it to the user (no loop of a run failing at once)."""
    from .setup_runs import LIVE

    latest = instance.own_runs().filter(kind=kind).exclude(status__in=LIVE).order_by("-created", "-pk").first()
    return latest is None or latest.status == "done"


def queue_review(instance: Instance) -> tuple[Run | None, str]:
    """The story's reviewer in its own worktree, the machine asking for it past its QA gate (JSW-92, spec §17 step 18):
    ``(run, "")``, or ``(None, why not)``: a reviewer run live, or done on the story's heads now, or the latest one not
    ended done (the user's); a refusal (QA required and not cleared, a run in the worktree) starts with ``!``."""
    from .landing import branch_heads
    from .qa import covers
    from .setup_runs import LIVE, RunRefused, queue_executor

    runs = instance.own_runs().filter(kind="reviewer")
    if runs.filter(status__in=LIVE).exists():
        return None, "a reviewer run is live in the story's worktree"
    if not _ended_done(instance, "reviewer"):
        return None, "the story's last reviewer run didn't end done: run it again from the story's page"
    heads = branch_heads(instance.worktree_path, instance.branch) if instance.branch else {}
    if any(covers(r.heads, heads) for r in runs.filter(status="done").order_by("-created", "-pk")[:20]):
        return None, "the reviewer has run on the story's heads"
    try:
        return queue_executor(instance, by="machine", kind="reviewer"), ""
    except (RunRefused, instance_guard.InstanceRefused) as exc:
        return None, f"!{exc}"


# --- steps -----------------------------------------------------------------------------------------------------------


def _queue(project: Project, key: str, kind: str, target: str, *, by: str, agent=None,
           args: dict | None = None) -> tuple[StoryAction, bool]:
    """A queued step, or the one already queued or running for the same target and kind (``created`` False)."""
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()
        liveness.expire(project.story_actions.filter(issue_key=key))  # a lost one never blocks the next
        live = project.story_actions.filter(kind=kind, target=target, status__in=liveness.LIVE).first()
        if live is not None:
            return live, False
        action = StoryAction.objects.create(project=project, issue_key=key, kind=kind, target=target,
                                            requested_by=by[:40], agent_session=agent, args=args or {})
        emit("story_action.queued", action, {"key": key, "kind": kind, "target": target, "by": by})
    return action, True


def queue_action(project: Project, key: str, kind: str, target: str = "", *, by: str,
                 agent=None) -> tuple[StoryAction, bool]:
    """A step on story ``key`` asked for (Read again, Start), or :class:`StoryRefused`. ``agent``: the agent session
    asking, whose run a start's executor is (JSW-111)."""
    instance_guard.check(instance_guard.project_refusal(project))  # a cut pushes from the main checkout (JSW-29)
    if kind == "read":  # whatever the kept kind says: the read is what refreshes it (JSW-117, _read_kind)
        return _queue(project, key, "read", key, by=by)
    if not is_story(project, key):
        raise StoryRefused(not_a_story(key), status=404)
    target = target or key
    if kind == "start":
        if target not in {f.key for f in features(project, key)}:
            raise StoryRefused(f"{target} isn't a feature of {key}", status=404)
        node = feature_node(kept(project, key), target)
        if node and not startable(project, key, node):
            raise StoryRefused(f"{target} is {node.get('state') or 'not read'} as the machine last read it: only a "
                               "feature it would cut, or one cut with no executor run yet, starts (Read again if that "
                               "has changed)")
        return _queue(project, key, "start", target, by=by, agent=agent)
    if kind == "cut":
        story = kept(project, key)
        answer = (story.plan or {}) if story is not None else {}
        if script_due(answer):  # the machine's script step: cut the story's branch or QA worktree, refresh (advance)
            return _queue(project, key, "advance", key, by=by,
                          args={"due": script_due(answer), "seen": _seen(answer)})
        if not needs_worktree(answer):
            raise StoryRefused(f"{key} is {answer.get('state') or 'not read yet'}, next: {answer.get('action') or '-'} "
                               f"({answer.get('who') or '-'}): the machine asks for no cut, nor a run in its worktree")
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

    node = feature_node(kept(action.project, action.issue_key), action.target)
    if node.get("action") == "execute":  # cut already (merge's or advance's): its executor run is what is due
        steps.step("cut", f"{action.target}: cut already ({node.get('state') or '?'}, next: execute)")
    else:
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


def _advance(action: StoryAction, steps: _Steps) -> None:
    """``repos.sh advance <STORY>``: every ``who=script`` action the machine has due on the story (its branch, its QA
    worktree, a ready feature's cut, a refresh), under the story's lock; what it did is shown (its ``did=`` and
    ``remains=`` lines, never read for a decision), then the worktrees it cut are read (the git and instance syncs). The
    read after the step queues what the machine asks next (its QA, a feature's executor)."""
    from .git_sync import sync_project_git
    from .instances import sync_project_instances

    code, out, err = repos(action.project, "advance", action.target, timeout=ADVANCE_TIMEOUT_S)
    for line in out.splitlines()[:20]:
        if line.startswith(("did=", "remains=", "notice=")):
            steps.step("advance", line)
    if code != 0:
        steps.step("advance", _said(code, out, err), ok=False)
        raise StepFailed(f"repos.sh advance {action.target}: {_said(code, out, err)}")
    sync_project_git(action.project)
    sync_project_instances(action.project)
    steps.step("instances", "read again")


def _story_cut(action: StoryAction, steps: _Steps) -> Run | None:
    _cut(action, steps)
    instance = _instance(action, steps)
    run, why = queue_qa(instance, by=f"story {action.issue_key}")
    steps.step("qa", f"run {run.pk} queued" if run is not None else why, ok=run is not None or not why.startswith("!"))
    return run


def _read_kind(action: StoryAction, steps: _Steps) -> str:
    """A read step's first read, ``repos.sh next``, whatever the kept kind says (JSW-117): the kind it reads is what
    makes the key a story here (``is_story``), so a key the assigner turned into a story since its last read (a bare
    issue then) is read a story now, and its plan read after. "" when it is a story; else the refusal: the same as
    before the read, with why when ``next`` couldn't read it."""
    project, key = action.project, action.issue_key
    row = machine.read_next(project, key, by=action.requested_by)
    steps.step("next", row.error or f"kind={row.kind or '-'}, {row.state or '?'}", ok=not row.error)
    if is_story(project, key):
        return ""
    return not_a_story(key) + (f" (repos.sh next couldn't read it: {row.error})" if row.error else "")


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
            elif action.kind == "advance":
                _advance(action, steps)
            elif action.kind in StoryAction.USER_COMMANDS:
                error = _command(action, steps)
            elif action.kind == "read":
                error = _read_kind(action, steps)
            if not error and (action.kind in ("read", "start", "cut", "advance")
                              or action.kind in StoryAction.USER_COMMANDS):
                story = read_plan(action.project, action.issue_key, by=action.requested_by)
                answer = story.plan or {}
                steps.step("read", story.plan_error or f"{answer.get('state', '?')}, next: {answer.get('action', '-')} "
                                                       f"({answer.get('who', '-')})", ok=not story.plan_error)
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
    """A worktree run ended (``setup_runs.after_run``): its story is read again, and that read queues what the
    machine asks for next (``after_read``: a story QA run that ended leaves its plan's result to the machine, which
    names the next plan left)."""
    if not run.issue_key:
        return
    moved(run.project, run.issue_key, by=f"run {run.pk}")


def assigner_ended(run: Run) -> None:
    """An assigner run kept the issues it made: each is read by the machine first (``repos.sh next``: a key it planned
    into a story was a bare issue at its last read, JSW-117), then each story among them gets its plan read."""
    for key in run.issue_keys or []:
        try:
            machine.read_next(run.project, key, by=f"run {run.pk}")
        except Exception:  # noqa: BLE001 - one key's read never keeps the others'
            log.exception("assigner run %s: repos.sh next %s", run.pk, key)
        if is_story(run.project, key):
            moved(run.project, key, by=f"run {run.pk}")


# --- the story's QA --------------------------------------------------------------------------------------------------
#
# The machine says the round's plans and their results (``repos.sh story``'s ``plan=`` lines, contracts/repos-story.txt)
# and the ``jsw/qa`` result on the story's heads (``qa_result``); each QA run records its plan's result (``repos.sh
# record qa … --plan``). The app keeps one thing the machine can't see: an executor's ``QA: owed`` (JSW-115), which
# holds the story and keeps that feature's plan from running: owed QA is never skipped QA.


def round_plans(project: Project, key: str) -> list[dict]:
    """The story's QA round as the machine last read it: ``[{plan, result}]``, ``plan`` a feature's key or
    ``findings``, ``result`` "" while no run recorded one on the story's heads."""
    story = kept(project, key)
    return list(((story.plan or {}) if story is not None else {}).get("plans") or [])


def _qa_owed(planned: set[str], runs: list[Run], on_story=None) -> dict | None:
    """The ``QA: owed`` word still standing among a feature's executor runs (``runs``: those whose QA line was read,
    newest first), or None. Owed QA is never skipped QA (JSW-115): only a later run that said ``QA: none``, or named a
    plan the story's QA round has (``planned``: the machine's plans) in code the story's branch has (``on_story(run)``,
    item 283: else the round's file is an earlier revision's, and that same path would clear it against a stale file),
    clears it; a run that named nothing, or a plan the story doesn't have yet, leaves it standing."""
    for run in runs:
        said = run.qa
        if said["state"] == "none" or (said.get("plan") and _plan_key(said["plan"]) in planned
                                       and (on_story is None or on_story(run))):
            return None
        if said["state"] == "no_plan" and said.get("reason", "").startswith("QA owed:"):
            return said
    return None


def on_story_branch(instance: Instance, run: Run) -> bool:
    """Item 283: the head ``run`` ended on, in the repo its plan is in (``Run.heads``), is on the story's branch as the
    story's worktree last fetched it (``git merge-base --is-ancestor``): the round's plan file is then that run's. A run
    with no head recorded, or a read that fails, says no (unknown is not yes)."""
    from .qa import plan_repo
    from .safe_git import safe_git

    heads = run.heads or {}
    repo = plan_repo((run.qa or {}).get("plan", ""), heads)
    sha = heads.get(repo)
    if not sha or not instance.branch:
        return False
    path = instance.worktree_path if repo == "." else os.path.join(instance.worktree_path, repo)
    try:
        done = safe_git(path, "merge-base", "--is-ancestor", sha, f"refs/remotes/origin/{instance.branch}")
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def _plan_key(path: str) -> str:
    """``docs/qa/<KEY>.md`` (at the root or in a member) → ``<KEY>``."""
    return os.path.basename(path)[:-3] if path.endswith(".md") else ""


def plan_path(instance: Instance, key: str) -> str:
    """Where feature ``key``'s plan is in the story's worktree, from its root: ``docs/qa/<KEY>.md`` at the root or in a
    member (the root's path when neither has it yet: the worktree may be behind the branch the machine read)."""
    from .landing import submodule_paths

    for repo in ("", *submodule_paths(instance.worktree_path)):
        path = f"{repo}/docs/qa/{key}.md" if repo else f"docs/qa/{key}.md"
        if os.path.isfile(os.path.join(instance.worktree_path, path)):
            return path
    return f"docs/qa/{key}.md"


def _qa_features(instance: Instance) -> list[dict]:
    """The story's features in the machine's order: ``{feature, planned, owed, runs, ran}``: whether the round has its
    plan (``planned``), the ``QA: owed`` word still standing (``_qa_owed``), its executor runs whose QA line was read
    (``Run.qa`` with a state), newest first, and all its runs (``ran``). A run that didn't end done (queued, running,
    failed, cancelled, stopped at a limit) had nothing read, so it says nothing either way."""
    from .resolutions import is_resolver

    story = kept(instance.project, instance.issue_key)
    order = [n["key"] for n in ((story.plan or {}).get("features") or [])] if story is not None else []
    keys = order + [f.key for f in features(instance.project, instance.issue_key) if f.key not in order]
    planned = {p["plan"] for p in round_plans(instance.project, instance.issue_key)}
    rows = []
    for key in keys:
        ran = [r for r in instance.project.runs.filter(issue_key=key, kind="executor").order_by("-created", "-pk")
               if not is_resolver(r)]
        runs = [r for r in ran if (r.qa or {}).get("state")]
        owed = _qa_owed(planned, runs, lambda run: on_story_branch(instance, run))
        rows.append({"feature": key, "planned": key in planned, "owed": owed, "runs": runs,
                     "ran": ran})
    return rows


def qa_untested(instance: Instance) -> list[dict]:
    """``[{feature, why, owed}]`` (JSW-115): each feature the story's QA doesn't test, and why: no plan in the
    machine's round (why from its latest executor run whose QA line was read, ``Run.qa``), or a plan from before its
    ``QA: owed``; ``owed``: a ``QA: owed`` still stands (``_qa_owed``), which holds the story (``story_clearance``) and
    keeps its plan from running (``next_qa``)."""
    untested = []
    for row in _qa_features(instance):
        key, planned, owed, runs = row["feature"], row["planned"], row["owed"], row["runs"]
        if owed is not None:
            why = owed["reason"] + ("; its plan in the story's QA round is from before that" if planned else "")
        elif planned:
            continue
        elif not runs:
            why = (f"its executor's QA line wasn't read (run {row['ran'][0].pk})" if row["ran"]
                   else "no executor run here said what its QA is")
        elif (said := runs[0].qa)["state"] == "none":
            why = f"QA: none, because {said.get('reason', '')}"
        elif said["state"] == "no_plan":
            why = said.get("reason") or "its executor named no QA plan"
        else:
            why = f"its plan {said.get('plan', '')} isn't on the story's branch"
        untested.append({"feature": key, "why": why, "owed": owed is not None})
    return untested


def plan_of(run: Run) -> str:
    """Which plan of the story's round a QA run ran: its note's ``issue=`` (a feature's), or ``findings``."""
    lines = (run.note or "").splitlines()
    if any(ln.startswith("findings=") for ln in lines):
        return "findings"
    return next((ln[len("issue="):].strip() for ln in lines if ln.startswith("issue=")), "")


def next_qa(instance: Instance, *, again: bool = False) -> str | None:
    """The plan of the round the machine names left (no result on the story's heads) that the app hasn't run on
    these heads yet, first in its order; never a feature's whose QA is owed (JSW-115). None when there is none.
    ``again`` (a QA run asked for by hand): when none is left, the first whose result isn't passed, else the first."""
    from .landing import branch_heads
    from .qa import covers

    owed = {row["feature"] for row in qa_untested(instance) if row["owed"]}
    plans = [p for p in round_plans(instance.project, instance.issue_key) if p["plan"] not in owed]
    heads = branch_heads(instance.worktree_path, instance.branch) if instance.branch else {}
    # The app's own queue, never twice on the same heads: a run done whose record the machine's read can't see yet.
    ran = {plan_of(r) for r in instance.own_runs().filter(kind="qa", status="done").order_by("-created", "-pk")[:50]
           if covers(r.heads, heads)}
    left = [p["plan"] for p in plans if not p["result"] and p["plan"] not in ran]
    if left:
        return left[0]
    if not again or not plans:
        return None
    return next((p["plan"] for p in plans if p["result"] and p["result"] != "passed"), plans[0]["plan"])


def qa_note(instance: Instance, plan: str) -> str:
    """A story QA run's note: a feature's plan and the feature whose criteria it covers (the QA skill's ``issue=``),
    or the round's ``findings`` plan (the open findings' comment ids)."""
    if plan == "findings":
        story = kept(instance.project, instance.issue_key)
        ids = [f["id"] for f in ((story.plan or {}) if story is not None else {}).get("open_findings") or []]
        return f"findings={','.join(ids)}"
    return f"plan={plan_path(instance, plan)}\nissue={plan}"


def queue_qa(instance: Instance, *, by: str) -> tuple[Run | None, str]:
    """The story's next QA run in its worktree (``next_qa``), when the project's QA setting is on and this station runs
    QA: ``(run, "")``, or ``(None, why not)``; a why starting ``!`` is a refusal, the others say there was nothing to
    do."""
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
        return None, "the machine names no QA plan left on the story's heads"
    try:
        return queue_executor(instance, by=by[:40], kind="qa", note=qa_note(instance, found)), ""
    except (RunRefused, instance_guard.InstanceRefused) as exc:
        return None, f"!{exc}"


def story_clearance(instance: Instance, heads: dict) -> str | None:
    """For a story's own worktree (None for any other): why QA doesn't clear the story ("" when it does). Owed QA holds
    it first (JSW-115: ``QA: owed`` never becomes a skipped QA, ``_qa_owed``; the refusal says how to clear it); then
    the machine's ``jsw/qa`` result on the story's heads (``qa_result``) must be passed (the user's override reads
    passed). ``heads`` is the issue gate's: the machine reads the story's own."""
    if not is_story(instance.project, instance.issue_key):
        return None
    for row in qa_untested(instance):  # first: no QA run of the story's can clear it
        if row["owed"]:
            # Item 283: the feature has merged into the story, so a new run of it can't clear this (a new PR from it
            # stops the story: reopened-after-merge); the way out is the user's.
            return f"{row['feature']}'s QA is owed ({row['why']}): nothing has tested its latest revision. Check it " \
                   "by hand, then Land without passing QA (the story page, with your reason), or set the story's QA " \
                   f"setting to reported. A new run of {row['feature']} can't clear it: it has merged into the story"
    story = kept(instance.project, instance.issue_key)
    answer = (story.plan or {}) if story is not None else {}
    if not answer.get("state"):
        return "the story machine hasn't read the story yet: Read again"
    result, plans = answer.get("qa_result", ""), answer.get("plans") or []
    if result == "passed":
        return ""
    if result == "invalid":
        return "the jsw/qa status on the story's heads isn't one the machine posted: QA it again"
    if result in ("failed", "incomplete"):
        bad = [f"{p['plan']} {p['result']}" for p in plans if p["result"] and p["result"] != "passed"]
        return f"the story's QA round {answer.get('round', 0)} {result}" + (f" ({', '.join(bad)})" if bad else "") + \
            ": confirm a fixes feature, dismiss the findings, or Land without passing QA"
    left = [p["plan"] for p in plans if not p["result"]]
    if left:
        return f"the story's QA plans {', '.join(left)} have no result on its heads yet"
    return "no QA is recorded on the story's heads yet"


# --- the user's commands (JSW-92) -----------------------------------------------------------------------------------


REASON_MAX = 500


def _reason(args: dict) -> str:
    reason = str(args.get("reason") or "").strip()
    if not reason:
        raise StoryRefused("a reason is required: it is written on the story", status=400)
    return reason[:REASON_MAX]


def _ids(value, name: str) -> list[str]:
    ids = [str(v).strip() for v in (value or [])] if isinstance(value, list) else []
    if not isinstance(value, (list, type(None))) or any(not i.isdigit() for i in ids):
        raise StoryRefused(f"{name} is a list of finding ids (comment ids)", status=400)
    return ids


def command_args(project: Project, key: str, command: str, body: dict) -> tuple[str, dict]:
    """The command's target and arguments from the page's body, checked for their shape only (what the plugin may do
    with them is its own): :class:`StoryRefused` (400) says what is missing."""
    if command == "dismiss":
        finding = str(body.get("finding") or "").strip()
        if not finding.isdigit():
            raise StoryRefused("finding is the finding's id (its comment id)", status=400)
        return key, {"finding": finding, "reason": _reason(body)}
    if command in ("override", "release-hold"):
        return key, {"reason": _reason(body)}
    if command == "confirm-fixes":
        args: dict = {"findings": _ids(body.get("findings"), "findings"),
                      "leave_out": _ids(body.get("leave_out"), "leave_out")}
        part = body.get("part")
        if part not in (None, ""):
            if not str(part).isdigit():
                raise StoryRefused("part is a number", status=400)
            args["part"] = str(part)
        return key, args
    if command == "relink":
        feature, depends_on = str(body.get("feature") or "").strip(), str(body.get("depends_on") or "").strip()
        op = body.get("op", "add")
        if op not in ("add", "drop", "remove"):
            raise StoryRefused("op is add or drop", status=400)
        for k in (feature, depends_on):
            if not KEY_RE.match(k):
                raise StoryRefused(f"{k or 'an empty key'} isn't an issue key", status=400)
        if feature == depends_on:
            raise StoryRefused(f"{feature} can't depend on itself", status=400)
        _edge_refused(project, key, feature, depends_on, add=op == "add", exists_checked=False)
        return feature, {"depends_on": depends_on, "op": "add" if op == "add" else "drop"}
    raise StoryRefused(f"command must be one of {', '.join(StoryAction.USER_COMMANDS)}, not {command}", status=400)


def command_argv(action: StoryAction) -> list[str]:
    """The plugin's verb for the step (contracts/user-entry.txt; user-commands.txt names them as user.sh's)."""
    a, key = action.args or {}, action.issue_key
    if action.kind == "dismiss":
        return ["dismiss", key, "--finding", a["finding"], "--reason", a["reason"]]
    if action.kind == "override":
        return ["record", "qa", "override", key, "--reason", a["reason"]]
    if action.kind == "release-hold":
        return ["release-hold", key, "--reason", a["reason"]]
    if action.kind == "confirm-fixes":
        argv = ["fixes", key]
        if a.get("findings"):
            argv += ["--findings", ",".join(a["findings"])]
        if a.get("leave_out"):
            argv += ["--leave-out", ",".join(a["leave_out"])]
        if a.get("part"):
            argv += ["--part", a["part"]]
        return argv
    if action.kind == "relink":
        return ["relink", action.target, f"--{a['op']}", a["depends_on"]]
    raise ValueError(action.kind)


def queue_command(project: Project, key: str, command: str, body: dict, *, by: str) -> tuple[StoryAction, bool]:
    """The user's click on the story page: a step that runs ``command`` through the app's confirmed entry. The same
    command with the same arguments, still queued or running, is that one (``created`` False)."""
    instance_guard.check(instance_guard.project_refusal(project))
    if not is_story(project, key):
        raise StoryRefused(not_a_story(key), status=404)
    target, args = command_args(project, key, command, body)
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()
        liveness.expire(project.story_actions.filter(issue_key=key))
        live = project.story_actions.filter(issue_key=key, kind=command, target=target, args=args,
                                            status__in=liveness.LIVE).first()
        if live is not None:
            return live, False
        action = StoryAction.objects.create(project=project, issue_key=key, kind=command, target=target, args=args,
                                            requested_by=by[:40])
        emit("story_action.queued", action, {"key": key, "kind": command, "target": target, "by": by})
    return action, True


def _command(action: StoryAction, steps: _Steps) -> str:
    """The step's command, through a new entry (``core.entries``): the plugin confirms it with the app first. Its
    lines are the step's result; an error, the step's."""
    from . import entries
    from .landing import _run

    entry = entries.mint(action.project, action.target, action.kind, by=action.requested_by, story_action=action)
    argv = ["bash", str(settings.JSW_REPOS_SH), *command_argv(action), "--role", settings.JSW_JIRA_ROLE]
    code, out, err = _run(argv, action.project.repo_path, COMMAND_TIMEOUT_S, entries.entry_env(entry))
    answer = entries.parse_command(out)
    detail = " · ".join(f"{k}={v if isinstance(v, str) else ', '.join(v)}" for k, v in answer["lines"].items())
    if code == 0 and not answer["error"]:
        steps.step(action.kind, detail or "done")
        return ""
    why = answer["error"] or _said(code, out, err)
    steps.step(action.kind, why, ok=False)
    return f"{action.kind}: {why}"


# --- the edges: the lead's planning (the user's decision "Lead can edit", round 4's point 2) -------------------------
# The machine's states of a feature whose branch isn't cut yet: a new dependency can still hold it.
UNCUT = ("blocked", "ready")


def _path(graph: dict[str, set[str]], start: str, goal: str) -> list[str]:
    """A path ``start → … → goal`` following "depends on" (``graph[k]``: what k depends on), or []. The edit's guard
    only: what a cycle does to the story's features is the machine's (its features wait, naming it)."""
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


def _edge_refused(project: Project, key: str, feature: str, depends_on: str, *, add: bool,
                  exists_checked: bool = True) -> None:
    """:class:`StoryRefused` when the edit can't be made: an issue that isn't one of the story's features, a feature
    depending on itself, an edge that exists already (or, to remove, doesn't: ``exists_checked``), a new dependency
    that closes a cycle (read from the read model's links), or one of a feature the machine reads started (past
    ``ready``: its branch was cut without the other's code) or hasn't read yet. Both the lead's write and the user's
    relink are checked by it."""
    for k in (feature, depends_on):
        if not KEY_RE.match(k or ""):
            raise StoryRefused(f"{k or 'an empty key'} isn't an issue key", status=400)
    if feature == depends_on:
        raise StoryRefused(f"{feature} can't depend on itself", status=400)
    mine = {f.key: f for f in features(project, key)}
    for k in (feature, depends_on):
        if k not in mine:
            raise StoryRefused(f"{k} isn't a feature of {key}", status=404)
    exists = depends_on in (mine[feature].blocked_by or [])
    if not add:
        if exists_checked and not exists:
            raise StoryRefused(f"{feature} doesn't depend on {depends_on} (as the Jira sync last read it)", status=404)
        return
    if exists_checked and exists:
        raise StoryRefused(f"{feature} depends on {depends_on} already")
    state = feature_state(kept(project, key), feature)
    if not state:
        raise StoryRefused(f"{feature} isn't read by the story machine yet: Read again, then add the dependency")
    if state not in UNCUT:
        raise StoryRefused(f"{feature} has started ({state}): its branch was cut without {depends_on}'s code, so "
                           "a new dependency can't hold it any more")
    graph = {k: set(f.blocked_by or []) & set(mine) for k, f in mine.items()}
    if cycle := _path(graph, depends_on, feature):
        raise StoryRefused(f"{feature} can't depend on {depends_on}: that closes a cycle "
                           f"({' → '.join([feature, *cycle])}, each depending on the next)")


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
    """The lead's edit (the ``plan`` scope): ``feature`` depends on ``depends_on`` (``add``), or no longer does,
    written to Jira's "Blocks" link as ``JSW_REVIEW_ROLE`` (the assigner, who made the story), then the read model, an
    event (``story.edge_added`` / ``story.edge_removed``) and a story read. The user's click is the ``relink`` command
    instead (``queue_command``, through the confirmed entry). :class:`StoryRefused` says why not (``_edge_refused``)."""
    instance_guard.check(instance_guard.project_refusal(project))
    if not is_story(project, key):
        raise StoryRefused(not_a_story(key), status=404)
    _edge_refused(project, key, feature, depends_on, add=add)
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
    return {"id": action.pk, "kind": action.kind, "target": action.target, "args": action.args, "status": action.status,
            "requested_by": action.requested_by, "created": action.created, "started": action.started,
            "finished": action.finished, "steps": (action.results or {}).get("steps", []), "error": action.error,
            "run": action.run_id}


def _instance_brief(instance: Instance | None) -> dict | None:
    if instance is None:
        return None
    return {"id": instance.pk, "worktree_path": instance.worktree_path, "branch": instance.branch,
            "state": instance.state, "n": instance.n}


def story_payload(project: Project, key: str) -> dict | None:
    """The story page's read: the story as the machine last read it, each feature (its Jira row, its edges, its state,
    action and reason from that read, its instance, latest run and landing, a live start), the edges, the story's own worktree and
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
        run = project.runs.filter(issue_key=k).exclude(kind__in=MAKER_KINDS).order_by("-created", "-pk").first()
        rows.append({
            "key": k, "summary": f.summary, "status": f.status,
            "depends_on": [d for d in f.blocked_by or [] if d in keys],
            "state": node.get("state", ""), "reason": node.get("reason", ""),
            # JSW-92: the machine's next action for it, and what it waits for.
            "kind": node.get("kind", ""), "action": node.get("action", ""), "who": node.get("who", ""),
            "code": node.get("code", ""), "by": node.get("by", []),
            "instance": _instance_brief(instance), "run": _run_brief(run),
            "landing": landing_payload(project.landings.filter(issue_key=k).order_by("-created").first()),
            "starting": action_payload(live.get(("start", k))),
            # JSW-92: its Start may start it (``startable``: the machine would cut it, or it is cut with its executor due)
            "startable": startable(project, key, node),
        })
    own = live_instance(project, key)
    found = grants.resolve(project, START_SCOPE, key)
    return {
        "key": key, "summary": issue.summary, "status": issue.status, "project": project.slug,
        "branch": plan.get("branch", ""), "state": plan.get("state", ""),
        # The machine's answer for the story (JSW-92): its next action and who takes it, why it stopped, its QA.
        "action": plan.get("action", ""), "who": plan.get("who", ""), "code": plan.get("code", ""),
        "qa": plan.get("qa", ""), "round": plan.get("round", 0), "rounds": plan.get("rounds", 0),
        "waiting": plan.get("waiting", []), "findings": plan.get("open_findings", []),
        "worktree_due": needs_worktree(plan),
        "reason": "; ".join(f"{w['key']}: {w['reason']}" for w in plan.get("waiting", [])),
        "read_at": story.plan_read_at if story is not None else None,
        "plan_error": story.plan_error if story is not None else "",
        "plan_exit": story.plan_exit if story is not None else None,
        "features": rows,
        "edges": [{"from": d, "to": r["key"]} for r in rows for d in r["depends_on"]],
        "instance": _instance_brief(own),
        "landing": landing_payload(project.landings.filter(issue_key=key).order_by("-created").first()),
        "land_refusal": landing_refusal(own) if own is not None else "the story has no worktree yet",
        # JSW-92: the round's plans and their results, as the machine read them (``findings``: the open findings).
        "qa_plans": [{"feature": p["plan"], "plan": "" if p["plan"] == "findings" or own is None
                      else plan_path(own, p["plan"]), "result": p["result"]} for p in plan.get("plans") or []],
        "qa_result": plan.get("qa_result", ""),
        # JSW-92: the landing lock held for this story ({state: held|expired, since}, or null), as the machine read it:
        # the page's hold and its Release button (the user's release-hold, through the confirmed entry).
        "hold": plan.get("hold"),
        # JSW-92: what the machine says is ready for Done (repos.sh next's notice, kept per issue): the story and its
        # features merged, Done still the user's to set (D9: nothing moves it there).
        "notices": ready_for_done(project, [key, *(r["key"] for r in rows)]),
        # JSW-115: the features the story's QA doesn't test (no plan in its worktree), and why.
        "qa_untested": qa_untested(own) if own is not None else [],
        # JSW-92: every QA run of the story, every round, newest first: the plan each ran (its feature), how it ended,
        # its report's first line; each opens in the story's QA tab (its steps, screenshots, report, findings).
        "qa_runs": [{"id": r.pk, "status": r.status, "outcome": r.outcome, "marker": (r.marker or "").split("\n")[0][:300],
                     "plan": plan_of(r),
                     "created": r.created, "finished": r.finished}
                    for r in project.runs.filter(issue_key=key, kind="qa").order_by("-created", "-pk")[:50]],
        "start_policy": "auto" if found is not None and found.allow else "button",
        "reading": action_payload(live.get(("read", key))),
        "cutting": action_payload(live.get(("cut", key)) or live.get(("advance", key))),
        "actions": [action_payload(a) for a in actions[:ACTIONS_SHOWN]],
        "request": _request(project, key),
    }


def ready_for_done(project: Project, keys: list[str]) -> list[str]:
    """The keys among ``keys`` whose kept ``repos.sh next`` answer says ``notice=ready-for-done``, in ``keys``' order."""
    from .models import MachineAnswer

    ready = {row.issue_key for row in MachineAnswer.objects.filter(project=project, issue_key__in=keys)
             if (row.answer or {}).get("notice") == "ready-for-done"}
    return [k for k in keys if k in ready]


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
