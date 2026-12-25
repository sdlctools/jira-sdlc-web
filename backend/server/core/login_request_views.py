"""Signing in by a link: the API (``core.login_requests``).

| endpoint | who | what |
| -- | -- | -- |
| ``POST agent/requests/`` ``{label?, scopes?, lane?, hours?, again?, replaces?}``, the header ``X-Jsw-Conversation`` | anyone on this computer | ask: 201 ``{request: {id, check, label, scopes, lane, hours, left_out, expires_at, minutes, path, web}, secret}``, the secret in this answer only. ``again``: scopes a request can't give are left out (``left_out``), not refused. ``replaces``: the secret of the asker's earlier request, which ends |
| ``POST agent/requests/state/`` ``{secret, wait?}`` | the secret | ``{state}``, waiting up to ``wait`` seconds (0-25) while it is ``pending``; never the token. 404: no request answers to it |
| ``POST agent/requests/collect/`` ``{secret}``, the same header | the secret, from the conversation that asked | 201 ``{token, session}``, once; 409 before the user's answer, after a deny or its end, and the second time |
| ``GET agent/requests/`` | staff | ``{requests}``: the ones waiting for an answer |
| ``GET agent/requests/<id>/`` | staff | one, whatever its state |
| ``POST agent/requests/<id>/allow/`` ``{scopes?, hours?}`` | staff | allow it, as asked or with less; 409 when it was answered or ended |
| ``POST agent/requests/<id>/deny/`` | staff | deny it; 409 likewise |

The first three are the session's: no token and no session is read there (an expired token asks again), the caller's
address must be this computer's, and the call must say its body is JSON (``AskerView.initial``: an empty one too, which
no parser reads, and before it counts for the throttle), so a web page of another site can't ask from the user's browser
(a form post is refused, a JSON one needs a leave this app never gives). A secret goes in a body, never in a
URL. A refusal is ``{"error": reason}``.
"""

import time

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.exceptions import UnsupportedMediaType
from rest_framework.parsers import JSONParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import agents, events, front_door, login_requests
from .actors import AUTH, actor_allows
from .agents import AgentRefused
from .auth_views import CsrfErrorMixin
from .models import LoginRequest

JSON = extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
MAX_WAIT_S = 25


def _refused(exc: AgentRefused) -> Response:
    return Response({"error": str(exc)}, status=exc.status)


class AskerView(APIView):
    """The session's side: from this computer, JSON only, no credentials read."""

    authentication_classes: list = []
    permission_classes: list = []
    parser_classes = [JSONParser]
    throttle_classes = [ScopedRateThrottle]

    def initial(self, request, *args, **kwargs):
        if request.method == "POST" and request.META.get("CONTENT_TYPE", "").split(";")[0].strip().lower() != "application/json":
            raise UnsupportedMediaType(request.META.get("CONTENT_TYPE", ""))
        super().initial(request, *args, **kwargs)

    def post(self, request):
        if not front_door.is_loopback(request.META.get("REMOTE_ADDR")):
            return Response({"error": login_requests.ONLY_HERE}, status=403)
        if not isinstance(request.data, dict):
            return Response({"error": "body must be an object"}, status=400)
        try:
            return self.answer(request)
        except AgentRefused as exc:
            return _refused(exc)


@extend_schema_view(get=JSON, post=JSON)
class LoginRequestsView(AskerView):
    throttle_scope = "login_request"

    def _asking(self) -> bool:  # the schema generator reads the view with no request
        return getattr(self.request, "method", "POST") == "POST"

    def get_authenticators(self):
        return [] if self._asking() else [cls() for cls in AUTH]

    def get_throttles(self):
        return super().get_throttles() if self._asking() else []

    def get(self, request):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        return Response(login_requests.listed())

    def answer(self, request):
        row, secret, left_out = login_requests.ask(
            request.data, conversation=agents.conversation_of(request), address=request.META["REMOTE_ADDR"])
        return Response({"request": login_requests.asked(row, left_out), "secret": secret}, status=201)


@extend_schema_view(post=JSON)
class LoginRequestStateView(AskerView):
    throttle_scope = "login_request_wait"

    def answer(self, request):
        secret, wait = request.data.get("secret"), request.data.get("wait", 0)
        if isinstance(wait, bool) or not isinstance(wait, int) or not 0 <= wait <= MAX_WAIT_S:
            raise AgentRefused(f"wait must be a whole number of seconds, 0 to {MAX_WAIT_S}")
        found = login_requests.state_of(secret)
        if wait and found == "pending":
            deadline = time.monotonic() + wait
            with events.Listener() as listener:  # LISTEN first, then read: an answer between the two still wakes it
                while (found := login_requests.state_of(secret)) == "pending":
                    if (left := deadline - time.monotonic()) <= 0:
                        break
                    listener.wait(left)
        return Response({"state": found})


@extend_schema_view(post=JSON)
class LoginRequestCollectView(AskerView):
    throttle_scope = "login_request_wait"

    def answer(self, request):
        session, token = login_requests.collect(request.data.get("secret"), conversation=agents.conversation_of(request))
        return Response({"token": token, "session": agents.payload(session)}, status=201)


@extend_schema_view(get=JSON)
class LoginRequestView(APIView):
    authentication_classes = AUTH

    def get(self, request, public_id):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        row = LoginRequest.objects.select_related("answered_by", "session").filter(public_id=public_id).first()
        if row is None:
            return Response({"error": "no such sign-in request"}, status=404)
        return Response(login_requests.payload(row))


@extend_schema_view(post=JSON)
class LoginRequestAnswerView(CsrfErrorMixin, APIView):
    """The user's click: a staff session with its CSRF token. No agent's token opens it (``core.actors.USER_ONLY``)."""

    authentication_classes = AUTH
    allow = True

    def post(self, request, public_id):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        try:
            row = (login_requests.allow(public_id, request.data, user=request.user) if self.allow
                   else login_requests.deny(public_id, user=request.user))
        except AgentRefused as exc:
            return _refused(exc)
        return Response(login_requests.payload(row))
