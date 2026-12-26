"""One actor model (JSW-41, A0a; JSW-55): who is calling, and what it may do.

A request's **actor** is a staff session (the human's login), an **agent** (a bearer token from ``core.agents``), or
nobody. Every write endpoint asks one function, ``actor_allows(request, scope, issue)``, which answers None (go on) or
a 403 with the reason: ``{"error": "manager-2 has no merge scope"}``. ``actor_name(request)`` is the ``by`` /
``requested_by`` every row and event records: the staff user's name, or ``manager-2 for admin``, never free text.

**A staff session may do everything**: it is never refused here, whoever else is live. **An agent only what its
scopes allow**, and an issue-scoped action only on its lane's issues (no lane = any issue):

| scope | lets an agent | issue-scoped |
| -- | -- | -- |
| ``read`` | the reads: open to anyone from loopback; off loopback (a station's LAN bind, JSW-45) only with a live token or a staff session (``core.front_door``) | |
| ``run`` | queue the executor or the reviewer, a revision, cancel a run; the merge-conflict card's agent and review | yes |
| ``answer`` | answer an executor's or a reviewer's question card (``RunAsk.kind == "question"``) as itself; record the user's own answer, sent as ``relayed: true`` (the ``relay`` action below) | yes (an idea's question has no issue) |
| ``sync`` | read again now: the instances, the resources, a statuscheck, an instance's conflicts | the conflicts' |
| ``command`` | an instance's start, stop and teardown (not wipe) | yes |
| ``plan`` | the backlog's triage and requests, the ideas' writes (JSW-52: add, edit, status, promote, ask and withdraw a question), an issue's review edits, the assigner and its question cards: **the lead conversation's only** | the review's |
| ``merge`` | merge by policy (JSW-44, ``core.merge_policy``): ``POST issues/<KEY>/merge/``, under the project's setting; the Merge button's landing stays the user's | yes |
| ``land-story`` (needs ``merge``) | land a story into its base (JSW-73, ``core.stories``): ``POST issues/<STORY>/merge/``, under the project's setting, as a merge by policy | yes |
| ``backlog`` | add a backlog item and tag one (backlog 1020), and edit one with ``plan`` too (JSW-100): granted on purpose, never by default (the lead's; a manager's when its start code ticks it; never a station's) | |

**The lead conversation shares the seat with the user** (JSW-55, ``core.agents``): the one live lead conversation
plans (``plan``) with nothing to take, and the user is never refused while it is live. The seat's exclusivity only
stops a second lead: a manager (``plan`` is never a manager's), or a lead token that isn't the live lead
conversation's. A lead has every scope and no lane.

**Relaying the user's own words** (``relay``, asked with ``relayed: true``) is the ``answer`` scope, for any agent: an
idea's question (JSW-52), and an executor's or a reviewer's question card (JSW-55), recorded as the user's answer and
who relayed it (``admin (relayed by lead-3)``). It is not answering as the agent, so no away box gates it.

**Granted, never standing** (``GRANTED``): ``done`` and ``wipe`` (wipe also needs ``command``), only with the user's
grant for the issue (``core.grants``: the issue's, else the project's; a deny there wins over everything below).

**Away mode** (``core.agents.AWAY_BOXES``): what the user lets the live lead do while they are away, a box each, read
from the lead's row on every check and in force only while its switch is on, its end not passed and the box ticked.
One rule per box, each refusal naming the box:

| box | the action asked here | without the box, the lead |
| -- | -- | -- |
| Merge by policy | ``merge`` (then the project's setting and ``core.merge_policy``'s conditions decide, as for any agent) | is refused, whatever the project's setting |
| Land a story | ``land-story``: a story's landing into its base (JSW-73), then the setting and the conditions, as a merge | is refused, whatever the project's setting (the Merge box doesn't cover a story) |
| Done | ``done`` | needs the user's ``done`` grant for the issue, as any agent |
| Wipe | ``wipe`` | needs the user's ``wipe`` grant for the issue, as any agent |
| Approve an issue | ``approve`` | is refused: the user's |
| Answer question cards | ``answer`` on an executor's or a reviewer's card, as the lead | relays the user's own answer (``relay``) |
| Answer permission cards | ``permission``: this call only, never a rule for the run or the project | is refused: the user's |

A manager's ``answer`` and ``merge`` are its session's scopes, chosen when it was made: the boxes are the lead's.
Each use of a box emits ``agent.away_used`` (``actor_allows``). **Never an agent's, whatever its scopes or the boxes**
(``USER_ONLY``): the Merge button's landing (an agent's merge is by policy), the merge screen, grants, away mode and
its boxes, lead conversations and agent sessions, a session's request to sign in (``core.login_requests``), tool rules, worker and credential profiles, prices, onboarding (its
runs' question cards included) and every other setting; and for every agent but the lead under its box, approving an
issue and answering a permission card.

**A job's manager run** (JSW-62, ``core.jobs``) holds a token of its own (``JSW_TOKEN``, ``RunUser``): bound to its
run's session, gone when the run ends, and good only for its own job's verbs in its step (``core.jobs.refusal``); every
scope here refuses it but ``backlog``, on its own job's project (JSW-100): the job's findings go in as items, each
recording the run that added them. An executor's or a reviewer's run holds no token and never adds items: what a run
found is filed afterwards, by the lead or by a job that re-reads it.

**Jobs and lanes** (JSW-100, D4): starting, cancelling, retrying and resuming a job is ``plan`` (``core.jobs.refusal``),
so the user's and the live lead's; and an issue-less ``run`` (nothing to check a lane against) is refused to a session
with a lane.

**A station session** (JSW-45: what a hub reads this station with) holds ``read`` only (JSW-100: the hub never asked
for ``sync``), has no lane,
is never the lead, and is refused every other scope here too, whatever its row says (``STATION_SCOPES``). Bearer
tokens are checked on every endpoint (the default authentication class): an unknown, revoked or expired one, one
handed over, or one sent from a conversation it isn't bound to (``X-Jsw-Conversation``, ``core.agents``) is a 401,
``{"error": reason}``; off loopback, the front door (``core.front_door``) refuses a request without one (or a staff
session) before any view runs.
"""

from __future__ import annotations

from dataclasses import dataclass

from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, SessionAuthentication, get_authorization_header
from rest_framework.response import Response

from . import agents, front_door
from .models import AgentSession

SCOPES = ("read", "run", "answer", "sync", "command", "plan", "merge", "backlog")
# Granted per issue by the user (core.grants), never standing; the value is the scope it needs as well.
GRANTED = {"done": "", "wipe": "command"}
# Recording the user's own words (``relayed: true``): the scope it needs.
RELAYED = {"relay": "answer"}
# An action that needs another scope (JSW-73): landing a story into its base needs ``merge``, and for the lead its own
# away box (``land-story``), not the merge box.
NEEDS = {**RELAYED, "land-story": "merge"}
# The user's, whatever an agent's scopes: what each refusal says the agent can't do. ``approve`` and ``permission``
# are the live lead's too, under its away box (``agents.AWAY_BOXES``); the rest are never grantable.
USER_ONLY = {
    "approve": "approve an issue",
    "permission": "answer a permission card",
    "land": "queue or cancel a landing with the Merge button (an agent merges by policy: POST issues/<KEY>/merge/)",
    "merge-screen": "resolve a conflict by hand",
    "grant": "set or clear a grant",
    "settings": "change settings",
}


class AgentUser:
    """``request.user`` for an agent: signed in, never staff, so a check that still asks ``is_staff`` refuses it
    (agents get less, never more)."""

    is_authenticated = True
    is_anonymous = False
    is_active = True
    is_staff = False
    is_superuser = False
    pk = None
    id = None

    def __init__(self, session: AgentSession):
        self.session = session

    def get_username(self) -> str:
        return name_of(self.session)

    def __str__(self) -> str:
        return self.get_username()


name_of = agents.name_of


class RunUser:
    """``request.user`` for a job's manager run (JSW-62): signed in as that run, never staff."""

    is_authenticated = True
    is_anonymous = False
    is_active = True
    is_staff = False
    is_superuser = False
    pk = None
    id = None

    def __init__(self, run):
        self.run = run

    def get_username(self) -> str:
        from .jobs import actor_name_of

        return actor_name_of(self.run)

    def __str__(self) -> str:
        return self.get_username()


class AgentTokenAuthentication(BaseAuthentication):
    """``Authorization: Bearer <token>``: the agent session's (``core.agents``). Without the header it passes (another
    class, or nobody); with a token that doesn't open a live session it is a 401 with the reason."""

    def authenticate(self, request):
        header = get_authorization_header(request).split()
        if not header or header[0].lower() != b"bearer":
            return None
        if len(header) != 2:
            raise exceptions.AuthenticationFailed("Authorization: Bearer <token>, one token")
        # Checked (and its call recorded) already at the front door (off loopback, JSW-45): the same token.
        checked = getattr(getattr(request, "_request", request), front_door.SESSION_ATTR, None)
        if checked is not None:
            return AgentUser(checked), checked
        try:
            token = header[1].decode("ascii")
        except UnicodeDecodeError:
            raise exceptions.AuthenticationFailed("unknown agent token") from None
        conversation = agents.conversation_of(request)
        try:
            session = agents.session_for_token(token, call=f"{request.method} {request.path}", conversation=conversation)
        except agents.TokenRefused as exc:
            from .jobs import run_for_token

            try:  # a job's manager run's own token (JSW-62)?
                run = run_for_token(token, conversation)
            except agents.TokenRefused as refused:
                raise exceptions.AuthenticationFailed(str(refused)) from None
            if run is None:
                raise exceptions.AuthenticationFailed(str(exc)) from None
            return RunUser(run), run
        setattr(getattr(request, "_request", request), front_door.CALLER_ATTR, session)  # its answer says when it ends
        return AgentUser(session), session

    def authenticate_header(self, request):
        return 'Bearer realm="jsw"'


class AgentTokenScheme(OpenApiAuthenticationExtension):
    """The token in the OpenAPI schema (``api/schema/``): HTTP bearer."""

    target_class = "core.actors.AgentTokenAuthentication"
    name = "agentToken"

    def get_security_definition(self, auto_schema):
        return {"type": "http", "scheme": "bearer", "description": "an agent session's token (POST agent/exchange/)"}


# Every endpoint that takes a session takes a token too; the token's class first, so a bad token answers 401.
AUTH = [AgentTokenAuthentication, SessionAuthentication]


def exception_handler(exc, context):
    """DRF's, with a failed authentication in the API's ``{"error": reason}`` shape."""
    from rest_framework.views import exception_handler as drf_exception_handler  # rest_framework.views imports this

    response = drf_exception_handler(exc, context)
    if response is not None and isinstance(exc, (exceptions.AuthenticationFailed, exceptions.NotAuthenticated)):
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        response.data = {"error": detail}
    return response


@dataclass
class Actor:
    kind: str  # "staff", "agent", "run" (a job's manager run, JSW-62) or "none"
    user: object = None
    session: AgentSession | None = None
    run: object = None

    @property
    def name(self) -> str:
        if self.session is not None:
            return name_of(self.session)
        if self.run is not None:
            return self.user.get_username()
        # A signed-in user who isn't staff may still add a backlog item, under their own name.
        if self.user is not None and getattr(self.user, "is_authenticated", False):
            return self.user.get_username()
        return "anonymous"

    @property
    def agent(self) -> bool:
        return self.session is not None


def actor_of(request) -> Actor:
    user = getattr(request, "user", None)
    if isinstance(user, AgentUser):
        return Actor("agent", user, user.session)
    if isinstance(user, RunUser):
        return Actor("run", user, run=user.run)
    if user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_staff", False):
        return Actor("staff", user)
    return Actor("none", user)


def agent_session_of(request) -> AgentSession | None:
    """The agent session a run this request queues is for (JSW-111, ``Run.agent_session``): the caller's own, never a
    station's (it queues nothing); None for a staff session, nobody or a job's manager run."""
    actor = actor_of(request)
    return actor.session if actor.agent and actor.session.role != "station" else None


def actor_name(request) -> str:
    """Who a row or an event says did it: the staff user, or ``manager-2 for admin``."""
    return actor_of(request).name


def _lane_refusal(session: AgentSession, issue, scope: str = "") -> str:
    if session.role == "lead" or not session.lane:  # a lead has no lane
        return ""
    if issue is None:
        if scope == "run":  # JSW-100 (D4): an issue-less run is outside every lane
            return f"{session.label} has a lane ({', '.join(session.lane)}): a run on no issue isn't in it"
        return ""
    if issue not in session.lane:
        return f"{issue or 'this'} isn't in {session.label}'s lane ({', '.join(session.lane)})"
    return ""


def _lead_refusal(session: AgentSession) -> str:
    """Why this lead session isn't the lead ("" when it is the live lead conversation)."""
    lead = agents.live_lead()
    if lead is not None and lead.pk == session.pk:
        return ""
    if lead is None:
        return f"{session.label} isn't the live lead conversation: there is none (the Lead view makes one)"
    return (f"{session.label} isn't the lead: the lead conversation is {lead.label} (conversation "
            f"{lead.conversation_id})")


def _check(actor: Actor, scope: str, issue: str | None, project) -> tuple[str, str]:
    """``(why not, the away box that let it through)``: at most one of the two is set."""
    if scope not in SCOPES and scope not in GRANTED and scope not in USER_ONLY and scope not in NEEDS:
        raise ValueError(f"unknown scope {scope}")
    if actor.kind == "none":
        return "staff session required", ""
    if actor.kind == "staff":
        return "", ""
    if actor.kind == "run":
        if scope == "backlog" and project is not None and project.pk == actor.run.project_id:
            return "", ""  # JSW-100: a job's findings, into its own project's backlog
        return (f"{actor.name} is job {actor.run.job_id}'s manager run: its token is good only for its own job's "
                "verbs and its project's backlog"), ""
    session = actor.session
    lead = session.role == "lead"
    if scope in USER_ONLY:
        if not (lead and scope in agents.AWAY_BOXES):
            return f"{session.label} can't {USER_ONLY[scope]}: that is the user's", ""
        if reason := _lead_refusal(session) or agents.away_refusal(session, scope):
            return reason, ""
        return "", scope
    if session.role == "station" and scope not in agents.STATION_SCOPES:
        return (f"{session.label} is a station: it reads ({', '.join(agents.STATION_SCOPES)}), never "
                f"{RELAYED.get(scope, scope)}"), ""
    if scope in GRANTED:
        needed = GRANTED[scope]
        if needed and needed not in session.scopes:
            return f"{session.label} has no {needed} scope", ""
        if reason := _lane_refusal(session, issue):
            return reason, ""
        from . import grants

        # No issue (a job's environment, JSW-101): the project's grant answers.
        found = grants.resolve(project, scope, issue or "") if project is not None else None
        if found is not None and found.allow:
            return "", ""
        needs = f"{session.label} can't {scope} {issue or 'this'}: that needs the user's {scope} grant for it"
        if found is not None:  # a deny, the issue's or the project's: it wins over the away box
            return needs, ""
        if not lead:
            return needs, ""
        if reason := _lead_refusal(session):
            return reason, ""
        if agents.away_refusal(session, scope):
            title = agents.AWAY_BOXES[scope][0]
            return f"{needs}, or away mode's \"{title}\" box in force (the user's, in the Lead view)", ""
        return "", scope
    needed = NEEDS.get(scope, scope)
    if needed not in session.scopes:
        return f"{session.label} has no {needed} scope", ""
    if scope == "plan":
        if not lead:
            return f"{session.label} is a {session.role}: plan is the lead conversation's", ""
        return _lead_refusal(session), ""
    if lead and scope in agents.AWAY_BOXES:  # merge, land-story, and a question card answered as the lead
        if reason := _lead_refusal(session) or agents.away_refusal(session, scope):
            return reason, ""
        return "", scope
    return _lane_refusal(session, issue, scope), ""


def refusal(actor: Actor, scope: str, issue: str | None = None, project=None) -> str:
    """Why ``actor`` may not do ``scope`` (on ``issue``: "" for a thing without one), or "" when it may: the module's
    tables. ``project`` is needed for the granted scopes (``done``, ``wipe``), and for a job's run's ``backlog`` (its own
    project's only: none named, refused)."""
    return _check(actor, scope, issue, project)[0]


def signed_in(request) -> Response | None:
    """None for a staff session or an agent, else the 403 every write answers nobody with (before any lookup)."""
    return Response({"error": "staff session required"}, status=403) if actor_of(request).kind == "none" else None


def actor_allows(request, scope: str, issue: str | None = None, *, project=None) -> Response | None:
    """None when the request's actor may do ``scope`` (on ``issue``), else the 403 that says why. A lead let through by
    an away box has the use recorded (``agent.away_used``): call this once, where the action is about to happen."""
    actor = actor_of(request)
    reason, box = _check(actor, scope, issue, project)
    if reason:
        return Response({"error": reason}, status=403)
    if box:
        agents.note_away_use(actor.session, box, issue, f"{request.method} {request.path}")
    return None
