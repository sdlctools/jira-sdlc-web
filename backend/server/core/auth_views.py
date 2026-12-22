"""Human session authentication: one staff user, Django session + CSRF.

Copied from controlfreak@ada8bed (core/auth_views.py), then owned here.
Every write asks ``core.actors.actor_allows`` (JSW-41): a staff session, or an agent's token within its scopes.
"""

from django.contrib.auth import authenticate, login, logout
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .actors import AUTH
from .instance_guard import payload as instance_payload


def session_payload(request):
    user = getattr(request, "user", None)
    authenticated = bool(user is not None and getattr(user, "is_authenticated", False))
    return {
        "authenticated": authenticated,
        "username": user.get_username() if authenticated else "",
        "is_staff": bool(user.is_staff) if authenticated else False,
        # This app as instance N (null for the main app), the station it runs on and the main app's UI (JSW-126).
        **instance_payload(),
        # For a page whose browser keeps its cookies from it: ours in the Chrome extension's side panel (backlog 918), where
        # the session cookie goes with a request but document.cookie is empty. Only our own origin can read it: no answer
        # of ours, nor of the frontend's server in front of us (vite.config.ts, cors), has an Access-Control-Allow-* header.
        "csrf_token": get_token(request),
    }


def staff_required_response(request):
    """Return a 403 response unless ``request`` has a staff session user. Kept for code written before the actor
    model (JSW-41); new code asks ``core.actors.actor_allows``. An agent is never staff here: it is refused."""
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False) or not user.is_staff:
        return Response({"error": "staff session required"}, status=403)
    return None


def object_body_response(request):
    """Return a 400 response unless the request body is a JSON object."""
    if not isinstance(getattr(request, "data", None), dict):
        return Response({"error": "body must be an object"}, status=400)
    return None


class CsrfErrorMixin:
    """Map DRF's CSRF ``detail`` error onto the API's ``error`` shape."""

    def handle_exception(self, exc):
        if isinstance(exc, PermissionDenied):
            detail = getattr(exc, "detail", "")
            text = detail if isinstance(detail, str) else str(detail)
            if "CSRF Failed" in text:
                return Response({"error": text}, status=403)
        return super().handle_exception(exc)


@method_decorator(ensure_csrf_cookie, name="dispatch")
class SessionView(CsrfErrorMixin, APIView):
    # A bearer token too (JSW-41): a bad, revoked or expired one is a 401 here as on every endpoint.
    authentication_classes = AUTH

    def get(self, request):
        return Response(session_payload(request), status=200)


@method_decorator(csrf_protect, name="dispatch")
class LoginView(CsrfErrorMixin, APIView):
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        error = object_body_response(request)
        if error is not None:
            return error
        username = request.data.get("username")
        password = request.data.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            return Response({"error": "invalid username or password"}, status=400)
        user = authenticate(request._request, username=username, password=password)
        if user is None:
            return Response({"error": "invalid username or password"}, status=400)
        if not user.is_staff:
            return Response({"error": "staff only"}, status=403)
        login(request._request, user)
        request.user = user
        return Response(session_payload(request), status=200)


@method_decorator(csrf_protect, name="dispatch")
class LogoutView(CsrfErrorMixin, APIView):
    authentication_classes = [SessionAuthentication]

    def post(self, request):
        logout(request._request)
        return Response(status=204)

