"""The plugin's question about a landing (JSW-92): ``GET landings/<id>/confirm/?key=<KEY>``.

| endpoint | who | what |
| -- | -- | -- |
| ``GET landings/<id>/confirm/?key=<KEY>`` | the landing's own job (``X-Jsw-Landing-Secret``), never a session or a run | 200 ``{confirmed, landing, key, started: user\\|policy, by}``; 409 ``{error}`` refused; 404 no such landing |

``repos.sh merge``'s landing entry (the plugin's machine/merge.sh, ``JSW_LANDING``) asks it through ``jsw.sh landing
check`` before it reads anything (contracts/jsw-api.txt ``landing-confirm``); ``core.landing.confirm`` decides.
"""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from . import landing
from .actors import AUTH, actor_of
from .agents import conversation_of

SECRET_HEADER = "HTTP_X_JSW_LANDING_SECRET"


class LandingConfirmView(APIView):
    authentication_classes = AUTH

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request, landing_id):
        try:
            answer = landing.confirm(landing_id, str(request.query_params.get("key") or ""),
                                     secret=str(request.META.get(SECRET_HEADER) or ""), caller=actor_of(request).kind,
                                     conversation=conversation_of(request))
        except landing.NotConfirmed as exc:
            return Response({"error": str(exc)}, status=exc.status)
        return Response(answer)
