r"""The live reads (JSW-42): the outbox as server-sent events, and a run as it works.

| endpoint | who | what |
| -- | -- | -- |
| ``GET events/stream`` ``?after=<id>`` + ``events/``'s filters, ``runs=<id>:<line>,…`` | anyone | the outbox's events as server-sent events, in id order, from ``after`` (``Last-Event-ID`` resumes; neither: from now); with ``runs``, those runs' transcript lines too |
| ``GET runs/<id>/`` | anyone | a run and what its end kept: outcome, marker, report, cost and own cost, usage, PRs, issue keys, its asks |
| ``GET runs/<id>/stream`` ``?after=<line>`` | anyone | the run's transcript as server-sent events, one per line of its ``stream.jsonl`` after ``after`` (``Last-Event-ID`` resumes), until it ends |

The three are plain Django views (``StreamingHttpResponse``): DRF's content negotiation would refuse an
``Accept: text/event-stream``. They check an agent's bearer token as every DRF endpoint does (``core.actors``, JSW-41): a
bad one is a 401. Each stream holds one thread of the server for as long as its client reads: ``runserver`` is threaded,
so that is fine on localhost; no new service or dependency. A comment line every ``HEARTBEAT_S`` keeps proxies from
closing a quiet stream, and is how a gone client is noticed (the write fails, the server closes the generator). Between
its reads a stream gives Django's database connection back (``_release_db``): only its ``LISTEN`` connection stays.

**The events stream** (``docs/events.md``): it opens with ``event: ready``, ``id:`` its cursor (so a drop before the
first event resumes from there, not from now). Each event is ``id: <event id>`` and ``data: <the event's JSON>``, the
same fields as ``events/``, with no ``event:`` field (EventSource's ``message``). It reads the table after its cursor,
sends what matches, then waits on ``LISTEN jsw_events`` (``core.events.Listener``). A sync's heartbeats
(``project.*_synced``) are left out unless ``include=sync``.

**A run's lines** would be too many for the outbox, so they are read from its ``stream.jsonl`` (``RunTail``). The web
UI asks for them on its one events stream (``runs=<run id>:<after line>``, a browser has few connections per host):
``event: line`` with ``{run, line, offset, entries}`` (no ``id:``: the cursor stays the outbox's), then ``event:
run_end`` with ``{run, status, line, offset}``. A reader of one run (``jsw``) has ``runs/<id>/stream``: each line is
``id: <line number>`` (from 1) and ``data: {line, offset, entries}`` (``offset`` the byte after the line, the JSON
follow's cursor); once the run has ended and the file is read to its end, ``event: end`` with ``{status, line,
offset}``, and the stream closes (the client closes its EventSource on it, or it would reconnect).
"""

from __future__ import annotations

import json
import time

from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection
from django.http import JsonResponse, StreamingHttpResponse
from django.views import View
from rest_framework import exceptions

from . import events
from .actors import AgentTokenAuthentication
from .models import Run
from .serializers import EventSerializer
from .setup_runs import LIVE, detail, entries_of, run_dir

HEARTBEAT_S = 15.0
RETRY_MS = 3000  # how long EventSource waits before it reconnects
BATCH = 200
TAIL_S = 0.5  # how often a run's lines are read again while it is quiet
STATUS_S = 1.0  # how often a quiet run's status is read
MAX_RUNS = 20  # the runs one events stream follows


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


def _token_refusal(request) -> JsonResponse | None:
    """A bearer token that opens no live agent session: a 401, as on every DRF endpoint (JSW-41)."""
    try:
        AgentTokenAuthentication().authenticate(request)
    except exceptions.AuthenticationFailed as exc:
        response = JsonResponse({"error": str(exc.detail)}, status=401)
        response["WWW-Authenticate"] = 'Bearer realm="jsw"'
        return response
    return None


def _release_db() -> None:
    """Give Django's connection back between a stream's reads: a quiet stream holds only its LISTEN one. (Not inside a
    transaction: the tests' own, which the stream reads through.)"""
    if not connection.in_atomic_block:
        connection.close()


class RunTail:
    """A run's ``stream.jsonl`` from line ``after + 1``: ``read()`` the lines written since, ``end()`` once it has ended
    and its file is read to the end."""

    def __init__(self, run: Run | None, after: int):
        self.run_id = run.pk if run is not None else None
        self.path = run_dir(run) / "stream.jsonl" if run is not None else None
        self.after, self.line, self.offset, self.pending, self.file = after, 0, 0, b"", None
        self.status = run.status if run is not None else "gone"
        self.checked = time.monotonic()

    def read(self) -> list[dict]:
        """``{line, offset, entries}`` for each complete line after ``after`` that gives the transcript entries."""
        if self.file is None and self.path is not None and self.path.exists():
            self.file = open(self.path, "rb")
        data = self.file.read() if self.file is not None else b""
        found = []
        if not data:
            return found
        self.pending += data
        while (cut := self.pending.find(b"\n")) >= 0:
            raw, self.pending = self.pending[:cut], self.pending[cut + 1:]
            self.line, self.offset = self.line + 1, self.offset + cut + 1
            if self.line <= self.after:
                continue
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                continue
            entries = entries_of(event) if isinstance(event, dict) else []
            if entries:
                found.append({"line": self.line, "offset": self.offset, "entries": entries})
        return found

    def end(self) -> dict | None:
        """After a ``read()`` that found nothing: ``{status, line, offset}`` once the run has ended (its status read
        before that last read), else None; a live run's status is read again every ``STATUS_S``."""
        if self.status not in LIVE:
            return {"status": self.status, "line": self.line, "offset": self.offset}
        if time.monotonic() - self.checked >= STATUS_S:
            self.checked = time.monotonic()
            self.status = Run.objects.filter(pk=self.run_id).values_list("status", flat=True).first() or "gone"
        return None

    def close(self) -> None:
        if self.file is not None:
            self.file.close()
            self.file = None


def _runs_of(raw: str | None) -> dict[int, int]:
    """``runs=<id>:<after line>,…`` (``<id>`` alone: from its first line)."""
    found: dict[int, int] = {}
    for part in (p.strip() for p in str(raw or "").split(",")):
        if not part:
            continue
        run_id, _, after = part.partition(":")
        if not run_id.isdigit() or (after and not after.isdigit()):
            raise events.BadFilter("runs", "a comma list of <run id>:<after line>, as 12:40")
        found[int(run_id)] = int(after or 0)
    if len(found) > MAX_RUNS:
        raise events.BadFilter("runs", f"at most {MAX_RUNS} runs")
    return found


class EventsStream(View):
    """``GET events/stream``: the outbox as it commits, and the transcript lines of the runs it names."""

    def get(self, request):
        if (refused := _token_refusal(request)) is not None:
            return refused
        params = request.GET
        try:
            events.filtered(params)  # a bad filter is a 400 now, not a broken stream
            runs = _runs_of(params.get("runs"))
            cursor = events.cursor_of(request.headers.get("Last-Event-ID"), "Last-Event-ID")
            if cursor is None:
                cursor = events.cursor_of(params.get("after"))
        except events.BadFilter as exc:
            return _bad(exc.field, str(exc))
        if cursor is None:
            cursor = events.latest_id()
        found = {run.pk: run for run in Run.objects.filter(pk__in=list(runs))}
        tails = {run_id: RunTail(found.get(run_id), after) for run_id, after in runs.items()}
        _release_db()
        return _streaming(_events(params.copy(), cursor, tails))


def _events(params, cursor: int, tails: dict[int, RunTail]):
    """The events after ``cursor`` that match ``params``, as they commit; the lines of the runs in ``tails``."""
    with events.Listener() as listener:  # LISTEN before the first read: nothing committed after it is missed
        yield f"retry: {RETRY_MS}\n" + _sse({"after": cursor, "version": events.EVENTS_VERSION}, id=cursor, event="ready")
        beat = time.monotonic()
        try:
            while True:
                batch = list(events.filtered(params).filter(id__gt=cursor)[:BATCH])
                for event in batch:
                    cursor = event.pk
                    yield _sse(EventSerializer(event).data, id=event.pk)
                lines = False
                for run_id, tail in list(tails.items()):
                    found = tail.read()
                    for line in found:
                        yield _sse({"run": run_id, **line}, event="line")
                    lines = lines or bool(found)
                    if not found and (ended := tail.end()) is not None:
                        yield _sse({"run": run_id, **ended}, event="run_end")
                        tail.close()
                        del tails[run_id]
                _release_db()
                if batch or lines:
                    beat = time.monotonic()
                    if len(batch) == BATCH:
                        continue
                quiet = time.monotonic() - beat
                if quiet >= HEARTBEAT_S:
                    yield ": heartbeat\n\n"
                    beat, quiet = time.monotonic(), 0.0
                listener.wait(min(HEARTBEAT_S - quiet, TAIL_S) if tails else HEARTBEAT_S - quiet)
        finally:
            for tail in tails.values():
                tail.close()


class RunDetail(View):
    """``GET runs/<id>/``: a run and what its end kept."""

    def get(self, request, run_id: int):
        if (refused := _token_refusal(request)) is not None:
            return refused
        run = Run.objects.filter(pk=run_id).select_related("profile").first()
        if run is None:
            return JsonResponse({"error": f"no run {run_id}"}, status=404)
        return JsonResponse(detail(run), encoder=DjangoJSONEncoder)  # ISO 8601 times, as the rest of the API


class RunStream(View):
    """``GET runs/<id>/stream``: one run's transcript as it works."""

    def get(self, request, run_id: int):
        if (refused := _token_refusal(request)) is not None:
            return refused
        run = Run.objects.filter(pk=run_id).first()
        if run is None:
            return JsonResponse({"error": f"no run {run_id}"}, status=404)
        try:
            after = events.cursor_of(request.headers.get("Last-Event-ID"), "Last-Event-ID")
            if after is None:
                after = events.cursor_of(request.GET.get("after")) or 0
        except events.BadFilter as exc:
            return _bad(exc.field, str(exc))
        tail = RunTail(run, after)
        _release_db()
        return _streaming(_run_lines(tail, after))


def _run_lines(tail: RunTail, after: int):
    """The transcript of ``tail``'s run from line ``after + 1``, tailed until the run has ended and its file is read."""
    yield f"retry: {RETRY_MS}\nid: {after}\n: run {tail.run_id} after line {after}\n\n"
    beat = time.monotonic()
    try:
        while True:
            lines = tail.read()
            for line in lines:
                yield _sse(line, id=line["line"])
            if lines:
                beat = time.monotonic()
                continue
            ended = tail.end()
            _release_db()
            if ended is not None:
                yield _sse(ended, event="end")
                return
            if time.monotonic() - beat >= HEARTBEAT_S:
                yield ": heartbeat\n\n"
                beat = time.monotonic()
            time.sleep(TAIL_S)
    finally:
        tail.close()
