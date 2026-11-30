"""The API's version, for a client that checks it speaks this app's API before it acts (``jsw``, JSW-43).

``GET status/version/`` answers ``{"api": API_VERSION, "events": EVENTS_VERSION}``: no database, no authentication, as
``status/health/``. ``jsw`` reads it on every call and stops (exit 7) when either number isn't the one it was written
for, so a drift between the plugin's command and the app is said, never parsed wrong.

**API_VERSION** is the endpoints a client parses (the plugin's jira-api-reference.md §14, "The app's side, call by
call", names ``jsw``'s): adding an endpoint or a field is not a new version; renaming or removing one, or changing
what a field means, is. **events** is ``core.events.EVENTS_VERSION``, ``docs/events.md``'s.
"""

from django.http import JsonResponse

from .events import EVENTS_VERSION

# The plugin's jsw.sh speaks it (JSW_API): ``contract: jsw-api``, skills/_shared/contracts/jsw-api.txt.
API_VERSION = 1


def version(request):
    return JsonResponse({"api": API_VERSION, "events": EVENTS_VERSION})
