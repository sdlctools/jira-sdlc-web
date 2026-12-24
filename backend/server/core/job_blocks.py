"""**The three blocks a machine starts** (jobs version 2), and what does the agents' work.

| block | what | it ends |
| -- | -- | -- |
| ``agent`` | one task | with its answer (``xstate.done.actor.<name>``), or fails (``xstate.error.actor.<name>``) |
| ``agents`` | one task per item | once every one has ended: ``[{taskId, ok: true, data} | {taskId, ok: false, reason}]``, the machine's own ``Ended``, in the items' order |
| ``askUser`` | a card: a title, what it shows, its answers | with ``{answer, note?, data?}``, once |

A block's end is an event of the job (``JobStep``), saved in the transaction that ends it and taken by the mover
(``core.machine_jobs``) in its turn.

**An answer has a shape** (the machine's ``answers.ts``, by role). In another shape, or missing (Claude Code says success
all the same), the same agent is told once what is wrong and answers again; wrong again, the task failed. An agent that
failed isn't asked again: whether to try is the machine's to say.

**What does the work is an** ``Agents``: app runs (``core.job_runs``), a fake in the tests. It is told of an attempt inside the
transaction that saves it, so it may only write rows there (a queued run); it is asked how an attempt ended, so an end
nobody told of is found again after a crash; one that stopped for a mechanical reason hasn't ended, and is carried on; and
it may be told to stop the same one twice.

Everything here runs inside a transaction that holds the job's row lock (``core.machine_jobs``), and gives back the events
to emit last.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from django.utils import timezone

from . import job_runs, json_shape
from .models import JobAttempt, JobBlock, JobStep, JobTask, MachineJob
from .xstate_script import MachineError

Emits = list[tuple[str, object, dict]]
TRIES = 2  # the first answer, and one more when its shape was wrong
TOLD = "Your answer didn't have the shape asked for: {why}. Answer again, in that shape."
NO_ANSWER = "there was no answer in the shape asked for"


@dataclass(frozen=True)
class End:
    """How an attempt ended: ``data``, its answer (None: it gave none, whatever else it said), or ``error``, why the
    agent failed."""

    data: object = None
    error: str = ""


class Agents(Protocol):
    """What does the agents' work. An attempt's task has all it needs: ``role``, ``model``, ``effort``, ``tools``,
    ``task``, and its role's answer schema (``schema_of``); a second attempt carries on the first one's conversation
    with ``told``."""

    def start(self, attempt: JobAttempt) -> Emits:
        """Ask for its work. Inside the transaction that saves the attempt: write rows only, start nothing. A
        ``MachineError`` when what the machine asks for can't be given: the step isn't saved."""

    def ended(self, attempt: JobAttempt) -> End | None:
        """How it ended, or None while it works: one stopped by the usage limit, or lost, still does."""

    def carry_on(self, attempt: JobAttempt) -> None:
        """Go on with one that stopped so. Outside any transaction; asked at any time, for one that didn't stop too."""

    def stop(self, attempt: JobAttempt) -> None:
        """Stop it: the job left what it was for. Outside any transaction; asked again when the app stopped halfway."""


AGENTS: Agents | None = job_runs.RunAgents()  # None: no job starts

# The types made here and in ``core.machine_jobs`` that no ``emit`` names (docs/events.md's; its test reads this).
EVENTS = ("machine_card.asked", "machine_card.answered", "machine_card.closed", "machine_task.started",
          "machine_task.asked_again", "machine_task.ended", "machine_job.moved", "machine_job.ended")


def schema_of(task: JobTask) -> dict:
    return task.block.job.machine.about["answers"][task.role]


def _where(block: JobBlock) -> dict:
    return {"job": block.job_id, "block": block.pk, "at": block.at}


# --- a block starts -----------------------------------------------------------------------------------------------------


def start(job: MachineJob, step: JobStep, asked: dict) -> Emits:
    """A block the machine started (``{id, block, at, input}``). A ``MachineError`` when what it was given can't be
    carried out: the step isn't saved."""
    kind, given, at = asked["block"], asked["input"], asked["at"]
    what = f"{at} starts {kind}"
    if not isinstance(given, dict):
        raise MachineError(f"{what} with no input")
    block = JobBlock(job=job, step=step, name=asked["id"], kind=kind, at=at, input=given)
    if kind == "askUser":
        answers = given.get("answers")
        if not given.get("title") or not isinstance(answers, list) or not answers:
            raise MachineError(f"{what} with no title or no answers to choose from")
        block.save()
        return [("machine_card.asked", block, {**_where(block), "title": given["title"], "answers": answers})]
    tasks = given.get("tasks") if kind == "agents" else [given.get("task")]
    if not isinstance(tasks, list):
        raise MachineError(f"{what} with no list of tasks")
    role, runs = given.get("role"), given.get("runs") or {}
    if role not in job.machine.about["answers"]:
        raise MachineError(f"{what} for the role {role!r}, whose answer has no schema in answers.ts")
    if not runs.get("model") or not runs.get("effort"):
        raise MachineError(f"{what} with no model or no effort for {role}")
    block.save()
    emits: Emits = []
    for position, one in enumerate(tasks):
        task_id = str(one.get("id") or "") if kind == "agents" and isinstance(one, dict) else ""
        if kind == "agents" and not task_id:
            raise MachineError(f"{what}, and item {position + 1} has no id")
        task = JobTask.objects.create(block=block, position=position, task_id=task_id, role=role, model=runs["model"],
                                      effort=runs["effort"], tools=runs.get("tools") or [], task=one)
        emits += _attempt(task)
        emits.append(("machine_task.started", task, {**_where(block), "role": role, "task": task_id}))
    if not tasks:
        _end(block, answer=[])
    return emits


def _attempt(task: JobTask, *, told: str = "", number: int = 1) -> Emits:
    if AGENTS is None:
        raise MachineError("there are no agents to work with yet")
    attempt = JobAttempt.objects.create(task=task, number=number, told=told)
    return AGENTS.start(attempt)


# --- a block ends -------------------------------------------------------------------------------------------------------


def _end(block: JobBlock, *, answer=None, error: str = "", by: str = "") -> None:
    """The block ended: its end waits as the job's event."""
    block.status, block.answer, block.error, block.by, block.finished = "ended", answer, error, by[:40], timezone.now()
    block.save()
    how, payload = ("error", {"error": error}) if error else ("done", {"output": answer})
    JobStep.objects.create(job=block.job, type=f"xstate.{how}.actor.{block.name}", payload=payload, block=block, by=by[:40])


def hear(attempt: JobAttempt, end: End) -> Emits:
    """An attempt ended. Heard once: an end that comes twice, or for work the job has left, changes nothing."""
    if attempt.status != "working":
        return []
    task, now = attempt.task, timezone.now()
    data = end.data
    deep = json_shape.too_deep(data, "the answer")  # nothing else can be asked of such a value, nor can it be kept
    data = None if deep else json_shape.storable(data)
    if end.error:
        why, again = json_shape.storable(end.error), False
    else:
        why = deep or NO_ANSWER if data is None else json_shape.problems(data, schema_of(task), "the answer")
        again = bool(why) and attempt.number < TRIES
    attempt.status, attempt.error, attempt.finished = "failed" if why else "done", why, now
    attempt.answer = json_shape.spelled(data) if why else data  # a wrong one may hold NaN, which can't be saved
    attempt.save()
    if again:
        emits = _attempt(task, told=TOLD.format(why=why), number=attempt.number + 1)
        return [*emits, ("machine_task.asked_again", task, {**_where(task.block), "role": task.role, "why": why})]
    task.status, task.finished = attempt.status, now
    if why:
        # As the editor's fake says it: the role first.
        task.error = f"{task.role}: {why}" + ("" if end.error else f" (asked {attempt.number} times)")
    else:
        task.answer = data
    task.save()
    _end_if_over(task.block)
    return [_task_ended(task)]


def _task_ended(task: JobTask) -> tuple[str, object, dict]:
    return ("machine_task.ended", task, {**_where(task.block), "role": task.role, "task": task.task_id,
                                         "status": task.status, "error": task.error})


def _end_if_over(block: JobBlock) -> None:
    tasks = list(block.tasks.order_by("position"))
    if any(task.status == "working" for task in tasks):
        return
    if block.kind == "agent":
        _end(block, answer=tasks[0].answer, error=tasks[0].error)
    else:
        _end(block, answer=[{"taskId": t.task_id, "ok": True, "data": t.answer} if t.status == "done" else
                            {"taskId": t.task_id, "ok": False, "reason": t.error} for t in tasks])


def answer(card: JobBlock, chosen: str, *, by: str, note: str = "", data=None, relayed: bool = False) -> tuple[str, Emits]:
    """A person's answer to a card: ``("", events)``, or why it isn't taken. ``relayed``: their words, handed on."""
    if card.kind != "askUser":
        return f"block {card.pk} is no card", []
    if card.status == "left":
        return "this card is closed: the job went on without it", []
    if card.status != "working":
        return f"this card is answered already: {card.answer['answer']}, by {card.by}", []
    if chosen not in card.input["answers"]:
        return f"the answers are {', '.join(map(str, card.input['answers']))}, not {chosen!r}", []
    if not isinstance(note, str):
        return "the note must be a text", []
    given = {"answer": chosen}
    if note.strip():
        given["note"] = json_shape.storable(note.strip())
    if data is not None:
        if why := json_shape.too_deep(data, "the data"):
            return why, []
        schema = card.job.machine.about["cards"].get(card.at)
        if schema is None:
            return "this card takes no data with its answer", []
        if why := json_shape.problems(data, schema, "the data"):
            return why, []
        given["data"] = json_shape.storable(data)
    _end(card, answer=given, by=by)
    return "", [("machine_card.answered", card, {**_where(card), "answer": chosen, "by": by,
                                                 **({"relayed": True} if relayed else {})})]


# --- a block is left ----------------------------------------------------------------------------------------------------


def leave(block: JobBlock) -> Emits:
    """The job left the block's state before the machine had its end: nothing of it is waited for any more. Its agents
    still working are told to stop once this is saved (``to_stop``)."""
    now = timezone.now()
    if block.finished is None:
        block.finished = now
    block.status = "left"
    block.save()
    if block.kind == "askUser":
        return [("machine_card.closed", block, _where(block))]
    emits: Emits = []
    for task in block.tasks.filter(status="working"):
        task.status, task.finished = "left", now
        task.save()
        task.attempts.filter(status="working").update(status="left", finished=now)
        emits.append(_task_ended(task))
    return emits


def to_stop(job: MachineJob):
    """The attempts whose agents are still to be told to stop."""
    return JobAttempt.objects.filter(task__block__job=job, status="left", stopped_at=None).select_related("task")
