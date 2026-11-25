"""The run's own side of its asks (onboarding slice 4b): what ``core/permit_mcp.py`` calls.

| endpoint | who | what |
| -- | -- | -- |
| ``POST setup-runs/<id>/asks/`` ``{tool_name, input, tool_use_id}`` | the run | file a question or a permission prompt; 409 once the run isn't running |
| ``GET setup-runs/<id>/asks/<ask>/`` | the run | its status and, once decided, the answer |

**Who**: the run's permit server only, by the token in its environment (``X-JSW-Run-Token``,
compared with the hash ``SetupRun`` keeps). No session, so no CSRF; a wrong or missing token is a
403 that says nothing about the run. The human answers through ``setup_views`` with a staff session.
"""

from rest_framework.response import Response
from rest_framework.views import APIView

from . import asks
from .models import SetupRun

TOKEN_HEADER = "HTTP_X_JSW_RUN_TOKEN"


def _run(request, run_id) -> SetupRun | None:
    run = SetupRun.objects.filter(pk=run_id).first()
    return run if run is not None and asks.token_ok(run, request.META.get(TOKEN_HEADER)) else None


FORBIDDEN = {"error": "this run's token is required"}


class RunAsksView(APIView):
    authentication_classes: list = []
    permission_classes: list = []

    def post(self, request, run_id):
        run = _run(request, run_id)
        if run is None:
            return Response(FORBIDDEN, status=403)
        try:
            ask = asks.file_ask(run, request.data)
        except asks.RunNotRunning as exc:
            return Response({"error": str(exc)}, status=409)
        except asks.AskRefused as exc:
            return Response({"error": str(exc)}, status=400)
        return Response(asks.ask_for_permit(ask), status=201)


class RunAskView(APIView):
    authentication_classes: list = []
    permission_classes: list = []

    def get(self, request, run_id, ask_id):
        run = _run(request, run_id)
        ask = run.asks.filter(pk=ask_id).first() if run is not None else None
        if ask is None:
            return Response(FORBIDDEN, status=403)
        return Response(asks.ask_for_permit(ask))
