"""The world around a job of version 2, for its tests: agents that answer by a plan, a person who answers cards by the same
plan, and crashes.

A ``Path`` says what each agent answers and what the person does, by the machine's state and which visit of it this is. A
``World`` plays it on a job, seeing only what is saved, as the real ones do: an agent works once its attempt is
committed, a person answers a card they can see. So the same world carries on after a crash.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import dataclass, field

from django.db import connection

from core import job_blocks, machine_jobs
from core.job_blocks import End
from core.models import Event, JobAttempt, JobBlock, MachineJob, Project

QUESTIONS = [{"id": "q1", "text": "What exists today?"}, {"id": "q2", "text": "What does it cost?"}]


def finding(question: str) -> dict:
    return {"questionId": question, "claim": f"about {question}", "url": f"https://example.com/{question}",
            "quote": "a short quote", "readOn": "2026-12-23"}


def usual(attempt: JobAttempt) -> End:
    """What an agent answers when the path says nothing."""
    task = attempt.task
    return End({"planner": {"questions": QUESTIONS}, "researcher": {"findings": [finding(task.task_id)]},
                "checker": {"gaps": []}, "writer": {"report": f"# Report {visit(task.block)}"},
                "worker": {"said": "done"}}[task.role])


def visit(block: JobBlock) -> int:
    """Which visit of its state this block is, from 1."""
    return JobBlock.objects.filter(job=block.job_id, at=block.at, pk__lte=block.pk).count()


@dataclass
class Path:
    """``agents``: ``{(state, visit, position, attempt number): End}``; ``people``: ``{(state, visit): answer_card's
    arguments}``, else the first answer offered; ``cancel``: ``(state, visit)`` where the person cancels."""

    agents: dict = field(default_factory=dict)
    people: dict = field(default_factory=dict)
    cancel: tuple | None = None
    given: dict = field(default_factory=dict)


class World:
    """Agents (``job_blocks.Agents``) and a person. ``worked``: every attempt an agent worked on, in order: a second time
    for one would be work done twice."""

    def __init__(self, path: Path):
        self.path, self.ends, self.worked, self.stopped = path, {}, [], []

    # The interface.
    def start(self, attempt: JobAttempt) -> list:
        assert connection.in_atomic_block
        return []

    def ended(self, attempt: JobAttempt) -> End | None:
        return self.ends.get(attempt.pk)

    def carry_on(self, attempt: JobAttempt) -> None:
        """Nothing stops them for a mechanical reason: test_job_runs.py's do."""

    def stop(self, attempt: JobAttempt) -> None:
        self.stopped.append(attempt.pk)

    # What goes on outside.
    def work(self, attempt: JobAttempt) -> None:
        block = attempt.task.block
        key = (block.at, visit(block), attempt.task.position, attempt.number)
        self.worked.append(key)
        self.ends[attempt.pk] = self.path.agents.get(key) or usual(attempt)
        machine_jobs.agent_ended(attempt, self.ends[attempt.pk])

    def turn(self, project: Project) -> bool:
        """One thing happens. False once the job has ended and nothing is left to do."""
        job = project.machine_jobs.first()
        if job is None:
            machine_jobs.start_job(project, "web-research", self.path.given, by="s")
            return True
        if job.status == "ended":
            return bool(machine_jobs.advance_project(project)) or job_blocks.to_stop(job).exists()
        block = job.blocks.filter(status="working").first()
        if block is not None and self.path.cancel == (block.at, visit(block)):
            machine_jobs.cancel(job, by="s")
            return True
        for attempt in JobAttempt.objects.filter(task__block__job=job, status="working"):
            if attempt.pk not in self.ends:
                self.work(attempt)
                return True
        if block is not None and block.kind == "askUser":
            given = self.path.people.get((block.at, visit(block)), {"chosen": block.input["answers"][0]})
            machine_jobs.answer_card(block, **given, by="s")
            return True
        assert machine_jobs.advance_project(project), f"nothing moves job {job.pk} ({job.status}, {job.at}: {job.error})"
        return True

    def play(self, project: Project) -> MachineJob:
        for _ in range(200):
            if not self.turn(project):
                return project.machine_jobs.get()
        raise AssertionError("the job never ends")


def record(job: MachineJob) -> dict:
    """All that is saved of a job, without the ids: two jobs that went the same way have the same."""
    def seen(event: Event) -> tuple:
        return event.type, {k: v for k, v in event.payload.items() if k not in ("job", "block")}

    steps = list(job.steps.order_by("number", "pk"))
    blocks = list(job.blocks.select_related("step"))
    return {
        "job": (job.status, job.at, job.steps_taken, job.state, job.output, job.error),
        "steps": [(s.number, s.type, s.payload, s.outcome, s.why, s.at, s.state, s.by) for s in steps],
        "blocks": [(b.step.number, b.name, b.kind, b.at, b.input, b.status, b.answer, b.error, b.by) for b in blocks],
        "tasks": [(t.block.step.number, t.position, t.task_id, t.role, t.model, t.effort, t.tools, t.task, t.status,
                   t.answer, t.error, [(a.number, a.told, a.status, a.answer, a.error, a.stopped_at is not None)
                                       for a in t.attempts.all()]) for b in blocks for t in b.tasks.all()],
        "events": [seen(e) for e in Event.objects.filter(project=job.project_id, type__startswith="machine_").order_by("pk")],
    }


def states(job: MachineJob) -> list[str]:
    """The states the job went through, in order."""
    return [s.at for s in job.steps.filter(outcome="taken").order_by("number")]


# --- crashes ------------------------------------------------------------------------------------------------------------


class Crash(BaseException):
    """The process is gone: nothing catches it."""


@contextmanager
def crash_at(point: int | None = None):
    """The process dies at the ``point``-th place where something is saved or is about to be: before each write, before
    each commit (what was written is lost with it) and right after it, and after a write in no transaction, which is
    saved at once. Gives a list whose length is the places passed."""
    passed: list[str] = []
    outside = connection.in_atomic_block, len(connection.savepoint_ids)

    def here(what: str) -> bool:
        passed.append(what)
        return len(passed) == point

    def write(execute, sql, params, many, context):
        if sql.split(" ", 1)[0] not in ("INSERT", "UPDATE", "DELETE"):
            return execute(sql, params, many, context)
        if here(sql[:60]):
            raise Crash
        done = execute(sql, params, many, context)
        if (connection.in_atomic_block, len(connection.savepoint_ids)) == outside and here(f"after {sql[:60]}"):
            raise Crash
        return done

    def around(name: str, undo):
        """``connection.<name>`` (a commit; a savepoint's, when the test holds a transaction of its own), crashing before
        it, what it would have saved undone, or after it."""
        real = getattr(connection, name)

        def commit(*args):
            if here(f"before a {name}"):
                undo(*args)
                raise Crash
            real(*args)
            if here(f"after a {name}"):
                raise Crash

        setattr(connection, name, commit)

    around("commit", connection.rollback)
    around("savepoint_commit", connection.savepoint_rollback)
    try:
        with connection.execute_wrapper(write):
            yield passed
    finally:
        del connection.commit, connection.savepoint_commit  # the class's own again


def remembering(ask):
    """The XState script's answers, each asked for once: it is a calculation, so the same request has the same answer."""
    known: dict[str, str] = {}

    def asked(**request):
        key = json.dumps(request, sort_keys=True)
        if key not in known:
            known[key] = json.dumps(ask(**request))
        return json.loads(known[key])

    asked.__wrapped__ = ask
    return asked
