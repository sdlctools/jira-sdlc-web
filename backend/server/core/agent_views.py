r"""Agent sessions' API (JSW-41, JSW-55, ``core.agents``, ``core.actors``).

| endpoint | who | what |
| -- | -- | -- |
| ``GET agent/sessions/`` | staff | the sessions (the newest 50: live, waiting for their code, ended) |
| ``POST agent/sessions/`` ``{role, lane?, scopes?, label?, expires_hours?}`` | staff | create a manager or a station: 201 with the session and its ``code``, shown once (single use, ten minutes); a lead is made at ``agent/lead/`` |
| ``POST agent/sessions/<id>/revoke/`` | staff | end it now (a lead conversation too): its token gets 401 from then on; 409 when ended already |
| ``POST agent/exchange/`` ``{code}``, the header ``X-Jsw-Conversation: <id>`` | anyone | trade a start code for the bearer token: 201 ``{token, session}``, the session bound to that conversation (to none without the header; a lead's code needs it, and its exchange hands the lead over); 403 when the code is used, expired or unknown |
| ``POST agent/renew/`` | a station session, with its token | trade the token it was sent with for a new one: 201 ``{token, session}``, the same session, role and scope, for as long as it was made for (7 days at most). The old token works until the new one is first used; 403 for any other session's token |
| ``GET agent/me/`` | anyone | who the request is, as ``core.actors`` sees it: ``{kind, name, session?}``; a lead's ``session.away`` is its away grant as it stands now (``on``, ``until``, ``ended``, ``boxes``, ``in_force``); its ``expires_at`` is the end of the token it was asked with, ``ends_in_s`` the seconds to it (null: none) and ``ends_soon`` whether to ask again now |
| ``GET agent/runs/`` ``?live=1&after=N`` | an agent session | its own runs (JSW-111, ``Run.agent_session``: queued by its token, or carrying one of its runs on), newest first, 100 at most: ``{session: {id, label}, runs: [{id, kind, status, outcome, issue_key, project, revises, limit_resume, not_before, requested_by, created, finished}]}``; ``live`` the queued and running ones, and ``pending`` (``[{kind, id, issue_key}]``: a story's Start whose run isn't queued yet, an executor run of its own whose QA isn't read yet), ``after`` (an event id) also those with an event after it (``jsw wait --mine``). No token 401, a staff session or a job's run 403: "mine" is an agent session's; 400 a bad ``after`` |
| ``GET agent/lead/`` | staff | the Lead view: the live lead conversation, the ones waiting for their code, the past ones, away mode's boxes |
| ``POST agent/lead/`` ``{label?, without_brief?}`` | staff | a new lead conversation: 201 with the session, its ``code`` and the ``command`` to start it with (the predecessor's latest brief after the code), shown once. It ends nobody until its code is exchanged. 409 while the predecessor has no brief, unless ``without_brief`` is true (JSW-59) |
| ``PUT agent/lead/away/`` ``{on?, boxes?, until?}`` | staff | set the live lead's away grant; 409 with no live lead |
| ``GET agent/lead/<id>/`` | staff | one lead: its row, every version of its brief, the brief its start line carried (JSW-59) |
| ``GET agent/lead/<id>/brief/`` ``?version=N`` | anyone (read) | its brief alone, the latest or that version: ``{lead, version, text, how, by, at, run, chars, budget, versions}`` (``jsw lead brief``); 404 when it has none |
| ``GET agent/lead/instructions/`` | anyone | the standing instructions: ``{version, text, by, at, versions}`` (``jsw lead instructions``) |
| ``PUT agent/lead/instructions/`` ``{text}`` | staff | a new version of them; 409 when the text is the current one |
| ``PUT agent/lead/handover/`` ``{text}`` | the live lead | its own handover brief, a new version (``jsw lead handover``); anybody else 403; 400 when a start line can't carry it (``lead_start.ARGUMENT_MAX``, 100,000 bytes with its command, code and header) |
| ``GET agent/lead/threads/`` ``?status=open\|closed\|all`` | anyone (read) | the lead's open threads (``core.lead_threads``): ``{changed, threads, counts}``; it marks nothing read; ``jsw lead thread list`` |
| ``POST agent/lead/threads/`` ``{text, waits_on, ref?}`` | staff, the live lead | open one: 201 with the thread |
| ``PATCH agent/lead/threads/<id>/`` ``{text?, waits_on?, ref?}`` | staff, the live lead | change an open one's words, who it waits on, what it hangs on; 409 when closed, and to the lead (as its close and reopen) over a change of the user's it hasn't read, whose words the reason shows |
| ``POST agent/lead/threads/<id>/close/`` ``{ending}`` | staff, the live lead | close it, with how it ended (the user may leave that out); 409 when closed already |
| ``POST agent/lead/threads/<id>/reopen/`` | staff, the live lead | open it again; 409 when open |
| ``POST agent/lead/threads/read/`` ``{changes: [number, …]}`` | the live lead | it has read these of the list's ``changed``: ``{read, unread}``; 409, and none marked, when one isn't an unread change; until then every answer to it carries ``X-Jsw-Threads-Changed`` |
| ``GET agent/lead/<id>/handover-run/`` | staff | what a late handover would cost: ``{available, reason, context, model, cost_usd, …}`` |
| ``POST agent/lead/<id>/handover-run/`` | staff | queue it: a ``handover`` run forking that lead's conversation (201 with the run); 409 when it has a brief, one is under way, or its transcript isn't here |
| ``GET recap/`` ``?since&until&session&conversation&issue&project&as=markdown`` | anyone (read) | the recap of a window, scripted (``core.recap``): JSON, or ``{markdown}`` |

A refusal is ``{"error": reason}``. Neither a code nor a token is ever in a list, an event or a log line: each is in
one answer only, the one that made it. A token sent from a conversation its session isn't bound to is a 401 on every
endpoint (``agents.session_for_token``).
"""

from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import agents, front_door, lead_start, lead_threads, recap
from .actors import AUTH, actor_allows, actor_name, actor_of
from .landing import agent_landings
from .setup_runs import agent_pending, agent_runs
from .auth_views import CsrfErrorMixin
from .models import AgentSession


JSON = extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)


def _refused(exc: agents.AgentRefused) -> Response:
    return Response({"error": str(exc)}, status=exc.status)


@extend_schema_view(get=JSON, post=JSON)
class AgentSessionsView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def get(self, request):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        return Response(agents.sessions_payload())

    def post(self, request):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        try:
            session, code = agents.create(request.data, user=request.user)
        except agents.AgentRefused as exc:
            return _refused(exc)
        return Response({"session": agents.payload(session), "code": code}, status=201)


@extend_schema_view(post=JSON)
class AgentSessionRevokeView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def post(self, request, session_id):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        session = get_object_or_404(AgentSession, pk=session_id)
        try:
            session = agents.revoke(session, by=actor_name(request))
        except agents.AgentRefused as exc:
            return _refused(exc)
        return Response({"session": agents.payload(session)})


@extend_schema_view(post=JSON)
class AgentExchangeView(APIView):
    """No session and no token: the code is the credential. Throttled as the login is."""

    authentication_classes: list = []
    permission_classes: list = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        code = request.data.get("code") if isinstance(request.data, dict) else None
        try:
            session, token = agents.exchange(code, agents.conversation_of(request))
        except agents.AgentRefused as exc:
            return _refused(exc)
        return Response({"token": token, "session": agents.payload(session)}, status=201)


@extend_schema_view(post=JSON)
class AgentRenewView(APIView):
    """A hub trades a station's token for a new one (``agents.renew``): the token it is sent with is the one renewed."""

    authentication_classes = AUTH

    def post(self, request):
        actor = actor_of(request)
        if not actor.agent:
            status = 401 if actor.kind == "none" else 403
            return Response({"error": "agent/renew/ renews the station token it is sent with"}, status=status)
        try:
            session, token = agents.renew(front_door.bearer(request) or "")
        except agents.AgentRefused as exc:
            return _refused(exc)
        return Response({"token": token, "session": agents.payload(session)}, status=201)


@extend_schema_view(get=JSON)
class AgentMeView(APIView):
    authentication_classes = AUTH

    def get(self, request):
        # A read (JSW-68): a grant past its end shows as ended (``agents.away``); the liveness job records it.
        actor = actor_of(request)
        session = agents.payload(actor.session) if actor.agent else None
        if session is not None:
            # A station's old token, kept until the renewed one is used, ends before its session does.
            session["expires_at"] = getattr(actor.session, "token_ends", session["expires_at"])
            session["ends_in_s"], session["ends_soon"] = agents.ends_in(actor.session), agents.ends_soon(actor.session)
        return Response({"kind": actor.kind, "name": actor.name, "session": session})


@extend_schema_view(get=JSON)
class AgentRunsView(APIView):
    """The calling agent session's own runs (JSW-111; a lead's: the seat's, JSW-115), and its landings (JSW-116: the
    ones it asked for, and the user's on an issue it watches): what ``jsw wait --mine`` watches."""

    authentication_classes = AUTH

    def get(self, request):
        actor = actor_of(request)
        if actor.kind == "none":
            return Response({"error": "agent/runs/ lists the calling agent session's own runs, and this call has no "
                                      "agent token (jsw login --request)"}, status=401)
        if not actor.agent:
            return Response({"error": f"agent/runs/ lists the calling agent session's own runs: {actor.name} isn't an "
                                      "agent session"}, status=403)
        after = request.query_params.get("after")
        if after is not None and not after.isdigit():
            return Response({"error": f"after must be an event id (got {after!r})"}, status=400)
        live = request.query_params.get("live") in ("1", "true")
        session = actor.session
        # Pending first, then the runs: never swap them. A pending run queued between the two reads then shows in
        # ``runs`` (in both at worst); read the other way it would be in neither, and the watch would answer idle.
        # ``live``: what it caused that queues a run a moment later: a watch isn't idle while one is pending.
        pending = agent_pending(session) if live else None
        cursor = int(after) if after is not None else None
        answer = {"session": {"id": session.pk, "label": session.label},
                  "runs": agent_runs(session, live=live, after=cursor),
                  # JSW-116: the landings it asked for, and the user's on the issues it watches (core.landing)
                  "landings": agent_landings(session, live=live, after=cursor)}
        if live:
            answer["pending"] = pending
        return Response(answer)


@extend_schema_view(get=JSON, post=JSON)
class LeadView(CsrfErrorMixin, APIView):
    """The Lead view (JSW-55): the lead conversations, and a new one's code."""

    authentication_classes = AUTH

    def get(self, request):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        return Response(agents.lead_payload())

    def post(self, request):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        try:
            session, code = agents.create_lead(request.data, user=request.user)
        except agents.AgentRefused as exc:
            return _refused(exc)
        return Response({"session": agents.payload(session), "code": code,
                         "command": lead_start.line_for(session, code)}, status=201)


@extend_schema_view(put=JSON)
class LeadAwayView(CsrfErrorMixin, APIView):
    """Away mode (JSW-55): the user's grant to the live lead. Never an agent's to change, the lead's included."""

    authentication_classes = AUTH

    def put(self, request):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        try:
            agents.set_away(request.data, by=actor_name(request))
        except agents.AgentRefused as exc:
            return _refused(exc)
        return Response(agents.lead_payload())


def _lead_refused(exc: lead_start.LeadRefused) -> Response:
    return Response({"error": str(exc)}, status=exc.status)


def _lead_or_404(session_id: int) -> AgentSession:
    return get_object_or_404(AgentSession.objects.select_related("user", "brief_of", "start_brief", "start_brief__session",
                                                                 "instructions"), pk=session_id,
                             role="lead")


@extend_schema_view(get=JSON)
class LeadDetailView(APIView):
    """One lead conversation (JSW-56): its briefs and the brief it started with (JSW-59)."""

    authentication_classes = AUTH

    def get(self, request, session_id):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        return Response(agents.lead_detail(_lead_or_404(session_id)))


@extend_schema_view(get=JSON)
class LeadBriefView(APIView):
    """A lead's handover brief alone (JSW-59, ``jsw lead brief``): read scope, anyone (the next lead, after its brief
    moved or a compaction); ``?version=N`` an older one. Never the recap: that is ``GET recap/``."""

    authentication_classes = AUTH

    def get(self, request, session_id):
        try:
            return Response(lead_start.brief_payload(_lead_or_404(session_id), request.query_params.get("version")))
        except lead_start.LeadRefused as exc:
            return _lead_refused(exc)


@extend_schema_view(get=JSON, put=JSON)
class LeadInstructionsView(CsrfErrorMixin, APIView):
    """The standing instructions (JSW-56): anyone reads them (the lead, after its version moved); the user saves."""

    authentication_classes = AUTH

    def get(self, request):
        return Response(lead_start.instructions_payload(lead_start.current_instructions(), history=True))

    def put(self, request):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        try:
            row = lead_start.save_instructions(request.data, by=actor_name(request))
        except lead_start.LeadRefused as exc:
            return _lead_refused(exc)
        return Response(lead_start.instructions_payload(row, history=True))


@extend_schema_view(put=JSON)
class LeadHandoverView(CsrfErrorMixin, APIView):
    """The live lead writes its handover brief (JSW-56, ``/jira-sdlc:handover``): its token only."""

    authentication_classes = AUTH

    def put(self, request):
        actor = actor_of(request)
        if actor.kind == "none":
            return Response({"error": "a handover is written by the live lead conversation, with its token"}, status=403)
        try:
            row = lead_start.write_handover(actor.session, request.data, by=actor.name)
        except lead_start.LeadRefused as exc:
            return _lead_refused(exc)
        return Response({"session": actor.session.label, "handover": lead_start.handover_payload(row)})


def _thread_write(request, work, status: int = 200) -> Response:
    """A write on the lead's threads: the user's or the live lead's (``plan``), ``work(by, session)`` answering a thread."""
    if (refused := actor_allows(request, "plan")) is not None:
        return refused
    actor = actor_of(request)
    try:
        return Response(lead_threads.payload(work(actor.name, actor.session)), status=status)
    except lead_threads.ThreadRefused as exc:
        return Response({"error": str(exc)}, status=exc.status)


@extend_schema_view(get=JSON, post=JSON)
class LeadThreadsView(CsrfErrorMixin, APIView):
    """The lead's open threads (backlog 992, ``core.lead_threads``): anyone who may read reads them."""

    authentication_classes = AUTH

    def get(self, request):
        try:
            return Response(lead_threads.listing(request.query_params.get("status") or "open"))
        except lead_threads.ThreadRefused as exc:
            return Response({"error": str(exc)}, status=exc.status)

    def post(self, request):
        return _thread_write(request, lambda by, session: lead_threads.add(request.data, by=by, session=session), 201)


@extend_schema_view(patch=JSON)
class LeadThreadView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def patch(self, request, thread_id):
        return _thread_write(request, lambda by, session: lead_threads.edit(thread_id, request.data, by=by, session=session))


@extend_schema_view(post=JSON)
class LeadThreadCloseView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def post(self, request, thread_id):
        return _thread_write(request, lambda by, session: lead_threads.close(thread_id, request.data, by=by, session=session))


@extend_schema_view(post=JSON)
class LeadThreadReopenView(CsrfErrorMixin, APIView):
    authentication_classes = AUTH

    def post(self, request, thread_id):
        return _thread_write(request, lambda by, session: lead_threads.reopen(thread_id, by=by, session=session))


@extend_schema_view(post=JSON)
class LeadThreadsReadView(CsrfErrorMixin, APIView):
    """The live lead has read these changes of the user's: its own look only, so not the user's to say."""

    authentication_classes = AUTH

    def post(self, request):
        if (refused := actor_allows(request, "plan")) is not None:
            return refused
        try:
            return Response(lead_threads.confirm(request.data, session=actor_of(request).session))
        except lead_threads.ThreadRefused as exc:
            return Response({"error": str(exc)}, status=exc.status)


@extend_schema_view(get=JSON, post=JSON)
class LeadHandoverRunView(CsrfErrorMixin, APIView):
    """A late handover (JSW-56): what it would cost, and the run that makes it from the lead's conversation."""

    authentication_classes = AUTH

    def get(self, request, session_id):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        return Response(lead_start.handover_estimate(_lead_or_404(session_id)))

    def post(self, request, session_id):
        if (refused := actor_allows(request, "settings")) is not None:
            return refused
        try:
            run = lead_start.queue_handover_run(_lead_or_404(session_id), by=actor_name(request))
        except lead_start.LeadRefused as exc:
            return _lead_refused(exc)
        return Response({"run": lead_start.handover_run_payload(run)}, status=201)


@extend_schema_view(get=JSON)
class RecapView(APIView):
    """The recap of a window (JSW-56, ``core.recap``): scripted from the app's records, read scope."""

    authentication_classes = AUTH

    def get(self, request):
        params = request.query_params
        try:
            found = recap.recap(params)
        except recap.RecapRefused as exc:
            return Response({"error": str(exc)}, status=exc.status)
        # ``as``, not ``format``: DRF reads ``format`` as its renderer's name.
        if params.get("as") == "markdown":
            return Response({"markdown": recap.markdown(found)})
        if params.get("as") not in (None, "", "json"):
            return Response({"error": "as is json or markdown"}, status=400)
        return Response(recap.as_json(found))
