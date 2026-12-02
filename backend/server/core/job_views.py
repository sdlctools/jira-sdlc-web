"""Jobs' API (JSW-62, ``core.jobs``; JSW-63, the kinds, ``core.job_kinds``): what the Jobs section, a project's Jobs
tab, the job page and ``jsw job`` call.

| endpoint | who | what |
| -- | -- | -- |
| ``GET projects/<slug>/jobs/`` | anyone | ``{jobs}``: the project's jobs, newest first |
| ``POST projects/<slug>/jobs/`` ``{kind | prompt, args?, title?, drive?, team?, cwd?, environment?, tools?}`` | staff, the lead (``plan``, JSW-100) (``terminal``: the lead, bound to its conversation, which drives it) | a new job: 201. ``kind``: a kind's name or id, its defaults for what the body leaves out; ``prompt``: the instruction. ``skill`` is refused (JSW-63). ``environment`` (JSW-101): ``main``, ``worktree`` or ``instance`` (the kind's default); ``tools``: the extended boxes, ``shell``, ``web``, ``write``, a dedicated environment's only |
| ``GET jobs/?state=plan_ready`` | anyone | ``{jobs}``: every project's jobs in those states (a comma list; none: every job), with ``project_name``: the Jobs section, Active, the Waiting list's plan cards |
| ``GET jobs/kinds/`` | anyone | ``{kinds, seats, agent_roles, drives, environments, tools, contract}``: every kind with its card and its skill's check, read now |
| ``POST jobs/kinds/`` ``{skill, name?, title?, purpose?, manager_seat?, agent_role?, team?, drive?, args?, environment?}`` | staff, an agent with ``settings`` | add a kind: 201; its skill must be found (its name, title and purpose default to its frontmatter's) |
| ``POST jobs/kinds/check/`` ``{skill, project?}`` | staff, an agent with ``settings`` (JSW-100: it reads any path it is given) | the check of one reference, nothing written (Add kind's preview) |
| ``GET``, ``PATCH``, ``DELETE jobs/kinds/<id>/`` | anyone; staff, an agent with ``settings`` | a kind; edit it; remove it (204: its jobs stay, their ``kind`` nulled) |
| ``GET jobs/<id>/`` | anyone | the job in full (``core.jobs.detail``) |
| ``POST jobs/<id>/plan/`` ``{nodes}`` | the job's plan step (its manager run's token), a terminal job's driver, staff | propose the plan → ``plan_ready`` |
| ``POST jobs/<id>/plan/run/`` ``{edits?}`` | staff, the lead; never the job's own conversation (JSW-100, ``jobs._proposer``: the one that proposed it, whatever its session row or the drive) | the plan card's Run: the plan as run, with the edits → ``running`` |
| ``POST jobs/<id>/plan/revise/`` ``{note}`` | as Run | Revise with a note → ``planning`` |
| ``POST jobs/<id>/agents/`` ``{node, brief?}`` | the job's start step, a terminal job's driver, staff | a node's agent: 201, the run |
| ``POST jobs/<id>/report/`` ``{text, path?}`` | the job's report step, a terminal job's driver, staff | the report, kept by the app (JSW-101); with ``path``, a file in the notes folder, linked and copied |
| ``POST jobs/<id>/environment/wipe/`` | staff; the lead only under its away grant's Wipe box or the user's wipe grant (JSW-101: never another agent, never a job's run) | Wipe an ended job's dedicated environment (JSW-101): its instance torn down, its worktree and branch removed (an instance op ``wipe``), refused while it holds uncommitted or unpushed work |
| ``POST jobs/<id>/cancel/``, ``…/retry/`` | staff, the lead (``plan``, JSW-100), a terminal job's driver only when it is the lead; a job's run's cancel (``runs/<id>/cancel/``) too | cancel the job and its live runs; carry a stopped job on |
| ``POST jobs/<id>/take-over/`` | staff | the app drives a terminal job on, once its conversation has gone quiet |
| ``POST jobs/<id>/resume/`` | as cancel | Resume now on a paused job (JSW-65, ``jobs.resume_job``): the user's word that the usage window is open; its held nodes released, a limit-stopped node's session resumed |

A refusal is ``{"error": reason}``: 400 (the body), 403 (who), 404, 409 (the job's state). Every write is an
instance's 403 (``{"error", "reason": "instance"}``, JSW-29) unless the job's project is its own: a job runs there.
"""

from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from . import job_kinds, jobs
from .actors import AUTH, actor_allows, actor_name, actor_of, signed_in
from .auth_views import CsrfErrorMixin, object_body_response
from .models import Job, JobKind, Project


def _refused(exc: Exception) -> Response:
    return Response({"error": str(exc)}, status=getattr(exc, "status", 400))


def _job(job_id) -> Job:
    return get_object_or_404(Job.objects.select_related("project", "team", "driver", "kind", "env"), pk=job_id)


class ProjectJobsView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def get(self, request, slug):
        return Response(jobs.listing(get_object_or_404(Project, slug=slug)))

    def post(self, request, slug):
        if (denied := actor_allows(request, "plan") or object_body_response(request)) is not None:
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


class JobResumeView(_JobAction):
    verb = "resume"

    def act(self, job, data, by):
        if data.get("now", True) is not True:
            raise jobs.JobRefused("now: a job resumes now (the runs' own Resume waits for the reset)")
        return jobs.detail(jobs.resume_job(job, by=by))


def wipe_denied(request, job: Job) -> Response | None:
    """None when the request's actor may wipe ``job``'s environment (``jobs.refusal``'s ``wipe_environment``), else
    the 403. A lead let through by its away Wipe box has the use recorded (``actor_allows``)."""
    actor = actor_of(request)
    if reason := jobs.refusal(actor, job, "wipe_environment"):
        return Response({"error": reason}, status=403)
    return None if actor.kind == "staff" else actor_allows(request, "wipe", project=job.project)


class JobWipeEnvironmentView(_JobAction):
    verb = "wipe_environment"

    def post(self, request, job_id):
        if (denied := signed_in(request) or object_body_response(request)) is not None:
            return denied
        job = _job(job_id)
        if (denied := wipe_denied(request, job)) is not None:
            return denied
        jobs.guard(job.project)
        try:
            jobs.wipe_environment(job, by=actor_name(request))
        except jobs.JobRefused as exc:
            return _refused(exc)
        job.refresh_from_db()
        return Response(jobs.detail(job))


class JobTakeOverView(_JobAction):
    verb = "take_over"

    def act(self, job, data, by):
        return jobs.detail(jobs.take_over(job, by=by))


# --- the kinds (JSW-63) ---------------------------------------------------------------------------------------------------


class JobKindsView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def get(self, request):
        return Response(job_kinds.listing())

    def post(self, request):
        if (denied := actor_allows(request, "settings") or object_body_response(request)) is not None:
            return denied
        try:
            kind = job_kinds.create_kind(request.data, by=actor_name(request))
        except job_kinds.KindRefused as exc:
            return _refused(exc)
        return Response(job_kinds.payload(kind), status=201)


class JobKindCheckView(CsrfErrorMixin, APIView):
    """One reference checked, nothing written: what Add kind shows before it adds."""

    authentication_classes = AUTH

    def post(self, request):
        if (denied := actor_allows(request, "settings") or object_body_response(request)) is not None:
            return denied
        slug = request.data.get("project")
        project = get_object_or_404(Project, slug=slug) if isinstance(slug, str) and slug else None
        try:
            return Response(job_kinds.check(request.data.get("skill"), project))
        except job_kinds.KindRefused as exc:
            return _refused(exc)


class JobKindView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def get(self, request, kind_id):
        return Response(job_kinds.payload(get_object_or_404(JobKind.objects.select_related("team"), pk=kind_id)))

    def patch(self, request, kind_id):
        if (denied := actor_allows(request, "settings") or object_body_response(request)) is not None:
            return denied
        kind = get_object_or_404(JobKind, pk=kind_id)
        try:
            kind = job_kinds.update_kind(kind, request.data, by=actor_name(request))
        except job_kinds.KindRefused as exc:
            return _refused(exc)
        return Response(job_kinds.payload(JobKind.objects.select_related("team").get(pk=kind.pk)))

    def delete(self, request, kind_id):
        if (denied := actor_allows(request, "settings")) is not None:
            return denied
        job_kinds.remove_kind(get_object_or_404(JobKind, pk=kind_id), by=actor_name(request))
        return Response(status=204)
