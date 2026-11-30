"""The way out of a merge-conflict pause (JSW-33, part B of three; ``docs/architecture.md``).

JSW-32's pause (the gate's ``conflict``, ``core.landing.paused``) asks a question: resolve it yourself, or let the
agent resolve it. Standing grants (``core.grants``, scope ``resolve-conflicts``) answer it ahead of time. After the
resolution, by the agent or by hand, the **resolution review** runs (a fresh reviewer run), then the step that was
waiting resumes. Each attempt is a ``Resolution`` row:

| when | what happens | status |
| -- | -- | -- |
| the gate starts reading ``conflict`` (``gate_moved``, from ``landing.remember_gate``) | a grant that allows it (the issue's, else the project's) starts the resolver at once, unless the plugin marked a file sensitive (``Instance.gate_sensitive``): that always asks | ``resolving`` |
| "Let the agent resolve it" (``start``, staff) | the executor in resolve mode in the worktree; "…and for the rest of this issue" also sets the issue grant | ``resolving`` |
| the resolver run ends (``run_ended``) | its marker (``CONFLICT RESOLVED …`` / ``CONFLICT NOT RESOLVED: …``) and the gate read again: resolved and no longer ``conflict`` → its review is queued; anything else fails it | ``reviewing`` / ``failed`` |
| the gate stops reading ``conflict`` with no resolver running (``gate_moved``: a merge pushed by hand) | the resolution review is queued | ``reviewing`` |
| "Resolve it myself" opens the three-way merge screen (JSW-34, ``core.merge_screen``) | a ``hand`` resolution with its ``screen``, ``resolving`` while the user works; its save pushes the merge, and the gate's lift (``gate_moved``) queues its review. Abandoned, the card asks again | ``resolving`` → ``reviewing`` / ``abandoned`` |
| the resolution review ends | APPROVED → the flow resumes: a landing paused on the conflict is queued again (``resume``), and Merge comes back; anything else fails it | ``approved`` / ``failed`` |

**Still paused** (``blocking``, read by ``landing.paused``): while a resolution is ``resolving`` or ``reviewing``, and
after one ``failed`` while the gate no longer reads ``conflict`` (its review wasn't APPROVED: fix it, then "Review the
resolution again", ``review_again``). Nothing reviews, lands or merges meanwhile, but its own review.

What to resolve, and how, is the plugin's: the app only says "resolve mode" (``MODE_LINE``, the note's first line), and
for the review "resolution review" (``REVIEW_LINE``); the skills do the rest. A resolution's review that couldn't
start (the worktree busy) is queued again by ``advance`` (after every worktree run, the instance sync and the liveness
sweep), which also finishes a resolution whose run ended without ``run_ended`` (a lost run).
"""

from __future__ import annotations

import logging
import re

from django.db import transaction
from django.utils import timezone

from . import grants, instance_guard
from .events import emit
from .models import Instance, Landing, Resolution, Run

log = logging.getLogger(__name__)

SCOPE = "resolve-conflicts"
MODE_LINE = "mode=resolve-conflicts"
REVIEW_LINE = "mode=resolution-review"
SENSITIVE_LINE = "sensitive=yes"
# Exactly the resolve mode's two lines: a repo@sha per repo it resolved in, or a reason. A near-miss ("CONFLICT
# RESOLVED" alone, "CONFLICT RESOLVEDX", a reason with no colon) is no marker, never an outcome.
MARKER_RE = re.compile(r"^(CONFLICT RESOLVED)(?: \S+@[0-9a-f]{7,40})+$|^(CONFLICT NOT RESOLVED): \S.*$")
OUTCOME_OF = {"CONFLICT RESOLVED": "resolved", "CONFLICT NOT RESOLVED": "not_resolved"}
# Context for the skill, not process logic: what to resolve and how is the resolve mode's own.
RESOLVER_NOTE = """{mode}
{sensitive}The app paused {key} on a merge conflict: {conflict}.
{who}"""
REVIEW_NOTE = """{mode}
The conflict that paused {key}: {conflict}.
It was resolved {how}. Review that merge's resolution against both sides, not the whole diff again.
Once it is APPROVED the app carries on (a landing waiting on it, or Merge): don't ask whether to move the issue to
Done, nobody is waiting on that question."""


class ResolutionRefused(ValueError):
    pass


def latest(instance: Instance) -> Resolution | None:
    return instance.resolutions.order_by("-created", "-pk").first()


def is_resolver(run: Run) -> bool:
    """An executor run asked for resolve mode (its note's first line), or the resume of one that stopped on the usage
    limit (JSW-47: it carries on the same resolve, and ends on the same marker)."""
    if run.kind != "executor":
        return False
    if (run.note or "").split("\n", 1)[0].strip() == MODE_LINE:
        return True
    return run.limit_resume and run.revises is not None and run.revises.pk != run.pk and is_resolver(run.revises)


def resolver_marker(text: str) -> tuple[str, str]:
    """``(marker line, outcome)`` from the resolver's final text: its last non-empty line; empty when it has none.

    The plugin's contract: ``contract: resolve-markers`` in _shared/resolve-conflicts.md, its cases in
    ``skills/_shared/contracts/resolve-markers.txt`` (``core/tests/test_contracts.py``).
    """
    for line in reversed([ln.strip() for ln in (text or "").splitlines() if ln.strip()]):
        line = line.strip("`")  # a line the model fenced as code
        found = MARKER_RE.match(line)
        if found:
            return line, OUTCOME_OF[found.group(1) or found.group(2)]
        break
    return "", ""


def _limit_stopped(run: Run | None) -> bool:
    """The resolution's run stopped on the usage limit (JSW-47): it waits for its resume, not failed."""
    return run is not None and run.finished is not None and run.outcome == "limit_stopped"


def blocking(instance: Instance, *, review_of: Resolution | None = None) -> str:
    """Why the issue stays paused once the gate no longer reads ``conflict`` ("" when it doesn't): its latest
    resolution is under way, or wasn't approved. ``review_of``: that resolution's own review may start."""
    res = latest(instance)
    if res is None:
        return ""
    if res.status == "resolving" and res.by == "hand":
        return (f"{res.started_by or 'someone'} is resolving the merge conflict on the merge screen (resolution "
                f"{res.pk}): nothing else starts until it is saved or abandoned")
    stopped = _limit_stopped(res.resolver_run if res.status == "resolving" else res.review_run)
    if res.status == "resolving":
        if stopped:
            return (f"the agent resolving the merge conflict stopped on the usage limit (run {res.resolver_run_id}): "
                    "resume it after the reset; nothing else starts until then")
        return f"the agent is resolving the merge conflict (run {res.resolver_run_id}): nothing else starts until then"
    if res.status == "reviewing":
        if review_of is not None and review_of.pk == res.pk:
            return ""
        run = f" (run {res.review_run_id})" if res.review_run_id else ""
        if stopped:
            return (f"the merge conflict's resolution review stopped on the usage limit{run}: resume it after the "
                    "reset; nothing else starts until it approves")
        return f"the merge conflict's resolution waits for its review{run}: nothing else starts until it approves"
    if res.status == "failed" and instance.gate_phase != "conflict":
        return (f"the merge conflict's resolution wasn't approved: {res.error or 'no reason given'}. Fix it, then "
                "review the resolution again")
    return ""


# --- starting the resolver -----------------------------------------------------------------------


def start(instance: Instance, *, by: str = "", grant=None, for_issue: bool = False) -> Resolution:
    """The resolver run on ``instance``'s pause: asked for by ``by`` (a staff user), or by ``grant``.
    :class:`ResolutionRefused` when it can't start now."""
    from .setup_runs import RunRefused, queue_executor

    instance_guard.check(instance_guard.instance_refusal(instance))  # an instance acts only on its own (JSW-29)
    if instance.retired:
        raise ResolutionRefused(instance.retired_refusal)
    with transaction.atomic():
        instance = Instance.objects.select_for_update().select_related("project").get(pk=instance.pk)
        if instance.gate_phase != "conflict":
            raise ResolutionRefused("the issue isn't paused by a merge conflict (Refresh reads the gate again)")
        current = latest(instance)
        if current is not None and current.status == "resolving" and current.by == "hand":
            raise ResolutionRefused(blocking(instance))
        if current is not None and current.status in Resolution.LIVE:
            raise ResolutionRefused(f"a resolution of this conflict is {current.status} already (resolution {current.pk})")
        sensitive = list(instance.gate_sensitive or [])
        if grant is not None and sensitive:  # a sensitive path always asks, grant or not
            raise ResolutionRefused(f"sensitive paths always ask: {', '.join(sensitive)}")
        who = (f"Started by the {grant.level} grant set by {grant.set_by} at {grant.set_at:%Y-%m-%d %H:%M} UTC, "
               "without asking." if grant is not None else f"{by} chose to let the agent resolve it.")
        note = RESOLVER_NOTE.format(mode=MODE_LINE, sensitive=f"{SENSITIVE_LINE}\n" if sensitive else "",
                                    key=instance.issue_key, conflict=instance.gate_reason or "repos.sh gate reads conflict",
                                    who=who)
        try:
            run = queue_executor(instance, by=by or f"grant {grant.pk}", note=note[:2000])
        except RunRefused as exc:
            raise ResolutionRefused(str(exc)) from None
        res = Resolution.objects.create(
            project=instance.project, instance=instance, issue_key=instance.issue_key,
            worktree_path=instance.worktree_path, status="resolving", by="agent", started_by=by[:40], grant=grant,
            conflict=instance.gate_reason[:500], sensitive=sensitive, resolver_run=run)
        emit("resolution.started", res, {"key": res.issue_key, "by": by or None, "grant": grant.pk if grant else None,
                                         "run": run.pk, "sensitive": sensitive})
    if for_issue and by:
        grants.set_grant(instance.project, scope=SCOPE, level="issue", issue_key=instance.issue_key, allow=True, by=by)
    return res


def _paused_now(instance_id: int) -> None:
    """The gate started reading ``conflict``: a grant that allows it starts the resolver, else the card asks."""
    instance = Instance.objects.select_related("project").filter(pk=instance_id).first()
    if instance is None or instance.retired or not instance.issue_key:
        return
    grant = grants.allows(instance.project, SCOPE, instance.issue_key)
    if grant is None or instance.gate_sensitive:
        return
    current = latest(instance)
    if current is not None and current.status in Resolution.LIVE:
        return
    try:
        start(instance, grant=grant)
    except (ResolutionRefused, instance_guard.InstanceRefused) as exc:  # the card asks instead, and says why
        log.info("grant %s didn't start the resolver for %s: %s", grant.pk, instance.issue_key, exc)


def _lifted(instance_id: int, conflict: str) -> None:
    """The gate stopped reading ``conflict``: with no resolver running it was resolved by hand, so its review runs. A
    merge-screen session whose merge is pushed (nothing mid-merge in it any more) is that hand resolution (JSW-34)."""
    from .merge_screen import mid_merge, repo_dirs

    instance = Instance.objects.filter(pk=instance_id).first()
    on_screen = latest(instance) if instance is not None else None
    # Read git before taking the lock: a session still mid-merge is the screen's to save, and its save reads the gate.
    if on_screen is not None and on_screen.status == "resolving" and on_screen.by == "hand" \
            and any(mid_merge(path) for path in repo_dirs(instance, on_screen)):
        return
    with transaction.atomic():
        instance = Instance.objects.select_for_update().select_related("project").filter(pk=instance_id).first()
        if instance is None or instance.retired:
            return
        current = latest(instance)
        if current is not None and current.status == "resolving" and current.by == "hand":
            current.status, current.error = "reviewing", ""
            current.save(update_fields=["status", "error"])
            res = current
        elif current is not None and current.status in Resolution.LIVE:
            return  # the resolver's own end (``run_ended``) decides, or its review is under way already
        else:
            res = Resolution.objects.create(
                project=instance.project, instance=instance, issue_key=instance.issue_key,
                worktree_path=instance.worktree_path, status="reviewing", by="hand", conflict=conflict[:500])
            emit("resolution.started", res, {"key": res.issue_key, "by": "hand"})
    queue_review(res)


LIFTS = ("review", "land", "review-landing")


def gate_moved(instance_id: int, before: str, before_reason: str, after: str) -> None:
    """``landing.remember_gate`` kept a new answer: a pause that starts, or one that lifts (into a phase that would
    review or merge; ``merged`` or a ``stop`` is the gate's own answer, not a resolution). Never raises."""
    try:
        if after == "conflict" and before != "conflict":
            _paused_now(instance_id)
        elif before == "conflict" and after in LIFTS:
            _lifted(instance_id, before_reason)
    except Exception:  # noqa: BLE001 - the gate's answer is kept whatever this does; advance() catches up
        log.exception("after the gate moved (%s -> %s) for instance %s", before, after, instance_id)


# --- the review, and how it ends -------------------------------------------------------------------


def queue_review(res: Resolution) -> Run | None:
    """The resolution review, a fresh reviewer run; None when it can't start yet (``advance`` tries again)."""
    from .setup_runs import RunRefused, queue_executor

    instance = Instance.objects.select_related("project").filter(pk=res.instance_id).first()
    if instance is None or instance.retired:
        _finish(res, "failed", "the worktree's instance is gone")
        return None
    how = (f"by the agent (resolver run {res.resolver_run_id})" if res.by == "agent" else
           f"by hand, by {res.started_by or 'a user'} on the app's three-way merge screen" if res.screen else
           "by hand (a merge pushed outside the app)")
    note = REVIEW_NOTE.format(mode=REVIEW_LINE, key=res.issue_key, conflict=res.conflict or "not recorded", how=how)
    try:
        run = queue_executor(instance, by=f"resolution {res.pk}", kind="reviewer", note=note[:2000], resolution=res)
    except (RunRefused, instance_guard.InstanceRefused) as exc:
        Resolution.objects.filter(pk=res.pk).update(error=f"its review couldn't start yet: {exc}"[:2000])
        return None
    with transaction.atomic():
        row = Resolution.objects.select_for_update().get(pk=res.pk)
        row.review_run, row.error = run, ""
        row.save(update_fields=["review_run", "error"])
        emit("resolution.reviewing", row, {"key": row.issue_key, "run": run.pk})
    return run


def _finish(res: Resolution, status: str, error: str = "") -> Resolution | None:
    """The resolution ends as ``status``; the row, or None when it had already ended (nothing changed)."""
    with transaction.atomic():
        row = Resolution.objects.select_for_update().get(pk=res.pk)
        if row.status not in Resolution.LIVE:
            return None
        row.status, row.error, row.finished = status, error[:2000], timezone.now()
        row.save(update_fields=["status", "error", "finished"])
        emit("resolution.finished", row, {"key": row.issue_key, "status": status, "error": row.error})
    return row


def _resolver_ended(res: Resolution, run: Run) -> None:
    """The resolver run ended: read the gate again in its worktree, then queue the review or fail it."""
    from .conflicts import check_instance, live_instances

    if run.outcome == "limit_stopped":  # an interruption (JSW-47): its resume carries the resolution on
        return
    instance = Instance.objects.select_related("project").filter(pk=res.instance_id).first()
    if instance is None or instance.retired:
        _finish(res, "failed", "the worktree's instance is gone")
        return
    if run.status != "done":
        _finish(res, "failed", f"the resolver run {run.pk} {run.status}: {run.error or 'no reason given'}")
        return
    if run.outcome != "resolved":
        _finish(res, "failed", run.marker or f"the resolver run {run.pk} ended without its marker line")
        return
    found = check_instance(instance, [o for o in live_instances(instance.project) if o.pk != instance.pk], gate=True)
    instance.refresh_from_db(fields=["gate_phase", "gate_reason"])
    if found.get("gate_error"):
        _finish(res, "failed", f"resolved, but the gate couldn't be read after it: {found['gate_error']}")
    elif instance.gate_phase == "conflict":
        _finish(res, "failed", f"the resolver said resolved, but the gate still reads conflict: {instance.gate_reason}")
    else:
        with transaction.atomic():
            row = Resolution.objects.select_for_update().get(pk=res.pk)
            if row.status != "resolving":
                return
            row.status = "reviewing"
            row.save(update_fields=["status"])
        queue_review(row)


def _review_ended(res: Resolution, run: Run) -> None:
    if run.outcome == "limit_stopped":  # an interruption, not a verdict (JSW-47): its resume reviews on
        return
    if run.outcome == "approved":
        if (row := _finish(res, "approved")) is not None:  # only the run that approved it resumes the landings
            resume(row)
    else:
        said = run.marker or run.error or f"it ended {run.status} without a verdict"
        _finish(res, "failed", f"the resolution review (run {run.pk}) didn't approve: {said}")


def run_ended(run: Run) -> None:
    """A worktree run ended (``setup_runs.after_run``): a resolver's or a resolution review's moves its resolution.
    Then whatever is waiting in the project moves on. Never raises."""
    try:
        if run.kind == "executor":
            res = Resolution.objects.filter(resolver_run=run, status="resolving").first()
            if res is not None:
                _resolver_ended(res, run)
        elif run.kind == "reviewer":
            res = Resolution.objects.filter(review_run=run, status="reviewing").first()
            if res is not None:
                _review_ended(res, run)
        advance(run.project)
    except Exception:  # noqa: BLE001 - the run's own outcome is kept; advance() catches up later
        log.exception("after run %s ended", run.pk)


def advance(project) -> dict:
    """What waits moves on: a review that couldn't start is queued, and a resolution whose run ended unseen (a lost
    run) finishes. ``{queued, finished}``."""
    done = {"queued": 0, "finished": 0}
    for res in project.resolutions.filter(status__in=Resolution.LIVE).select_related("resolver_run", "review_run"):
        if _limit_stopped(res.resolver_run if res.status == "resolving" else res.review_run):
            continue  # it waits for its resume after the usage limit's reset (JSW-47)
        if res.status == "resolving" and res.resolver_run is not None and res.resolver_run.finished is not None:
            _resolver_ended(res, res.resolver_run)
            done["finished"] += 1
        elif res.status == "resolving" and res.by == "hand":
            continue  # the merge screen's session: its save or its abandon ends it, never a lost run
        elif res.status == "resolving" and res.resolver_run is None:
            _finish(res, "failed", "its resolver run is gone")
            done["finished"] += 1
        elif res.status == "reviewing" and res.review_run is None:
            done["queued"] += queue_review(res) is not None
        elif res.status == "reviewing" and res.review_run.finished is not None:
            _review_ended(res, res.review_run)
            done["finished"] += 1
    return done


def review_again(instance: Instance, *, by: str) -> Resolution:
    """After a resolution that wasn't approved (and a fix, by hand or an executor run): its review again, as a new
    resolution of the same conflict."""
    instance_guard.check(instance_guard.instance_refusal(instance))
    if instance.retired:
        raise ResolutionRefused(instance.retired_refusal)
    with transaction.atomic():
        instance = Instance.objects.select_for_update().select_related("project").get(pk=instance.pk)
        last = latest(instance)
        if last is None or last.status != "failed":
            raise ResolutionRefused("there is no resolution that wasn't approved to review again")
        if instance.gate_phase == "conflict":
            raise ResolutionRefused("the gate still reads conflict: resolve it first")
        res = Resolution.objects.create(
            project=instance.project, instance=instance, issue_key=instance.issue_key,
            worktree_path=instance.worktree_path, status="reviewing", by=last.by, started_by=by[:40],
            conflict=last.conflict, sensitive=last.sensitive, resolver_run=last.resolver_run, screen=last.screen)
        emit("resolution.started", res, {"key": res.issue_key, "by": by, "again": last.pk})
    if queue_review(res) is None:
        res.refresh_from_db()
        raise ResolutionRefused(res.error or "its review couldn't start")
    res.refresh_from_db()
    return res


# --- the resume -------------------------------------------------------------------------------------


def resume(res: Resolution) -> list[Landing]:
    """The resolution review approved: each landing of the worktree paused on the conflict is queued again, as a new
    landing (Dagster runs each landing once) that ``resumes`` it. A Merge that wasn't pressed yet simply comes back.
    A merge by policy (JSW-44) is cancelled instead: what it checked was the head before the resolution."""
    queued = []
    for pk in Landing.objects.filter(project=res.project, worktree_path=res.worktree_path, status="paused") \
            .values_list("pk", flat=True):
        with transaction.atomic():
            old = Landing.objects.select_for_update().get(pk=pk)
            if old.status != "paused":
                continue
            if old.policy:  # its checks were of the head before the resolution: the agent asks again (JSW-44)
                old.status, old.finished = "cancelled", timezone.now()
                old.error = (f"{old.error}\nnot carried on after resolution {res.pk}: a merge by policy checked the "
                             "head before it, so ask again (POST issues/<KEY>/merge)").strip()[:2000]
                old.save(update_fields=["status", "finished", "error"])
                emit("landing.cancelled", old, {"key": old.issue_key, "by": "resolution", "resolution": res.pk})
                continue
            new = Landing.objects.create(
                project=old.project, instance=old.instance, issue_key=old.issue_key, worktree_path=old.worktree_path,
                branch=old.branch, requested_by=old.requested_by, resumes=old,
                steps=[{"step": "resume", "ok": True, "at": timezone.now().isoformat(),
                        "detail": f"carries on landing {old.pk} after resolution {res.pk} was approved"}])
            old.status, old.finished = "resumed", timezone.now()
            old.save(update_fields=["status", "finished"])
            emit("landing.resumed", old, {"key": old.issue_key, "by": new.pk, "resolution": res.pk})
            emit("landing.queued", new, {"key": new.issue_key, "by": new.requested_by, "resumes": old.pk})
        queued.append(new)
    return queued


# --- reading ----------------------------------------------------------------------------------------


def _run_brief(run: Run | None) -> dict | None:
    if run is None:
        return None
    return {"id": run.pk, "status": run.status, "outcome": run.outcome, "marker": run.marker, "error": run.error}


def payload(res: Resolution | None) -> dict | None:
    if res is None:
        return None
    return {
        "id": res.pk, "status": res.status, "by": res.by, "started_by": res.started_by,
        "grant": grants.payload(res.grant), "conflict": res.conflict, "sensitive": res.sensitive,
        "resolver_run": _run_brief(res.resolver_run), "review_run": _run_brief(res.review_run),
        "error": res.error, "created": res.created, "finished": res.finished,
        # The merge screen's session (JSW-34): made there, and pushed yet.
        "screen": bool(res.screen), "pushed": bool((res.screen or {}).get("pushed")),
    }
