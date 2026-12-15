"""The epics' API (JSW-76, ``core.epics``).

| endpoint | who | what |
| -- | -- | -- |
| ``GET projects/<slug>/epics/`` | anyone | every Epic of the project (the read model), newest first, each with its done and left |
| ``POST projects/<slug>/epics/`` ``{summary, description?}`` | ``plan`` | a new Epic in Jira (``jira.sh issue create --type Epic`` as the assigner), read back: 201 ``{key, read, epic}`` |
| ``GET epics/<KEY>/`` | anyone | the epic's page: its issues and stories, its linked ideas, items, requests, jobs and refs, done and left per kind and in all |
| ``GET epics/<KEY>/jira/`` | anyone | the epic as Jira holds it now (its description as Markdown), read live |
| ``POST epics/<KEY>/links/`` ``{kind, target, op: add\\|remove}`` | ``plan`` | link a thing to the epic, or unlink it: ``kind`` idea, item, request, job (``target`` its id: a thing on another epic moves) or ref (``target`` a doc path or a URL): the epic's page |

``plan`` is the ideas' and the backlog's rule (``core.actors``): a staff session, or the live lead conversation; a
manager or a station is refused. A refusal is ``{"error": reason}``: 400 a bad value, 403 not yours to do (an instance
creates no epic), 404 not an epic here or not linked, 409 linked already, 502 Jira's failure.
"""

from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from . import epics
from .actors import AUTH, actor_allows, actor_name
from .auth_views import CsrfErrorMixin
from .issue_work import project_of
from .models import Project


def _refused(exc: epics.EpicRefused) -> Response:
    return Response({"error": str(exc)}, status=exc.status)


def _body(request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


def _project(key: str):
    """The epic's project, or the 404 that says it isn't one."""
    project = project_of(key)
    if project is None or not epics.epics_qs(project).filter(key=key).exists():
        return None, Response({"error": epics.not_an_epic(key)}, status=404)
    return project, None


class ProjectEpicsView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request, slug):
        return Response(epics.list_epics(get_object_or_404(Project, slug=slug)))

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    def post(self, request, slug):
        if (refused := actor_allows(request, "plan")) is not None:
            return refused
        project = get_object_or_404(Project, slug=slug)
        body = _body(request)
        try:
            made = epics.create(project, summary=body.get("summary"), description=body.get("description"),
                                by=actor_name(request))
            page = epics.epic_payload(project, made["key"]) if made["read"] else None
        except epics.EpicRefused as exc:
            return _refused(exc)
        return Response({**made, "epic": page}, status=201)


class EpicView(APIView):
    authentication_classes = AUTH

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request, key):
        project, missing = _project(key)
        if missing is not None:
            return missing
        return Response(epics.epic_payload(project, key))


class EpicJiraView(APIView):
    authentication_classes = AUTH

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request, key):
        project, missing = _project(key)
        if missing is not None:
            return missing
        try:
            return Response(epics.description(project, key))
        except epics.EpicRefused as exc:
            return _refused(exc)


class EpicLinksView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    def post(self, request, key):
        if (refused := actor_allows(request, "plan")) is not None:
            return refused
        project, missing = _project(key)
        if missing is not None:
            return missing
        body = _body(request)
        op = body.get("op", "add")
        if op not in ("add", "remove"):
            return Response({"error": "body: {kind, target, op: add|remove}"}, status=400)
        try:
            if op == "add":
                epics.link(project, key, body.get("kind"), body.get("target"), by=actor_name(request))
            else:
                epics.unlink(project, key, body.get("kind"), body.get("target"), by=actor_name(request))
        except epics.EpicRefused as exc:
            return _refused(exc)
        return Response(epics.epic_payload(project, key), status=201 if op == "add" else 200)
