"""The story page's API (JSW-73, ``core.stories``).

| endpoint | who | what |
| -- | -- | -- |
| ``GET stories/<KEY>/`` | anyone who reads | the story: its plan as last read, its features, edges, steps, own worktree and landing |
| ``POST stories/<KEY>/read/`` | ``sync`` | read the plan again (a ``read`` step) |
| ``POST stories/<KEY>/edges/`` ``{feature, depends_on, op: add\\|remove}`` | ``plan`` (the user, the lead) | "feature depends on depends_on", written to Jira |
| ``POST stories/<KEY>/features/<F>/start/`` | ``run`` (on F) | a ready feature's branch, worktree and executor run (a ``start`` step) |
| ``POST stories/<KEY>/cut/`` | ``run`` (on the story) | the story's own worktree and its QA, when the plan reads ``qa`` (a ``cut`` step; the plan's read queues it too) |

Landing the story into its base is ``POST issues/<KEY>/merge/`` (``core.views.IssueMergeView``: the ``land-story``
scope for a story).
"""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from . import instance_guard, stories
from .actors import AUTH, actor_allows, actor_name
from .auth_views import CsrfErrorMixin
from .issue_work import project_of


def _project(key: str, *, writes: bool = True):
    """The story's project, or the 404 that says it isn't one. A write is the instance guard's first (JSW-29): an
    instance doesn't write its project's checkout or Jira, story or not."""
    project = project_of(key)
    if writes and project is not None:
        instance_guard.check(instance_guard.project_refusal(project))
    if project is None or not stories.is_story(project, key):
        return None, Response({"error": f"{key} isn't a story here (a Jira Story with no parent, as the Jira sync "
                                        "last read it)"}, status=404)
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
        project, missing = _project(key)
        if missing is not None:
            return missing
        try:
            action, created = stories.queue_action(project, key, "read", by=actor_name(request))
        except stories.StoryRefused as exc:
            return _refused(exc)
        return Response(stories.action_payload(action), status=201 if created else 200)


class StoryEdgesView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    def post(self, request, key):
        if (refused := actor_allows(request, "plan", key)) is not None:
            return refused
        project, missing = _project(key)
        if missing is not None:
            return missing
        body = request.data if isinstance(request.data, dict) else {}
        op = body.get("op", "add")
        feature, depends_on = body.get("feature"), body.get("depends_on")
        if op not in ("add", "remove") or not isinstance(feature, str) or not isinstance(depends_on, str):
            return Response({"error": "body: {feature, depends_on, op: add|remove}"}, status=400)
        try:
            done = stories.edit_edge(project, key, feature=feature.strip(), depends_on=depends_on.strip(),
                                     add=op == "add", by=actor_name(request))
        except stories.StoryRefused as exc:
            return _refused(exc)
        return Response({**done, "story": stories.story_payload(project, key)}, status=201 if op == "add" else 200)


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
            action, created = stories.queue_action(project, key, "start", feature, by=actor_name(request))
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
