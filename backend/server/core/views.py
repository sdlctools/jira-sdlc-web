r"""The read API. Reads are open (the stack binds to 127.0.0.1); every write asks the actor model
(``core.actors.actor_allows``, JSW-41): "staff" below is a staff session, or an agent's token with the scope named in
its docstring's table (``run``, ``sync``, ``command``, ``plan``, ``merge`` by policy; the Merge button's landing, the
merge screen, grants, tool rules, profiles and an issue's approval stay the user's). Onboarding's are in ``setup_views``.

| endpoint | who | what |
| -- | -- | -- |
| ``GET projects/<slug>/instances/`` | anyone | the issue worktrees' instances as last read, and whether a refresh is waiting (slice 5a) |
| ``POST projects/<slug>/instances/`` | staff | read them again now (git first): 202, or 200 when a refresh is already waiting |
| ``POST projects/<slug>/instances/<id>/ops/`` ``{action, confirm?, anyway?}`` | staff | start, stop, tear down or wipe (slice 5b): 201 with the op, 409 with the reason it can't now; a playground's wipe (its Discard, JSW-122) needs ``confirm: true``, else 409 saying what it loses |
| ``GET/POST projects/<slug>/playgrounds/`` ``{name}`` | anyone / staff | the project's live playgrounds (JSW-122, ``core.playgrounds``); New playground: its row and its make queued (``repos.sh playground <name>``, then ``./stack start``): 201 with the instance, 409 with the reason |
| ``GET/POST projects/<slug>/instances/<id>/convert/`` ``{note?, profile?, anyway?}`` | anyone / staff (``plan``) | a playground's Convert to issue (JSW-123, ``core.convert``): its convert runs (``latest``, ``history``); queue one, the assigner's playground mode in its worktree (``note``: the session's requests, context for the issue): 201 with the run, 400 with the reason |
| ``GET/POST playgrounds/<id>/chat/`` ``?chat=<id>`` / ``{message, chat?, fresh?, profile?, subagents?, anyway?, little_room?}`` | anyone / ``run`` | a playground's chats (JSW-124, ``core.playground_chat``): the turns, oldest first, of every chat or of one (``?chat=<id>``, ``?chat=latest``; 404 for an unknown one), each a run with its ``chat``, ``message``, ``files`` (its pictures, backlog 917) and ``reply``; ``resume`` (the session the next message resumes: its id, turns, context and window; null when there is none); ``chats``, each one's line (backlog 930), and ``default_profile``, what a new one runs on; ``held_by`` (a Convert to issue holding its worktree, else null), and ``refusal`` (why no message can be sent now, "" when one can); a message: the next turn queued in its worktree, in ``chat``, in a new one with ``fresh: true`` (backlog 688), else in the last one, on ``profile`` from then on when given (backlog 934), its subagents on ``subagents`` (a profile, or ``"same"``: as the chat): 201 with the turn, 409 with the reason; with pictures, as ``multipart/form-data`` (the same fields, ``images`` parts). Kept, read only, after Convert to issue |
| ``GET playgrounds/<id>/chat/files/<file>/`` | anyone | a picture sent in that chat (backlog 917, ``core.files``), with its checked type; else 404 |
| ``GET/POST playgrounds/<id>/agents/`` ``{agent, session?}``, ``GET playgrounds/<id>/agents/<agent>/`` ``?session=&after=`` | anyone / ``run`` | a playground's subagents (``core.playground_agents``): its chats' and the leads' linked ones, by caller and message, what they cost; link a lead's; one's conversation |
| ``GET projects/<slug>/instances/<id>/changes/`` | anyone | what its worktree changed per repo, ``repos.sh diff`` read now (a playground's page, its Discard's confirm): ``{repos, error, lost}`` |
| ``GET projects/<slug>/instances/<id>/ops/<op>/log/`` | anyone | the op's log as scrubbed on disk (its last 64 KiB) |
| ``GET/POST projects/<slug>/instances/<id>/runs/`` ``{note?, kind?, profile?}`` | anyone / staff | an instance's executor runs (``?kind=reviewer``: its reviewer runs); run the executor, or the reviewer, in its worktree (slices 6a, 6c): 201, or 400 with the reason |
| ``GET projects/<slug>/instances/<id>/merge-check/`` | anyone | before a Merge (JSW-21): the reviewer's verdict, the machine's state (``repos.sh next``, read now), each open PR's checks, sensitive paths and size, read live from GitHub |
| ``GET/POST projects/<slug>/instances/<id>/landings/`` | anyone / staff | the issue's landings; queue one (Merge): 201, or 409 with the reason it can't now |
| ``POST projects/<slug>/landings/<id>/cancel/`` | staff | cancel a queued or paused landing: 200, or 409 once it has started |
| ``POST projects/<slug>/instances/<id>/resolution/`` ``{action: "agent" \| "review", for_issue?}`` | staff | the merge-conflict card (JSW-33): let the agent resolve the pause (``for_issue``: and set the issue's grant), or review a resolution that wasn't approved again: 201 with the card, 409 with the reason |
| ``GET/POST projects/<slug>/grants/`` ``?issue=<KEY>`` / ``{scope, level, issue_key?, allow, expires_at?}`` | anyone / staff | the project's grants (and the issue's), what resolves, the history; set one (JSW-33): 201, 400 with the reason |
| ``POST projects/<slug>/grants/<id>/clear/`` | staff | clear a grant (kept for the record): 200, or 409 when it was cleared already |
| ``GET/POST projects/<slug>/tool-rules/`` ``?issue=<KEY>`` / ``{rule, level, issue_key?, allow}`` | anyone / staff | the tools its runs may use beyond the fixed ones (JSW-38): the project's rules, the issue's, what is in force, the history; set one: 201, 400 with the reason |
| ``POST projects/<slug>/tool-rules/<id>/clear/`` | staff | clear a rule (kept for the record): 200, or 409 when it was cleared already |
| ``GET/POST projects/<slug>/run-limits/`` / ``{kind, minutes}`` or ``{kind, tokens}`` | anyone / staff | its runs' two limits per kind (``core.run_limits``): ``time``, after how many minutes one notice is given (``value`` null: none), and ``context``, how many tokens a conversation may hold; each with its default, the project's row and what is in force; the ranges, the history; set one (whole minutes, 5 to 1,440, or null; or whole tokens, 100,000 to 5,000,000): 201, 400 with the reason |
| ``POST projects/<slug>/run-limits/<kind>/clear/`` ``{what?}`` | staff | clear a kind's limit (``what``: ``time``, the default, or ``context``), back to its default (kept for the record): 200, 409 when it has none, 400 for an unknown kind |
| ``GET/POST projects/<slug>/assigner/`` ``{request, profile?}`` | anyone / staff | the project's assigner runs; plan a request into issues and worktrees (slice 6b): 201, or 400 with the reason |
| ``GET projects/<slug>/issues/<KEY>/review/`` | anyone | an issue an assigner run created, read live from Jira: its summary, its description as Markdown, its approval (JSW-17) |
| ``PATCH projects/<slug>/issues/<KEY>/review/`` ``{summary?, description?, base}`` | staff | write what changed to Jira: the issue as Jira then holds it; 409 when Jira changed since ``base`` |
| ``POST projects/<slug>/issues/<KEY>/review/approve/`` | staff | post the approval comment (information only: it gates nothing): 201, or 200 when approved already |
| ``POST issues/<KEY>/merge/`` ``{instance?}`` | an agent with ``merge`` / staff | merge by policy (JSW-44, ``core.merge_policy``): an agent's merge under the project's setting, every condition checked, then the landing queued: 201 with the landing, 409 naming the condition that failed (404 without a live worktree); a staff session's is its Merge button's |
| ``GET issues/<KEY>/work/`` ``?instance=<id>`` | anyone | an issue's work in one read (JSW-23): the issue, its project, its instances, its runs by kind (by key, with or without an instance), its landings and conversations; only the instance shown (the newest, or ``instance``) reads git |
| ``GET active/`` | anyone | every project's issues in flight, grouped: waiting on you, running, the rest (JSW-23); ``playgrounds``: every project's live playgrounds (JSW-122) |
| ``GET projects/<slug>/timeline/`` ``?issue=&kinds=&station=&order=&limit=&offset=`` | anyone | the project's timeline (JSW-48, ``core.timeline``): every recorded step of its issues, newest first, filtered and paged (``count``, ``next``, ``results``), with what the filters can pick |
| ``GET issues/<KEY>/timeline/`` (the same parameters) | anyone | one issue's timeline: the same entries, of that issue |
| ``GET resources/`` | anyone | every project's resources.conf and the plugin's check of it, with its claimed N's ports (slice 5c) |
| ``POST resources/`` | staff | read every project with a resources.conf again (its instances, then its check) |
"""

import time
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404
from django.views import View
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Commit, Conversation, Grant, Instance, InstanceOp, JiraIssue, Landing, Project, ToolRule
from .overview import load_overview
from .setup_views import ProjectSetupActions
from .backlog_views import ProjectBacklogActions, ProjectIdeaActions
from .auth_views import CsrfErrorMixin
from .actors import AUTH, actor_allows, actor_name, actor_of, agent_session_of
from .instance_ops import OpRefused, op_payload, queue_op, read_log
from .instances import has_stack, refreshing, request_refresh
from .landing import LandingRefused, cancel_landing, landing_payload, merge_check, queue_landing
from . import conflicts, events, grants, merge_policy, merge_screen, resolutions, run_limits, timeline, tool_rules
from .issue_work import active_issues, issue_work, project_of
from .issue_review import ReviewError, approve, read_issue, reviewable_keys, save_edits
from .resources import clash_rows, conf_path, workspace_payload
from . import profiles
from .setup_runs import RunRefused, assigner_runs, instance_runs, queue_assigner, queue_executor
from .setup_runs import payload as run_payload
from .stream_views import _token_refusal
from .transcript import file_transcript
from .serializers import (
    BranchSerializer,
    CommitSerializer,
    ConversationSerializer,
    EventSerializer,
    InstanceSerializer,
    JiraIssueSerializer,
    KeptInstanceSerializer,
    ProjectSerializer,
    WorktreeSerializer,
    kept_instances,
    machine_payload,
)


def timeline_response(request, project, issue: str | None = None) -> Response:
    """A timeline read (``core.timeline.read``), paged as every list (``limit``, ``offset``: ``count``, ``next``,
    ``previous``, ``results``), with the filters' choices beside them."""
    try:
        found = timeline.read(project, request.query_params, issue=issue)
    except timeline.BadTimelineFilter as exc:
        raise ValidationError({exc.field: str(exc)}) from None
    pager = LimitOffsetPagination()
    page = pager.paginate_queryset(found.pop("results"), request)
    response = pager.get_paginated_response(page)
    response.data.update({"project": project.slug, "issue": issue, **found})
    return response


class ProjectViewSet(CsrfErrorMixin, ProjectSetupActions, ProjectBacklogActions, ProjectIdeaActions,
                     viewsets.ReadOnlyModelViewSet):
    queryset = Project.objects.all().order_by("slug")
    serializer_class = ProjectSerializer
    lookup_field = "slug"
    # Any slug without a slash: the viewer import kept its own (talking-head.dev), and DRF's
    # default ([^/.]+) would turn every URL of such a project into a 404 (JSW-9).
    lookup_value_regex = r"[^/]+"
    pagination_class = None

    @action(detail=True)
    def branches(self, request, slug=None):
        project = self.get_object()
        return Response(BranchSerializer(project.branches.all(), many=True).data)

    @action(detail=True)
    def worktrees(self, request, slug=None):
        project = self.get_object()
        return Response(WorktreeSerializer(project.worktrees.all(), many=True).data)

    @action(detail=True, methods=["get", "post"], authentication_classes=AUTH)
    def instances(self, request, slug=None):
        project = self.get_object()
        status = 200
        if request.method == "POST":
            if (refused := actor_allows(request, "sync")) is not None:
                return refused
            status = 202 if request_refresh(project, by=actor_name(request)) else 200
        return Response({
            "has_stack": has_stack(project.repo_path),
            "synced_at": project.instances_synced_at,
            "requested_at": project.instances_requested_at,
            "refreshing": refreshing(project),
            # The plugin's resource check's FAIL rows (slice 5c): a clash with another project, or the host.
            "resource_clashes": clash_rows(project),
            # The project's latest assigner run (slice 6b): it plans the work these worktrees are for.
            "assigner": assigner_runs(project)["latest"],
            # The issues its assigner runs created, each with a review screen (JSW-17).
            "reviewable": reviewable_keys(project),
            # The live rows in full; the wiped and gone ones (JSW-26) with their own fields only, so the poll's cost
            # doesn't grow with them: a row's record is read when it is opened (``instances/<id>/``).
            "instances": InstanceSerializer(project.instances.exclude(state__in=Instance.RETIRED), many=True).data,
            "kept": KeptInstanceSerializer(kept_instances(project), many=True).data,
        }, status=status)

    @action(detail=True, methods=["get"])
    def timeline(self, request, slug=None):
        """The project's timeline (JSW-48): its issues' every recorded step, newest first."""
        return timeline_response(request, self.get_object())

    @action(detail=True, methods=["get"], url_path=r"instances/(?P<instance_id>[0-9]+)")
    def instance_detail(self, request, slug=None, instance_id=None):
        """One instance in full: a kept row's record (its ops, runs and landing) when it is opened (JSW-26)."""
        instance = get_object_or_404(Instance, project=self.get_object(), pk=instance_id)
        return Response(InstanceSerializer(instance).data)

    @action(detail=True, methods=["post"], url_path=r"instances/(?P<instance_id>[0-9]+)/ops",
            authentication_classes=AUTH)
    def instance_ops(self, request, slug=None, instance_id=None):
        project = self.get_object()
        if not isinstance(request.data, dict) or not isinstance(request.data.get("action"), str):
            if (refused := actor_allows(request, "command")) is not None:
                return refused
            return Response({"error": "body must be {\"action\": \"start\" | \"stop\" | \"teardown\" | \"wipe\"}"}, status=400)
        instance = get_object_or_404(Instance, project=project, pk=instance_id)
        if request.data["action"] == "make":  # JSW-101: a job's environment is made by its job, at its start
            return Response({"error": "a job's environment is made by its job (its start, or Retry), a playground by "
                                      "New playground"}, status=400)
        if instance.kind == "job" and request.data["action"] == "wipe":  # JSW-101: the job's rule, wherever it's asked
            from .job_views import wipe_denied
            from .models import Job

            job = Job.objects.filter(env=instance).first()
            if job is not None and (denied := wipe_denied(request, job)) is not None:
                return denied
            try:
                op = queue_op(instance, "wipe", by=actor_name(request))
            except OpRefused as exc:
                return Response({"error": str(exc)}, status=409)
            return Response(op_payload(op), status=201)
        if instance.kind == "playground" and request.data["action"] == "wipe" and request.data.get("confirm") is not True:
            # JSW-122: its Discard runs no remove-check (nothing of it is pushed): the asker confirms what goes. Asked
            # before the actor's check, which records a lead's away use (nothing is used by a Discard not confirmed).
            from .playgrounds import LOSES, name_of

            return Response({"error": f"a playground's discard removes {LOSES.format(name=name_of(instance))}: read "
                                      f"what goes (changes/), then ask again with confirm: true"}, status=409)
        scope = "wipe" if request.data["action"] == "wipe" else "command"
        if (refused := actor_allows(request, scope, instance.issue_key, project=project)) is not None:
            return refused
        try:
            op = queue_op(instance, request.data["action"], by=actor_name(request),
                          anyway=request.data.get("anyway") is True)
        except OpRefused as exc:
            return Response({"error": str(exc)}, status=409)
        return Response(op_payload(op), status=201)

    @action(detail=True, methods=["get", "post"], authentication_classes=AUTH)
    def playgrounds(self, request, slug=None):
        """The project's live playgrounds; New playground (JSW-122): a name, its make queued."""
        from . import playgrounds

        project = self.get_object()
        if request.method == "GET":
            return Response({"playgrounds": [playgrounds.brief(row) for row in project.instances.filter(
                kind="playground").exclude(state__in=Instance.RETIRED).order_by("-created", "-pk")]})
        if (refused := actor_allows(request, "command", project=project)) is not None:
            return refused
        if not isinstance(request.data, dict):
            return Response({"error": "body must be {\"name\": \"<name>\"}"}, status=400)
        try:
            instance = playgrounds.new(project, request.data.get("name"), by=actor_name(request))
        except playgrounds.PlaygroundRefused as exc:
            return Response({"error": str(exc)}, status=409)
        return Response(InstanceSerializer(instance).data, status=201)

    @action(detail=True, methods=["get", "post"], url_path=r"instances/(?P<instance_id>[0-9]+)/convert",
            authentication_classes=AUTH)
    def instance_convert(self, request, slug=None, instance_id=None):
        """Convert to issue (JSW-123): a playground's convert runs; queue one (it creates a Jira issue: ``plan``)."""
        from . import convert

        project = self.get_object()
        instance = get_object_or_404(Instance, project=project, pk=instance_id)
        if request.method == "GET":
            return Response(convert.latest(instance))
        if (refused := actor_allows(request, "plan")) is not None:
            return refused
        if not isinstance(request.data, dict):
            return Response({"error": "body must be an object"}, status=400)
        try:
            run = convert.queue_convert(instance, by=actor_name(request), note=str(request.data.get("note") or ""),
                                        profile=profiles.pick(request.data.get("profile")),
                                        agent=agent_session_of(request), anyway=request.data.get("anyway") is True)
        except (RunRefused, profiles.ProfileRefused) as exc:
            return Response({"error": str(exc)}, status=400)
        return Response(run_payload(run), status=201)

    @action(detail=True, methods=["get"], url_path=r"instances/(?P<instance_id>[0-9]+)/changes")
    def instance_changes(self, request, slug=None, instance_id=None):
        """What its worktree changed per repo (JSW-122): ``repos.sh diff``, read now; a playground's ``lost`` too."""
        from .playgrounds import changes

        instance = get_object_or_404(Instance, project=self.get_object(), pk=instance_id)
        return Response(changes(instance))

    @action(detail=True, methods=["get", "post"], authentication_classes=AUTH)
    def assigner(self, request, slug=None):
        project = self.get_object()
        if request.method == "GET":
            return Response(assigner_runs(project))
        if (refused := actor_allows(request, "plan")) is not None:
            return refused
        if not isinstance(request.data, dict):
            return Response({"error": "body must be an object"}, status=400)
        try:
            run = queue_assigner(project, by=actor_name(request), request=str(request.data.get("request") or ""),
                                 profile=profiles.pick(request.data.get("profile")), agent=agent_session_of(request))
        except (RunRefused, profiles.ProfileRefused) as exc:
            return Response({"error": str(exc)}, status=400)
        return Response(run_payload(run), status=201)

    @action(detail=True, methods=["get", "post"], url_path=r"instances/(?P<instance_id>[0-9]+)/runs",
            authentication_classes=AUTH)
    def instance_runs(self, request, slug=None, instance_id=None):
        project = self.get_object()
        instance = get_object_or_404(Instance, project=project, pk=instance_id)
        if request.method == "GET":
            return Response(instance_runs(instance, request.query_params.get("kind") or "executor"))
        if (refused := actor_allows(request, "run", instance.issue_key)) is not None:
            return refused
        if not isinstance(request.data, dict):
            return Response({"error": "body must be an object"}, status=400)
        try:
            run = queue_executor(instance, by=actor_name(request), note=str(request.data.get("note") or ""),
                                 kind=str(request.data.get("kind") or "executor"),
                                 profile=profiles.pick(request.data.get("profile")), agent=agent_session_of(request))
        except (RunRefused, profiles.ProfileRefused) as exc:
            return Response({"error": str(exc)}, status=400)
        return Response(run_payload(run), status=201)

    @action(detail=True, methods=["get", "patch"], url_path=r"issues/(?P<key>[^/]+)/review",
            authentication_classes=AUTH)
    def issue_review(self, request, slug=None, key=None):
        project = self.get_object()
        try:
            if request.method == "GET":
                return Response(read_issue(project, key))
            if (refused := actor_allows(request, "plan", key)) is not None:
                return refused
            if not isinstance(request.data, dict):
                return Response({"error": "body must be an object"}, status=400)
            return Response(save_edits(project, key, request.data, by=actor_name(request)))
        except ReviewError as exc:
            return Response({"error": str(exc), "reason": exc.reason}, status=exc.status)

    @action(detail=True, methods=["post"], url_path=r"issues/(?P<key>[^/]+)/review/approve",
            authentication_classes=AUTH)
    def issue_approve(self, request, slug=None, key=None):
        project = self.get_object()
        if (refused := actor_allows(request, "approve", key)) is not None:
            return refused
        try:
            issue, posted = approve(project, key, by=actor_name(request))
        except ReviewError as exc:
            return Response({"error": str(exc), "reason": exc.reason}, status=exc.status)
        return Response(issue, status=201 if posted else 200)

    @action(detail=True, methods=["get"], url_path=r"instances/(?P<instance_id>[0-9]+)/merge-check")
    def instance_merge_check(self, request, slug=None, instance_id=None):
        instance = get_object_or_404(Instance, project=self.get_object(), pk=instance_id)
        return Response(merge_check(instance))

    @action(detail=True, methods=["post"], url_path=r"instances/(?P<instance_id>[0-9]+)/conflicts/refresh",
            authentication_classes=AUTH)
    def instance_conflicts_refresh(self, request, slug=None, instance_id=None):
        """The merge-conflict card's Refresh (staff, JSW-32): ``repos.sh conflicts`` and the story machine (``repos.sh
        next``), read again now for this worktree; a machine that no longer reads ``conflict`` lifts the pause. Not the
        Behind Refresh (an executor run). ``machine``: its answer as kept (JSW-93: ``gate`` before)."""
        project = self.get_object()
        instance = get_object_or_404(Instance, project=project, pk=instance_id)
        if (refused := actor_allows(request, "sync", instance.issue_key)) is not None:
            return refused
        try:
            instance = conflicts.refresh(instance)
        except LandingRefused as exc:
            return Response({"error": str(exc)}, status=409)
        return Response({"merge": conflicts.summary(instance), "machine": machine_payload(instance)})

    @action(detail=True, methods=["post"], url_path=r"instances/(?P<instance_id>[0-9]+)/resolution",
            authentication_classes=AUTH)
    def instance_resolution(self, request, slug=None, instance_id=None):
        """The merge-conflict card's question (staff, JSW-33): ``agent`` lets the agent resolve the pause (the executor
        in resolve mode; ``for_issue`` also sets the issue's grant), ``review`` reviews a resolution that wasn't
        approved again. "Resolve it myself" is the worktree and Refresh: no call of its own."""
        project = self.get_object()
        instance = get_object_or_404(Instance, project=project, pk=instance_id)
        body = request.data if isinstance(request.data, dict) else {}
        if (refused := actor_allows(request, "run", instance.issue_key)) is not None:
            return refused
        # ``for_issue`` also sets the issue's grant: a grant is the user's.
        if body.get("for_issue") is True and (refused := actor_allows(request, "grant")) is not None:
            return refused
        by = actor_name(request)
        try:
            if body.get("action") == "agent":
                resolutions.start(instance, by=by, for_issue=body.get("for_issue") is True)
            elif body.get("action") == "review":
                resolutions.review_again(instance, by=by)
            else:
                return Response({"error": "body must be {\"action\": \"agent\" | \"review\", \"for_issue\"?: bool}"},
                                status=400)
        except (resolutions.ResolutionRefused, grants.GrantRefused) as exc:
            return Response({"error": str(exc)}, status=409)
        instance.refresh_from_db()
        return Response({"merge": conflicts.summary(instance)}, status=201)

    @action(detail=True, methods=["get", "post"], url_path=r"instances/(?P<instance_id>[0-9]+)/merge-screen",
            authentication_classes=AUTH)
    def instance_merge_screen(self, request, slug=None, instance_id=None):
        """The three-way merge screen (JSW-34): GET its state (the open session, each repo's conflicted files); POST
        (staff) ``{"action": "open" | "again" | "save" | "abandon"}``: open starts the merge in the worktree (or
        carries on the open one), save commits and pushes it, then reads the machine (``repos.sh next``), abandon aborts it. 409 says why
        not."""
        project = self.get_object()
        instance = get_object_or_404(Instance, project=project, pk=instance_id)
        if request.method == "GET":
            return Response(merge_screen.state(instance))
        if (refused := actor_allows(request, "merge-screen", instance.issue_key)) is not None:
            return refused
        body = request.data if isinstance(request.data, dict) else {}
        by, act = actor_name(request), body.get("action")
        calls = {"open": lambda: merge_screen.open_screen(instance, by=by),
                 "again": lambda: merge_screen.open_screen(instance, by=by, again=True),
                 "save": lambda: merge_screen.save(instance, by=by),
                 "abandon": lambda: merge_screen.abandon(instance, by=by)}
        if act not in calls:
            return Response({"error": 'body must be {"action": "open" | "again" | "save" | "abandon"}'}, status=400)
        try:
            return Response(calls[act]())
        except (merge_screen.MergeRefused, merge_screen.MergeFailed) as exc:
            return Response({"error": str(exc), "state": merge_screen.state(instance)}, status=409)

    @action(detail=True, methods=["get", "post"], url_path=r"instances/(?P<instance_id>[0-9]+)/merge-screen/file",
            authentication_classes=AUTH)
    def instance_merge_screen_file(self, request, slug=None, instance_id=None):
        """One conflicted file of the screen's merge (JSW-34): GET ``?repo=&path=`` its stages (base, ours, theirs) and
        the result as the worktree has it; POST (staff) ``{"repo", "path", "text"}`` writes the result and stages it."""
        project = self.get_object()
        instance = get_object_or_404(Instance, project=project, pk=instance_id)
        try:
            if request.method == "GET":
                return Response(merge_screen.read_file(instance, str(request.query_params.get("repo") or "."),
                                                       str(request.query_params.get("path") or "")))
            if (refused := actor_allows(request, "merge-screen", instance.issue_key)) is not None:
                return refused
            body = request.data if isinstance(request.data, dict) else {}
            return Response(merge_screen.write_file(instance, str(body.get("repo") or "."), str(body.get("path") or ""),
                                                    body.get("text"), by=actor_name(request)))
        except (merge_screen.MergeRefused, merge_screen.MergeFailed) as exc:
            return Response({"error": str(exc)}, status=409)

    @action(detail=True, methods=["get", "post"], authentication_classes=AUTH)
    def grants(self, request, slug=None):
        project = self.get_object()
        if request.method == "GET":
            return Response(grants.grants_payload(project, str(request.query_params.get("issue") or "")))
        if (refused := actor_allows(request, "grant")) is not None:
            return refused
        body = request.data if isinstance(request.data, dict) else {}
        try:
            grant = grants.set_grant(project, scope=str(body.get("scope") or ""), level=str(body.get("level") or ""),
                                     issue_key=str(body.get("issue_key") or ""), allow=body.get("allow", True),
                                     by=actor_name(request), expires_at=body.get("expires_at"), value=body.get("value"))
        except grants.GrantRefused as exc:
            return Response({"error": str(exc)}, status=400)
        return Response({"grant": grants.payload(grant),
                         **grants.grants_payload(project, grant.issue_key)}, status=201)

    @action(detail=True, methods=["post"], url_path=r"grants/(?P<grant_id>[0-9]+)/clear",
            authentication_classes=AUTH)
    def grant_clear(self, request, slug=None, grant_id=None):
        project = self.get_object()
        if (refused := actor_allows(request, "grant")) is not None:
            return refused
        grant = get_object_or_404(Grant, project=project, pk=grant_id)
        try:
            grant = grants.clear_grant(grant, by=actor_name(request))
        except grants.GrantRefused as exc:
            return Response({"error": str(exc)}, status=409)
        return Response({"grant": grants.payload(grant), **grants.grants_payload(project, grant.issue_key)})

    @action(detail=True, methods=["get", "post"], url_path="tool-rules", authentication_classes=AUTH)
    def tool_rules(self, request, slug=None):
        project = self.get_object()
        if request.method == "GET":
            return Response(tool_rules.rules_payload(project, str(request.query_params.get("issue") or "")))
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        body = request.data if isinstance(request.data, dict) else {}
        try:
            row = tool_rules.set_rule(project, rule=body.get("rule"), level=str(body.get("level") or ""),
                                      issue_key=str(body.get("issue_key") or ""), allow=body.get("allow", True),
                                      by=actor_name(request))
        except tool_rules.RuleRefused as exc:
            return Response({"error": str(exc)}, status=400)
        return Response({"tool_rule": tool_rules.payload(row), **tool_rules.rules_payload(project, row.issue_key)},
                        status=201)

    @action(detail=True, methods=["post"], url_path=r"tool-rules/(?P<rule_id>[0-9]+)/clear",
            authentication_classes=AUTH)
    def tool_rule_clear(self, request, slug=None, rule_id=None):
        project = self.get_object()
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        row = get_object_or_404(ToolRule, project=project, pk=rule_id)
        try:
            row = tool_rules.clear_rule(row, by=actor_name(request))
        except tool_rules.RuleRefused as exc:
            return Response({"error": str(exc)}, status=409)
        return Response({"tool_rule": tool_rules.payload(row), **tool_rules.rules_payload(project, row.issue_key)})

    @action(detail=True, methods=["get", "post"], url_path="run-limits", authentication_classes=AUTH)
    def run_limits(self, request, slug=None):
        project = self.get_object()
        if request.method == "GET":
            return Response(run_limits.limits_payload(project))
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        body = request.data if isinstance(request.data, dict) else {}
        if ("minutes" in body) == ("tokens" in body):  # a null minutes is a choice (no notice), so a missing one isn't
            return Response({"error": "say minutes (null: no notice) or tokens"}, status=400)
        try:
            what = run_limits.CONTEXT if "tokens" in body else run_limits.TIME
            row = run_limits.set_limit(project, kind=body.get("kind"), what=what, value=body.get("tokens", body.get("minutes")),
                                       by=actor_name(request))
        except run_limits.LimitRefused as exc:
            return Response({"error": str(exc)}, status=400)
        return Response({"run_limit": run_limits.payload(row), **run_limits.limits_payload(project)}, status=201)

    @action(detail=True, methods=["post"], url_path=r"run-limits/(?P<kind>[a-z_]+)/clear",
            authentication_classes=AUTH)
    def run_limit_clear(self, request, slug=None, kind=None):
        project = self.get_object()
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        if kind not in run_limits.DEFAULTS:
            return Response({"error": f"kind must be one of {', '.join(run_limits.KINDS)}"}, status=400)
        body = request.data if isinstance(request.data, dict) else {}
        if (what := body.get("what", run_limits.TIME)) not in run_limits.WHAT:
            return Response({"error": f"what must be one of {', '.join(run_limits.WHAT)}"}, status=400)
        try:
            row = run_limits.clear_limit(project, kind=kind, what=what, by=actor_name(request))
        except run_limits.LimitRefused as exc:
            return Response({"error": str(exc)}, status=409)
        return Response({"run_limit": run_limits.payload(row), **run_limits.limits_payload(project)})

    @action(detail=True, methods=["get", "post"], url_path=r"instances/(?P<instance_id>[0-9]+)/landings",
            authentication_classes=AUTH)
    def instance_landings(self, request, slug=None, instance_id=None):
        project = self.get_object()
        instance = get_object_or_404(Instance, project=project, pk=instance_id)
        if request.method == "GET":
            landings = instance.own_landings().order_by("-created")
            return Response({"latest": landing_payload(landings.first()),
                             "history": [landing_payload(landing) for landing in landings[:10]]})
        if (refused := actor_allows(request, "land", instance.issue_key)) is not None:
            return refused
        try:
            landing = queue_landing(instance, by=actor_name(request), agent=agent_session_of(request))
        except LandingRefused as exc:
            return Response({"error": str(exc)}, status=409)
        return Response(landing_payload(landing), status=201)

    @action(detail=True, methods=["post"], url_path=r"landings/(?P<landing_id>[0-9]+)/cancel",
            authentication_classes=AUTH)
    def landing_cancel(self, request, slug=None, landing_id=None):
        project = self.get_object()
        if (refused := actor_allows(request, "land")) is not None:
            return refused
        landing = get_object_or_404(Landing, project=project, pk=landing_id)
        try:
            return Response(landing_payload(cancel_landing(landing, by=actor_name(request))))
        except LandingRefused as exc:
            return Response({"error": str(exc)}, status=409)

    @action(detail=True, methods=["get"], url_path=r"instances/(?P<instance_id>[0-9]+)/ops/(?P<op_id>[0-9]+)/log")
    def instance_op_log(self, request, slug=None, instance_id=None, op_id=None):
        project = self.get_object()
        op = get_object_or_404(InstanceOp, pk=op_id, instance__pk=instance_id, instance__project=project)
        return Response(read_log(op))


class ResourcesView(CsrfErrorMixin, APIView):
    """The workspace's resources (slice 5c): what each project's stack claims, and whether it clashes."""

    authentication_classes = AUTH

    def get(self, request):
        return Response(workspace_payload())

    def post(self, request):
        if (refused := actor_allows(request, "sync")) is not None:
            return refused
        by = actor_name(request)
        asked = [p.slug for p in Project.objects.order_by("slug") if conf_path(p) and request_refresh(p, by=by)]
        return Response({**workspace_payload(), "asked": asked}, status=202)


class IssueMergeView(CsrfErrorMixin, APIView):
    """Merge by policy (JSW-44, ``core.merge_policy``): ``POST issues/<KEY>/merge/`` ``{instance?}``. For a story
    (JSW-73) it lands the story into its base from its own worktree: the "Land into development" button (a staff
    session's landing), an agent's under the ``land-story`` scope and the project's setting."""

    authentication_classes = AUTH

    def post(self, request, key):
        from .stories import is_story

        project = project_of(key)
        # A story's landing into its base (JSW-73) is the land-story scope: the lead's own away box, not the merge one.
        scope = "land-story" if project is not None and is_story(project, key) else "merge"
        if (refused := actor_allows(request, scope, key)) is not None:
            return refused
        body = request.data if isinstance(request.data, dict) else {}
        raw = body.get("instance")
        if raw is not None and (isinstance(raw, bool) or not isinstance(raw, int)):
            return Response({"error": "instance must be an instance id"}, status=400)
        if project is None:
            return Response({"error": f"nothing here names {key}"}, status=404)
        try:
            instance = merge_policy.find_instance(project, key, raw)
            queued = merge_policy.merge(instance, by=actor_name(request), agent=actor_of(request).agent,
                                        session=agent_session_of(request))
        except merge_policy.MergeRefused as exc:
            return Response({"error": str(exc)}, status=exc.status)
        return Response(landing_payload(queued), status=201)


class LandingDetailView(APIView):
    """``GET landings/<id>/`` (JSW-116): one landing, as its tab shows it (``landing_payload``), with its project and
    the agent session that asked for it: what ``jsw wait --landing`` reads."""

    authentication_classes = AUTH

    def get(self, request, landing_id):
        landing = Landing.objects.select_related("project", "agent_session").filter(pk=landing_id).first()
        if landing is None:
            return Response({"error": f"no landing {landing_id}"}, status=404)
        return Response(landing_payload(landing))


class IssueWorkView(APIView):
    """An issue's work in one read (JSW-23, ``core.issue_work``)."""

    def get(self, request, key):
        raw = request.query_params.get("instance") or ""
        if raw and not raw.isdigit():
            raise ValidationError({"instance": "must be an instance id"})
        found = issue_work(key, int(raw) if raw else None)
        if found is None:
            return Response({"error": f"nothing here names {key}"}, status=404)
        return Response(found)


class IssueTimelineView(APIView):
    """An issue's timeline (JSW-48, ``core.timeline``): the project's entries of that issue."""

    def get(self, request, key):
        project = project_of(key)
        if project is None:
            return Response({"error": f"nothing here names {key}"}, status=404)
        return timeline_response(request, project, key)


def _number(text: str | None) -> int | str | None:
    """An id sent as text (a query's, a form's) as the number it is; anything else as it came, for its reader to refuse."""
    return int(text) if text and text.isascii() and text.isdigit() else text


class PlaygroundChatView(CsrfErrorMixin, APIView):
    """A playground's chats (JSW-124, ``core.playground_chat``): their turns, read by anyone; a message sent, the ``run``
    scope (a playground is on no issue, so a session with a lane is refused)."""

    authentication_classes = AUTH

    def get(self, request, instance_id):
        from . import playground_chat

        instance = get_object_or_404(Instance.objects.select_related("project"), pk=instance_id)
        if not playground_chat.turns(instance).exists() and instance.kind != "playground":
            return Response({"error": f"instance {instance_id} isn't a playground, and has no chat"}, status=404)
        asked = request.query_params.get("chat")
        try:
            return Response(playground_chat.read(instance, _number(asked)))
        except playground_chat.NoSuchChat as exc:
            return Response({"error": str(exc)}, status=404)

    def post(self, request, instance_id):
        from . import playground_chat

        if (refused := actor_allows(request, "run")) is not None:
            return refused
        instance = get_object_or_404(Instance.objects.select_related("project"), pk=instance_id)
        body = request.data if isinstance(request.data, dict) else {}
        message, fresh, images = body.get("message", ""), body.get("fresh", False), []
        chat, profile, anyway = body.get("chat"), body.get("profile"), body.get("anyway", False)
        subagents, little_room = body.get("subagents"), body.get("little_room", False)
        if isinstance(body, QueryDict):  # multipart, with pictures: its values are text, its line ends CRLF
            images = request.FILES.getlist("images")
            if len(images) != sum(len(sent) for _, sent in request.FILES.lists()):  # a file as message or fresh too
                return Response({"error": "a message's pictures go in its images parts; its other fields are text"},
                                status=409)
            said = {"true": True, "false": False}
            message, fresh, anyway = message.replace("\r\n", "\n"), said.get(fresh, fresh), said.get(anyway, anyway)
            little_room = said.get(little_room, little_room)
            chat, profile, subagents = _number(chat), _number(profile), _number(subagents)
        try:
            run = playground_chat.say(instance, message, by=actor_name(request), agent=agent_session_of(request),
                                      chat=chat, fresh=fresh, profile=profiles.pick(profile),
                                      subagents=profiles.pick_subagents(subagents), images=images, anyway=anyway,
                                      little_room=little_room)
        except (playground_chat.ChatRefused, profiles.ProfileRefused) as exc:
            return Response({"error": str(exc)}, status=409)
        return Response(playground_chat.turn_payload(run), status=201)


class PlaygroundAgentsView(CsrfErrorMixin, APIView):
    """A playground's subagents (``core.playground_agents``): read by anyone; a lead's linked to it, the ``run`` scope."""

    authentication_classes = AUTH

    def get(self, request, instance_id):
        from . import playground_agents, playground_chat

        instance = get_object_or_404(Instance.objects.select_related("project"), pk=instance_id)
        if (instance.kind != "playground" and not playground_chat.turns(instance).exists()
                and not playground_agents.has_any(instance)):
            return Response({"error": f"instance {instance_id} isn't a playground, and has no subagents"}, status=404)
        return Response(playground_agents.read(instance))

    def post(self, request, instance_id):
        from . import playground_agents

        if (refused := actor_allows(request, "run")) is not None:
            return refused
        instance = get_object_or_404(Instance.objects.select_related("project"), pk=instance_id)
        body = request.data if isinstance(request.data, dict) else {}
        try:
            row, linked = playground_agents.link(instance, body.get("agent"), session=body.get("session") or "",
                                                 by=actor_name(request), caller=agent_session_of(request))
        except playground_agents.LinkRefused as exc:
            return Response({"error": str(exc)}, status=409)
        return Response({"linked": linked, "playground": instance.pk, "agent": row}, status=201 if linked else 200)


class PlaygroundAgentView(APIView):
    """``GET playgrounds/<id>/agents/<agent>/`` ``?session=&after=``: one of them, with its conversation from a byte on."""

    def get(self, request, instance_id, agent_id):
        from . import playground_agents

        instance = get_object_or_404(Instance.objects.select_related("project"), pk=instance_id)
        after = _number(request.query_params.get("after") or "0")
        if not isinstance(after, int):
            return Response({"after": ["a byte offset, 0 or more"]}, status=400)
        try:
            return Response(playground_agents.one(instance, agent_id, request.query_params.get("session") or "", after))
        except playground_agents.NoSuchAgent as exc:
            return Response({"error": str(exc)}, status=404)


class PlaygroundChatFile(View):
    """``GET playgrounds/<id>/chat/files/<file>/`` (backlog 917): a picture sent in this chat, to an ``<img>``."""

    def get(self, request, instance_id: int, file_id: int):
        from . import files, playground_chat

        if (refused := _token_refusal(request)) is not None:
            return refused
        found = playground_chat.picture(instance_id, file_id)
        if found is None:
            return JsonResponse({"error": f"no file {file_id} in this chat"}, status=404)
        try:
            content = open(files.path_of(found), "rb")
        except OSError:
            return JsonResponse({"error": f"file {file_id} isn't on this machine"}, status=404)
        response = FileResponse(content, content_type=found.type, filename=found.name)  # shown inline
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
        response["Cache-Control"] = "private, max-age=60"
        return response


class ActiveView(APIView):
    """Every project's issues in flight (JSW-23), and its live playgrounds (JSW-122)."""

    def get(self, request):
        from .playgrounds import active

        return Response({**active_issues(), "playgrounds": active()})


class CommitViewSet(viewsets.ReadOnlyModelViewSet):
    """A project's commits, newest first: ``?project=<slug>`` is required."""

    serializer_class = CommitSerializer

    def get_queryset(self):
        slug = self.request.query_params.get("project")
        if not slug:
            raise ValidationError({"project": "required"})
        project = get_object_or_404(Project, slug=slug)
        return Commit.objects.filter(project=project).order_by("-date")


class JiraIssueViewSet(viewsets.ReadOnlyModelViewSet):
    """Every project's issues, newest first. Filters: ``project``, ``status``, ``hide_done``."""

    serializer_class = JiraIssueSerializer
    lookup_field = "key"

    def get_queryset(self):
        qs = JiraIssue.objects.select_related("project").prefetch_related("status_changes").order_by("-created")
        params = self.request.query_params
        if params.get("project"):
            qs = qs.filter(project__slug=params["project"])
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("hide_done") in ("1", "true"):
            qs = qs.exclude(status__iexact="done")
        return qs

    def paginate_queryset(self, queryset):
        # Each issue's kind (JSW-96) in one read per project for the page, not one per row.
        from .stories import kinds_of

        page = super().paginate_queryset(queryset)
        self._kinds = kinds_of(page if page is not None else queryset)
        return page

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "kinds": getattr(self, "_kinds", None)}


class ConversationViewSet(viewsets.ReadOnlyModelViewSet):
    """Conversations, newest first. Filters: ``project``, ``issue``, ``skill``, ``provider``."""

    serializer_class = ConversationSerializer

    def get_queryset(self):
        qs = Conversation.objects.select_related("project", "claudeconversation", "museconversation").order_by("-first_ts")
        params = self.request.query_params
        for param, field in (("project", "project__slug"), ("issue", "issue_key"), ("skill", "skill"),
                             ("provider", "provider")):
            if params.get(param):
                qs = qs.filter(**{field: params[param]})
        return qs

    @action(detail=True, methods=["get"])
    def transcript(self, request, pk=None):
        """The conversation's session file as the viewer reads it (``core.transcript``, slice 4c):
        the app's own copy under ``JSW_DATA_ROOT``. A session can run more than one skill: this is
        the whole session."""
        conversation = self.get_object()
        root = Path(settings.JSW_DATA_ROOT).resolve()
        path = (root / conversation.copy_path).resolve() if conversation.copy_path else None
        if path is None or not path.is_relative_to(root):
            return Response({"error": "no copy of this conversation's file"}, status=404)
        found = file_transcript(path, conversation.provider)
        if found is None:
            return Response({"error": "this conversation's file is gone"}, status=404)
        return Response({**found, "provider": conversation.provider, "session_id": conversation.session_id})


class OverviewView(APIView):
    def get(self, request):
        return Response(load_overview())


class EventViewSet(viewsets.ReadOnlyModelViewSet):
    """The outbox (``docs/events.md``, JSW-42): events after a cursor (``after=<id>``), filtered as
    ``core.events.filtered`` reads them (``project``, ``issue``, ``subject``, ``types``, ``include=sync``).

    ``?wait=N`` (0-60 s) holds the answer until one matches or N seconds pass: it waits on ``LISTEN jsw_events``
    (``core.events.Listener``), so it answers as soon as the event's transaction commits, from any process. The
    stream of the same events is ``events/stream`` (``core.stream_views``)."""

    serializer_class = EventSerializer

    def get_queryset(self):
        params = self.request.query_params
        try:
            qs = events.filtered(params)
            after_id = events.cursor_of(params.get("after"))
        except events.BadFilter as exc:
            raise ValidationError({exc.field: str(exc)}) from None
        return qs if after_id is None else qs.filter(id__gt=after_id)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["X-Events-Version"] = str(events.EVENTS_VERSION)
        return response

    def list(self, request, *args, **kwargs):
        raw = request.query_params.get("wait")
        if raw is None:
            return super().list(request, *args, **kwargs)
        try:
            wait = int(raw)
        except (TypeError, ValueError):
            raise ValidationError({"wait": "must be an integer between 0 and 60"}) from None
        if not 0 <= wait <= 60:
            raise ValidationError({"wait": "must be an integer between 0 and 60"})
        deadline = time.monotonic() + wait
        if wait:
            # LISTEN first, then read: an event committed between the two still wakes the wait.
            with events.Listener() as listener:
                while not self.filter_queryset(self.get_queryset()).exists():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    listener.wait(remaining)
        return super().list(request, *args, **kwargs)
