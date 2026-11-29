"""Agent sessions: start codes, bearer tokens and the lead seat (JSW-41, A0a).

A coding assistant drives jira-sdlc through the API as an **agent session** (``models.AgentSession``):

1. A staff user creates one on Settings → Agents (``create``): a role (``lead``, ``manager`` or ``station``), a lane (a
   manager's issue keys; none = any issue), its scopes (``core.actors.SCOPES``), a label and an expiry (12 h by
   default, 7 days at most). The answer carries its **start code** once: single use, ten minutes.
2. The agent trades the code for a **bearer token** (``exchange``, ``POST agent/exchange``), sent from then on as
   ``Authorization: Bearer <token>`` (``core.actors.AgentTokenAuthentication``). Only the sha256 of the code and the
   token is kept, as ``Run.ask_token_hash``.
3. The token works until its expiry or a revoke (``revoke``); after either it gets 401.

**A station session** (JSW-45) is what a hub reads this station with (``core.stations``, on the hub): ``read`` and
``sync`` only (``STATION_SCOPES``; ``command`` comes with N3), no lane, never the lead seat. The hub exchanges its code
at this station's ``agent/exchange/`` and keeps the token in a file of its own.

**The lead seat** (``models.LeadSeat``): one holder, the user or a lead session. Taking it is explicit
(``take_seat``); only its holder may plan. A lead session without the seat acts as a manager with no lane. A revoked
or expired holder's seat is the user's again.

Every create, exchange, revoke and seat change emits an event (``agent.session_created``, ``agent.session_started``,
``agent.session_revoked``, ``agent.lead_seat_taken``); none carries a code or a token.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .events import emit
from .models import AgentSession, LeadSeat

CODE_TTL = timedelta(minutes=10)
DEFAULT_HOURS = 12
MAX_HOURS = 7 * 24
LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,19}$")
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-[0-9]+$")
ROLES = ("lead", "manager", "station")
# What a station session may hold (JSW-45): it reads, and asks for a read again now. Never run, answer, plan, merge or
# command (N3 will add the latter), never a lane, never the lead seat.
STATION_SCOPES = ("read", "sync")
SEAT_PK = 1


class AgentRefused(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class TokenRefused(ValueError):
    """A bearer token that doesn't open a session: unknown, revoked or expired (the 401's reason)."""


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def live(rows=None, now=None):
    """Sessions still in force: not revoked, not expired (a code not yet exchanged included)."""
    now = now or timezone.now()
    rows = AgentSession.objects.all() if rows is None else rows
    return rows.filter(revoked_at__isnull=True, expires_at__gt=now)


def is_live(session: AgentSession, now=None) -> bool:
    now = now or timezone.now()
    return session.revoked_at is None and session.expires_at > now


def state(session: AgentSession, now=None) -> str:
    """``revoked``, ``expired``, ``waiting`` (its code not exchanged yet; ``code_expired`` past ten minutes) or
    ``live``."""
    now = now or timezone.now()
    if session.revoked_at is not None:
        return "revoked"
    if session.expires_at <= now:
        return "expired"
    if session.exchanged_at is None:
        return "waiting" if session.code_expires_at > now else "code_expired"
    return "live"


def _scopes(value, role: str) -> list[str]:
    from .actors import SCOPES

    if not isinstance(value, list) or not all(isinstance(s, str) for s in value):
        raise AgentRefused("scopes must be a list of scope names")
    unknown = [s for s in value if s not in SCOPES]
    if unknown:
        raise AgentRefused(f"unknown scope {', '.join(unknown)}: the scopes are {', '.join(SCOPES)}")
    if role == "station" and (extra := [s for s in SCOPES if s in value and s not in STATION_SCOPES]):
        raise AgentRefused(f"a station reads: {', '.join(STATION_SCOPES)} only, never {', '.join(extra)}")
    if "plan" in value and role != "lead":
        raise AgentRefused("plan is the lead seat's: a manager can't hold it")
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
    if keys and role == "lead":
        raise AgentRefused("a lead has no lane: it acts on any issue")
    if keys and role == "station":
        raise AgentRefused("a station has no lane: it reads, it doesn't act on issues")
    return keys


def _hours(value) -> int:
    if value in (None, ""):
        return DEFAULT_HOURS
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not str(value).isdigit():
        raise AgentRefused(f"expires_hours must be a whole number of hours, 1 to {MAX_HOURS}")
    hours = int(value)
    if not 1 <= hours <= MAX_HOURS:
        raise AgentRefused(f"expires_hours must be 1 to {MAX_HOURS}")
    return hours


def create(data, *, user) -> tuple[AgentSession, str]:
    """A new session and its start code (returned once, never kept)."""
    if not isinstance(data, dict):
        raise AgentRefused("body must be an object")
    role = data.get("role")
    if role not in ROLES:
        raise AgentRefused("role must be lead, manager or station")
    scopes = _scopes(data.get("scopes", list(STATION_SCOPES) if role == "station" else ["read"]), role)
    lane = _lane(data.get("lane"), role)
    hours = _hours(data.get("expires_hours"))
    label = str(data.get("label") or "").strip().lower()
    now = timezone.now()
    code = secrets.token_urlsafe(24)
    with transaction.atomic():
        taken = set(live().values_list("label", flat=True))
        if label:
            if not LABEL_RE.match(label):
                raise AgentRefused("label: up to 20 lowercase letters, digits and dashes, from a letter or digit")
            if label in taken:
                raise AgentRefused(f"a live session is called {label} already")
        else:
            n = AgentSession.objects.filter(role=role).count() + 1
            while f"{role}-{n}" in taken:
                n += 1
            label = f"{role}-{n}"
        session = AgentSession.objects.create(
            label=label, role=role, lane=lane, scopes=scopes, user=user, expires_at=now + timedelta(hours=hours),
            code_hash=_hash(code), code_expires_at=now + CODE_TTL)
        emit("agent.session_created", session, {**_summary(session), "by": user.get_username()})
    return session, code


def exchange(code) -> tuple[AgentSession, str]:
    """Trade a start code for a bearer token: once, within ten minutes."""
    if not isinstance(code, str) or not code.strip():
        raise AgentRefused("body must be {\"code\": \"<start code>\"}")
    now = timezone.now()
    token = secrets.token_urlsafe(32)
    with transaction.atomic():
        session = (AgentSession.objects.select_for_update().select_related("user")
                   .filter(code_hash=_hash(code.strip())).first())
        # One answer for every code that doesn't work: it says nothing about which sessions exist.
        if session is None or session.exchanged_at is not None:
            raise AgentRefused("this start code isn't valid (each works once)", 403)
        if session.code_expires_at <= now:
            raise AgentRefused("this start code expired: they last ten minutes", 403)
        if not is_live(session, now):
            raise AgentRefused(f"this session is {state(session, now)}", 403)
        session.code_hash, session.token_hash, session.exchanged_at = "", _hash(token), now
        session.save(update_fields=["code_hash", "token_hash", "exchanged_at"])
        emit("agent.session_started", session, _summary(session))
    return session, token


def session_for_token(token: str, *, call: str = "") -> AgentSession:
    """The live session a bearer token opens; ``TokenRefused`` with the reason otherwise. Records the call."""
    if not token:
        raise TokenRefused("a bearer token is required")
    session = AgentSession.objects.select_related("user").filter(token_hash=_hash(token)).first()
    if session is None:
        raise TokenRefused("unknown agent token")
    if session.revoked_at is not None:
        raise TokenRefused(f"{session.label}'s session was revoked")
    now = timezone.now()
    if session.expires_at <= now:
        raise TokenRefused(f"{session.label}'s session expired")
    AgentSession.objects.filter(pk=session.pk).update(last_call_at=now, last_call=call[:200])
    session.last_call_at, session.last_call = now, call[:200]
    return session


def revoke(session: AgentSession, *, by: str) -> AgentSession:
    """End a session now; its seat, if it held it, is the user's again."""
    with transaction.atomic():
        session = AgentSession.objects.select_for_update().get(pk=session.pk)
        if session.revoked_at is not None:
            raise AgentRefused(f"{session.label} was revoked already, by {session.revoked_by}", 409)
        session.revoked_at, session.revoked_by = timezone.now(), by[:40]
        session.save(update_fields=["revoked_at", "revoked_by"])
        seat = LeadSeat.objects.select_for_update().filter(pk=SEAT_PK, session=session).first()
        if seat is not None:
            seat.session, seat.taken_by, seat.taken_at = None, by[:40], timezone.now()
            seat.save()
        emit("agent.session_revoked", session, {**_summary(session), "by": by})
    return session


def seat_holder() -> AgentSession | None:
    """The lead session holding the seat, or None: the user's."""
    seat = LeadSeat.objects.select_related("session", "session__user").filter(pk=SEAT_PK).first()
    if seat is None or seat.session is None or not is_live(seat.session):
        return None
    return seat.session


def take_seat(session: AgentSession | None, *, by: str) -> LeadSeat:
    """Give the seat to ``session`` (a live lead holding ``plan``), or to the user (None)."""
    if session is not None and (session.role != "lead" or not is_live(session)):
        raise AgentRefused(f"{session.label} isn't a live lead session: only a lead takes the seat", 403)
    if session is not None and "plan" not in session.scopes:
        raise AgentRefused(f"{session.label} has no plan scope: the seat is for planning", 403)
    with transaction.atomic():
        seat, _ = LeadSeat.objects.select_for_update().get_or_create(pk=SEAT_PK)
        seat.session, seat.taken_by, seat.taken_at = session, by[:40], timezone.now()
        seat.save()
        emit("agent.lead_seat_taken", seat, {"holder": session.label if session else "user",
                                             "session": session.pk if session else None, "by": by})
    return seat


def _summary(session: AgentSession) -> dict:
    return {"label": session.label, "role": session.role, "lane": session.lane, "scopes": session.scopes,
            "for": session.user.get_username()}


def payload(session: AgentSession, now=None, holder: AgentSession | None | bool = False) -> dict:
    """One session as the page and ``agent/me`` show it; ``holder`` the seat's, when the caller read it already."""
    holder = seat_holder() if holder is False else holder
    return {"id": session.pk, "label": session.label, "role": session.role, "lane": session.lane,
            "scopes": session.scopes, "for": session.user.get_username(),
            "name": f"{session.label} for {session.user.get_username()}", "state": state(session, now),
            "created": session.created, "expires_at": session.expires_at, "code_expires_at": session.code_expires_at,
            "exchanged_at": session.exchanged_at, "revoked_at": session.revoked_at, "revoked_by": session.revoked_by,
            "last_call_at": session.last_call_at, "last_call": session.last_call,
            "holds_seat": holder is not None and holder.pk == session.pk}


def seat_payload() -> dict:
    holder = seat_holder()
    seat = LeadSeat.objects.filter(pk=SEAT_PK).first()
    return {"holder": "agent" if holder else "user", "session": holder.pk if holder else None,
            "label": holder.label if holder else "", "taken_by": seat.taken_by if seat else "",
            "taken_at": seat.taken_at if seat else None}


def sessions_payload() -> dict:
    """Settings → Agents: the newest 50 sessions (each with its ``state``: live, waiting for its code, ended), the
    seat."""
    now = timezone.now()
    rows = list(AgentSession.objects.select_related("user").order_by("-created", "-pk")[:50])
    holder = seat_holder()
    return {"sessions": [payload(s, now, holder) for s in rows], "seat": seat_payload(),
            "default_hours": DEFAULT_HOURS, "code_minutes": int(CODE_TTL.total_seconds() // 60)}
