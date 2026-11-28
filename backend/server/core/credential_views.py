"""Credential profiles' API (JSW-37, ``core.credential_profiles``): the Profiles page. Staff only, reads too: the
listing names the machine's profiles, their owners and the projects using them (never a value).

| endpoint | who | what |
| -- | -- | -- |
| ``GET credential-profiles/`` | staff | every profile: name, owners, per-key state, mode, the projects using it; the default |
| ``POST credential-profiles/`` ``{name, <the seven keys>, PROFILE_GITHUB_OWNERS}`` | staff | a new profile (0600); 201 |
| ``GET credential-profiles/<name>/`` | staff | one profile |
| ``PATCH credential-profiles/<name>/`` ``{KEY: value, …}`` | staff | replace keys (a token, the owners); reruns the users' checks |

A value never comes back: not in an answer, an error, an event or a log line.
"""

from django.views.decorators.debug import sensitive_variables
from rest_framework.authentication import SessionAuthentication
from rest_framework.response import Response
from rest_framework.views import APIView

from . import credential_profiles
from .auth_views import CsrfErrorMixin, object_body_response, staff_required_response


def refused(exc: credential_profiles.ProfileRefused, status: int = 400) -> Response:
    return Response({"error": str(exc), **({"fields": exc.fields} if exc.fields else {})}, status=status)


class CredentialProfilesView(CsrfErrorMixin, APIView):
    authentication_classes = [SessionAuthentication]

    def get(self, request):
        if (denied := staff_required_response(request)) is not None:
            return denied
        return Response(credential_profiles.listing())

    @sensitive_variables("request")
    def post(self, request):
        if (denied := staff_required_response(request) or object_body_response(request)) is not None:
            return denied
        try:
            return Response(credential_profiles.create_profile(request.data, by=request.user.get_username()), status=201)
        except credential_profiles.ProfileRefused as exc:
            return refused(exc)


class CredentialProfileView(CsrfErrorMixin, APIView):
    authentication_classes = [SessionAuthentication]

    def get(self, request, name):
        if (denied := staff_required_response(request)) is not None:
            return denied
        try:
            if not credential_profiles.profile_path(name).is_file():
                return Response({"error": f"no profile {name}"}, status=404)
            return Response(credential_profiles.payload(name))
        except credential_profiles.ProfileRefused as exc:
            return refused(exc)

    @sensitive_variables("request")
    def patch(self, request, name):
        if (denied := staff_required_response(request) or object_body_response(request)) is not None:
            return denied
        try:
            return Response(credential_profiles.update_profile(name, request.data, by=request.user.get_username()))
        except credential_profiles.ProfileRefused as exc:
            return refused(exc, 404 if str(exc).startswith("no profile") else 400)
