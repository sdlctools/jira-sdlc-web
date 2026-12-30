"""Onboarding's API (docs/architecture.md §8, slice 1), as actions on ``/projects/``.

| endpoint | who | what |
| -- | -- | -- |
| ``POST projects/inspect/`` ``{path}`` | staff | what registering that path would propose (``registration.inspect_repo``) |
| ``POST projects/register/`` ``{slug, name, repo_path, jira_key?}`` | staff | create the project, queue its first check |
| ``GET projects/<slug>/setup/`` | anyone | the team config, which secrets are set, the latest check |
| ``PUT projects/<slug>/setup/team-config/`` | staff | write ``.jst/jira-sdlc-tools.env`` |
| ``POST projects/<slug>/setup/secrets/`` ``{KEY: value}`` | staff | write keys into ``.jst/jira-sdlc-tools.local.env``; answers which keys are set |
| ``POST projects/<slug>/setup/credentials/`` ``{profile: name}`` or ``{profile: null}`` | staff | run on a credential profile (``JST_CREDENTIALS`` in the team file, the group out of the local file), or back on the project's own; queues a check (JSW-37) |
| ``GET/POST projects/<slug>/setup/check/`` | anyone / staff | the latest statuscheck; queue a new one |
| ``GET projects/<slug>/setup/jira-projects/`` | staff | the Jira projects the read credential sees (jst-install 3b) |
| ``GET projects/<slug>/setup/jira-statuses/?key=K`` | staff | that project's statuses and issue types |
| ``GET/POST projects/<slug>/setup/actions/`` ``{kind}`` | anyone / staff | the latest of each action; queue one (2b, 3d) |
| ``GET/POST projects/<slug>/setup/runs/`` ``{kind, note?, profile?}`` | anyone / staff | the latest survey, stack and release runs and the history; queue one (onboarding.md §6.1) |
| ``GET projects/<slug>/setup/runs/<id>/stream/?offset=N`` | anyone | the run's transcript from byte N, the next offset, the run and its asks |
| ``GET projects/<slug>/setup/document/`` | anyone | the survey's ``stack.d/STACK.md`` as its branch or PR has it, and where it was read (slice 4c, JSW-132) |
| ``GET projects/<slug>/setup/releases/`` | anyone | its releases, read-only (JSW-143, ``core.releases``): each repo's latest ``vX.Y.Z``, a workspace's pinned member versions, the GitHub pages |
| ``POST projects/<slug>/setup/runs/<id>/revise/`` ``{note, anyway?, little_room?}`` | staff | ask for changes: a run that resumes this one's session (slice 4c); with little room left in it, only with ``anyway`` or ``little_room`` (``anyway`` also goes on beside a linked subagent at work) |
| ``POST projects/<slug>/setup/runs/<id>/asks/<ask>/answer/`` | staff | answer a question ``{answers: [{id, pick, text}]}`` or ``{reply}`` (an agent recording the user's own answer adds ``relayed: true``, JSW-55); decide a permission ``{allow, note?, scope?, rule?}`` (slice 4b; ``scope`` ``run`` / ``project``, JSW-38: never an agent's) |
| ``POST projects/<slug>/setup/runs/<id>/cancel/`` | staff | stop a queued or running run |
| ``projects/<slug>/runs/<id>/stream/``, ``…/cancel/``, ``…/revise/``, ``…/asks/<ask>/answer/`` | as above | the same, for any run of the project: an executor's too (slice 6a) |
| ``POST projects/<slug>/runs/<id>/resume/`` ``{note?, now?, anyway?, little_room?}`` | as its revise | the way on for a run that stopped (JSW-177): Continue after a cancel, a failure or a lost run, Resume after the usage limit; 400 with the rule's reason (``core.go_on``) |
| ``POST projects/<slug>/runs/<id>/subagents/resume/`` ``{little_room?}`` | as its revise | its session asked to resume its subagents that the usage limit stopped (``core.run_subagents.ask``): a playground's turn, as its chat's next message; another run, as its revision. 201 with the run queued; 400 with the reason, as when none is |
| ``POST projects/<slug>/runs/<id>/relink/`` | staff, the lead (``plan``) | read a finished run's record from the world again (JSW-128, ``setup_runs.relink``): an assigner's issues from Jira (its backlog request moves on), an executor's or a reviewer's PRs from GitHub; 409 a live run, another kind, a world that couldn't be read |

Reads are open like the rest of the API (the stack binds to 127.0.0.1); every write needs a staff
session and its CSRF token, or an agent's token where ``core.actors`` lets one: a statuscheck (``sync``), a run's
cancel and revise (``run`` for an executor's or a reviewer's, ``plan`` for an assigner's), a question's answer
(``answer``; the lead's own answer and a permission's decision only under away mode's boxes, JSW-55). The rest stays
the user's. **A secret value never comes back**: not in an answer, an error, an
event or a log line.
"""

import os

from django.db import transaction
from django.views.decorators.debug import sensitive_variables
from rest_framework.decorators import action
from rest_framework.response import Response

from . import credential_profiles, instance_guard, jst_config, registration, stack_branches, stack_conf
from .actors import AUTH, actor_allows, actor_name, actor_of, agent_session_of, signed_in
from .auth_views import object_body_response
from .events import emit
from .jira_board import board_projects, board_statuses
from .jira_sync import JiraError
from .models import Project
from .setup_actions import ActionRefused, action_payload, latest_actions, queue_action, remote_branches
from . import asks, profiles
from .releases import releases as project_releases
from .setup_runs import (RunRefused, cancel_run, latest_runs, queue_resume, queue_revision, queue_run, read_follow,
                         survey_document)
from .setup_runs import payload as run_payload
from .statuscheck import check_payload, plugin_problem, queue_check


def _refused(exc: Exception, status: int = 400) -> Response:
    body = {"error": str(exc)}
    if isinstance(exc, (jst_config.ConfigError, credential_profiles.ProfileRefused)) and exc.fields:
        body["fields"] = exc.fields
    return Response(body, status=status)


def _guard(request, scope: str = "settings", issue: str | None = None):
    """The actor check (``core.actors``), then the body's: onboarding and its runs are the user's (``settings``)."""
    return actor_allows(request, scope, issue) or object_body_response(request)


# What a run's cancel or revise asks for, by its kind: an executor's, a reviewer's or a QA run's is ``run`` (on its issue), an
# assigner's ``plan`` (and Convert to issue's, JSW-123: it makes an issue as the assigner does, so it is queued with ``plan``),
# an onboarding run's the user's.
RUN_SCOPE = {"executor": "run", "reviewer": "run", "qa": "run", "assigner": "plan", "convert": "plan",  # qa: JSW-51
             "manager": "run", "agent": "run",  # a job's runs (JSW-62): their cards; a cancel is the job's (plan)
             "task": "plan",  # a job of version 2's agent: its cancel and its resume are the job's
             "playground": "run"}  # a playground's chat turn (JSW-124): on no issue, so a laned session is refused


def _run_scope(run) -> tuple[str, str | None]:
    scope = RUN_SCOPE.get(run.kind, "settings")
    return scope, (run.issue_key if scope == "run" else None)


def _answer_scope(run, ask, relayed: bool = False) -> tuple[str, str | None]:
    """What answering ``ask`` asks for: a permission card is the user's (the lead's under its away box, never another
    agent's); a question card is ``answer`` on an executor's or a reviewer's issue (``relay`` when an agent records the
    user's own answer, ``relayed``), ``plan`` on an assigner's (its answers steer the plan: the lead's), the user's on
    an onboarding run's. Only an issue run's card is lane-checked, so a run without an issue never passes as "any
    issue"."""
    if ask.kind != "question":
        return "permission", run.issue_key
    scope, issue = _run_scope(run)
    return (("relay" if relayed else "answer"), issue) if scope == "run" else (scope, None)


def team_config_payload(project: Project) -> dict:
    values = jst_config.read_team_config(project.repo_path)
    return {
        "path": f"{jst_config.JST_DIR}/{jst_config.TEAM_FILE}",
        "exists": values is not None,
        # A project without the file yet: the form starts from what the Project row knows.
        "values": values or {
            "PROJECT_KEY": project.jira_key,
            **{k: (project.statuses[i] if i < len(project.statuses) else "") for i, k in enumerate(jst_config.STATUS_KEYS)},
            "JIRA_ACCOUNT_URL": project.jira_url, "JST_CREDENTIALS": "",
        },
        "submodules": [m["path"] for m in registration.submodules(project.repo_path)],
        # The base and production branch, never this file's (JSW-148): stack.d/stack.conf's, read-only here,
        # ``{base, production, error}`` ("" and the reader's reason, naming /stack:survey, when it records none).
        "stack_branches": stack_branches.read(project.repo_path),
        # The members, never this file's (JSW-151, JST_MEMBERS retired): stack.d/stack.conf's MEMBERS, read-only here,
        # ``{members, error}`` ([] for a single repo; [] and the reader's reason when it can't be read).
        "stack_members": {k: v for k, v in stack_conf.read(project.repo_path).items() if k in ("members", "error")},
        "branches": registration.branches(project.repo_path),
        # As last fetched: whether origin has a branch, without a network call.
        "remote_branches": remote_branches(project.repo_path),
        "uncommitted": jst_config.jst_git_status(project.repo_path),
    }


def setup_payload(project: Project) -> dict:
    checkout = project.repo_path
    present = os.path.isdir(checkout)
    return {
        "checkout_present": present,
        "jst_present": present and jst_config.jst_dir(checkout).is_dir(),
        "team_config": team_config_payload(project) if present else None,
        "secrets": jst_config.local_env_state(checkout) if present else None,
        "check": check_payload(project.status_checks.order_by("-created").first()),
        # The credentials row as the latest finished check read it: still shown while a newer check runs (JSW-37).
        "credentials": credential_profiles.credential_source_of(project),
        # The complete profiles for the project's GitHub owner: what the credentials step offers (JSW-37).
        "credential_offers": credential_profiles.offers(credential_profiles.owner_of_remote(registration.origin(checkout)))
        if present else [],
        "actions": latest_actions(project),
        "runs": latest_runs(project),
        "plugin_problem": plugin_problem(),
        # Why this app doesn't write the project's checkout ("" = it does): on an instance, never (JSW-126).
        "read_only": instance_guard.refusal("write a project's checkout", path=f"/projects/{project.slug}/setup"),
    }


class ProjectSetupActions:
    """Mixed into ``ProjectViewSet`` (``lookup_field = "slug"``)."""

    @action(detail=False, methods=["post"], authentication_classes=AUTH)
    def inspect(self, request):
        if (refused := _guard(request)) is not None:
            return refused
        try:
            return Response(registration.inspect_repo(request.data.get("path")))
        except registration.RepoPathError as exc:
            return _refused(exc)

    @action(detail=False, methods=["post"], authentication_classes=AUTH)
    def register(self, request):
        if (refused := _guard(request)) is not None:
            return refused
        try:
            project = registration.register_project(request.data, by=actor_name(request))
        except registration.RepoPathError as exc:
            return _refused(exc)
        return Response(self.get_serializer(project).data, status=201)

    # Not `setup`: that is Django's View.setup().
    @action(detail=True, methods=["get"], url_path="setup")
    def setup_state(self, request, slug=None):
        return Response(setup_payload(self.get_object()))

    @action(detail=True, methods=["put"], url_path="setup/team-config", authentication_classes=AUTH)
    def team_config(self, request, slug=None):
        if (refused := _guard(request)) is not None:
            return refused
        project = self.get_object()
        # Before the checks (JSW-126).
        instance_guard.refuse("write a project's checkout", path=f"/projects/{project.slug}/setup")
        try:
            values = jst_config.checked_team_config(project.repo_path, request.data)
            made = jst_config.write_team_config(project.repo_path, values)
        except jst_config.ConfigError as exc:
            return _refused(exc)
        fields = {**jst_config.config_fields(jst_config.read_team_config(project.repo_path)),
                  **stack_branches.cache_fields(project.repo_path)}
        with transaction.atomic():
            for field, value in fields.items():
                setattr(project, field, value)
            project.save()
            emit("project.team_config_written", project, {"by": actor_name(request), "created": made})
        return Response(team_config_payload(project))

    @action(detail=True, methods=["get", "put"], url_path="setup/story-qa", authentication_classes=AUTH)
    def story_qa(self, request, slug=None):
        """JSW-92: the project's story QA settings, the team file's keys the plugin's story machine reads (``JST_QA``,
        ``JST_STORY_QA_ON_REFRESH``, ``JST_STORY_QA_ROUNDS``, ``JST_QA_HOLD_TTL``): ``{values, defaults, choices}``, ""
        for unset (the plugin's default). PUT sets the keys given (staff), "" removes one."""
        project = self.get_object()
        if request.method == "PUT":
            if (refused := _guard(request)) is not None:
                return refused
            instance_guard.refuse("write a project's checkout", path=f"/projects/{project.slug}/setup")
            body = request.data if isinstance(request.data, dict) else {}
            try:
                jst_config.write_story_qa(project.repo_path, body)
            except jst_config.ConfigError as exc:
                return _refused(exc)
            with transaction.atomic():
                emit("project.team_config_written", project, {"by": actor_name(request), "story_qa": body})
        return Response({"values": jst_config.read_story_qa(project.repo_path),
                         "defaults": jst_config.STORY_QA_DEFAULTS,
                         "choices": {k: list(v) for k, v in jst_config.STORY_QA_KEYS.items() if v is not None}})

    @action(detail=True, methods=["post"], url_path="setup/secrets", authentication_classes=AUTH)
    @sensitive_variables("updates")
    def secrets(self, request, slug=None):
        if (refused := _guard(request)) is not None:
            return refused
        project = self.get_object()
        # Before the checks (JSW-126).
        instance_guard.refuse("write a project's checkout", path=f"/projects/{project.slug}/setup")
        try:
            updates = jst_config.checked_local_values(request.data)
            written = jst_config.write_local_env(project.repo_path, updates)
        except jst_config.ConfigError as exc:
            return _refused(exc)
        with transaction.atomic():
            # The key names only: the event feed is readable without a session.
            emit("project.secrets_written", project, {"by": actor_name(request), "keys": written})
        return Response(jst_config.local_env_state(project.repo_path))

    @action(detail=True, methods=["post"], url_path="setup/credentials", authentication_classes=AUTH)
    def credentials(self, request, slug=None):
        if (refused := _guard(request)) is not None:
            return refused
        project = self.get_object()
        # Before the checks (JSW-126).
        instance_guard.refuse("write a project's checkout", path=f"/projects/{project.slug}/setup")
        name = request.data.get("profile")
        try:
            if name is not None:
                name = credential_profiles.checked_name(name)
                if not credential_profiles.profile_path(name).is_file():
                    raise credential_profiles.ProfileRefused(f"no profile {name}", {"profile": "no such profile"})
            jst_config.set_team_value(project.repo_path, "JST_CREDENTIALS", name)
            # A key of the group left in the local file would make the project its own source again.
            removed = jst_config.remove_local_credentials(project.repo_path) if name else []
        except (jst_config.ConfigError, credential_profiles.ProfileRefused) as exc:
            return _refused(exc)
        with transaction.atomic():
            emit("project.credentials_source_set", project,
                 {"by": actor_name(request), "profile": name, "removed_keys": removed})
        queue_check(project, by=actor_name(request))
        return Response(setup_payload(project))

    @action(detail=True, methods=["get", "post"], url_path="setup/check", authentication_classes=AUTH)
    def setup_check(self, request, slug=None):
        project = self.get_object()
        if request.method == "GET":
            return Response(check_payload(project.status_checks.order_by("-created").first()))
        if (refused := actor_allows(request, "sync")) is not None:
            return refused
        check, created = queue_check(project, by=actor_name(request))
        return Response(check_payload(check), status=201 if created else 200)

    # jst-install 3b: the board's own answers, read with the project's credentials (so staff only).
    @action(detail=True, methods=["get"], url_path="setup/jira-projects", authentication_classes=AUTH)
    def jira_projects(self, request, slug=None):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        try:
            return Response({"projects": board_projects(self.get_object())})
        except JiraError as exc:
            return Response({"error": str(exc)}, status=502)

    @action(detail=True, methods=["get"], url_path="setup/jira-statuses", authentication_classes=AUTH)
    def jira_statuses(self, request, slug=None):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        try:
            return Response(board_statuses(self.get_object(), request.query_params.get("key", "")))
        except ValueError as exc:
            return Response({"error": str(exc)}, status=400)
        except JiraError as exc:
            return Response({"error": str(exc)}, status=502)

    @action(detail=True, methods=["get", "post"], url_path="setup/actions", authentication_classes=AUTH)
    def setup_actions(self, request, slug=None):
        project = self.get_object()
        if request.method == "GET":
            return Response(latest_actions(project))
        if (refused := _guard(request)) is not None:
            return refused
        try:
            queued, created = queue_action(project, request.data.get("kind"), by=actor_name(request))
        except ActionRefused as exc:
            return _refused(exc)
        return Response(action_payload(queued), status=201 if created else 200)

    @action(detail=True, methods=["get", "post"], url_path="setup/runs", authentication_classes=AUTH)
    def setup_runs(self, request, slug=None):
        project = self.get_object()
        if request.method == "GET":
            return Response(latest_runs(project))
        if (refused := _guard(request)) is not None:
            return refused
        try:
            run = queue_run(project, request.data.get("kind"), by=actor_name(request),
                            note=str(request.data.get("note") or ""), profile=profiles.pick(request.data.get("profile")),
                            agent=agent_session_of(request))
        except (RunRefused, profiles.ProfileRefused) as exc:
            return _refused(exc)
        return Response(run_payload(run), status=201)

    @action(detail=True, methods=["get"], url_path="setup/document")
    def setup_document(self, request, slug=None):
        return Response(survey_document(self.get_object()))

    @action(detail=True, methods=["get"], url_path="setup/releases")
    def setup_releases(self, request, slug=None):
        return Response(project_releases(self.get_object()))

    def _run(self, run_id):
        return self.get_object().runs.filter(pk=run_id).first()

    @action(detail=True, methods=["get"], url_path=r"setup/runs/(?P<run_id>[0-9]+)/stream")
    def setup_run_stream(self, request, slug=None, run_id=None):
        run = self._run(run_id)
        if run is None:
            return Response({"error": f"no run {run_id} for this project"}, status=404)
        try:
            offset = int(request.query_params.get("offset", "0"))
        except ValueError:
            return Response({"error": "offset must be an integer"}, status=400)
        return Response(read_follow(run, offset))

    @action(detail=True, methods=["post"], url_path=r"setup/runs/(?P<run_id>[0-9]+)/cancel",
            authentication_classes=AUTH)
    def setup_run_cancel(self, request, slug=None, run_id=None):
        if (refused := signed_in(request)) is not None:
            return refused
        run = self._run(run_id)
        if run is None:
            return Response({"error": f"no run {run_id} for this project"}, status=404)
        if run.attempt_id:  # a job of version 2's agent: its job's rule, the same
            if (refused := actor_allows(request, "plan")) is not None:
                return refused
        elif run.job_id:  # JSW-100 (D4): a job's run, its manager run included, under its job's cancel rule (plan)
            from .actors import actor_of
            from .jobs import refusal as job_refusal

            if reason := job_refusal(actor_of(request), run.job, "cancel"):
                return Response({"error": reason}, status=403)
        elif (refused := actor_allows(request, *_run_scope(run))) is not None:
            return refused
        try:
            return Response(run_payload(cancel_run(run, by=actor_name(request))))
        except RunRefused as exc:
            return _refused(exc)

    @action(detail=True, methods=["post"], url_path=r"setup/runs/(?P<run_id>[0-9]+)/revise",
            authentication_classes=AUTH)
    def setup_run_revise(self, request, slug=None, run_id=None):
        if (refused := signed_in(request) or object_body_response(request)) is not None:
            return refused
        run = self._run(run_id)
        if run is None:
            return Response({"error": f"no run {run_id} for this project"}, status=404)
        if (refused := actor_allows(request, *_run_scope(run))) is not None:
            return refused
        try:
            revision = queue_revision(run, by=actor_name(request), note=str(request.data.get("note") or ""),
                                      anyway=request.data.get("anyway") is True,
                                      little_room=request.data.get("little_room") is True,
                                      agent=agent_session_of(request))
        except RunRefused as exc:
            return _refused(exc)
        return Response(run_payload(revision), status=201)

    @action(detail=True, methods=["post"], url_path=r"runs/(?P<run_id>[0-9]+)/resume",
            authentication_classes=AUTH)
    def run_resume(self, request, slug=None, run_id=None):
        """The way on for a run that stopped (JSW-177, ``setup_runs.queue_resume``): Continue, in its session, with ``note``
        (a message, which may be empty); after the usage limit, Resume (JSW-47): at once when its window has reset, else
        queued not before the reset (``not_before``). ``{now: true}`` (JSW-65): Resume now, the user's word that the
        window is open; a resume already queued is released, not queued twice; refused for a run that didn't stop on the
        limit. ``anyway`` and ``little_room``: as a revision's. A job's run after the limit too, under its job's rule
        (``jobs.refusal``: staff or the lead, ``plan``, JSW-100). 201 with the run queued."""
        if (refused := signed_in(request) or object_body_response(request)) is not None:
            return refused
        given = {name: request.data.get(name, False) for name in ("now", "anyway", "little_room")}
        if wrong := next((name for name, value in given.items() if not isinstance(value, bool)), None):
            return Response({"error": f"{wrong}: true or false"}, status=400)
        note = request.data.get("note", "")
        if not isinstance(note, str):
            return Response({"error": "note: a text"}, status=400)
        run = self._run(run_id)
        if run is None:
            return Response({"error": f"no run {run_id} for this project"}, status=404)
        if run.attempt_id:
            if (refused := actor_allows(request, "plan")) is not None:
                return refused
        elif run.job_id:
            from .actors import actor_of
            from .jobs import refusal as job_refusal

            if reason := job_refusal(actor_of(request), run.job, "resume"):
                return Response({"error": reason}, status=403)
        elif (refused := actor_allows(request, *_run_scope(run))) is not None:
            return refused
        try:
            resumed = queue_resume(run, by=actor_name(request), note=note, resume_now=given["now"], anyway=given["anyway"],
                                   little_room=given["little_room"], agent=agent_session_of(request))
        except RunRefused as exc:
            return _refused(exc)
        return Response(run_payload(resumed), status=201)

    @action(detail=True, methods=["post"], url_path=r"runs/(?P<run_id>[0-9]+)/subagents/resume",
            authentication_classes=AUTH)
    def run_subagents_resume(self, request, slug=None, run_id=None):
        """The one press on a run that went on without its subagents: its session is asked to resume those the usage limit
        stopped (``core.run_subagents.ask``); with ``little_room: true`` in a conversation with little room left too. 201
        with the run queued."""
        from . import run_subagents

        if (refused := signed_in(request) or object_body_response(request)) is not None:
            return refused
        run = self._run(run_id)
        if run is None:
            return Response({"error": f"no run {run_id} for this project"}, status=404)
        if (refused := actor_allows(request, *_run_scope(run))) is not None:
            return refused
        try:
            asked = run_subagents.ask(run, by=actor_name(request), agent=agent_session_of(request),
                                      little_room=request.data.get("little_room") is True)
        except RunRefused as exc:
            return _refused(exc)
        return Response(run_payload(asked), status=201)

    @action(detail=True, methods=["post"], url_path=r"runs/(?P<run_id>[0-9]+)/relink",
            authentication_classes=AUTH)
    def run_relink(self, request, slug=None, run_id=None):
        """``jsw run relink RUN`` (JSW-128): a finished run's record read from the world again (an assigner's issues
        from Jira, then its backlog request moves on; an executor's or a reviewer's PRs from GitHub). Staff or the lead
        (``plan``). 200: the run as ``GET runs/<id>/`` has it, with ``relinked`` (``{kind, was, now, request}``); 409 a
        live run, another kind, or a world that couldn't be read."""
        from .setup_runs import detail, relink

        if (refused := signed_in(request) or object_body_response(request)) is not None:
            return refused
        run = self._run(run_id)
        if run is None:
            return Response({"error": f"no run {run_id} for this project"}, status=404)
        if (refused := actor_allows(request, "plan")) is not None:
            return refused
        try:
            relinked = relink(run, by=actor_name(request))
        except RunRefused as exc:
            return _refused(exc, 409)
        run.refresh_from_db()
        return Response({**detail(run), "relinked": relinked})

    # Any run of the project, a Setup step's or an executor's (slice 6a): the same handlers.
    @action(detail=True, methods=["get"], url_path=r"runs/(?P<run_id>[0-9]+)/stream")
    def run_stream(self, request, slug=None, run_id=None):
        return self.setup_run_stream(request, slug=slug, run_id=run_id)

    @action(detail=True, methods=["post"], url_path=r"runs/(?P<run_id>[0-9]+)/cancel",
            authentication_classes=AUTH)
    def run_cancel(self, request, slug=None, run_id=None):
        return self.setup_run_cancel(request, slug=slug, run_id=run_id)

    @action(detail=True, methods=["post"], url_path=r"runs/(?P<run_id>[0-9]+)/revise",
            authentication_classes=AUTH)
    def run_revise(self, request, slug=None, run_id=None):
        return self.setup_run_revise(request, slug=slug, run_id=run_id)

    @action(detail=True, methods=["post"], url_path=r"runs/(?P<run_id>[0-9]+)/asks/(?P<ask_id>[0-9]+)/answer",
            authentication_classes=AUTH)
    def run_answer(self, request, slug=None, run_id=None, ask_id=None):
        return self.setup_run_answer(request, slug=slug, run_id=run_id, ask_id=ask_id)

    @action(detail=True, methods=["post"], url_path=r"setup/runs/(?P<run_id>[0-9]+)/asks/(?P<ask_id>[0-9]+)/answer",
            authentication_classes=AUTH)
    def setup_run_answer(self, request, slug=None, run_id=None, ask_id=None):
        if (refused := signed_in(request) or object_body_response(request)) is not None:
            return refused
        run = self._run(run_id)
        ask = run.asks.filter(pk=ask_id).first() if run is not None else None
        if ask is None:
            return Response({"error": f"no ask {ask_id} in run {run_id} of this project"}, status=404)
        actor = actor_of(request)
        # ``relayed`` (JSW-55): an agent records the user's own answer to a question card, as an idea's question has it.
        relayed = actor.agent and ask.kind == "question" and request.data.get("relayed") is True
        if (refused := actor_allows(request, *_answer_scope(run, ask, relayed))) is not None:
            return refused
        by = actor_name(request)
        if relayed:
            by = f"{actor.session.user.get_username()} (relayed by {actor.session.label})"
        try:
            # ``scope`` (JSW-38): ``run`` / ``project`` with a permission's allow (and its ``rule``); refused on a question.
            scope = request.data.get("scope") or ""
            if ask.kind == "question":
                ask = asks.answer_question(ask, by=by, answers=request.data.get("answers"),
                                           reply=request.data.get("reply") or "", scope=scope,
                                           agent=actor.agent and not relayed, relayed=relayed)
            else:
                ask = asks.decide_permission(ask, by=by, allow=request.data.get("allow"),
                                             note=request.data.get("note") or "", scope=scope,
                                             rule=request.data.get("rule") or "", agent=actor.agent)
        except asks.AskRefused as exc:
            return _refused(exc)
        return Response(asks.payload(ask))
