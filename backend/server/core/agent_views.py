"""Agent sessions' API (JSW-41, ``core.agents``, ``core.actors``).

| endpoint | who | what |
| -- | -- | -- |
| ``GET agent/sessions/`` | staff | the sessions (live first, then the last ended ones), the lead seat |
| ``POST agent/sessions/`` ``{role, lane?, scopes?, label?, expires_hours?}`` | staff | create one: 201 with the session and its ``code``, shown once (single use, ten minutes) |
| ``POST agent/sessions/<id>/revoke/`` | staff | end it now: its token gets 401 from then on; 409 when revoked already |
| ``POST agent/exchange/`` ``{code}`` | anyone | trade a start code for the bearer token: 201 ``{token, session}``; 403 when the code is used, expired or unknown |
| ``GET agent/me/`` | anyone | who the request is, as ``core.actors`` sees it: ``{kind, name, session?}`` |
| ``GET/POST agent/lead-seat/`` | anyone / staff or a lead agent | who holds the lead seat; take it (staff: for the user; a lead token: for itself) |

A refusal is ``{"error": reason}``. Neither a code nor a token is ever in a list, an event or a log line: each is in
one answer only, the one that made it.
"""

from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import agents
from .actors import AUTH, actor_allows, actor_name, actor_of
from .auth_views import CsrfErrorMixin
from .models import AgentSession


JSON = extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)


def _refused(exc: agents.AgentRefused) -> Response:
    return Response({"error": str(exc)}, status=exc.status)


@extend_schema_view(get=JSON, post=JSON)
class AgentSessionsView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def get(self, request):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        return Response(agents.sessions_payload())

    def post(self, request):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        try:
            session, code = agents.create(request.data, user=request.user)
        except agents.AgentRefused as exc:
            return _refused(exc)
        return Response({"session": agents.payload(session), "code": code}, status=201)


@extend_schema_view(post=JSON)
class AgentSessionRevokeView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def post(self, request, session_id):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        session = get_object_or_404(AgentSession, pk=session_id)
        try:
            session = agents.revoke(session, by=actor_name(request))
        except agents.AgentRefused as exc:
            return _refused(exc)
        return Response({"session": agents.payload(session), "seat": agents.seat_payload()})


@extend_schema_view(post=JSON)
class AgentExchangeView(APIView):
    """No session and no token: the code is the credential. Throttled as the login is."""

    authentication_classes: list = []
    permission_classes: list = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        code = request.data.get("code") if isinstance(request.data, dict) else None
        try:
            session, token = agents.exchange(code)
        except agents.AgentRefused as exc:
            return _refused(exc)
        return Response({"token": token, "session": agents.payload(session)}, status=201)


@extend_schema_view(get=JSON)
class AgentMeView(APIView):
    authentication_classes = AUTH

    def get(self, request):
        actor = actor_of(request)
        return Response({"kind": actor.kind, "name": actor.name,
                         "session": agents.payload(actor.session) if actor.agent else None})


@extend_schema_view(get=JSON, post=JSON)
class LeadSeatView(CsrfErrorMixin, APIView):
    """The lead seat: a staff session takes it for the user; a lead agent's token for its own session."""

    authentication_classes = AUTH

    def get(self, request):
        return Response(agents.seat_payload())

    def post(self, request):
        actor = actor_of(request)
        if actor.kind == "none":
            return Response({"error": "staff session required"}, status=403)
        try:
            agents.take_seat(actor.session if actor.agent else None, by=actor.name)
        except agents.AgentRefused as exc:
            return _refused(exc)
        return Response(agents.seat_payload())
