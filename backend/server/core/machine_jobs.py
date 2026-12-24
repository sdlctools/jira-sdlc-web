"""**Jobs version 2**: a job driven by an XState machine (``machines/<name>/``). The machine decides every step; this
module keeps the job and moves it. Version 1 is ``core.jobs``: nothing here reads or writes its tables, and it can be
deleted without this. What both share is below them: the runs (``core.setup_runs``; an agent's are ``core.job_runs``), the
usage window (``core.usage_limit``) and what carries a stopped run on (``core.run_again``).

**One step** (``_take``), from an event to its result:

1. **The event is saved** as a waiting ``JobStep``, in the transaction of what caused it: the job's start, a block's end
   (``core.job_blocks``), an event from outside (``send``). A crash after that loses nothing.
2. **The mover takes the job's first waiting event** and asks the XState script what it leads to
   (``core.xstate_script``: files, state and event in, the new state and the blocks to start out). No lock is held: it is a
   calculation, and asking twice changes nothing.
3. **It is all saved in one transaction**, under the job's row lock: the step and the state after it, the blocks it left
   and the ones it started, their agents' attempts. When another process took a step meanwhile (``steps_taken`` moved
   on), nothing is saved and the mover looks again. So an event is taken once, in its turn, however many movers there are.
4. **Then** the agents of the blocks it left are told to stop, and the next waiting event is taken.

A crash before 3 commits leaves the event waiting; after it, the step is whole. Whoever moves the job next (``advance``: on
each event, and every live job each minute on the liveness sweep) reads the rows and goes on from there.

**An end belongs to the block's row, not to its name**: the machine uses one name (``agent``, ``card``) in many states. An
end whose block the job has left is ``late``: recorded, never given to the machine.

**A step that can't be taken** (the machine throws, or asks for something this app can't do) saves nothing of it: the job is
``stuck``, ``error`` says why, the event still waits, and ``retry`` takes it again.
"""

from __future__ import annotations

import logging

from django.db import InterfaceError, OperationalError, transaction
from django.utils import timezone

from . import instance_guard, job_blocks, json_shape, xstate_script
from .events import emit
from .job_blocks import Emits, End
from .models import JobAttempt, JobBlock, JobMachine, JobStep, MachineJob, Project
from .xstate_script import MachineError

log = logging.getLogger(__name__)

INIT = "xstate.init"
OUTSIDE = "EVENTS.EXTERNAL."  # the only events a job takes from outside: the rest are the machine's and the editor's own
CANCEL = "EVENTS.EXTERNAL.CANCEL"


class JobRefused(ValueError):
    """What was asked can't be done now: why. ``status`` is the HTTP one."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def _guard() -> None:
    instance_guard.refuse("act on a job", path="/jobs")  # JSW-126: a job's work is real runs


def _lock(job: MachineJob) -> MachineJob:
    return MachineJob.objects.select_for_update(of=("self",)).select_related("machine", "project").get(pk=job.pk)


def _emit_all(emits: Emits) -> None:
    for kind, subject, payload in emits:
        emit(kind, subject, payload)


# --- starting -----------------------------------------------------------------------------------------------------------


def load_machine(name: str) -> JobMachine:
    """``machines/<name>/`` as it is now, kept: the row of these very files. A machine this app can't run is refused here
    (``MachineError``, the reason)."""
    files = xstate_script.read_files(name)
    sha = xstate_script.sha_of(name, files)
    found = JobMachine.objects.filter(sha256=sha).first()
    if found is None:
        about = xstate_script.describe(files)
        found, _ = JobMachine.objects.get_or_create(sha256=sha, defaults={"name": name, "files": files, "about": about})
    return found


def start_job(project: Project, name: str, given: dict | None = None, *, by: str) -> MachineJob:
    """A new job on ``machines/<name>/``. ``given`` is its input: a field left out is what its form starts as."""
    _guard()
    if job_blocks.AGENTS is None:
        raise JobRefused("jobs version 2 has no agents to work with yet", 503)
    try:
        machine = load_machine(name)
    except MachineError as exc:
        raise JobRefused(str(exc), 400) from None
    if given is not None and not isinstance(given, dict):
        raise JobRefused("the input must be an object", 400)
    schema = machine.about["input"]
    if why := json_shape.too_deep(given or {}, "the input"):
        raise JobRefused(why, 400)
    given = json_shape.storable({**json_shape.defaults(schema), **(given or {})})
    if why := json_shape.problems(given, schema, "the input"):
        raise JobRefused(why, 400)
    with transaction.atomic():
        job = MachineJob.objects.create(project=project, machine=machine, input=given, by=by[:40])
        JobStep.objects.create(job=job, type=INIT, by=by[:40])
        emit("machine_job.created", job, {"by": by, "machine": name, "sha256": machine.sha256})
    return advance(job)


# --- events from outside --------------------------------------------------------------------------------------------------


def send(job: MachineJob, kind: str, payload: dict | None = None, *, by: str) -> MachineJob:
    """An event for the job's machine (``EVENTS.EXTERNAL.*``). One nothing takes in its state is ``ignored``."""
    _guard()
    if not kind.startswith(OUTSIDE) or kind not in job.machine.about["events"]:
        raise JobRefused(f"the machine has no event {kind} from outside", 400)
    payload = {} if payload is None else payload
    if not isinstance(payload, dict):  # its fields are the event's: a step made of anything else could never be taken
        raise JobRefused("what is sent with an event must be an object", 400)
    if why := json_shape.problems(payload, {}, "the event"):
        raise JobRefused(why, 400)
    with transaction.atomic():
        job = _lock(job)
        if job.status != "running":
            raise JobRefused(f"job {job.pk} is {job.status}")
        JobStep.objects.create(job=job, type=kind, payload=json_shape.storable(payload), by=by[:40])
    return advance(job)


def answer_card(card: JobBlock, chosen: str, *, by: str, note: str = "", data=None, relayed: bool = False) -> MachineJob:
    """A person's answer to a card, once: ``chosen`` is one of its answers; ``data`` what they edited, in the shape the
    machine's ``answers.ts`` gives for that card. ``relayed``: the lead hands on their words, and ``by`` says so."""
    _guard()
    with transaction.atomic():
        job = _lock(card.job)
        card = JobBlock.objects.select_related("job__machine").get(pk=card.pk)
        why, emits = job_blocks.answer(card, chosen, by=by, note=note, data=data, relayed=relayed)
        if why:  # an open card: what was sent is wrong; else the card's own state is
            raise JobRefused(why, 400 if card.status == "working" else 409)
        _emit_all(emits)
    return advance(job)


def agent_ended(attempt: JobAttempt, end: End) -> MachineJob:
    """An attempt's agent ended. Whoever does the agents' work says so; when it can't, ``advance`` finds it."""
    job = attempt.task.block.job
    _hear(job, attempt, end)
    return advance(job)


def _hear(job: MachineJob, attempt: JobAttempt, end: End) -> None:
    with transaction.atomic():
        _lock(job)  # several ending together are heard one after the other, so the last one sees that all have
        attempt = JobAttempt.objects.select_related("task__block__job__machine").get(pk=attempt.pk)
        _emit_all(job_blocks.hear(attempt, end))


def cancel(job: MachineJob, *, by: str) -> MachineJob:
    """Cancel the job: its machine's own ``CANCEL``, so it ends in the state it chose. A stuck job's machine can't take
    a step, and some have no such event: those are ended here, where they are."""
    _guard()
    job.refresh_from_db()
    if job.status == "running" and CANCEL in job.machine.about["events"]:
        return send(job, CANCEL, by=by)
    with transaction.atomic():
        job = _lock(job)
        if job.status == "ended":
            raise JobRefused(f"job {job.pk} has ended: {job.at}")
        emits = [e for block in job.blocks.filter(status__in=JobBlock.LIVE) for e in job_blocks.leave(block)]
        was, job.at = job.at, "cancelled"
        _end(job)
        job.save()
        _emit_all([*emits, ("machine_job.ended", job, {"at": job.at, "from": was, "by": by})])
    return advance(job)


def retry(job: MachineJob, *, by: str) -> MachineJob:
    """A stuck job tries the step it is stuck at again."""
    _guard()
    with transaction.atomic():
        job = _lock(job)
        if job.status != "stuck":
            raise JobRefused(f"job {job.pk} is {job.status}: only a stuck job is tried again")
        job.status, was, job.error = "running", job.error, ""
        job.save()
        emit("machine_job.retried", job, {"by": by, "was": was})
    return advance(job)


# --- the mover ------------------------------------------------------------------------------------------------------------


def advance(job: MachineJob) -> MachineJob:
    """**Move the job on from its rows**, as far as it goes by itself. Safe to call at any time, from any process, several
    at once. An instance leaves jobs as they are: its copied database holds the main app's (JSW-126)."""
    if not instance_guard.is_instance():
        _find_ends(job)
        while (step := _next(job)) is not None:
            _take(step)
        _stop_agents(job)
    return MachineJob.objects.select_related("machine", "project").get(pk=job.pk)


def _find_ends(job: MachineJob) -> None:
    """The attempts that ended and nobody said so: the app was down, or stopped halfway through hearing it. One that only
    stopped (the usage limit, a lost run) goes on."""
    working = JobAttempt.objects.filter(task__block__job=job, status="working").select_related("task__block__job")
    for attempt in list(working) if job_blocks.AGENTS is not None else []:
        if (end := job_blocks.AGENTS.ended(attempt)) is not None:
            _hear(job, attempt, end)
        else:
            job_blocks.AGENTS.carry_on(attempt)


def _next(job: MachineJob) -> JobStep | None:
    """The running job's first waiting event."""
    return (JobStep.objects.filter(job=job, job__status="running", outcome="waiting")
            .select_related("job__machine", "job__project", "block").order_by("pk").first())


def _take(step: JobStep) -> None:
    job = step.job
    late = step.block is not None and step.block.status == "left"
    try:
        found = None if late else _ask(job, step)
        with transaction.atomic():
            if (mine := _still_first(step, job.steps_taken)) is not None:
                _save(mine, found)
    except (OperationalError, InterfaceError):
        raise  # the database went away: the event waits, and the sweep comes back to it
    except MachineError as exc:
        _stick(step, job.steps_taken, str(exc))
    except Exception as exc:  # noqa: BLE001 - a job that can't go on says so, instead of failing at every sweep unseen
        log.exception("machine job %s: %s", job.pk, step.type)
        _stick(step, job.steps_taken, f"{type(exc).__name__}: {exc}")


def _ask(job: MachineJob, step: JobStep) -> dict:
    files = job.machine.files
    if step.type == INIT:
        return xstate_script.start(files, job.input)
    return xstate_script.step(files, job.state, {**step.payload, "type": step.type})


def _still_first(step: JobStep, steps_taken: int) -> JobStep | None:
    """The step again, under its job's lock; None when the job moved since it was read."""
    job = _lock(step.job)
    if job.status != "running" or job.steps_taken != steps_taken:
        return None
    step = JobStep.objects.select_related("block").get(pk=step.pk)
    step.job = job
    return step


def _save(step: JobStep, found: dict | None) -> None:
    """The step and all it led to. ``found`` None: it came late."""
    job, now, emits = step.job, timezone.now(), []
    job.steps_taken += 1
    step.number, step.taken_at, was = job.steps_taken, now, job.at
    if found is None:
        step.outcome, step.why = "late", f"the job had left {step.block.at}"
    elif not found["taken"]:
        step.outcome, step.why = "ignored", found["why"]
    else:
        step.outcome, step.state = "taken", found["state"]
        job.state, job.at = found["state"], found["at"]
    step.at = job.at
    step.save()
    if step.outcome == "taken":
        if step.block is not None:
            step.block.status = "taken"
            step.block.save(update_fields=["status"])
        live = {block.name: block for block in job.blocks.filter(status__in=JobBlock.LIVE)}
        gone = live if found["ended"] else [name for name in found["left"] if name in live]
        for name in gone:
            emits += job_blocks.leave(live[name])
        if found["ended"]:
            job.output = found["output"]
            _end(job)
        for asked in found["start"]:
            emits += job_blocks.start(job, step, asked)
        emits.append(("machine_job.moved", job, {
            "number": step.number, "event": step.type, "from": was, "to": job.at, "by": step.by,
            "started": [asked["block"] for asked in found["start"]]}))
        if found["ended"]:
            emits.append(("machine_job.ended", job, {"at": job.at, "from": was, "by": step.by}))
    job.save()
    _emit_all(emits)


def _end(job: MachineJob) -> None:
    job.status, job.error, job.finished = "ended", "", timezone.now()
    job.steps.filter(outcome="waiting").update(outcome="late", why="the job had ended")


def _stick(step: JobStep, steps_taken: int, why: str) -> None:
    with transaction.atomic():
        step = _still_first(step, steps_taken)
        if step is None:
            return
        job = step.job
        job.status, job.error = "stuck", json_shape.storable(why)
        job.save()
        emit("machine_job.stuck", job, {"at": job.at, "event": step.type, "error": job.error})


def _stop_agents(job: MachineJob) -> None:
    """The agents of the blocks the job left, told to stop. Not in a step's transaction: stopping one is slow, and one
    that a crash forgot is still on this list."""
    for attempt in list(job_blocks.to_stop(job)) if job_blocks.AGENTS is not None else []:
        try:
            job_blocks.AGENTS.stop(attempt)
        except Exception:  # noqa: BLE001 - the job goes on; the sweep tells it again
            log.exception("machine job %s: stop attempt %s", job.pk, attempt.pk)
            continue
        JobAttempt.objects.filter(pk=attempt.pk).update(stopped_at=timezone.now())


def advance_project(project: Project) -> list[int]:
    """Every job of the project that may have something to do, moved on (the liveness sweep's minute). The ids moved."""
    if instance_guard.is_instance():
        return []
    unstopped = JobAttempt.objects.filter(status="left", stopped_at=None).values("task__block__job")
    moved = []
    for job in project.machine_jobs.exclude(status="ended") | project.machine_jobs.filter(pk__in=unstopped):
        try:
            after = advance(job)
        except Exception:  # noqa: BLE001 - one job's trouble isn't the others'; the next minute tries again
            log.exception("machine job %s: advance", job.pk)
            continue
        if (after.steps_taken, after.status) != (job.steps_taken, job.status):
            moved.append(job.pk)
    return moved
