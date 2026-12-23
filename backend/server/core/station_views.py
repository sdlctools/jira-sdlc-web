"""The hub's stations API (JSW-45, ``core.stations``): Settings → Stations.

| endpoint | who | what |
| -- | -- | -- |
| ``GET station/`` | anyone (a read; off loopback, a hub's token) | this machine, as a hub reads it: its repos' commits, its Dagster, its last update (``core.this_station``) |
| ``GET stations/`` | anyone (a read) | the hub first, then each station: its handshake, health, last seen, token expiry, live runs, refusal, whether it is ready and how far its code is from this hub's; the kinds and which are offered |
| ``POST stations/`` ``{name, kind, url, code}`` | staff | add one: the code traded at the station's ``agent/exchange/``, its token kept in a file, then checked; 201 with the row |
| ``POST stations/<id>/repair/`` ``{code}`` | staff | a new start code: the token file replaced, the row kept, then checked |
| ``POST stations/<id>/check/`` | staff, or an agent with ``sync`` | check it now |
| ``PATCH stations/<id>/`` ``{web_url}`` | staff | its web address (JSW-46): where a copied run's link opens, ``""`` for none |
| ``DELETE stations/<id>/`` | staff | remove it: the row, its token file and its copies (JSW-46) |

A refusal is ``{"error": reason}`` (with ``fields`` for a field's); 502 when the station didn't answer. No answer here
carries a code or a token.
"""

from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.response import Response
from rest_framework.views import APIView

from . import stations, this_station
from .actors import AUTH, actor_allows, actor_name
from .auth_views import CsrfErrorMixin
from .models import Station

JSON = extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)


def _refused(exc: stations.StationRefused) -> Response:
    body = {"error": str(exc)}
    if exc.fields:
        body["fields"] = exc.fields
    return Response(body, status=exc.status)


@extend_schema_view(get=JSON)
class ThisStationView(APIView):
    authentication_classes = AUTH

    def get(self, request):
        return Response(this_station.payload())


@extend_schema_view(get=JSON, post=JSON)
class StationsView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def get(self, request):
        return Response(stations.stations_payload())

    def post(self, request):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        try:
            station = stations.add(request.data, by=actor_name(request))
        except stations.StationRefused as exc:
            return _refused(exc)
        return Response({"station": stations.payload(station)}, status=201)


@extend_schema_view(patch=JSON, delete=JSON)
class StationView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def patch(self, request, station_id):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        station = get_object_or_404(Station, pk=station_id)
        if not isinstance(request.data, dict) or set(request.data) != {"web_url"}:
            return Response({"error": "the body is {web_url}: its other fields are the pairing's"}, status=400)
        try:
            station = stations.set_web_url(station, request.data.get("web_url"), by=actor_name(request))
        except stations.StationRefused as exc:
            return _refused(exc)
        return Response({"station": stations.payload(station)})

    def delete(self, request, station_id):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        stations.remove(get_object_or_404(Station, pk=station_id), by=actor_name(request))
        return Response({"removed": station_id})


@extend_schema_view(post=JSON)
class StationRepairView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def post(self, request, station_id):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        station = get_object_or_404(Station, pk=station_id)
        code = request.data.get("code") if isinstance(request.data, dict) else None
        try:
            station = stations.repair(station, code, by=actor_name(request))
        except stations.StationRefused as exc:
            return _refused(exc)
        return Response({"station": stations.payload(station)})


@extend_schema_view(post=JSON)
class StationCheckView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def post(self, request, station_id):
        if (refused := actor_allows(request, "sync")) is not None:
            return refused
        station = stations.check(get_object_or_404(Station, pk=station_id), by=actor_name(request))
        return Response({"station": stations.payload(station)})
