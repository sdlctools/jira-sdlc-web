"""Agent sessions: start codes, bearer tokens, the lead conversation and its away grant (JSW-41, JSW-55).

A coding assistant drives jira-sdlc through the API as an **agent session** (``models.AgentSession``):

1. A staff user creates one: a manager or a station on Settings → Agents (``create``: a lane, its scopes
   (``core.actors.SCOPES``), a label, an expiry of 12 h by default and 7 days at most), a lead in the Lead view
   (``create_lead``). The answer carries its **start code** once: single use, ten minutes.
2. The agent trades the code for a **bearer token** (``exchange``, ``POST agent/exchange``), sent from then on as
   ``Authorization: Bearer <token>`` (``core.actors.AgentTokenAuthentication``). Only the sha256 of the code and the
   token is kept, as ``Run.ask_token_hash``.
3. The token works until its expiry or a revoke (``revoke``); after either it gets 401. Near its end, every answer says
   so (``ends_soon``).

A manager's session has a second way in, with no code to copy: it asks, and the user allows it on its page
(``core.login_requests``).

**Bound to its conversation** (JSW-55). ``jsw`` sends the Claude Code conversation's id (``CLAUDE_CODE_SESSION_ID``)
as the ``X-Jsw-Conversation`` header on every call, the exchange included. A session exchanged with one is bound to it
(``conversation_id``), and its token is refused (401, the reason names the bound conversation) from another
conversation or from none: a headless run, another terminal session on the machine. A session exchanged without one
(a hub's read of a station, a plain terminal) is bound to none. Mistakes, not a hostile caller, are the threat model
(as JSW-44's merge guard): the id is not a secret.

**A station session** (JSW-45) is what a hub reads this station with (``core.stations``, on the hub): ``read`` only
(``STATION_SCOPES``, JSW-100; ``command`` comes with N3), no lane, never the lead. The hub exchanges its code
at this station's ``agent/exchange/`` and keeps the token in a file of its own.

**A station's token renews** (``renew``, ``POST agent/renew/``, a station session's alone): the hub trades the token it
holds for a new one of the same session, so with the same role and scope, for as long as the one it was made with (7
days at most). **Two work for a moment, on purpose**: the old one goes on working, to its own end, until the new one is
first used, and is gone then. Whatever is lost on the way (the answer, the hub's save, the hub itself), the token the
hub still has works, and trading it again replaces a new one nobody used. A revoke ends the session, so both.

**The lead conversation** (``role`` ``lead``): one conversation the user plans with. It is made in the Lead view
(``create_lead``), which shows its code and the line to start it with (``core.lead_start``, JSW-56: the app's plugin
checkout, the user's standing instructions and, JSW-59, its predecessor's handover brief, ``claude --plugin-dir …
--append-system-prompt '…' '/jira-sdlc:lead <code>`` + newline + ``<the brief>'``; while the predecessor has none, no
code unless the user chose to start without it); its code is exchanged only with a conversation id. **One is live at a time**: binding a new one ends the previous one in the
same transaction (``ended_how`` ``handover``; its token then gets a 401 that names the handover), under the lead
seat's lock (``models.LeadSeat``, one row: the live lead). A code never exchanged ends nothing. It holds every scope
(``LEAD_SCOPES``), has no lane and **no expiry**: it lives until a handover or a revoke. It **shares the seat** with
the user: its ``plan`` writes need nothing taken, and the user is never refused (``core.actors``).

**Away mode** (``set_away``, ``away``): the user's grant to the live lead, kept on its row and read there on every
check (``core.actors.refusal``), never from the lead's memory. A switch, a box per grantable action (``AWAY_BOXES``,
every one unticked on a new lead), and an optional end (``away_until``), past which every box is inert by itself. A
box is in force while the switch is on, the end not passed and the box ticked. Only a staff session changes them. A
handover or a revoke switches it off: the grant was that conversation's.

Every create, exchange, revoke, handover, switch and use emits an event (``agent.session_created``,
``agent.session_started``, ``agent.session_renewed``, ``agent.session_revoked``, ``agent.lead_handed_over``, ``agent.lead_seat_taken``,
``agent.away_on`` / ``_off`` / ``_changed`` / ``_expired`` / ``_used``); none carries a code or a token.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .events import emit
from .models import AgentSession, Conversation, LeadHandover, LeadSeat

CODE_TTL = timedelta(minutes=10)
DEFAULT_HOURS = 12
MAX_HOURS = 7 * 24
ENDS_SOON = timedelta(minutes=30)
# A station's token renews while its hub reaches it: how long it lasts is how long the PC may be off with no re-pair.
STATION_HOURS = MAX_HOURS
LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,19}$")
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-[0-9]+$")
ROLES = ("lead", "manager", "station")
# What Settings → Agents creates; a lead is made in the Lead view (``create_lead``).
CREATABLE = ("manager", "station")
# What a station session may hold (JSW-45): it reads. Never sync (JSW-100: the hub never asks for a read again now, and
# with it a station's token could queue statuschecks and refreshes), run, answer, plan, merge, backlog or command (N3
# will add the latter), never a lane, never the lead.
STATION_SCOPES = ("read",)
# A lead conversation holds every scope (``core.actors.SCOPES``); what it does with the user's actions is away mode's.
LEAD_SCOPES = ("read", "run", "answer", "sync", "command", "plan", "merge", "backlog")
SEAT_PK = 1
# The header jsw sends on every call: the Claude Code conversation's id.
CONVERSATION_HEADER = "HTTP_X_JSW_CONVERSATION"
CONVERSATION_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")


# Away mode's boxes, by the action ``core.actors.refusal`` is asked: (the box's name, what it lets the lead do).
AWAY_BOXES = {
    "merge": ("Merge by policy", "merge an issue's PR by policy"),
    "done": ("Done", "move an issue to Done"),
    "wipe": ("Wipe", "wipe a landed issue's instance"),
    "approve": ("Approve an issue", "approve an issue"),
    "answer": ("Answer question cards", "answer a run's question card as the lead"),
    "permission": ("Answer permission cards", "answer a permission card"),
    # JSW-73: a story's one landing into its base (the ``land-story`` scope, ``core.stories``).
    "land-story": ("Land a story", "land a story into development"),
}
# The riskiest: a permission card lets a run's tool call through.
AWAY_RISKY = ("permission",)
# Part of the list's design with nothing to gate yet: shown, never settable.
AWAY_LATER: dict[str, tuple[str, str]] = {}
PAST_LEADS = 50


class AgentRefused(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class TokenRefused(ValueError):
    """A bearer token that doesn't open a session: unknown, revoked, expired, or sent from a conversation it isn't
    bound to (the 401's reason)."""


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def name_of(session: AgentSession) -> str:
    """What its rows and events say: ``manager-2 for admin``."""
    return f"{session.label} for {session.user.get_username()}"[:40]


def live(rows=None, now=None):
    """Sessions still in force: not revoked, not expired (a code not yet exchanged included; a lead has no expiry)."""
    now = now or timezone.now()
    rows = AgentSession.objects.all() if rows is None else rows
    return rows.filter(revoked_at__isnull=True).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))


def is_live(session: AgentSession, now=None) -> bool:
    now = now or timezone.now()
    return session.revoked_at is None and (session.expires_at is None or session.expires_at > now)


def state(session: AgentSession, now=None) -> str:
    """``revoked``, ``handed_over`` (a lead, to the next one), ``replaced`` (its conversation signed in again), ``expired``, ``waiting`` (its code not exchanged yet;
    ``code_expired`` past ten minutes) or ``live``."""
    now = now or timezone.now()
    if session.revoked_at is not None:
        return {"handover": "handed_over", "replaced": "replaced"}.get(session.ended_how, "revoked")
    if session.expires_at is not None and session.expires_at <= now:
        return "expired"
    if session.exchanged_at is None:
        return "waiting" if session.code_expires_at > now else "code_expired"
    return "live"


def conversation_of(request) -> str:
    """The conversation a request says it comes from (``X-Jsw-Conversation``), "" for none."""
    return str(request.META.get(CONVERSATION_HEADER) or "").strip()


def _scopes(value, role: str) -> list[str]:
    from .actors import SCOPES

    if not isinstance(value, list) or not all(isinstance(s, str) for s in value):
        raise AgentRefused("scopes must be a list of scope names")
    unknown = [s for s in value if s not in SCOPES]
    if unknown:
        raise AgentRefused(f"unknown scope {', '.join(unknown)}: the scopes are {', '.join(SCOPES)}")
    if role == "station" and (extra := [s for s in SCOPES if s in value and s not in STATION_SCOPES]):
        raise AgentRefused(f"a station reads: {', '.join(STATION_SCOPES)} only, never {', '.join(extra)}")
    if "plan" in value:
        raise AgentRefused("plan is the lead conversation's: a manager can't hold it")
    return [s for s in SCOPES if s in value]


def _lane(value, role: str) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        value = [k for k in re.split(r"[\s,]+", value) if k]
    if not isinstance(value, list) or not all(isinstance(k, str) for k in value):
        raise AgentRefused("lane must be a list of issue keys")
    keys = list(dict.fromkeys(k.strip().upper() for k in value if k.strip()))
    bad = [k for k in keys if not KEY_RE.match(k)]
    if bad:
        raise AgentRefused(f"not an issue key: {', '.join(bad)}")
    if keys and role == "station":
        raise AgentRefused("a station has no lane: it reads, it doesn't act on issues")
    return keys


def _hours(value, role: str) -> int:
    if value in (None, ""):
        return STATION_HOURS if role == "station" else DEFAULT_HOURS
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not str(value).isdigit():
        raise AgentRefused(f"expires_hours must be a whole number of hours, 1 to {MAX_HOURS}")
    hours = int(value)
    if not 1 <= hours <= MAX_HOURS:
        raise AgentRefused(f"expires_hours must be 1 to {MAX_HOURS}")
    return hours


def _label(value, role: str) -> str:
    """The label asked for, or the role's next free one (``manager-3``); called inside the creating transaction."""
    label = str(value or "").strip().lower()
    taken = set(live().values_list("label", flat=True))
    if label:
        if not LABEL_RE.match(label):
            raise AgentRefused("label: up to 20 lowercase letters, digits and dashes, from a letter or digit")
        if label in taken:
            raise AgentRefused(f"a live session is called {label} already")
        return label
    n = AgentSession.objects.filter(role=role).count() + 1
    while f"{role}-{n}" in taken:
        n += 1
    return f"{role}-{n}"


def create(data, *, user) -> tuple[AgentSession, str]:
    """A new manager or station session and its start code (returned once, never kept)."""
    if not isinstance(data, dict):
        raise AgentRefused("body must be an object")
    role = data.get("role")
    if role == "lead":
        raise AgentRefused("a lead is made in the Lead view (Settings → Lead, POST agent/lead/), bound to its "
                           "conversation: not here")
    if role not in CREATABLE:
        raise AgentRefused("role must be manager or station")
    scopes = _scopes(data.get("scopes", list(STATION_SCOPES) if role == "station" else ["read"]), role)
    lane = _lane(data.get("lane"), role)
    hours = _hours(data.get("expires_hours"), role)
    now = timezone.now()
    code = secrets.token_urlsafe(24)
    with transaction.atomic():
        session = AgentSession.objects.create(
            label=_label(data.get("label"), role), role=role, lane=lane, scopes=scopes, user=user,
            expires_at=now + timedelta(hours=hours), code_hash=_hash(code), code_expires_at=now + CODE_TTL)
        emit("agent.session_created", session, {**_summary(session), "by": user.get_username()})
    return session, code


def create_lead(data, *, user) -> tuple[AgentSession, str]:
    """A new lead conversation and its start code (returned once, never kept). It ends nobody: the live lead goes on
    until this one's code is exchanged (``exchange``), and for good if it never is. What it starts with is kept on its
    row now (``core.lead_start.starting_with``): the instructions' version, its predecessor and that one's latest
    brief, which its line carries (``core.lead_start.line_for``). **The gate** (JSW-59): while the predecessor has no
    brief, refused (409) unless ``data`` says ``without_brief: true``."""
    from . import lead_start

    if not isinstance(data, dict):
        raise AgentRefused("body must be an object")
    now = timezone.now()
    code = secrets.token_urlsafe(24)
    with transaction.atomic():
        try:
            start = lead_start.starting_with(data)
        except lead_start.LeadRefused as exc:
            raise AgentRefused(str(exc), exc.status) from None
        session = AgentSession.objects.create(
            label=_label(data.get("label"), "lead"), role="lead", lane=[], scopes=list(LEAD_SCOPES), user=user,
            expires_at=None, code_hash=_hash(code), code_expires_at=now + CODE_TTL, **start)
        emit("agent.session_created", session, {**_summary(session), "by": user.get_username(),
                                                "instructions": session.instructions.version if session.instructions else None,
                                                "brief_of": session.brief_of.label if session.brief_of else None,
                                                "brief": session.start_brief.version if session.start_brief else None,
                                                "without_brief": session.without_brief})
    return session, code


def _conversation(value) -> str:
    value = "" if value is None else str(value).strip()
    if value and not CONVERSATION_RE.match(value):
        raise AgentRefused("X-Jsw-Conversation: a conversation id is up to 80 letters, digits, dots, dashes and "
                           "underscores")
    return value


def exchange(code, conversation: str = "") -> tuple[AgentSession, str]:
    """Trade a start code for a bearer token: once, within ten minutes. ``conversation``: the Claude Code conversation
    the code is exchanged from (the request's ``X-Jsw-Conversation``), which the session is bound to from then on. A
    lead's code needs one, and its exchange is the handover: the live lead before it ends in this transaction."""
    if not isinstance(code, str) or not code.strip():
        raise AgentRefused("body must be {\"code\": \"<start code>\"}")
    conversation = _conversation(conversation)
    code_hash = _hash(code.strip())
    now = timezone.now()
    token = secrets.token_urlsafe(32)
    with transaction.atomic():
        # A lead's exchange changes the seat: its lock first, then the sessions (``revoke``'s order too).
        seat = None
        if AgentSession.objects.filter(code_hash=code_hash, role="lead").exists():
            seat, _ = LeadSeat.objects.select_for_update().get_or_create(pk=SEAT_PK)
        session = (AgentSession.objects.select_for_update().select_related("user")
                   .filter(code_hash=code_hash).first())
        # One answer for every code that doesn't work: it says nothing about which sessions exist.
        if session is None or session.exchanged_at is not None:
            raise AgentRefused("this start code isn't valid (each works once)", 403)
        if session.code_expires_at <= now:
            raise AgentRefused("this start code expired: they last ten minutes", 403)
        if not is_live(session, now):
            raise AgentRefused(f"this session is {state(session, now)}", 403)
        if session.role == "lead" and not conversation:
            # Not used up: the same code still works from inside the conversation, within its ten minutes.
            raise AgentRefused(
                "a lead conversation's code is exchanged from inside its Claude Code conversation, which this call "
                "doesn't name (no X-Jsw-Conversation: an older jsw, or a shell outside Claude Code): start it with the "
                "line the Lead view showed, claude … '/jira-sdlc:lead <code>'", 403)
        ended = _hand_over(seat, session, now) if session.role == "lead" else []
        session.code_hash, session.token_hash, session.exchanged_at = "", _hash(token), now
        session.conversation_id = conversation
        session.save(update_fields=["code_hash", "token_hash", "exchanged_at", "conversation_id", "previous"])
        name = name_of(session)
        emit("agent.session_started", session, {**_summary(session), "conversation": conversation})
        for old, was_away in ended:
            if was_away:
                emit("agent.away_off", old, {**_summary(old), "by": name, "reason": "handover"})
            emit("agent.lead_handed_over", old, {
                **_summary(old), "conversation": old.conversation_id, "to": session.label, "to_session": session.pk,
                "to_conversation": conversation, "by": name})
        if seat is not None:
            emit("agent.lead_seat_taken", seat, {"holder": session.label, "session": session.pk, "by": name,
                                                 "conversation": conversation})
    return session, token


def _hand_over(seat: LeadSeat, session: AgentSession, now) -> list[tuple[AgentSession, bool]]:
    """Bind ``session`` as the lead: every live lead before it ends (``handover``, its away mode off), and the seat
    names the new one. The leads that ended, each with whether its away mode was on, for the events."""
    before = [s for s in AgentSession.objects.select_for_update().select_related("user").filter(
        role="lead", revoked_at__isnull=True, exchanged_at__isnull=False).exclude(pk=session.pk).order_by("exchanged_at", "pk")
        if is_live(s, now)]
    ended = []
    for old in before:
        ended.append((old, old.away_on))
        old.revoked_at, old.revoked_by, old.ended_how, old.away_on = now, f"handover to {session.label}"[:40], "handover", False
        old.save(update_fields=["revoked_at", "revoked_by", "ended_how", "away_on"])
    session.previous = before[-1] if before else None
    seat.session, seat.taken_by, seat.taken_at = session, name_of(session), now
    seat.save()
    return ended


def _ended(session: AgentSession) -> str:
    """Why a revoked session's token no longer works."""
    if session.ended_how == "handover":
        after = session.successors.order_by("pk").first()
        to = f" to {after.label} (conversation {after.conversation_id})" if after is not None else ""
        return (f"{session.label}'s lead conversation was handed over{to}: this conversation no longer acts as the "
                "lead")
    if session.ended_how == "replaced":
        return f"{session.label}'s session was {session.revoked_by}: its conversation signed in again"
    return f"{session.label}'s session was revoked"


def session_for_token(token: str, *, call: str = "", conversation: str = "") -> AgentSession:
    """The live session a bearer token opens; ``TokenRefused`` with the reason otherwise. ``conversation``: the one
    the call says it comes from (``conversation_of``); a session bound to a conversation answers only to it. Records
    the call."""
    if not token:
        raise TokenRefused("a bearer token is required")
    digest = _hash(token)
    session = (AgentSession.objects.select_related("user")
               .filter(Q(token_hash=digest) | Q(old_token_hash=digest)).first())
    if session is None:
        raise TokenRefused("unknown agent token")
    if session.revoked_at is not None:
        raise TokenRefused(_ended(session))
    now = timezone.now()
    ends = _token_ends(session, digest)
    if ends is not None and ends <= now:
        raise TokenRefused(f"{session.label}'s session expired")
    if session.role == "lead" and not session.conversation_id:
        raise TokenRefused(f"{session.label} is a lead bound to no conversation: make a lead conversation in the "
                           "Lead view")
    if session.conversation_id and conversation != session.conversation_id:
        here = (f"conversation {conversation[:80]}" if conversation else
                "no conversation (no X-Jsw-Conversation: an older jsw, or a shell outside Claude Code)")
        raise TokenRefused(f"{session.label} is bound to conversation {session.conversation_id}: this call comes "
                           f"from {here}, which doesn't act as it")
    # Written on a GET too, and kept so (JSW-68): it is the call's own record, not a state moved by who looks. Nothing
    # changes status on it and it emits no event; it records that this session called, which a job's take-over reads
    # (``jobs.TAKE_OVER_QUIET``: a driver quiet that long may be taken over) and the Agents page shows.
    AgentSession.objects.filter(pk=session.pk).update(last_call_at=now, last_call=call[:200])
    session.last_call_at, session.last_call = now, call[:200]
    if session.old_token_hash and session.token_hash == digest:  # the renewed token's first use: the one before is gone
        AgentSession.objects.filter(pk=session.pk, token_hash=digest).update(old_token_hash="", old_token_expires_at=None)
        session.old_token_hash, session.old_token_expires_at = "", None
    session.token_ends = ends  # this token's own end (``agent/me``): the old one's is before the session's
    return session


def ends_in(session: AgentSession, now=None) -> int | None:
    """Seconds until a session's end; None for one without (a lead)."""
    return None if session.expires_at is None else max(0, int((session.expires_at - (now or timezone.now())).total_seconds()))


def ends_soon(session: AgentSession, now=None) -> bool:
    """A manager's session near its end: its last half hour, or its last quarter when it was made for less than two
    hours. Every answer to it says so then (``core.front_door``, ``X-Jsw-Ends-In``), so it asks again in time
    (``core.login_requests``). A station's token renews by itself."""
    left = ends_in(session, now)
    if left is None or session.role != "manager":
        return False
    return left <= min(ENDS_SOON.total_seconds(), (session.expires_at - session.created).total_seconds() / 4)


def _token_ends(session: AgentSession, digest: str) -> datetime | None:
    return session.expires_at if session.token_hash == digest else session.old_token_expires_at


def renew(token: str) -> tuple[AgentSession, str]:
    """A station session's token traded for a new one: ``(the session, the new token)``. The token presented works on
    until the new one is first used, or to its own end; presented again before that, it replaces the new one."""
    digest, now = _hash(token or ""), timezone.now()
    fresh = secrets.token_urlsafe(32)
    with transaction.atomic():
        session = (AgentSession.objects.select_for_update(of=("self",)).select_related("user")
                   .filter(Q(token_hash=digest) | Q(old_token_hash=digest)).first())
        if not token or session is None:
            raise AgentRefused("unknown agent token", 401)
        if session.role != "station":
            raise AgentRefused(f"{session.label} is a {session.role}'s session: only a station's token renews", 403)
        if session.revoked_at is not None:
            raise AgentRefused(_ended(session), 401)
        ends = _token_ends(session, digest)
        if ends is None or ends <= now:
            raise AgentRefused(f"{session.label}'s session expired", 401)
        # As long as the one it was made with: whole seconds, or each trade would lose the moment between two clocks.
        life = timedelta(seconds=round((session.expires_at - (session.renewed_at or session.created)).total_seconds()))
        if session.token_hash == digest:
            session.old_token_hash, session.old_token_expires_at = digest, session.expires_at
        session.token_hash, session.renewed_at = _hash(fresh), now
        session.expires_at = now + min(life, timedelta(hours=MAX_HOURS))
        session.save(update_fields=["token_hash", "old_token_hash", "old_token_expires_at", "renewed_at", "expires_at"])
        emit("agent.session_renewed", session, {**_summary(session), "expires_at": session.expires_at.isoformat()})
    return session, fresh


def revoke(session: AgentSession, *, by: str) -> AgentSession:
    """End a session now; a lead's seat is the user's alone again, and its away mode off."""
    with transaction.atomic():
        seat = None
        if session.role == "lead":  # the seat's lock first, as ``exchange``
            seat, _ = LeadSeat.objects.select_for_update().get_or_create(pk=SEAT_PK)
        session = AgentSession.objects.select_for_update().select_related("user").get(pk=session.pk)
        if session.revoked_at is not None:
            raise AgentRefused(f"{session.label} was handed over already ({session.revoked_by})"
                               if session.ended_how == "handover" else
                               f"{session.label} was {session.revoked_by} already"
                               if session.ended_how == "replaced" else
                               f"{session.label} was revoked already, by {session.revoked_by}", 409)
        now = timezone.now()
        was_away = session.away_on
        session.revoked_at, session.revoked_by, session.ended_how, session.away_on = now, by[:40], "revoked", False
        session.save(update_fields=["revoked_at", "revoked_by", "ended_how", "away_on"])
        vacated = seat is not None and seat.session_id == session.pk
        if vacated:
            seat.session, seat.taken_by, seat.taken_at = None, by[:40], now
            seat.save()
        if was_away:
            emit("agent.away_off", session, {**_summary(session), "by": by, "reason": "revoked"})
        emit("agent.session_revoked", session, {**_summary(session), "by": by})
        if vacated:
            emit("agent.lead_seat_taken", seat, {"holder": "user", "session": None, "by": by})
    return session


def live_lead(now=None) -> AgentSession | None:
    """The live lead conversation (the one on the seat with the user), or None: the user plans alone."""
    seat = LeadSeat.objects.select_related("session", "session__user").filter(pk=SEAT_PK).first()
    if seat is None or seat.session is None:
        return None
    session = seat.session
    return session if session.role == "lead" and session.exchanged_at is not None and is_live(session, now) else None


# --- away mode -----------------------------------------------------------------------------------------------------


def away(session: AgentSession, now=None) -> dict:
    """The lead's away grant as it stands now: ``on`` (the switch, its end not passed), ``until``, ``ended`` (it ran
    out at ``until``), each box, and ``in_force``: the boxes the lead may use this moment."""
    now = now or timezone.now()
    ended = session.away_until is not None and session.away_until <= now
    on = session.away_on and not ended
    ticked = [box for box in AWAY_BOXES if box in (session.away_boxes or [])]
    return {"on": on, "until": session.away_until, "ended": ended,
            "boxes": {box: box in ticked for box in AWAY_BOXES}, "in_force": ticked if on else [],
            "set_by": session.away_set_by, "set_at": session.away_set_at}


def away_refusal(session: AgentSession, box: str, now=None) -> str:
    """Why the lead may not use ``box`` now ("" when it is in force); the reason names the box."""
    title, what = AWAY_BOXES[box]
    grant = away(session, now)
    if box in grant["in_force"]:
        return ""
    where = "the user's, in the Lead view"
    if grant["ended"]:
        return (f"{session.label} can't {what}: away mode ended at {session.away_until:%Y-%m-%d %H:%M} UTC, so its "
                f"\"{title}\" box is no longer in force ({where})")
    if not grant["on"]:
        return f"{session.label} can't {what}: away mode is off, and that needs its \"{title}\" box ({where})"
    return f"{session.label} can't {what}: away mode's \"{title}\" box isn't ticked ({where})"


def _until(value) -> datetime | None:
    if value in (None, ""):
        return None
    when = value if isinstance(value, datetime) else parse_datetime(str(value))
    if when is None:
        raise AgentRefused("until must be an ISO 8601 date and time, or null")
    return timezone.make_aware(when) if timezone.is_naive(when) else when


def set_away(data, *, by: str) -> AgentSession:
    """Set the live lead's away grant: ``{on?, boxes?, until?}``, each one given replacing its part. Switched off, it
    has no end; a box stays ticked for the next time. The user's (``settings``): the caller checked."""
    if not isinstance(data, dict):
        raise AgentRefused("body must be an object")
    expire_away()
    with transaction.atomic():
        LeadSeat.objects.select_for_update().get_or_create(pk=SEAT_PK)
        lead = live_lead()
        if lead is None:
            raise AgentRefused("no lead conversation is live: away mode is a live lead's", 409)
        session = AgentSession.objects.select_for_update().select_related("user").get(pk=lead.pk)
        now = timezone.now()
        was_on = session.away_on
        had = [box for box in AWAY_BOXES if box in (session.away_boxes or [])]
        before_until = session.away_until if was_on else None
        on = data.get("on", was_on)
        if not isinstance(on, bool):
            raise AgentRefused("on must be true or false")
        boxes = data.get("boxes", had)
        if not isinstance(boxes, list) or not all(isinstance(box, str) for box in boxes):
            raise AgentRefused("boxes must be a list of box names")
        if later := [box for box in boxes if box in AWAY_LATER]:
            raise AgentRefused(f"{', '.join(later)} can't be granted yet: there is nothing for it to allow")
        if unknown := [box for box in boxes if box not in AWAY_BOXES]:
            raise AgentRefused(f"unknown box {', '.join(unknown)}: the boxes are {', '.join(AWAY_BOXES)}")
        boxes = [box for box in AWAY_BOXES if box in boxes]
        until = _until(data["until"]) if "until" in data else before_until
        if not on:
            until = None
        elif until is not None and until <= now:
            raise AgentRefused("until is in the past")
        session.away_on, session.away_boxes, session.away_until = on, boxes, until
        session.away_set_by, session.away_set_at = by[:40], now
        session.save(update_fields=["away_on", "away_boxes", "away_until", "away_set_by", "away_set_at"])
        said = {**_summary(session), "boxes": boxes, "until": until.isoformat() if until else None, "by": by}
        if on and not was_on:
            emit("agent.away_on", session, said)
        elif was_on and not on:
            emit("agent.away_off", session, {**said, "reason": "switched off"})
        elif boxes != had or until != before_until:
            emit("agent.away_changed", session, {**said, "added": [b for b in boxes if b not in had],
                                                 "removed": [b for b in had if b not in boxes]})
    return session


def expire_away(now=None) -> int:
    """Switch off every away mode whose end has passed, with its event (``agent.away_expired``); how many. The boxes
    were inert from that moment anyway (``away``): this only records it, from the liveness job (each minute) and before
    a change (``set_away``); never on a read (JSW-68), which shows the grant ended without writing."""
    now = now or timezone.now()
    due = AgentSession.objects.filter(away_on=True, away_until__isnull=False, away_until__lte=now)
    if not due.exists():
        return 0
    with transaction.atomic():
        rows = list(AgentSession.objects.select_for_update().select_related("user").filter(
            away_on=True, away_until__isnull=False, away_until__lte=now))
        for session in rows:
            session.away_on = False
            session.save(update_fields=["away_on"])
        for session in rows:
            emit("agent.away_expired", session, {**_summary(session), "boxes": session.away_boxes,
                                                 "until": session.away_until.isoformat()})
    return len(rows)


def note_away_use(session: AgentSession, box: str, issue: str | None, call: str) -> None:
    """The lead was let through by an away box (``core.actors.actor_allows``): the use, as an event. What it asked for
    may still be refused by its own conditions (a merge by the project's policy)."""
    with transaction.atomic():
        emit("agent.away_used", session, {**_summary(session), "box": box, "key": issue or "", "call": call[:200],
                                          "by": name_of(session)})


# --- what the pages and whoami show --------------------------------------------------------------------------------


def _summary(session: AgentSession) -> dict:
    return {"label": session.label, "role": session.role, "lane": session.lane, "scopes": session.scopes,
            "for": session.user.get_username()}


def payload(session: AgentSession, now=None, lead: AgentSession | None | bool = False, start: dict | None = None) -> dict:
    """One session as the pages and ``agent/me`` show it; ``lead`` the live lead, and ``start`` a lead's ``lead`` part
    (``_lead_start``), when the caller read them already (a list reads them once, not per row).
    ``away`` is a lead's away grant (null for the others); ``holds_seat``: it is the live lead conversation. A lead's
    ``lead`` (JSW-56): the instructions it started with and the current ones (``moved``: read them again), whether it
    wrote its handover, and the brief it started with (``brief``, JSW-59: whose, which version, whether it was
    rewritten since, or that it started without one; re-read with ``jsw lead brief``)."""
    lead = live_lead(now) if lead is False else lead
    return {"id": session.pk, "label": session.label, "role": session.role, "lane": session.lane,
            "scopes": session.scopes, "for": session.user.get_username(),
            "name": name_of(session), "state": state(session, now),
            "created": session.created, "expires_at": session.expires_at, "renewed_at": session.renewed_at,
            "code_expires_at": session.code_expires_at,
            "exchanged_at": session.exchanged_at, "revoked_at": session.revoked_at, "revoked_by": session.revoked_by,
            "ended_how": session.ended_how, "conversation_id": session.conversation_id,
            "last_call_at": session.last_call_at, "last_call": session.last_call,
            "holds_seat": lead is not None and lead.pk == session.pk,
            "away": away(session, now) if session.role == "lead" else None,
            "lead": (start or _lead_start(session)) if session.role == "lead" else None}


def _lead_start(session: AgentSession, *, current=..., own=..., before=...) -> dict:
    """A lead's start state; ``current`` (the instructions), ``own`` (its latest brief) and ``before`` (its
    predecessor's latest brief) given when the caller read them already: each one left out is read here."""
    from . import lead_start

    own = lead_start.latest_handover(session) if own is ... else own
    return {"instructions": lead_start.instructions_state(session, current),
            "handover": None if own is None else {"version": own.version, "how": own.how, "at": own.created},
            "brief": lead_start.brief_state(session, before)}


def _newest(handovers) -> LeadHandover | None:
    return max(handovers, key=lambda h: h.version, default=None)


def sessions_payload() -> dict:
    """Settings → Agents: the newest 50 sessions (each with its ``state``: live, waiting for its code, ended)."""
    from . import lead_start

    now = timezone.now()
    rows = list(AgentSession.objects.select_related("user", "instructions", "brief_of", "start_brief")
                .prefetch_related("handovers", "brief_of__handovers").order_by("-created", "-pk")[:50])
    lead = live_lead(now)
    current = lead_start.current_instructions()  # once, not per lead (JSW-68)
    return {"sessions": [payload(s, now, lead, _lead_start(
                s, current=current, own=_newest(s.handovers.all()),
                before=_newest(s.brief_of.handovers.all()) if s.brief_of_id else None) if s.role == "lead" else None)
                for s in rows],
            "default_hours": DEFAULT_HOURS, "station_hours": STATION_HOURS, "code_minutes": int(CODE_TTL.total_seconds() // 60)}


def _conversations(ids) -> dict[str, dict]:
    """Each bound conversation as the transcript read model has it (``models.Conversation``: a row per skill the
    session ran): ``{id, project, cost_usd}``, the id its first row's (the page reads the whole session from it), the
    cost its rows' tokens at the model prices, null when a row can't be priced. A conversation not synced yet has no
    entry."""
    from .run_costs import all_prices, cost, price_of

    found: dict[str, dict] = {}
    prices = None
    rows = Conversation.objects.filter(session_id__in=[i for i in ids if i]).select_related("project")
    for row in rows.order_by("first_ts", "pk"):
        prices = all_prices() if prices is None else prices
        models_used = row.models_used or []
        price = price_of(models_used[0], prices) if len(models_used) == 1 else None
        # Claude Code writes its cache with the 1-hour TTL (``run_costs``): the row's cache writes are priced as that.
        usage = {"input": row.tokens_in, "output": row.tokens_out, "cache_read": row.tokens_cache_read,
                 "cache_write_1h": row.tokens_cache_write}
        part = cost(usage, price) if None not in usage.values() else None
        entry = found.setdefault(row.session_id, {"id": row.pk, "project": row.project.slug, "cost_usd": 0.0})
        entry["cost_usd"] = None if part is None or entry["cost_usd"] is None else round(entry["cost_usd"] + part, 6)
    return found


def _lead_row(session: AgentSession, now, lead, conversations: dict, current) -> dict:
    """A lead's row (JSW-56 adds): the instructions' version it started with, its brief (``handover``: the latest, with
    how many versions) or null, its latest handover run, and the brief it started with (``start_brief``, JSW-59)."""
    from . import lead_start

    after = next(iter(session.successors.all()), None)
    before = session.previous
    briefs = sorted(session.handovers.all(), key=lambda h: -h.version)
    runs = sorted(session.handover_runs.all(), key=lambda r: (-r.created.timestamp(), -r.pk))
    run = runs[0] if runs else None
    late = next((b for b in briefs if b.run_id), None)
    start = _lead_start(session, current=current, own=briefs[0] if briefs else None,
                        before=_newest(session.brief_of.handovers.all()) if session.brief_of_id else None)
    return {**payload(session, now, lead, start),
            "previous": {"id": before.pk, "label": before.label} if before is not None else None,
            "next": {"id": after.pk, "label": after.label} if after is not None else None,
            "conversation": conversations.get(session.conversation_id),
            "instructions_version": session.instructions.version if session.instructions_id else None,
            "handover": {**lead_start.handover_payload(briefs[0]), "versions": len(briefs)} if briefs else None,
            "handover_run": lead_start.handover_run_payload(run),
            # A late handover is a conversation of its own (the fork's): the Lead view links it beside its lead.
            "handover_conversation": conversations.get(late.run.session_id) if late and late.run else None,
            # JSW-59: whose brief its line carried, which version (null: none, or a lead from before JSW-59), or that it
            # started without one; null: it had no predecessor.
            "start_brief": {"of": {"id": session.brief_of.pk, "label": session.brief_of.label},
                            "version": session.start_brief.version if session.start_brief_id else None,
                            "without": session.without_brief} if session.brief_of_id else None}


def lead_detail(session: AgentSession) -> dict:
    """One lead as the view opens it: its row, every version of its brief, and the brief its line carried."""
    from . import lead_start

    now = timezone.now()
    conversations = _conversations([session.conversation_id])
    return {**_lead_row(session, now, live_lead(now), conversations, lead_start.current_instructions()),
            "handovers": [lead_start.handover_payload(h) for h in session.handovers.order_by("-version")],
            "start_brief_text": lead_start.handover_payload(session.start_brief)["text"] if session.start_brief_id else ""}


def lead_payload() -> dict:
    """The Lead view: the live lead conversation (null: none), the ones waiting for their code to be exchanged, the
    past ones (newest first: started ``exchanged_at``, ended ``revoked_at``, how ``ended_how``, the lead before and
    after, its conversation in the transcript read model, null until it is synced), and away mode's boxes. A read
    (JSW-68): a grant past its end shows as ended (``away``), and the liveness job records it (``expire_away``)."""
    now = timezone.now()
    lead = live_lead(now)
    rows = list(AgentSession.objects.filter(role="lead").select_related("user", "previous", "instructions", "brief_of", "start_brief")
                .prefetch_related("successors", "handovers", "handovers__run", "handover_runs",
                                  "handover_runs__project", "handover_runs__revises", "brief_of__handovers")
                .order_by("-created", "-pk")[:PAST_LEADS + 10])
    forks = [h.run.session_id for s in rows for h in s.handovers.all() if h.run_id and h.run]
    conversations = _conversations([s.conversation_id for s in rows] + forks)
    from . import lead_start

    current = lead_start.current_instructions()  # once, not per row (JSW-68: the list's queries are pinned)
    shown = [_lead_row(s, now, lead, conversations, current) for s in rows]
    boxes = [{"box": box, "name": title, "what": what, "risky": box in AWAY_RISKY, "available": True}
             for box, (title, what) in AWAY_BOXES.items()]
    boxes += [{"box": box, "name": title, "what": what, "risky": False, "available": False}
              for box, (title, what) in AWAY_LATER.items()]
    before = lead_start.predecessor(now)
    return {"lead": next((row for row in shown if row["holds_seat"]), None),
            "waiting": [row for row in shown if row["state"] == "waiting"],
            # A lead that never started (its code ran out) is no conversation: left out.
            "past": [row for row in shown if row["exchanged_at"] is not None and not row["holds_seat"]][:PAST_LEADS],
            "boxes": boxes, "code_minutes": int(CODE_TTL.total_seconds() // 60),
            # JSW-56: the standing instructions (their current version), and whose brief a new lead would start with.
            # JSW-59, the gate: while it has none, POST agent/lead/ refuses unless the user chose to start without it;
            # the view offers the three ways on (its /jira-sdlc:handover, a late one, or without).
            "instructions": lead_start.instructions_payload(lead_start.current_instructions()),
            "predecessor": None if before is None else {
                "id": before.pk, "label": before.label, "live": lead is not None and lead.pk == before.pk,
                "handover": lead_start.latest_handover(before) is not None,
                "brief_budget": lead_start.BRIEF_MAX,
                "handover_run": lead_start.handover_run_payload(
                    before.handover_runs.order_by("-created", "-pk").first())}}
