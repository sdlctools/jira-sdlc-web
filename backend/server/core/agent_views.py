"""Agent sessions' API (JSW-41, JSW-55, ``core.agents``, ``core.actors``).

| endpoint | who | what |
| -- | -- | -- |
| ``GET agent/sessions/`` | staff | the sessions (the newest 50: live, waiting for their code, ended) |
| ``POST agent/sessions/`` ``{role, lane?, scopes?, label?, expires_hours?}`` | staff | create a manager or a station: 201 with the session and its ``code``, shown once (single use, ten minutes); a lead is made at ``agent/lead/`` |
| ``POST agent/sessions/<id>/revoke/`` | staff | end it now (a lead conversation too): its token gets 401 from then on; 409 when ended already |
| ``POST agent/exchange/`` ``{code}``, the header ``X-Jsw-Conversation: <id>`` | anyone | trade a start code for the bearer token: 201 ``{token, session}``, the session bound to that conversation (to none without the header; a lead's code needs it, and its exchange hands the lead over); 403 when the code is used, expired or unknown |
| ``GET agent/me/`` | anyone | who the request is, as ``core.actors`` sees it: ``{kind, name, session?}``; a lead's ``session.away`` is its away grant as it stands now (``on``, ``until``, ``ended``, ``boxes``, ``in_force``) |
| ``GET agent/lead/`` | staff | the Lead view: the live lead conversation, the ones waiting for their code, the past ones, away mode's boxes |
| ``POST agent/lead/`` ``{label?}`` | staff | a new lead conversation: 201 with the session, its ``code`` and the ``command`` to start it with, shown once. It ends nobody until its code is exchanged |
| ``PUT agent/lead/away/`` ``{on?, boxes?, until?}`` | staff | set the live lead's away grant; 409 with no live lead |

A refusal is ``{"error": reason}``. Neither a code nor a token is ever in a list, an event or a log line: each is in
one answer only, the one that made it. A token sent from a conversation its session isn't bound to is a 401 on every
endpoint (``agents.session_for_token``).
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
        return Response({"session": agents.payload(session)})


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
            session, token = agents.exchange(code, agents.conversation_of(request))
        except agents.AgentRefused as exc:
            return _refused(exc)
        return Response({"token": token, "session": agents.payload(session)}, status=201)


@extend_schema_view(get=JSON)
class AgentMeView(APIView):
    authentication_classes = AUTH

    def get(self, request):
        actor = actor_of(request)
        if actor.agent:
            agents.expire_away()  # an away mode past its end is said as ended, with its event, before it is shown
            actor.session.refresh_from_db()
        return Response({"kind": actor.kind, "name": actor.name,
                         "session": agents.payload(actor.session) if actor.agent else None})


@extend_schema_view(get=JSON, post=JSON)
class LeadView(CsrfErrorMixin, APIView):
    """The Lead view (JSW-55): the lead conversations, and a new one's code."""

    authentication_classes = AUTH

    def get(self, request):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        return Response(agents.lead_payload())

    def post(self, request):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        try:
            session, code = agents.create_lead(request.data, user=request.user)
        except agents.AgentRefused as exc:
            return _refused(exc)
        return Response({"session": agents.payload(session), "code": code,
                         "command": agents.LEAD_COMMAND.format(code=code)}, status=201)


@extend_schema_view(put=JSON)
class LeadAwayView(CsrfErrorMixin, APIView):
    """Away mode (JSW-55): the user's grant to the live lead. Never an agent's to change, the lead's included."""

    authentication_classes = AUTH

    def put(self, request):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        try:
            agents.set_away(request.data, by=actor_name(request))
        except agents.AgentRefused as exc:
            return _refused(exc)
        return Response(agents.lead_payload())
