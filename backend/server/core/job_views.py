"""Jobs' API (JSW-62, ``core.jobs``): what the Jobs tab, the job page and ``jsw job`` call.

| endpoint | who | what |
| -- | -- | -- |
| ``GET projects/<slug>/jobs/`` | anyone | ``{jobs}``: the project's jobs, newest first |
| ``POST projects/<slug>/jobs/`` ``{skill, args?, title?, drive?, team?, cwd?}`` | staff, an agent with ``run`` (``terminal``: an agent session bound to its conversation, which drives it) | a new job: 201 |
| ``GET jobs/?state=plan_ready`` | anyone | ``{jobs}``: every project's jobs in those states (a comma list; the Waiting list's plan cards) |
| ``GET jobs/<id>/`` | anyone | the job in full (``core.jobs.detail``) |
| ``POST jobs/<id>/plan/`` ``{nodes}`` | the job's plan step (its manager run's token), a terminal job's driver, staff | propose the plan → ``plan_ready`` |
| ``POST jobs/<id>/plan/run/`` ``{edits?}`` | staff, the lead; a terminal job's driver | the plan card's Run: the plan as run, with the edits → ``running`` |
| ``POST jobs/<id>/plan/revise/`` ``{note}`` | as Run | Revise with a note → ``planning`` |
| ``POST jobs/<id>/agents/`` ``{node, brief?}`` | the job's start step, a terminal job's driver, staff | a node's agent: 201, the run |
| ``POST jobs/<id>/report/`` ``{path, text}`` | the job's report step, a terminal job's driver, staff | the report: linked, copied |
| ``POST jobs/<id>/cancel/``, ``…/retry/`` | staff, an agent with ``run``; a terminal job's driver | cancel the job and its live runs; carry a stopped job on |
| ``POST jobs/<id>/take-over/`` | staff | the app drives a terminal job on, once its conversation has gone quiet |

A refusal is ``{"error": reason}``: 400 (the body), 403 (who), 404, 409 (the job's state). Every write is an
instance's 403 (``{"error", "reason": "instance"}``, JSW-29) unless the job's project is its own: a job runs there.
"""

from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from . import jobs
from .actors import AUTH, actor_allows, actor_name, actor_of, signed_in
from .auth_views import CsrfErrorMixin, object_body_response
from .models import Job, Project


def _refused(exc: Exception) -> Response:
    return Response({"error": str(exc)}, status=getattr(exc, "status", 400))


def _job(job_id) -> Job:
    return get_object_or_404(Job.objects.select_related("project", "team", "driver"), pk=job_id)


class ProjectJobsView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def get(self, request, slug):
        return Response(jobs.listing(get_object_or_404(Project, slug=slug)))

    def post(self, request, slug):
        if (denied := actor_allows(request, "run") or object_body_response(request)) is not None:
            return denied
        project = get_object_or_404(Project, slug=slug)
        jobs.guard(project)  # an instance's 403 (JSW-29): a job runs in the project's checkout
        try:
            job = jobs.start_job(project, request.data, by=actor_name(request), actor=actor_of(request))
        except jobs.JobRefused as exc:
            return _refused(exc)
        return Response(jobs.detail(job), status=201)


class JobsView(APIView):
    authentication_classes = AUTH

    def get(self, request):
        states = [s for s in (request.query_params.get("state") or "").split(",") if s]
        unknown = sorted(set(states) - {s for s, _ in Job.STATES})
        if unknown:
            return Response({"error": f"state: no state {', '.join(unknown)}"}, status=400)
        return Response(jobs.across(states))


class JobView(APIView):
    authentication_classes = AUTH

    def get(self, request, job_id):
        return Response(jobs.detail(_job(job_id)))


class _JobAction(CsrfErrorMixin, APIView):
    """A write on a job: the actor's check (``core.jobs.refusal``), the body's, then ``act``."""

    authentication_classes = AUTH
    verb = ""
    status = 200

    def act(self, job: Job, data: dict, by: str):
        raise NotImplementedError

    def post(self, request, job_id):
        if (denied := signed_in(request) or object_body_response(request)) is not None:
            return denied
        job = _job(job_id)
        if reason := jobs.refusal(actor_of(request), job, self.verb):
            return Response({"error": reason}, status=403)
        jobs.guard(job.project)  # an instance's 403 (JSW-29), before anything is written
        try:
            result = self.act(job, request.data, actor_name(request))
        except jobs.JobRefused as exc:
            return _refused(exc)
        return Response(result, status=self.status)


class JobProposeView(_JobAction):
    verb = "propose"

    def act(self, job, data, by):
        return jobs.detail(jobs.propose(job, data.get("nodes"), by=by))


class JobRunPlanView(_JobAction):
    verb = "run_plan"

    def act(self, job, data, by):
        return jobs.detail(jobs.run_plan(job, data.get("edits"), by=by))


class JobReviseView(_JobAction):
    verb = "revise"

    def act(self, job, data, by):
        return jobs.detail(jobs.revise_plan(job, data.get("note"), by=by))


class JobAgentsView(_JobAction):
    verb = "agent"
    status = 201

    def act(self, job, data, by):
        from .setup_runs import payload

        node = data.get("node")
        if not isinstance(node, str) or not node:
            raise jobs.JobRefused("node: the plan's node id")
        run = jobs.start_agent(job, node, by=by, brief=data.get("brief"))
        return {**payload(run), "job_node": run.job_node, "role": run.role}


class JobReportView(_JobAction):
    verb = "report"

    def act(self, job, data, by):
        return jobs.detail(jobs.hand_report(job, data.get("path"), data.get("text"), by=by))


class JobCancelView(_JobAction):
    verb = "cancel"

    def act(self, job, data, by):
        return jobs.detail(jobs.cancel(job, by=by))


class JobRetryView(_JobAction):
    verb = "retry"

    def act(self, job, data, by):
        return jobs.detail(jobs.retry(job, by=by))


class JobTakeOverView(_JobAction):
    verb = "take_over"

    def act(self, job, data, by):
        return jobs.detail(jobs.take_over(job, by=by))
