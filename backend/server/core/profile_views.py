"""Worker profiles' API (JSW-20, ``core.profiles``). A project's defaults per role are
``projects/<slug>/profiles/`` (``views.ProjectViewSet.profiles``).

| endpoint | who | what |
| -- | -- | -- |
| ``GET profiles/`` | anyone | every profile, the retired ones last |
| ``POST profiles/`` ``{name, model, effort?, note?}`` | staff | a new profile: 201, or 400 with the reason (``fields``) |
| ``PATCH profiles/<id>/`` ``{name?, model?, effort?, note?, retired?}`` | staff | edit, retire or bring back a profile |
"""

from django.shortcuts import get_object_or_404
from rest_framework.authentication import SessionAuthentication
from rest_framework.response import Response
from rest_framework.views import APIView

from . import profiles
from .auth_views import CsrfErrorMixin, object_body_response, staff_required_response
from .models import WorkerProfile


def refused(exc: profiles.ProfileRefused) -> Response:
    return Response({"error": str(exc), **({"fields": exc.fields} if exc.fields else {})}, status=400)


class ProfilesView(CsrfErrorMixin, APIView):
    authentication_classes = [SessionAuthentication]

    def get(self, request):
        return Response({"profiles": profiles.all_profiles()})

    def post(self, request):
        if (denied := staff_required_response(request) or object_body_response(request)) is not None:
            return denied
        try:
            profile = profiles.create_profile(request.data, by=request.user.get_username())
        except profiles.ProfileRefused as exc:
            return refused(exc)
        return Response(profiles.payload(profile), status=201)


class ProfileView(CsrfErrorMixin, APIView):
    authentication_classes = [SessionAuthentication]

    def get(self, request, profile_id):
        return Response(profiles.payload(get_object_or_404(WorkerProfile, pk=profile_id)))

    def patch(self, request, profile_id):
        if (denied := staff_required_response(request) or object_body_response(request)) is not None:
            return denied
        profile = get_object_or_404(WorkerProfile, pk=profile_id)
        try:
            profile = profiles.update_profile(profile, request.data, by=request.user.get_username())
        except profiles.ProfileRefused as exc:
            return refused(exc)
        return Response(profiles.payload(profile))
