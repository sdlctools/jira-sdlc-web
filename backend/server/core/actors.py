"""One actor model (JSW-41, A0a): who is calling, and what it may do.

A request's **actor** is a staff session (the human's login), an **agent** (a bearer token from ``core.agents``), or
nobody. Every write endpoint asks one function, ``actor_allows(request, scope, issue)``, which answers None (go on) or
a 403 with the reason: ``{"error": "manager-2 has no merge scope"}``. ``actor_name(request)`` is the ``by`` /
``requested_by`` every row and event records: the staff user's name, or ``manager-2 for admin``, never free text.

**A staff session may do everything it may today**, with one exception it chooses: while a lead agent holds the
lead seat, the user's own requests and assigner (``plan``) are refused until they take the seat back (Settings → Agents); an
issue's review edit, the backlog's items and the ideas stay theirs. **An agent only
what its scopes allow**, and an issue-scoped action only on its lane's issues (no lane = any issue):

| scope | lets an agent | issue-scoped |
| -- | -- | -- |
| ``read`` | the reads: open to anyone from loopback; off loopback (a station's LAN bind, JSW-45) only with a live token or a staff session (``core.front_door``) | |
| ``run`` | queue the executor or the reviewer, a revision, cancel a run; the merge-conflict card's agent and review | yes |
| ``answer`` | answer an executor's or a reviewer's question card (``RunAsk.kind == "question"``); record the user's own answer to an idea's question (JSW-52), sent as ``relayed: true`` | yes (an idea's question has no issue) |
| ``sync`` | read again now: the instances, the resources, a statuscheck, an instance's conflicts | the conflicts' |
| ``command`` | an instance's start, stop and teardown (not wipe) | yes |
| ``plan`` | the backlog's triage and requests, the ideas' writes (JSW-52: add, edit, status, promote, ask and withdraw a question), an issue's review edits, the assigner and its question cards, taking the lead seat: **the lead seat's holder only** | the review's |
| ``merge`` | merge by policy (JSW-44, ``core.merge_policy``): ``POST issues/<KEY>/merge/``, under the project's setting; the Merge button's landing stays the user's | yes |

**Granted, never standing** (``GRANTED``): ``done`` and ``wipe`` (wipe also needs ``command``), only with the user's
grant for the issue (``core.grants``: the issue's, else the project's). **Never an agent's, whatever its scopes**
(``USER_ONLY``): approving an issue, answering a permission card, the Merge button's landing (an agent's merge is by
policy), the merge screen, grants,
tool rules, worker and credential profiles, prices, onboarding (its runs' question cards included), and agent sessions
themselves.

A lead session without the seat acts as a manager with no lane. **A station session** (JSW-45: what a hub reads this
station with) holds ``read`` and ``sync`` at most, has no lane, never takes the lead seat, and is refused every other
scope here too, whatever its row says (``STATION_SCOPES``). Bearer tokens are checked on every endpoint (the default
authentication class): an unknown, revoked or expired one is a 401, ``{"error": reason}``; off loopback, the front
door (``core.front_door``) refuses a request without one (or a staff session) before any view runs.
"""

from __future__ import annotations

from dataclasses import dataclass

from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, SessionAuthentication, get_authorization_header
from rest_framework.response import Response

from . import agents, front_door
from .models import AgentSession

SCOPES = ("read", "run", "answer", "sync", "command", "plan", "merge")
# Granted per issue by the user (core.grants), never standing; the value is the scope it needs as well.
GRANTED = {"done": "", "wipe": "command"}
# The user's, whatever an agent's scopes: what each refusal says the agent can't do.
USER_ONLY = {
    "approve": "approve an issue",
    "permission": "answer a permission card",
    "land": "queue or cancel a landing with the Merge button (an agent merges by policy: POST issues/<KEY>/merge/)",
    "merge-screen": "resolve a conflict by hand",
    "grant": "set or clear a grant",
    "settings": "change settings",
}


class AgentUser:
    """``request.user`` for an agent: signed in, never staff, so a check that still asks ``is_staff`` refuses it
    (agents get less, never more)."""

    is_authenticated = True
    is_anonymous = False
    is_active = True
    is_staff = False
    is_superuser = False
    pk = None
    id = None

    def __init__(self, session: AgentSession):
        self.session = session

    def get_username(self) -> str:
        return name_of(self.session)

    def __str__(self) -> str:
        return self.get_username()


def name_of(session: AgentSession) -> str:
    return f"{session.label} for {session.user.get_username()}"[:40]


class AgentTokenAuthentication(BaseAuthentication):
    """``Authorization: Bearer <token>``: the agent session's (``core.agents``). Without the header it passes (another
    class, or nobody); with a token that doesn't open a live session it is a 401 with the reason."""

    def authenticate(self, request):
        header = get_authorization_header(request).split()
        if not header or header[0].lower() != b"bearer":
            return None
        if len(header) != 2:
            raise exceptions.AuthenticationFailed("Authorization: Bearer <token>, one token")
        # Checked (and its call recorded) already at the front door (off loopback, JSW-45): the same token.
        checked = getattr(getattr(request, "_request", request), front_door.SESSION_ATTR, None)
        if checked is not None:
            return AgentUser(checked), checked
        try:
            token = header[1].decode("ascii")
        except UnicodeDecodeError:
            raise exceptions.AuthenticationFailed("unknown agent token") from None
        try:
            session = agents.session_for_token(token, call=f"{request.method} {request.path}")
        except agents.TokenRefused as exc:
            raise exceptions.AuthenticationFailed(str(exc)) from None
        return AgentUser(session), session

    def authenticate_header(self, request):
        return 'Bearer realm="jsw"'


class AgentTokenScheme(OpenApiAuthenticationExtension):
    """The token in the OpenAPI schema (``api/schema/``): HTTP bearer."""

    target_class = "core.actors.AgentTokenAuthentication"
    name = "agentToken"

    def get_security_definition(self, auto_schema):
        return {"type": "http", "scheme": "bearer", "description": "an agent session's token (POST agent/exchange/)"}


# Every endpoint that takes a session takes a token too; the token's class first, so a bad token answers 401.
AUTH = [AgentTokenAuthentication, SessionAuthentication]


def exception_handler(exc, context):
    """DRF's, with a failed authentication in the API's ``{"error": reason}`` shape."""
    from rest_framework.views import exception_handler as drf_exception_handler  # rest_framework.views imports this

    response = drf_exception_handler(exc, context)
    if response is not None and isinstance(exc, (exceptions.AuthenticationFailed, exceptions.NotAuthenticated)):
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        response.data = {"error": detail}
    return response


@dataclass
class Actor:
    kind: str  # "staff", "agent" or "none"
    user: object = None
    session: AgentSession | None = None

    @property
    def name(self) -> str:
        if self.session is not None:
            return name_of(self.session)
        # A signed-in user who isn't staff may still add a backlog item, under their own name.
        if self.user is not None and getattr(self.user, "is_authenticated", False):
            return self.user.get_username()
        return "anonymous"

    @property
    def agent(self) -> bool:
        return self.session is not None


def actor_of(request) -> Actor:
    user = getattr(request, "user", None)
    if isinstance(user, AgentUser):
        return Actor("agent", user, user.session)
    if user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_staff", False):
        return Actor("staff", user)
    return Actor("none", user)


def actor_name(request) -> str:
    """Who a row or an event says did it: the staff user, or ``manager-2 for admin``."""
    return actor_of(request).name


def _lane_refusal(session: AgentSession, issue) -> str:
    # A lead has no lane (with the seat or without: then it acts as a manager with no lane).
    if issue is None or session.role == "lead" or not session.lane:
        return ""
    if issue not in session.lane:
        return f"{issue or 'this'} isn't in {session.label}'s lane ({', '.join(session.lane)})"
    return ""


def _seat_refusal(actor: Actor) -> str:
    holder = agents.seat_holder()
    if actor.agent:
        if holder is None or holder.pk != actor.session.pk:
            return f"the lead seat is {holder.label if holder else 'the user'}'s"
        return ""
    if holder is not None:
        return f"the lead seat is {holder.label}'s: take it back on Settings → Agents"
    return ""


def refusal(actor: Actor, scope: str, issue: str | None = None, project=None, *, seat: bool = True) -> str:
    """Why ``actor`` may not do ``scope`` (on ``issue``: "" for a thing without one), or "" when it may. ``seat``
    False: a ``plan`` action the lead seat doesn't take from a staff session (an issue's review edit, an item's
    triage); an agent still needs ``plan`` and the seat for it."""
    if scope not in SCOPES and scope not in GRANTED and scope not in USER_ONLY:
        raise ValueError(f"unknown scope {scope}")
    if actor.kind == "none":
        return "staff session required"
    if actor.kind == "staff":
        return _seat_refusal(actor) if scope == "plan" and seat else ""
    session = actor.session
    if scope in USER_ONLY:
        return f"{session.label} can't {USER_ONLY[scope]}: that is the user's"
    if session.role == "station" and scope not in agents.STATION_SCOPES:
        return f"{session.label} is a station: it reads ({', '.join(agents.STATION_SCOPES)}), never {scope}"
    if scope in GRANTED:
        needed = GRANTED[scope]
        if needed and needed not in session.scopes:
            return f"{session.label} has no {needed} scope"
        if reason := _lane_refusal(session, issue):
            return reason
        from . import grants

        if project is None or not issue or grants.allows(project, scope, issue) is None:
            return f"{session.label} can't {scope} {issue or 'this'}: that needs the user's {scope} grant for it"
        return ""
    if scope not in session.scopes:
        return f"{session.label} has no {scope} scope"
    if scope == "plan":
        if session.role != "lead":
            return f"{session.label} is a manager: plan is the lead seat's"
        if reason := _seat_refusal(actor):
            return reason
    return _lane_refusal(session, issue)


def signed_in(request) -> Response | None:
    """None for a staff session or an agent, else the 403 every write answers nobody with (before any lookup)."""
    return Response({"error": "staff session required"}, status=403) if actor_of(request).kind == "none" else None


def actor_allows(request, scope: str, issue: str | None = None, *, project=None, seat: bool = True) -> Response | None:
    """None when the request's actor may do ``scope`` (on ``issue``), else the 403 that says why. ``project`` is
    needed for the granted scopes (``done``, ``wipe``); ``seat`` as ``refusal``'s."""
    reason = refusal(actor_of(request), scope, issue, project, seat=seat)
    return Response({"error": reason}, status=403) if reason else None
