"""QA's endpoints (JSW-51, ``core.qa``): this station's QA setting, and a QA run's evidence.

| endpoint | who | what |
| -- | -- | -- |
| ``GET qa-setting/`` | anyone | ``{enabled, profile, station, default_model, updated_by, updated}``: whether this station runs QA |
| ``PUT qa-setting/`` ``{enabled?, profile?}`` | staff | set it: 200, or 400 with the reason |
| ``GET runs/<id>/qa/`` | anyone | a QA run's evidence: ``{run, folder, files: [{name, kind, size, gif}], report, outcome, marker}`` |
| ``GET runs/<id>/qa/files/<name>`` | anyone | one file of it, an image or text (``text/plain``, never HTML); 404 for anything else |

The evidence endpoints serve the run's ``qa/`` folder only (``qa.evidence_file``: path-checked, no links, no file
outside it), as the run's other reads do: off loopback, ``core.front_door`` asks for a token or a staff session first.
"""

from __future__ import annotations

from django.core.serializers.json import DjangoJSONEncoder
from django.http import FileResponse, JsonResponse
from django.views import View
from rest_framework.response import Response
from rest_framework.views import APIView

from . import qa
from .actors import AUTH, actor_allows, actor_name
from .auth_views import CsrfErrorMixin, object_body_response
from .models import Run
from .stream_views import _token_refusal


class QaSettingView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def get(self, request):
        return Response(qa.setting_payload())

    def put(self, request):
        if (denied := actor_allows(request, "settings") or object_body_response(request)) is not None:
            return denied
        try:
            return Response(qa.set_station_setting(request.data, by=actor_name(request)))
        except qa.QaRefused as exc:
            return Response({"error": str(exc)}, status=400)


def _run(run_id: int) -> Run | None:
    return Run.objects.filter(pk=run_id).first()


class RunEvidence(View):
    """``GET runs/<id>/qa/``: what a QA run's ``qa/`` folder holds."""

    def get(self, request, run_id: int):
        if (refused := _token_refusal(request)) is not None:
            return refused
        run = _run(run_id)
        if run is None:
            return JsonResponse({"error": f"no run {run_id}"}, status=404)
        try:
            return JsonResponse(qa.evidence_files(run), encoder=DjangoJSONEncoder)
        except qa.QaRefused as exc:
            return JsonResponse({"error": str(exc)}, status=404)


class RunEvidenceFile(View):
    """``GET runs/<id>/qa/files/<name>``: one image or text file of it."""

    def get(self, request, run_id: int, name: str):
        if (refused := _token_refusal(request)) is not None:
            return refused
        run = _run(run_id)
        if run is None:
            return JsonResponse({"error": f"no run {run_id}"}, status=404)
        try:
            path, content_type = qa.evidence_file(run, name)
        except qa.QaRefused as exc:
            return JsonResponse({"error": str(exc)}, status=404)
        response = FileResponse(open(path, "rb"), content_type=content_type)
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
        response["Cache-Control"] = "private, max-age=60"
        return response
