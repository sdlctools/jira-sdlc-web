"""The plugin's question about a user command (JSW-92): ``GET entries/<id>/confirm/?key=<KEY>&command=<command>``.

| endpoint | who | what |
| -- | -- | -- |
| ``GET entries/<id>/confirm/?key=<KEY>&command=<command>`` | the entry's own job (``X-Jsw-Entry-Secret``), never a session, a run or a conversation | 200 ``{confirmed, entry, key, command, started: user\\|policy, by}`` (the entry is used); 409 ``{error}`` refused; 404 no such entry |

``repos.sh``'s guard asks it through ``jsw.sh entry check`` before any user command run through the app's entry
(the plugin's contracts/user-entry.txt, jsw-api.txt ``entry-confirm``); ``core.entries.confirm`` decides.
"""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from . import entries
from .actors import AUTH, actor_of
from .agents import conversation_of

SECRET_HEADER = "HTTP_X_JSW_ENTRY_SECRET"


class EntryConfirmView(APIView):
    authentication_classes = AUTH

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request, entry_id):
        try:
            answer = entries.confirm(entry_id, str(request.query_params.get("key") or ""),
                                     str(request.query_params.get("command") or ""),
                                     secret=str(request.META.get(SECRET_HEADER) or ""), caller=actor_of(request).kind,
                                     conversation=conversation_of(request))
        except entries.NotConfirmed as exc:
            return Response({"error": str(exc)}, status=exc.status)
        return Response(answer)
