"""Convert to issue (JSW-123, PG3b; the story JSW-119, idea 30 Q2): a playground becomes an ordinary issue.

A playground (``core.playgrounds``) is work done first, with no issue. **Convert to issue** runs the assigner's
playground mode (the plugin's ``_shared/playground-to-issue.md``, JSW-121) in the playground's worktree: one Jira
issue for what the diff does, the branches renamed in place to ``feature/<KEY>-<slug>`` and pushed, the PRs open, the
issue in review. What to create, and how, is the plugin's: the app only says "playground mode" (``MODE_LINE``, the
note's first line; the rest of the note is the session's requests, context only) and reads the marker the run ends on.

| step | what |
| -- | -- |
| **Convert to issue** (``queue_convert``) | a ``convert`` run (``/jira-sdlc:jira-task-assigner``, its note ``MODE_LINE``), in the playground's worktree, holding it as an issue's runs hold theirs (one at a time; no Discard while it runs); its asks and permissions are cards like any run's. Never on an instance: it creates a Jira issue (JSW-29) |
| its end (``setup_runs._run_claimed``) | the marker (``convert_marker``): ``CONVERTED <KEY> <PR url>…`` gives ``outcome`` ``converted``, the run's ``issue_key`` and ``issue_keys`` and its PRs; ``NOT CONVERTED: <reason>`` gives ``not_converted``; none (a failed or stopped run, a near-miss) gives nothing |
| **the row moves** (``adopt``, first thing in ``setup_runs.after_run``) | on ``converted``, in one transaction under the project's lock (the instances sync's): the playground's row becomes the issue's (``kind`` ``issue``, ``issue_key``, ``branch`` as its worktree reads it now), so the next sync reads it as the issue's row and makes no second one at its path (the ``(project, worktree_path)`` constraint). ``instance.converted`` is emitted |
| anything else | the playground stays as it was: its page shows the run, and why (its ``NOT CONVERTED`` reason, its error, or that it ended with no marker) |

**A row left behind**: a run whose end the app never reached (it went down meanwhile) keeps its marker on the row, and
the instances sync adopts it (``sync_playgrounds`` calls ``pending``), so the row moves at the latest on the next sync.

Once converted, the issue goes the ordinary way: the playground's page opens the issue view (JSW-23: its runs, its
stack, its PRs), the convert run shows there as the run that made the issue (``issue_work.assigner_runs_of``), and the
reviewer and the landing take it unchanged.
"""

from __future__ import annotations

import re
import subprocess

from django.db import transaction

from . import instance_guard
from .events import emit
from .models import Instance, Project, Run

# The note's first line: the plugin's contract ``convert-markers`` (contracts/convert-markers.txt).
MODE_LINE = "mode=playground-to-issue"
# Exactly the playground mode's two endings: a key and at least one PR (merge order: members first, the root's last),
# or a reason. A near-miss ("CONVERTED XX-9" with no PR, a lower-case key, a reason left empty) is no marker.
CONVERTED_RE = re.compile(r"^CONVERTED ([A-Z][A-Z0-9]*-[0-9]+)((?: https://github\.com/\S+/pull/[0-9]+)+)$")
NOT_CONVERTED_RE = re.compile(r"^NOT CONVERTED: \S.*$")
GIT_TIMEOUT_S = 20
# The run kinds that make an issue: the assigner's, and Convert to issue's (its playground mode). Wherever the app reads
# the run that made an issue (the review screen, the issue's stages and timeline, a station's copies, the machine's
# keys), a convert run counts as that issue's assigner run.
MAKER_KINDS = ("assigner", "convert")


class ConvertRefused(ValueError):
    pass


def convert_marker(text: str) -> tuple[str, str, str, list[str]]:
    """``(marker line, outcome, key, PR urls)`` from the run's final text: its last non-empty line (a line the model
    fenced as code read bare); all empty when it is no marker. ``outcome`` is ``converted`` or ``not_converted``.

    The plugin's contract: ``contract: convert-markers`` in _shared/playground-to-issue.md and jira-task-assigner's
    SKILL.md, its cases in ``skills/_shared/contracts/convert-markers.txt`` (``core/tests/test_contracts.py``).
    """
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    last = lines[-1].strip("`").strip() if lines else ""
    if found := CONVERTED_RE.match(last):
        return last, "converted", found[1], found[2].split()
    if NOT_CONVERTED_RE.match(last):
        return last, "not_converted", "", []
    return "", "", "", []


def note_for(text: str = "") -> str:
    """The run's note: ``MODE_LINE``, then what the human added (the session's requests: context for the issue)."""
    text = (text or "").strip()
    return f"{MODE_LINE}\n{text}" if text else MODE_LINE


def refusal(instance: Instance | None) -> str:
    """Why a convert run can't be queued in ``instance`` now ("" when it can): a made, live playground with no op under
    way. A row already converted (its kind is ``issue``) says so: its issue's skills run there now."""
    if instance is None:
        return "a convert run needs a playground"
    if instance.retired:
        return instance.retired_refusal
    if instance.kind == "issue" and instance.issue_key:
        return f"this worktree was converted to {instance.issue_key} already"
    if instance.kind != "playground":
        return "only a playground converts to an issue"
    from .playgrounds import made

    if not made(instance):
        return "this playground isn't made yet"
    if instance.state == "stale":
        return "this playground's worktree is gone"
    if (op := instance.ops.filter(status__in=("queued", "running")).order_by("-created", "-pk").first()) is not None:
        return f"its {op.action} is {op.status}: convert it once that has ended"
    return ""


def waits(instance: Instance, anyway) -> None:
    """Refused while a lead's linked subagent works in the worktree, unless the asker goes on ``anyway``
    (``core.playground_agents``)."""
    from .playground_agents import refusal as agents_refusal
    from .setup_runs import RunRefused

    if anyway is not True and (reason := agents_refusal(instance)):
        raise RunRefused(reason)


def queue_convert(instance: Instance, *, by: str, note: str = "", profile=None, agent=None, anyway: bool = False) -> Run:
    """Convert to issue: a ``convert`` run in the playground's worktree, its note ``note_for(note)``. Refused on an
    instance (it creates a Jira issue, as the assigner does), wherever ``refusal`` says, and while ``waits`` does."""
    from .setup_runs import RunRefused, queue_run

    instance_guard.refuse("start a Convert to issue run", path=f"/projects/{instance.project.slug}")  # first (JSW-126)
    if reason := refusal(instance):
        raise RunRefused(reason)
    waits(instance, anyway)
    return queue_run(instance.project, "convert", by=by, note=note_for(note), instance=instance, profile=profile,
                     agent=agent)


def worktree_branch(path: str) -> str:
    """The branch the worktree's root has checked out now ("" when git can't say, or it is detached)."""
    try:
        done = subprocess.run(["git", "-C", path, "symbolic-ref", "--quiet", "--short", "HEAD"], capture_output=True,
                              text=True, timeout=GIT_TIMEOUT_S, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def adopt(run: Run) -> Instance | None:
    """A convert run that ended ``converted``: its playground's row becomes the issue's, in one transaction under the
    project's lock, the one the instances sync takes, so a sync sees the row either as the playground's (and makes no
    row at its path, ``held``) or as the issue's (and reads it as its own), never neither. Idempotent: a row converted
    already, retired, or no longer the run's playground is left as it is (None)."""
    if run.kind != "convert" or run.outcome != "converted" or not run.issue_key or run.instance_id is None:
        return None
    row = Instance.objects.filter(pk=run.instance_id).first()
    if row is None:
        return None
    branch = worktree_branch(row.worktree_path)  # git before the transaction, never between it and its emit
    with transaction.atomic():
        Project.objects.select_for_update(no_key=True).filter(pk=run.project_id).first()
        row = Instance.objects.select_for_update(of=("self",)).filter(pk=run.instance_id).first()
        if row is None or row.kind != "playground" or row.retired:
            return None
        was = row.branch
        row.kind, row.issue_key = "issue", run.issue_key
        # The worktree's branch as it reads now: feature/<KEY>-<slug>, renamed by the run. The sync keeps it current.
        row.branch = branch or row.branch
        row.save(update_fields=["kind", "issue_key", "branch"])
        emit("instance.converted", row, {"key": row.issue_key, "n": row.n, "from": was, "to": row.branch,
                                         "run": run.pk, "prs": [pr["url"] for pr in run.prs or []]})
    return row


def pending(project: Project) -> int:
    """Adopt every live playground of ``project`` whose latest convert run ended ``converted`` but whose row never moved
    (the app went down between the run's end and its ``after_run``). The number of rows moved."""
    moved = 0
    for row in project.instances.filter(kind="playground").exclude(state__in=Instance.RETIRED):
        run = row.runs.filter(kind="convert").order_by("-created", "-pk").first()
        if run is not None and run.outcome == "converted" and adopt(run) is not None:
            moved += 1
    return moved


def latest(instance: Instance) -> dict:
    """The worktree's convert runs: the latest, and its history (the playground's page)."""
    from .setup_runs import payload, payloads

    runs = instance.own_runs().filter(kind="convert").order_by("-created", "-pk")
    return {"latest": payload(runs.first()), "history": payloads(runs[:10])}
