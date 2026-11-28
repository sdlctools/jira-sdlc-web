r"""The live reads (JSW-42): the outbox as server-sent events, and a run as it works.

| endpoint | who | what |
| -- | -- | -- |
| ``GET events/stream`` ``?after=<id>`` + ``events/``'s filters | anyone | the outbox's events as server-sent events, in id order, from ``after`` (``Last-Event-ID`` resumes; neither: from now) |
| ``GET runs/<id>/`` | anyone | a run and what its end kept: outcome, marker, report, cost and own cost, usage, PRs, issue keys, its asks |
| ``GET runs/<id>/stream`` ``?after=<line>`` | anyone | the run's transcript as server-sent events, one per line of its ``stream.jsonl`` after ``after`` (``Last-Event-ID`` resumes), until it ends |

The three are plain Django views (``StreamingHttpResponse``): DRF's content negotiation would refuse an
``Accept: text/event-stream``. Each holds one thread of the server for as long as its client reads: ``runserver`` is
threaded, so that is fine on localhost, for the few tabs and sessions that read; no new service or dependency. A
comment line every ``HEARTBEAT_S`` keeps proxies from closing a quiet stream, and is how a gone client is noticed (the
write fails, the server closes the generator).

**The events stream** (``docs/events.md``): each event is ``id: <event id>`` and ``data: <the event's JSON>``, the
same fields as ``events/``, with no ``event:`` field (EventSource's ``message``). It reads the table after its cursor,
sends what matches, then waits on ``LISTEN jsw_events`` (``core.events.Listener``). A sync's heartbeats
(``project.*_synced``) are left out unless ``include=sync``.

**A run's stream**: run lines would be too many for the outbox, so a run has a stream of its own, tailing its file.
Each line that gives the transcript entries (``core.transcript``) is ``id: <line number>`` (from 1) and ``data:
{line, offset, entries}`` (``offset``: the byte after the line, the JSON follow's cursor). Once the run has ended and
the file is read to its end: ``event: end`` with ``{status}``, and the stream closes (the client closes its
EventSource on it, or it would reconnect).
"""

from __future__ import annotations

import json
import time

from django.core.serializers.json import DjangoJSONEncoder
from django.http import JsonResponse, StreamingHttpResponse
from django.views import View

from . import events
from .models import Run
from .serializers import EventSerializer
from .setup_runs import LIVE, detail, entries_of, run_dir

HEARTBEAT_S = 15.0
RETRY_MS = 3000  # how long EventSource waits before it reconnects
BATCH = 200
TAIL_S = 0.5  # how often a run's stream reads its file again while it is quiet
STATUS_S = 1.0  # how often it reads the run's status while quiet


def _sse(data: dict, *, id: int | None = None, event: str | None = None) -> str:
    head = (f"id: {id}\n" if id is not None else "") + (f"event: {event}\n" if event else "")
    return f"{head}data: {json.dumps(data, default=str, separators=(',', ':'))}\n\n"


def _streaming(generator) -> StreamingHttpResponse:
    response = StreamingHttpResponse(generator, content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    response["X-Events-Version"] = str(events.EVENTS_VERSION)
    return response


def _bad(field: str, message: str) -> JsonResponse:
    return JsonResponse({field: [message]}, status=400)


class EventsStream(View):
    """``GET events/stream``: the outbox as it commits."""

    def get(self, request):
        return events_stream(request)


def events_stream(request):
    params = request.GET
    try:
        events.filtered(params)  # a bad filter is a 400 now, not a broken stream
        cursor = events.cursor_of(request.headers.get("Last-Event-ID"), "Last-Event-ID")
        if cursor is None:
            cursor = events.cursor_of(params.get("after"))
    except events.BadFilter as exc:
        return _bad(exc.field, str(exc))
    if cursor is None:
        cursor = events.latest_id()
    return _streaming(_events(params.copy(), cursor))


def _events(params, cursor: int):
    """The events after ``cursor`` that match ``params``, as they commit."""
    with events.Listener() as listener:  # LISTEN before the first read: nothing committed after it is missed
        yield f"retry: {RETRY_MS}\n: events v{events.EVENTS_VERSION} after {cursor}\n\n"
        beat = time.monotonic()
        while True:
            batch = list(events.filtered(params).filter(id__gt=cursor)[:BATCH])
            for event in batch:
                cursor = event.pk
                yield _sse(EventSerializer(event).data, id=event.pk)
            if batch:
                beat = time.monotonic()
                if len(batch) == BATCH:
                    continue
            quiet = time.monotonic() - beat
            if quiet >= HEARTBEAT_S:
                yield ": heartbeat\n\n"
                beat, quiet = time.monotonic(), 0.0
            listener.wait(HEARTBEAT_S - quiet)


class RunDetail(View):
    """``GET runs/<id>/``: a run and what its end kept."""

    def get(self, request, run_id: int):
        run = Run.objects.filter(pk=run_id).select_related("profile").first()
        if run is None:
            return JsonResponse({"error": f"no run {run_id}"}, status=404)
        return JsonResponse(detail(run), encoder=DjangoJSONEncoder)  # ISO 8601 times, as the rest of the API


class RunStream(View):
    """``GET runs/<id>/stream``: a run's transcript as it works."""

    def get(self, request, run_id: int):
        return run_stream(request, run_id)


def run_stream(request, run_id: int):
    run = Run.objects.filter(pk=run_id).first()
    if run is None:
        return JsonResponse({"error": f"no run {run_id}"}, status=404)
    try:
        after = events.cursor_of(request.headers.get("Last-Event-ID"), "Last-Event-ID")
        if after is None:
            after = events.cursor_of(request.GET.get("after")) or 0
    except events.BadFilter as exc:
        return _bad(exc.field, str(exc))
    return _streaming(_run_lines(run, after))


def _run_lines(run: Run, after: int):
    """The transcript of ``run`` from line ``after + 1``, tailed until the run has ended and its file is read."""
    path = run_dir(run) / "stream.jsonl"
    yield f"retry: {RETRY_MS}\n: run {run.pk} after line {after}\n\n"
    line, offset, pending, f = 0, 0, b"", None
    beat = checked = time.monotonic()
    status = run.status
    try:
        while True:
            if f is None and path.exists():
                f = open(path, "rb")
            data = f.read() if f is not None else b""
            if data:
                pending += data
                while (cut := pending.find(b"\n")) >= 0:
                    raw, pending = pending[:cut], pending[cut + 1:]
                    line, offset = line + 1, offset + cut + 1
                    if line <= after:
                        continue
                    try:
                        event = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    entries = entries_of(event) if isinstance(event, dict) else []
                    if entries:
                        beat = time.monotonic()
                        yield _sse({"line": line, "offset": offset, "entries": entries}, id=line)
                continue
            # Quiet: has the run ended? Its file was read to the end after its status said so.
            if status not in LIVE:
                yield _sse({"status": status, "line": line, "offset": offset}, event="end")
                return
            now = time.monotonic()
            if now - checked >= STATUS_S:
                checked = now
                status = Run.objects.filter(pk=run.pk).values_list("status", flat=True).first() or "gone"
                continue  # read the file once more before ending
            if now - beat >= HEARTBEAT_S:
                yield ": heartbeat\n\n"
                beat = now
            time.sleep(TAIL_S)
    finally:
        if f is not None:
            f.close()
