"""Jobs version 2's API (``core.machine_jobs``): start, look, answer, cancel, retry. ``jsw machine`` calls it; no page yet.

| endpoint | who | what |
| -- | -- | -- |
| ``GET machines/`` | anyone | ``{machines}``: each machine this app has, with its input's schema and what it starts as (``error``: why one can't run here) |
| ``GET projects/<slug>/machine-jobs/`` | anyone | ``{jobs}``: the project's, newest first |
| ``POST projects/<slug>/machine-jobs/`` ``{machine, input?}`` | staff, the lead (``plan``) | a new job: 201. A field of the input left out is what its form starts as |
| ``GET machine-jobs/?waiting=1`` | anyone | ``{jobs}``: every project's; with ``waiting``, those with a card to answer |
| ``GET machine-jobs/<id>/`` | anyone | the job in full: its blocks, their agents and each agent's runs, its steps, its output |
| ``POST machine-jobs/<id>/cancel/``, ``…/retry/`` | staff, the lead (``plan``) | cancel it, its agents stopped; a stuck one tries its step again |
| ``POST machine-jobs/cards/<id>/answer/`` ``{answer, note?, data?, relayed?}`` | staff; the lead (``plan``) with ``relayed: true`` | the user's answer to a card, once. Relayed, it is recorded as the user's, through that session |

The rights are version 1's (``core.job_views``). A refusal is ``{"error": reason}``: 400 (what was sent: the machine, its
input, an answer the open card doesn't have, its note or data), 403 (who), 404, 409 (the state: a card answered or closed
already, a job that has ended, or isn't stuck). Every write is an instance's 403 (JSW-126).
"""

import json
from pathlib import Path

from django.conf import settings
from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from . import json_shape, machine_jobs, xstate_script
from .actors import AUTH, actor_allows, actor_name, actor_of
from .auth_views import CsrfErrorMixin, object_body_response
from .machine_jobs import JobRefused
from .models import JobAttempt, JobBlock, JobMachine, JobTask, MachineJob, Project, Run
from .run_costs import costs_payload
from .usage_limit import paused

TOPIC_MAX = 200


def _refused(exc: JobRefused) -> Response:
    return Response({"error": str(exc)}, status=exc.status)


# --- what is shown --------------------------------------------------------------------------------------------------------


def machine_payload(name: str) -> dict:
    """``machines/<name>/`` as it is now."""
    try:
        machine = machine_jobs.load_machine(name)
    except (xstate_script.MachineError, OSError, UnicodeDecodeError) as exc:
        return {"name": name, "title": name, "input": None, "starts_as": None, "roles": [], "error": str(exc)}
    schema = machine.about["input"]
    return {"name": name, "title": _title(machine), "input": schema, "starts_as": json_shape.defaults(schema),
            "roles": sorted(machine.about["answers"]), "error": ""}


def _title(machine: JobMachine) -> str:
    try:
        return str(json.loads(machine.files["project.json"])["title"]["en"])
    except (KeyError, TypeError, ValueError):
        return machine.name


def _topic(job: MachineJob) -> str:
    """What the job is about: the first text of its input."""
    return next((v for v in job.input.values() if isinstance(v, str)), "")[:TOPIC_MAX]


def _card(job: MachineJob) -> dict | None:
    card = next((b for b in job.blocks.all() if b.kind == "askUser" and b.status == "working"), None)
    return card and {"id": card.pk, "at": card.at, "title": card.input["title"], "answers": card.input["answers"],
                     "takes_data": card.at in job.machine.about["cards"]}


def row(job: MachineJob) -> dict:
    return {"id": job.pk, "project": job.project.slug, "project_name": job.project.name, "machine": job.machine.name,
            "topic": _topic(job), "status": job.status, "at": job.at, "error": job.error, "by": job.by,
            "created": job.created, "finished": job.finished, "steps_taken": job.steps_taken, "card": _card(job)}


def _run(run: Run) -> dict:
    return {"id": run.pk, "status": run.status, "outcome": run.outcome, "error": run.error, "started": run.started,
            "finished": run.finished, "not_before": run.not_before if run.status == "queued" else None,
            "resumes": run.revises_id}


def _attempt(attempt: JobAttempt) -> dict:
    return {"number": attempt.number, "status": attempt.status, "told": attempt.told, "error": attempt.error,
            "runs": [_run(run) for run in sorted(attempt.runs.all(), key=lambda run: run.pk)]}


def _task(task: JobTask) -> dict:
    return {"id": task.pk, "task_id": task.task_id, "role": task.role, "model": task.model, "effort": task.effort,
            "tools": task.tools, "task": task.task, "status": task.status, "answer": task.answer, "error": task.error,
            "attempts": [_attempt(one) for one in sorted(task.attempts.all(), key=lambda one: one.number)]}


def _block(block: JobBlock) -> dict:
    shown = {"id": block.pk, "at": block.at, "kind": block.kind, "status": block.status, "error": block.error,
             "by": block.by, "finished": block.finished}
    if block.kind == "askUser":
        return {**shown, "title": block.input["title"], "show": block.input.get("show"), "answers": block.input["answers"],
                "answer": block.answer}
    return {**shown, "tasks": [_task(task) for task in sorted(block.tasks.all(), key=lambda task: task.position)]}


def detail(job: MachineJob) -> dict:
    job = _jobs().prefetch_related("blocks__tasks__attempts__runs").get(pk=job.pk)
    blocks = sorted(job.blocks.all(), key=lambda block: block.pk)
    runs = list(Run.objects.filter(attempt__task__block__job=job).select_related("revises"))
    known = [cost for run in runs if (cost := costs_payload(run).get("own_cost_usd")) is not None]
    return {**row(job), "input": job.input, "output": job.output, "blocks": [_block(block) for block in blocks],
            "steps": list(job.steps.order_by("number", "pk").values("number", "type", "outcome", "why", "at", "by", "created")),
            "cost_usd": round(sum(known), 6) if known else None, "paused": paused(runs)}


def _jobs():
    return MachineJob.objects.select_related("project", "machine").prefetch_related("blocks").order_by("-pk")


# --- the endpoints --------------------------------------------------------------------------------------------------------


class MachinesView(APIView):
    authentication_classes = AUTH

    def get(self, request):
        root = Path(settings.JSW_MACHINES_ROOT)
        names = sorted(path.parent.name for path in root.glob("*/main.ts")) if root.is_dir() else []
        return Response({"machines": [machine_payload(name) for name in names]})


class MachineJobsView(APIView):
    authentication_classes = AUTH

    def get(self, request):
        jobs = _jobs()
        if request.query_params.get("waiting"):
            jobs = jobs.filter(pk__in=JobBlock.objects.filter(kind="askUser", status="working").values("job"))
        return Response({"jobs": [row(job) for job in jobs]})


class ProjectMachineJobsView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def get(self, request, slug):
        project = get_object_or_404(Project, slug=slug)
        return Response({"jobs": [row(job) for job in _jobs().filter(project=project)]})

    def post(self, request, slug):
        if (denied := actor_allows(request, "plan") or object_body_response(request)) is not None:
            return denied
        project, name = get_object_or_404(Project, slug=slug), request.data.get("machine")
        if not isinstance(name, str) or not name:
            return Response({"error": "machine: which one (GET machines/ lists them)"}, status=400)
        try:
            job = machine_jobs.start_job(project, name, request.data.get("input"), by=actor_name(request))
        except JobRefused as exc:
            return _refused(exc)
        return Response(detail(job), status=201)


class MachineJobView(APIView):
    authentication_classes = AUTH

    def get(self, request, job_id):
        return Response(detail(get_object_or_404(MachineJob, pk=job_id)))


class _JobAction(CsrfErrorMixin, APIView):
    authentication_classes = AUTH
    act = None

    def post(self, request, job_id):
        if (denied := actor_allows(request, "plan") or object_body_response(request)) is not None:
            return denied
        try:
            return Response(detail(type(self).act(get_object_or_404(MachineJob, pk=job_id), by=actor_name(request))))
        except JobRefused as exc:
            return _refused(exc)


class MachineJobCancelView(_JobAction):
    act = machine_jobs.cancel


class MachineJobRetryView(_JobAction):
    act = machine_jobs.retry


class MachineCardAnswerView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def post(self, request, block_id):
        if (denied := actor_allows(request, "plan") or object_body_response(request)) is not None:
            return denied
        actor, body = actor_of(request), request.data
        relayed = body.get("relayed", False)
        if not isinstance(relayed, bool):
            return Response({"error": "relayed must be true or false"}, status=400)
        if actor.kind != "staff" and not relayed:
            return Response({"error": "a job's card is the user's to answer: with relayed, give the answer they gave you"},
                            status=403)
        by = (f"{actor.session.user.get_username()} (relayed by {actor.session.label})" if actor.kind != "staff"
              else actor_name(request))
        card = get_object_or_404(JobBlock.objects.select_related("job"), pk=block_id, kind="askUser")
        try:
            job = machine_jobs.answer_card(card, body.get("answer"), by=by, note=body.get("note") or "", data=body.get("data"),
                                           relayed=relayed and actor.kind != "staff")
        except JobRefused as exc:
            return _refused(exc)
        return Response(detail(job))
