"""Settings → Prices (JSW-38, ``core.run_costs``): each model's API prices per MTok, and K.

| endpoint | who | what |
| -- | -- | -- |
| ``GET prices/`` | anyone | every model's prices (input, cache read, cache write 5 min and 1 h, output) and K, the dollars per 1% of the 5-hour window (null: none set) |
| ``PUT prices/`` ``{models: [{model, input, cache_read, cache_write_5m, cache_write_1h, output}], window_k_usd}`` | staff | the whole table (a model not in it is removed): 200, or 400 with the reason |
"""

from rest_framework.authentication import SessionAuthentication
from rest_framework.response import Response
from rest_framework.views import APIView

from . import run_costs
from .auth_views import CsrfErrorMixin, object_body_response, staff_required_response


class PricesView(CsrfErrorMixin, APIView):
    authentication_classes = [SessionAuthentication]

    def get(self, request):
        return Response(run_costs.prices_payload())

    def put(self, request):
        if (denied := staff_required_response(request) or object_body_response(request)) is not None:
            return denied
        try:
            return Response(run_costs.set_prices(request.data, by=request.user.get_username()))
        except run_costs.PriceRefused as exc:
            return Response({"error": str(exc)}, status=400)
