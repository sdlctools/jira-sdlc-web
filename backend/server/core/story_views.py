"""The story page's API (JSW-73, ``core.stories``).

| endpoint | who | what |
| -- | -- | -- |
| ``GET stories/<KEY>/`` | anyone who reads | the story: its plan as last read, its features, edges, steps, own worktree and landing |
| ``POST stories/<KEY>/read/`` | ``sync`` | read the plan again (a ``read`` step: ``repos.sh next``, then ``story`` when it reads a story; any key of a project, whatever its kept kind, JSW-117) |
| ``POST stories/<KEY>/edges/`` ``{feature, depends_on, op: add\\|remove}`` | ``plan`` (the user, the lead) | "feature depends on depends_on": the user's click is the ``relink`` command (below, through the confirmed entry); the lead's is written to Jira by the app (``stories.edit_edge``) |
| ``POST stories/<KEY>/commands/`` ``{command, …}`` | the user (staff), never an agent's session or a run | the user's command (JSW-92): ``dismiss`` ``{finding, reason}``, ``confirm-fixes`` ``{findings?, leave_out?, part?}``, ``override`` ``{reason}`` (Land without passing QA), ``release-hold`` ``{reason}``, ``relink`` ``{feature, depends_on, op: add\\|drop}``: a step run through the app's confirmed entry (``core.entries``) |
| ``POST stories/<KEY>/features/<F>/start/`` | ``run`` (on F) | a ready feature's branch, worktree and executor run (a ``start`` step) |
| ``POST stories/<KEY>/cut/`` | ``run`` (on the story) | the machine's script step when its answer asks for one (``who=script``: an ``advance`` step, ``repos.sh advance``), else the story's own worktree when it asks for a model run on it (a ``cut`` step); the plan's read queues either too |

Landing the story into its base is ``POST issues/<KEY>/merge/`` (``core.views.IssueMergeView``: the ``land-story``
scope for a story).
"""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from . import instance_guard, stories
from .actors import AUTH, actor_allows, actor_name, actor_of, agent_session_of
from .auth_views import CsrfErrorMixin
from .issue_work import project_of


def _project(key: str, *, writes: bool = True, story: bool = True):
    """The story's project, or the 404 that says it isn't one. A write is the instance guard's first (JSW-29): an
    instance doesn't write its project's checkout or Jira, story or not. ``story=False`` (the read, JSW-117): any key
    of a project, whatever its kept kind: the read is what refreshes the kind, and refuses afterwards a key it reads
    is no story."""
    project = project_of(key)
    if writes and project is not None:
        instance_guard.check(instance_guard.project_refusal(project))
    if project is None or (story and not stories.is_story(project, key)):
        return None, Response({"error": stories.not_a_story(key)}, status=404)
    return project, None


def _refused(exc: stories.StoryRefused) -> Response:
    return Response({"error": str(exc)}, status=exc.status)


class StoryView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request, key):
        project, missing = _project(key, writes=False)
        if missing is not None:
            return missing
        return Response(stories.story_payload(project, key))


class StoryReadView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    def post(self, request, key):
        if (refused := actor_allows(request, "sync")) is not None:
            return refused
        project, missing = _project(key, story=False)
        if missing is not None:
            return missing
        try:
            action, created = stories.queue_action(project, key, "read", by=actor_name(request))
        except stories.StoryRefused as exc:
            return _refused(exc)
        return Response(stories.action_payload(action), status=201 if created else 200)


def _users(request) -> Response | None:
    """The user's commands are the user's click (JSW-92, D16): a staff session, never an agent's token or a run's."""
    if actor_of(request).kind != "staff":
        return Response({"error": "the user's command: only the user's click on the story page runs it (D16)"},
                        status=403)
    return None


def _command(request, key: str, command: str, body: dict) -> Response:
    if (refused := _users(request)) is not None:
        return refused
    project, missing = _project(key)
    if missing is not None:
        return missing
    try:
        action, created = stories.queue_command(project, key, command, body, by=actor_name(request))
    except stories.StoryRefused as exc:
        return _refused(exc)
    return Response(stories.action_payload(action), status=201 if created else 200)


class StoryEdgesView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    def post(self, request, key):
        body = request.data if isinstance(request.data, dict) else {}
        op = body.get("op", "add")
        if op not in ("add", "remove") or not isinstance(body.get("feature"), str) \
                or not isinstance(body.get("depends_on"), str):
            return Response({"error": "body: {feature, depends_on, op: add|remove}"}, status=400)
        if actor_of(request).kind == "staff":   # the user's click: the relink command, through the confirmed entry
            return _command(request, key, "relink", {**body, "op": "add" if op == "add" else "drop"})
        # the lead's planning (the plan scope: never a manager's, a station's or a run's), written to Jira here
        if (refused := actor_allows(request, "plan", key)) is not None:
            return refused
        project, missing = _project(key)
        if missing is not None:
            return missing
        try:
            done = stories.edit_edge(project, key, feature=body["feature"].strip(), depends_on=body["depends_on"].strip(),
                                     add=op == "add", by=actor_name(request))
        except stories.StoryRefused as exc:
            return _refused(exc)
        return Response({**done, "story": stories.story_payload(project, key)}, status=201 if op == "add" else 200)


class StoryCommandView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    def post(self, request, key):
        body = request.data if isinstance(request.data, dict) else {}
        return _command(request, key, str(body.get("command") or ""), body)


class StoryStartView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    def post(self, request, key, feature):
        if (refused := actor_allows(request, "run", feature)) is not None:
            return refused
        project, missing = _project(key)
        if missing is not None:
            return missing
        try:
            action, created = stories.queue_action(project, key, "start", feature, by=actor_name(request),
                                                   agent=agent_session_of(request))
        except stories.StoryRefused as exc:
            return _refused(exc)
        return Response(stories.action_payload(action), status=201 if created else 200)


class StoryCutView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    def post(self, request, key):
        if (refused := actor_allows(request, "run", key)) is not None:
            return refused
        project, missing = _project(key)
        if missing is not None:
            return missing
        try:
            action, created = stories.queue_action(project, key, "cut", by=actor_name(request))
        except stories.StoryRefused as exc:
            return _refused(exc)
        return Response(stories.action_payload(action), status=201 if created else 200)
