"""The front door (JSW-45, stations N0): off loopback, every request authenticates.

The app trusts loopback: the main app and its instances bind 127.0.0.1, and a request from there behaves as it always
has (the reads open, a bad bearer token a 401 where DRF or ``stream_views`` check it). A machine that is a **station**
also binds its API on its LAN address (``JSW_LAN_BIND``, ``./stack``), so a hub can read it; from then on a request may
come from another machine, and ``FrontDoor`` decides it, for every URL (DRF's, the plain views', ``admin/``,
``api/schema/``, ``api/docs/``, ``status/*``), before any view runs:

| the request's client address (``REMOTE_ADDR``, never a header) | what it needs |
| -- | -- |
| loopback (``127.0.0.0/8``, ``::1``, an IPv4-mapped ``::ffff:127.x``) | nothing more than today |
| anything else, or none | a live bearer token (``core.agents``: ``Authorization: Bearer <token>``) or a staff session; else a 401, ``{"error": reason}`` |

**The two ways in without either**: ``POST agent/exchange/`` (a hub trades a station's start code for its token; the
code is the credential) and ``POST auth/login/`` (a staff session is accepted, so its login is reachable). Both are
throttled (``login``, 10/min). The login is CSRF-protected: a 401 here carries the CSRF cookie, so a client that was
refused can sign in next.

``X-Forwarded-For`` and every other header about the client are ignored: nothing in front of the app is trusted to say
who called. The
token check is ``agents.session_for_token``, the one DRF's ``AgentTokenAuthentication`` uses (the conversation a bound
session answers to included: ``X-Jsw-Conversation``, JSW-55, the one header read here, and only to refuse); the session
it opens is kept on the request, so the call is checked (and recorded) once.

Asking to sign in by a link (``core.login_requests``) is not among them: it is for this computer only, so off loopback it
is refused here, and with a token or a session by its own views.

**On the way out**, an answer to a session near its end carries ``X-Jsw-Ends-In``, the seconds left; one to the live
lead, ``X-Jsw-Threads-Changed`` while the user's changes to the open threads aren't confirmed read (``core.lead_threads``).
"""

from __future__ import annotations

import ipaddress

from django.http import JsonResponse
from django.middleware.csrf import get_token

from . import agents, lead_threads

# The paths reachable off loopback with neither a token nor a session: both throttled, both POST.
OPEN = {"/api/v1/agent/exchange/", "/api/v1/auth/login/"}
SESSION_ATTR = "jsw_agent_session"
CALLER_ATTR = "jsw_calling_session"  # set by core.actors once it opened the session itself (loopback)
ENDS_IN_HEADER = "X-Jsw-Ends-In"  # seconds: only while ``agents.ends_soon``
THREADS_HEADER = "X-Jsw-Threads-Changed"  # to the live lead: how many changes of the user's it hasn't confirmed reading
NEEDED = "off loopback, a bearer token (Authorization: Bearer <token>) or a staff session is required"


def is_loopback(address: str | None) -> bool:
    """Whether a client address is this machine's loopback; anything unparseable is not (fail closed)."""
    try:
        ip = ipaddress.ip_address(str(address or "").strip())
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def bearer(request) -> str | None:
    """The bearer token of a request (``None`` without one); a malformed header is ``""``, refused as a token."""
    header = request.META.get("HTTP_AUTHORIZATION", "").split()
    if not header or header[0].lower() != "bearer":
        return None
    return header[1] if len(header) == 2 else ""


def _refused(request, reason: str) -> JsonResponse:
    get_token(request)  # the CSRF cookie, set on the way out: the staff login can follow
    response = JsonResponse({"error": reason}, status=401)
    response["WWW-Authenticate"] = 'Bearer realm="jsw"'
    return response


def refusal(request) -> JsonResponse | None:
    """The 401 a request gets at the front door, or None (go on)."""
    if is_loopback(request.META.get("REMOTE_ADDR")):
        return None
    if request.path in OPEN and request.method == "POST":
        return None
    token = bearer(request)
    if token is not None:
        if not token:
            return _refused(request, "Authorization: Bearer <token>, one token")
        try:
            session = agents.session_for_token(token, call=f"{request.method} {request.path}",
                                               conversation=agents.conversation_of(request))
        except agents.TokenRefused as exc:
            return _refused(request, str(exc))
        setattr(request, SESSION_ATTR, session)
        return None
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and user.is_staff:
        return None
    return _refused(request, NEEDED)


class FrontDoor:
    """The middleware: after ``AuthenticationMiddleware`` (a staff session is read from the cookie)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = refusal(request) or self.get_response(request)
        # The session a bearer token opened, here or in ``core.actors``: near its end, each answer says so.
        session = getattr(request, SESSION_ATTR, None) or getattr(request, CALLER_ATTR, None)
        if session is not None and agents.ends_soon(session):
            response[ENDS_IN_HEADER] = str(agents.ends_in(session))
        if session is not None and session.role == "lead" and (changed := lead_threads.unread()):
            response[THREADS_HEADER] = str(changed)
        return response
