"""The backlog's API (JSW-35, ``core.backlog``), as actions on ``/projects/``.

| endpoint | who | what |
| -- | -- | -- |
| ``GET projects/<slug>/backlog/items/`` ``?status=&urgency=&impact=&source=&q=`` | anyone | the items, newest first, and the counts per status |
| ``POST projects/<slug>/backlog/items/`` ``{title, what?, why?, urgency?, impact?, source?, refs?, run?}`` | signed in | add an item: 201 |
| ``GET/PATCH projects/<slug>/backlog/items/<id>/`` | anyone / staff, or the user who added it while it is new | an item in full (its history, what merged into it, its requests); edit its fields |
| ``POST projects/<slug>/backlog/items/<id>/triage/``, ``…/merge/`` ``{into}``, ``…/reject/`` ``{reason}``, ``…/reopen/`` | staff | triage it, merge it into another, reject it, reopen it |
| ``GET projects/<slug>/backlog/requests/`` | anyone | the requests, newest first |
| ``POST projects/<slug>/backlog/requests/`` ``{items: [id…], title}`` | staff | combine triaged items into a draft, its text prefilled: 201 |
| ``GET/PATCH projects/<slug>/backlog/requests/<id>/`` ``{title?, text?, items?}`` | anyone / staff | a request in full (its run, its history); edit a draft |
| ``POST projects/<slug>/backlog/requests/<id>/plan/`` ``{profile?}`` | staff | queue the assigner with its text: the request, planning; a refusal leaves it a draft |
| ``POST projects/<slug>/backlog/requests/<id>/discard/``, ``…/stop/`` | staff | discard a draft; stop a request whose assigner waits for a reply |

A refusal is ``{"error": reason}``: 400 a bad value, 403 not yours to do (staff only, an instance), 409 not in this
state (another run live for the project included). ``by`` is the actor's name (``core.actors``): the staff user, or
``manager-2 for admin``. "staff" above is a staff session, or a lead agent holding the lead seat (``plan``); an agent
adds items too (its ``source`` its role unless it says one).
"""

from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import action
from rest_framework.response import Response

from . import backlog, profiles
from .actors import AUTH, actor_allows, actor_name, actor_of, refusal
from .models import BacklogItem, BacklogRequest

FILTERS = [OpenApiParameter(name, str, description=what) for name, what in (
    ("status", "new, triaged, in_request, planned, merged, rejected (comma-separated for several)"),
    ("urgency", "now, soon, later"), ("impact", "high, medium, low"),
    ("source", "human, session, run, review, lead, manager"), ("q", "text in the title, what, why or by"))]
JSON = {"request": OpenApiTypes.OBJECT, "responses": OpenApiTypes.OBJECT}


def _refused(exc: backlog.BacklogRefused) -> Response:
    return Response({"error": str(exc)}, status=exc.status)


def _staff(request, what: str, *, seat: bool = False):
    """The lead's work (``core.actors``: ``plan``): a staff session, or the lead agent holding the lead seat. Nobody
    else signed in: "only staff …", as before agents. ``seat``: a request's edit or plan, which a staff session too
    does only while the user holds the seat; an item's triage stays every staff session's."""
    actor = actor_of(request)
    if actor.kind == "none":
        return Response({"error": f"only staff {what}"}, status=403)
    if actor.kind == "staff" and not seat:
        return None
    return actor_allows(request, "plan")


def _may_triage(request) -> bool:
    actor = actor_of(request)
    return actor.kind == "staff" or (actor.agent and not refusal(actor, "plan"))


def _user(request):
    """The user row an item records as its adder: the staff user's, none for an agent (its ``by`` names it)."""
    actor = actor_of(request)
    return None if actor.agent else request.user


def _body(request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


class ProjectBacklogActions:
    """Mixed into ``ProjectViewSet`` (``lookup_field = "slug"``)."""

    def _item(self, item_id) -> BacklogItem:
        return get_object_or_404(BacklogItem.objects.select_related("project", "user"), project=self.get_object(),
                                 pk=item_id)

    def _request(self, request_id) -> BacklogRequest:
        return get_object_or_404(BacklogRequest.objects.select_related("project"), project=self.get_object(),
                                 pk=request_id)

    @extend_schema(parameters=FILTERS, **JSON)
    @action(detail=True, methods=["get", "post"], url_path="backlog/items", authentication_classes=AUTH)
    def backlog_items(self, request, slug=None):
        project = self.get_object()
        try:
            if request.method == "GET":
                return Response(backlog.list_items(project, request.query_params))
            if not request.user.is_authenticated:
                return Response({"error": "sign in to add an item"}, status=403)
            data = request.data if isinstance(request.data, dict) else None
            actor = actor_of(request)
            if actor.agent and data is not None and "source" not in data:
                data = {**data, "source": actor.session.role}  # an agent's item is the lead's or a manager's
            item = backlog.add(project, data, by=actor_name(request), user=_user(request))
        except backlog.BacklogRefused as exc:
            return _refused(exc)
        return Response(backlog.item_payload(item, detail=True), status=201)

    @extend_schema(**JSON)
    @action(detail=True, methods=["get", "patch"], url_path=r"backlog/items/(?P<item_id>[0-9]+)",
            authentication_classes=AUTH)
    def backlog_item(self, request, slug=None, item_id=None):
        item = self._item(item_id)
        if request.method == "PATCH":
            try:
                item = backlog.edit(item, request.data if isinstance(request.data, dict) else None,
                                    by=actor_name(request), user=_user(request),
                                    staff=_may_triage(request))
            except backlog.BacklogRefused as exc:
                return _refused(exc)
        return Response(backlog.item_payload(item, detail=True))

    def _item_action(self, request, item_id, what: str, call):
        if (refused := _staff(request, what)) is not None:
            return refused
        item = self._item(item_id)
        try:
            item = call(item, _body(request), actor_name(request))
        except backlog.BacklogRefused as exc:
            return _refused(exc)
        return Response(backlog.item_payload(item, detail=True))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/items/(?P<item_id>[0-9]+)/triage",
            authentication_classes=AUTH)
    def backlog_item_triage(self, request, slug=None, item_id=None):
        return self._item_action(request, item_id, "triage items", lambda item, _b, by: backlog.triage(item, by=by))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/items/(?P<item_id>[0-9]+)/merge",
            authentication_classes=AUTH)
    def backlog_item_merge(self, request, slug=None, item_id=None):
        def call(item, body, by):
            into = body.get("into")
            if not isinstance(into, int) and not (isinstance(into, str) and into.isdigit()):
                raise backlog.BacklogRefused("say which item it merges into (into: its id)", 400)
            return backlog.merge(item, int(into), by=by)
        return self._item_action(request, item_id, "merge items", call)

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/items/(?P<item_id>[0-9]+)/reject",
            authentication_classes=AUTH)
    def backlog_item_reject(self, request, slug=None, item_id=None):
        return self._item_action(request, item_id, "reject items",
                                 lambda item, body, by: backlog.reject(item, reason=body.get("reason"), by=by))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/items/(?P<item_id>[0-9]+)/reopen",
            authentication_classes=AUTH)
    def backlog_item_reopen(self, request, slug=None, item_id=None):
        return self._item_action(request, item_id, "reopen items", lambda item, _b, by: backlog.reopen(item, by=by))

    @extend_schema(**JSON)
    @action(detail=True, methods=["get", "post"], url_path="backlog/requests",
            authentication_classes=AUTH)
    def backlog_requests(self, request, slug=None):
        project = self.get_object()
        if request.method == "GET":
            return Response(backlog.list_requests(project))
        if (refused := _staff(request, "make a request", seat=True)) is not None:
            return refused
        body = _body(request)
        try:
            req = backlog.make_request(project, body.get("items"), title=body.get("title"),
                                       by=actor_name(request))
        except backlog.BacklogRefused as exc:
            return _refused(exc)
        return Response(backlog.request_payload(req, detail=True), status=201)

    @extend_schema(**JSON)
    @action(detail=True, methods=["get", "patch"], url_path=r"backlog/requests/(?P<request_id>[0-9]+)",
            authentication_classes=AUTH)
    def backlog_request(self, request, slug=None, request_id=None):
        req = self._request(request_id)
        if request.method == "GET":
            return Response(backlog.read_request(req))
        if (refused := _staff(request, "edit a request", seat=True)) is not None:
            return refused
        try:
            req = backlog.edit_request(req, request.data if isinstance(request.data, dict) else None,
                                       by=actor_name(request))
        except backlog.BacklogRefused as exc:
            return _refused(exc)
        return Response(backlog.request_payload(req, detail=True))

    def _request_action(self, request, request_id, what: str, call):
        if (refused := _staff(request, what, seat=True)) is not None:
            return refused
        req = self._request(request_id)
        try:
            req = call(req, _body(request), actor_name(request))
        except backlog.BacklogRefused as exc:
            return Response({"error": str(exc), "request": backlog.read_request(req)}, status=exc.status)
        except profiles.ProfileRefused as exc:
            return Response({"error": str(exc)}, status=400)
        return Response(backlog.request_payload(req, detail=True))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/requests/(?P<request_id>[0-9]+)/plan",
            authentication_classes=AUTH)
    def backlog_request_plan(self, request, slug=None, request_id=None):
        return self._request_action(
            request, request_id, "plan a request",
            lambda req, body, by: backlog.plan(req, by=by, profile=profiles.pick(body.get("profile"))))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/requests/(?P<request_id>[0-9]+)/discard",
            authentication_classes=AUTH)
    def backlog_request_discard(self, request, slug=None, request_id=None):
        return self._request_action(request, request_id, "discard a request",
                                    lambda req, _b, by: backlog.discard_request(req, by=by))

    @extend_schema(**JSON)
    @action(detail=True, methods=["post"], url_path=r"backlog/requests/(?P<request_id>[0-9]+)/stop",
            authentication_classes=AUTH)
    def backlog_request_stop(self, request, slug=None, request_id=None):
        return self._request_action(request, request_id, "stop a request",
                                    lambda req, _b, by: backlog.stop(req, by=by))
