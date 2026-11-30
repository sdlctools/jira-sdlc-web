"""Worker profiles' API (JSW-20, ``core.profiles``) and this station's teams' (JSW-61, ``core.teams``).

| endpoint | who | what |
| -- | -- | -- |
| ``GET profiles/`` | anyone | every profile, the retired ones last |
| ``POST profiles/`` ``{name, model, effort?, note?}`` | staff | a new profile: 201, or 400 with the reason (``fields``) |
| ``PATCH profiles/<id>/`` ``{name?, model?, effort?, note?, retired?}`` | staff | edit, retire or bring back a profile; retiring one a team holds is refused, naming the teams |
| ``GET teams/`` | anyone | ``{teams, default, builtin, roles, station}``: this station's teams (each ``{id, name, default, roles: {role: profile or null}, created, updated}``), its default team's id (null: none), the built-in default (``{role: {model, effort}}``) |
| ``POST teams/`` ``{name, roles?, default?}`` | staff | a new team (``roles``: ``{role: a profile's id or null}``): 201, or 400 with the reason (``fields``) |
| ``PATCH teams/<id>/`` ``{name?, roles?, default?}`` | staff | rename it, set the roles named, make it the station's default (``true``) or leave the station with none (``false``) |
"""

from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from . import profiles, teams
from .actors import AUTH, actor_allows, actor_name
from .auth_views import CsrfErrorMixin, object_body_response
from .models import Team, WorkerProfile


def refused(exc: profiles.ProfileRefused) -> Response:
    return Response({"error": str(exc), **({"fields": exc.fields} if exc.fields else {})}, status=400)


class ProfilesView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def get(self, request):
        return Response({"profiles": profiles.all_profiles()})

    def post(self, request):
        if (denied := actor_allows(request, "settings") or object_body_response(request)) is not None:
            return denied
        try:
            profile = profiles.create_profile(request.data, by=actor_name(request))
        except profiles.ProfileRefused as exc:
            return refused(exc)
        return Response(profiles.payload(profile), status=201)


class ProfileView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def get(self, request, profile_id):
        return Response(profiles.payload(get_object_or_404(WorkerProfile, pk=profile_id)))

    def patch(self, request, profile_id):
        if (denied := actor_allows(request, "settings") or object_body_response(request)) is not None:
            return denied
        profile = get_object_or_404(WorkerProfile, pk=profile_id)
        try:
            profile = profiles.update_profile(profile, request.data, by=actor_name(request))
        except profiles.ProfileRefused as exc:
            return refused(exc)
        return Response(profiles.payload(profile))


def team_refused(exc: teams.TeamRefused) -> Response:
    return Response({"error": str(exc), **({"fields": exc.fields} if exc.fields else {})}, status=exc.status)


class TeamsView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def get(self, request):
        return Response(teams.listing())

    def post(self, request):
        if (denied := actor_allows(request, "settings") or object_body_response(request)) is not None:
            return denied
        try:
            team = teams.create_team(request.data, by=actor_name(request))
        except teams.TeamRefused as exc:
            return team_refused(exc)
        return Response(teams.payload(team), status=201)


class TeamView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def get(self, request, team_id):
        return Response(teams.payload(get_object_or_404(Team, pk=team_id)))

    def patch(self, request, team_id):
        if (denied := actor_allows(request, "settings") or object_body_response(request)) is not None:
            return denied
        team = get_object_or_404(Team, pk=team_id)
        try:
            team = teams.update_team(team, request.data, by=actor_name(request))
        except teams.TeamRefused as exc:
            return team_refused(exc)
        return Response(teams.payload(team))
