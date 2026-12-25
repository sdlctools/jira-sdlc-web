"""Signing in by a link the user approves (backlog item 49): a session asks, the user allows it in the app, and the
session gets its token by itself. No code is copied. ``core.agents`` has the sessions this makes and the start codes,
which stay.

1. A session asks (``ask``, ``POST agent/requests/``: ``jsw login --request``): a label, scopes, a lane, hours. The
   answer names the request (its ``id`` is in the link), shows a short **check code**, and carries a **secret**, made for
   ``jsw`` alone. The row keeps the secret's sha256 only.
2. The user opens the link (``/allow/<id>`` in the app), signed in as staff, compares the check code with the one the
   session showed, and allows (``allow``: the scopes and the hours made less, never more) or denies (``deny``).
3. ``jsw`` waits with the secret (``state_of``, ``POST agent/requests/state/``, a long-poll), then trades it for the token
   (``collect``, ``POST agent/requests/collect/``): **once**, from the conversation that asked. The session row and its
   token are made at that moment, bound to that conversation as a start code's are.

**The link is not enough.** It names the request to a signed-in user and gives nobody a token: the secret does, which is
in one answer only, the one that made it. The wait never carries the token: a wait lost with its connection loses nothing.

**Only the user's own click allows** (``core.actors``, ``settings``: a staff session, with its CSRF token). Never an
agent, the lead and its away boxes included, never a GET.

**Asking is open, so it is bounded**: from this computer only (``ONLY_HERE``: the client address, never a header; an SSH
tunnel's end is this computer too, which the page says), throttled, ``MAX_PENDING`` waiting at once, gone after ``TTL``.
A label comes from outside: ``label_of`` keeps lowercase letters, digits and dashes, 20 at most, and never one that
reads as a lead's or a station's.

**What it can give** is ``SCOPES``: a manager's rights without ``merge`` (``plan`` is no manager's). An allow-list on
purpose: a scope added to ``core.actors`` isn't in it by itself.

**Asked again** (``jsw login --request --again``): a session near its end, or past it, asks with what it had. Once the new
one is collected, the conversation's earlier manager session ends (``ended_how`` ``replaced``): its token was in the file
the new one takes. Its runs stay the conversation's to watch (``setup_runs._mine``). A plain terminal has no conversation
to tell it by: its session before goes on to its own end, and the new one takes the next free name.

Each step is an event (``agent.login_requested``, ``_allowed``, ``_denied``, ``_ended``, ``_collected``); none carries the
secret, the check code or a token. A request past its time reads ``ended`` at once and is recorded by the liveness job
(``end_due``): never by a read (JSW-68).
"""

from __future__ import annotations

import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import agents, instance_guard
from .agents import AgentRefused
from .events import _acquire_event_lock, emit
from .models import AgentSession, LoginRequest

TTL = timedelta(minutes=10)
# An answer given in the last moments still leaves the session time to collect it.
COLLECT_GRACE = timedelta(minutes=2)
MAX_PENDING = 5
SCOPES = ("read", "run", "answer", "sync", "command", "backlog")
# What is asked for when nothing is named: what Settings → Agents ticks for a new manager.
DEFAULT_SCOPES = ("read", "run", "answer")
# No I, L, O, U, 0 or 1: read aloud or compared at a glance, none is taken for another.
CHECK_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
OPEN = ("pending", "allowed")
RESERVED_RE = re.compile(r"^(lead|station)(-|$)")
ONLY_HERE = ("a sign-in is asked for from the computer the app runs on (an SSH tunnel to it counts): this call comes from "
             "another one")
UNKNOWN = "no sign-in request answers to this secret"


def label_of(value) -> str:
    """The label asked for, as the app keeps it ("" for none: the next free ``manager-N``)."""
    label = re.sub(r"[^a-z0-9]+", "-", str(value or "")[:200].lower()).strip("-")[:20].strip("-")
    if RESERVED_RE.match(label):
        raise AgentRefused(f"label: {label} reads as a lead's or a station's, which a request never is")
    return label


def _scopes(value, *, again: bool = False) -> tuple[list[str], list[str]]:
    """``(the scopes a request may ask for, those left out)``: one it can't give is refused, or left out when a
    session asks again with what a start code had given it."""
    from .actors import SCOPES as EVERY

    if not isinstance(value, list) or not all(isinstance(s, str) for s in value):
        raise AgentRefused("scopes must be a list of scope names")
    if unknown := [s for s in value if s not in EVERY]:
        raise AgentRefused(f"unknown scope {', '.join(unknown)}: a request asks for {', '.join(SCOPES)}")
    never = [s for s in EVERY if s in value and s not in SCOPES]
    if never and not again:
        raise AgentRefused(f"a sign-in request can't ask for {', '.join(never)}: it asks for {', '.join(SCOPES)} "
                           "(merge comes with a start code from Settings → Agents, plan is the lead conversation's)")
    kept = [s for s in SCOPES if s in value]
    if not kept:
        raise AgentRefused(f"name at least one scope of {', '.join(SCOPES)}")
    return kept, never


def _hours(value, most: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= most:
        raise AgentRefused(f"hours must be a whole number, 1 to {most}")
    return value


def state(row: LoginRequest, now=None) -> str:
    """``pending``, ``allowed`` (its token not collected yet), ``denied``, ``collected`` or ``ended`` (its time passed,
    or a newer request took its place)."""
    return "ended" if row.status in OPEN and row.expires_at <= (now or timezone.now()) else row.status


def pending(now=None):
    return LoginRequest.objects.filter(status="pending", expires_at__gt=now or timezone.now())


def _summary(row: LoginRequest) -> dict:
    return {"label": row.label, "scopes": row.scopes, "lane": row.lane, "hours": row.hours,
            "conversation": row.conversation_id, "address": row.address}


def _by_secret(secret, *, lock: bool = False) -> LoginRequest | None:
    if not isinstance(secret, str) or not secret:
        return None
    rows = LoginRequest.objects.select_for_update(of=("self",)) if lock else LoginRequest.objects
    return rows.filter(secret_hash=agents._hash(secret)).first()


def _end(row: LoginRequest, reason: str) -> None:
    row.status, row.ended_why = "ended", reason
    row.save(update_fields=["status", "ended_why"])
    emit("agent.login_ended", row, {**_summary(row), "reason": reason})


# --- the session's side --------------------------------------------------------------------------------------------


def ask(data, *, conversation: str, address: str) -> tuple[LoginRequest, str, list[str]]:
    """A new request: ``(the row, its secret, returned once and never kept, the scopes left out)``."""
    if not isinstance(data, dict):
        raise AgentRefused("body must be an object")
    if data.get("role") not in (None, "manager"):
        raise AgentRefused("a sign-in request makes a manager only: the lead's line is in Settings → Lead, a station's "
                           "code in Settings → Agents")
    conversation = agents._conversation(conversation)
    label = label_of(data.get("label"))
    scopes, left_out = _scopes(data.get("scopes", list(DEFAULT_SCOPES)), again=data.get("again") is True)
    lane = agents._lane(data.get("lane"), "manager")
    hours = _hours(data.get("hours", agents.DEFAULT_HOURS), agents.MAX_HOURS)
    now = timezone.now()
    _not_the_lead(conversation, now, 409)
    others = agents.live(now=now).filter(exchanged_at__isnull=False, label=label)
    if conversation or data.get("again") is True:  # its own; with no conversation, a plain terminal's asking again
        others = others.exclude(conversation_id=conversation)
    if label and others.exists():
        raise AgentRefused(f"a live session is called {label} already: ask with another --label", 409)
    secret = secrets.token_urlsafe(32)
    with transaction.atomic():
        before = _by_secret(data.get("replaces"), lock=True)
        if before is not None and before.status in OPEN and before.conversation_id == conversation:
            _end(before, "replaced" if before.expires_at > now else "time")
        _acquire_event_lock()  # emit's own, taken early: two asking at once are counted one after the other
        waiting = set(pending(now).values_list("check_code", flat=True))
        if len(waiting) >= MAX_PENDING:
            raise AgentRefused(f"{MAX_PENDING} sign-in requests wait for the user already: they answer them in the app "
                               f"(Waiting on you), and each ends by itself after {_minutes()} minutes", 409)
        check = _check_code()
        while check in waiting:
            check = _check_code()
        row = LoginRequest.objects.create(
            public_id=secrets.token_hex(8), secret_hash=agents._hash(secret), check_code=check, label=label,
            scopes=scopes, lane=lane, hours=hours, conversation_id=conversation, address=address[:45],
            expires_at=now + TTL)
        emit("agent.login_requested", row, _summary(row))
    return row, secret, left_out


def _not_the_lead(conversation: str, now, status: int) -> None:
    """Asked at both ends: a conversation may become the lead between its request and its token, which would then take
    the place of the lead's in its file."""
    if conversation and agents.live(now=now).filter(exchanged_at__isnull=False, role="lead",
                                                    conversation_id=conversation).exists():
        raise AgentRefused("this conversation is the live lead: it is signed in, with no end, and a manager's sign-in "
                           "would take its place", status)


def _check_code() -> str:
    code = "".join(secrets.choice(CHECK_ALPHABET) for _ in range(6))
    return f"{code[:3]}-{code[3:]}"


def _minutes() -> int:
    return int(TTL.total_seconds() // 60)


def state_of(secret) -> str:
    """The state of the request this secret is for (``jsw``'s wait): never the token."""
    row = _by_secret(secret)
    if row is None:
        raise AgentRefused(UNKNOWN, 404)
    return state(row)


def collect(secret, *, conversation: str) -> tuple[AgentSession, str]:
    """An allowed request's token: once, to its secret, from the conversation that asked. The session is made here, for
    the user who allowed it, with what they allowed."""
    now = timezone.now()
    token = secrets.token_urlsafe(32)
    with transaction.atomic():
        row = _by_secret(secret, lock=True)
        if row is None:
            raise AgentRefused(UNKNOWN, 404)
        if conversation != row.conversation_id:
            raise AgentRefused("this request was made from another conversation: its token goes to that one only", 403)
        now_state = state(row, now)
        if now_state != "allowed":
            raise AgentRefused({"collected": "this request's token was handed over already (each is, once): ask again",
                                "pending": "the user hasn't answered this request yet",
                                "denied": "the user denied this request"}.get(now_state, "this request ended"), 409)
        _not_the_lead(row.conversation_id, now, 403)
        user = row.answered_by
        if user is None or not (user.is_active and user.is_staff):
            raise AgentRefused("the user who allowed this request is no longer staff here", 403)
        replaced = list(_held_by(row.conversation_id, now).select_for_update(of=("self",)).select_related("user"))
        for old in replaced:  # before the label is chosen: asking again keeps it
            old.revoked_at, old.ended_how = now, "replaced"
            old.save(update_fields=["revoked_at", "ended_how"])
        try:
            label = agents._label(row.label, "manager")
        except AgentRefused:  # taken since it was asked for
            label = agents._label("", "manager")
        session = AgentSession.objects.create(
            label=label, role="manager", lane=row.lane, scopes=row.allowed_scopes, user=user,
            expires_at=now + timedelta(hours=row.allowed_hours), code_expires_at=now, exchanged_at=now,
            token_hash=agents._hash(token), conversation_id=row.conversation_id)
        for old in replaced:
            old.revoked_by = f"replaced by {label}"[:40]
            old.save(update_fields=["revoked_by"])
        row.status, row.session = "collected", session
        row.save(update_fields=["status", "session"])
        said = {**agents._summary(session), "by": user.get_username()}
        emit("agent.session_created", session, said)
        emit("agent.session_started", session, {**agents._summary(session), "conversation": row.conversation_id})
        for old in replaced:
            emit("agent.session_revoked", old, {**agents._summary(old), "by": agents.name_of(session)})
        emit("agent.login_collected", row, {**_summary(row), "session": session.pk, "as": session.label})
    return session, token


def _held_by(conversation: str, now):
    """The live manager sessions bound to a conversation: what a new sign-in of it takes the place of."""
    rows = agents.live(now=now).filter(role="manager", exchanged_at__isnull=False)
    return rows.filter(conversation_id=conversation) if conversation else rows.none()


# --- the user's side ------------------------------------------------------------------------------------------------


def _answerable(public_id: str, now) -> LoginRequest:
    row = LoginRequest.objects.select_for_update(of=("self",)).filter(public_id=public_id).first()
    if row is None:
        raise AgentRefused("no such sign-in request", 404)
    now_state = state(row, now)
    if now_state != "pending":
        who = f", by {row.answered_by.get_username()}" if row.answered_by is not None else ""
        raise AgentRefused({"allowed": f"this request was allowed already{who}",
                            "collected": f"this request was allowed already{who}",
                            "denied": f"this request was denied already{who}"}.get(
                                now_state, f"this request ended: it waited {_minutes()} minutes for an answer, or the "
                                           "session asked again. Nothing was allowed"), 409)
    return row


def allow(public_id: str, data, *, user) -> LoginRequest:
    """The user allows it: ``{scopes?, hours?}``, each what was asked for or less. The caller checked who asks."""
    if not isinstance(data, dict):
        raise AgentRefused("body must be an object")
    now = timezone.now()
    with transaction.atomic():
        row = _answerable(public_id, now)
        scopes = data.get("scopes", row.scopes)
        if not isinstance(scopes, list) or not all(isinstance(s, str) for s in scopes):
            raise AgentRefused("scopes must be a list of scope names")
        if more := [s for s in scopes if s not in row.scopes]:
            raise AgentRefused(f"it didn't ask for {', '.join(more)}: a request is allowed as asked, or with less")
        if not scopes:
            raise AgentRefused("allow at least one right, or deny the request")
        row.allowed_scopes = [s for s in row.scopes if s in scopes]
        row.allowed_hours = _hours(data.get("hours", row.hours), row.hours)
        row.status, row.answered_by, row.answered_at = "allowed", user, now
        row.expires_at = max(row.expires_at, now + COLLECT_GRACE)
        row.save(update_fields=["allowed_scopes", "allowed_hours", "status", "answered_by", "answered_at", "expires_at"])
        emit("agent.login_allowed", row, {**_summary(row), "allowed_scopes": row.allowed_scopes,
                                          "allowed_hours": row.allowed_hours, "by": user.get_username()})
    return row


def deny(public_id: str, *, user) -> LoginRequest:
    now = timezone.now()
    with transaction.atomic():
        row = _answerable(public_id, now)
        row.status, row.answered_by, row.answered_at = "denied", user, now
        row.save(update_fields=["status", "answered_by", "answered_at"])
        emit("agent.login_denied", row, {**_summary(row), "by": user.get_username()})
    return row


def end_due(now=None) -> int:
    """Record the requests whose time passed (the liveness job, each minute); how many."""
    now = now or timezone.now()
    due = LoginRequest.objects.filter(status__in=OPEN, expires_at__lte=now)
    if not due.exists():
        return 0
    with transaction.atomic():
        rows = list(due.select_for_update(of=("self",)))
        for row in rows:
            _end(row, "time" if row.status == "pending" else "not collected")
    return len(rows)


# --- what is shown ---------------------------------------------------------------------------------------------------


def web_url() -> str:
    """This app's pages, as this machine's browser reaches them: the main app's ``JSW_MAIN_URL``, an instance's own
    frontend. ``jsw`` is told another one when the user's browser is elsewhere (``--web``)."""
    if instance_guard.is_instance():
        return next(iter(settings.CSRF_TRUSTED_ORIGINS), "").rstrip("/")
    return instance_guard.main_url()


def path_of(row: LoginRequest) -> str:
    return f"/allow/{row.public_id}"


def asked(row: LoginRequest, left_out: list[str]) -> dict:
    """The answer to who asked: what to show the user, and where. The caller adds the secret."""
    return {"id": row.public_id, "check": row.check_code, "label": row.label, "scopes": row.scopes, "lane": row.lane,
            "hours": row.hours, "left_out": left_out, "expires_at": row.expires_at, "minutes": _minutes(),
            "path": path_of(row), "web": web_url()}


def payload(row: LoginRequest, now=None) -> dict:
    """A request as its page shows it (staff only)."""
    now = now or timezone.now()
    now_state = state(row, now)
    held = _held_by(row.conversation_id, now).order_by("-pk").first() if now_state == "pending" else None
    found = agents._conversations([row.conversation_id]).get(row.conversation_id)
    return {"id": row.public_id, "state": now_state, "check": row.check_code, "label": row.label, "scopes": row.scopes,
            "lane": row.lane, "hours": row.hours, "created": row.created, "expires_at": row.expires_at,
            "ends_in_s": max(0, int((row.expires_at - now).total_seconds())),
            "conversation_id": row.conversation_id,
            "conversation": {"id": found["id"], "project": found["project"]} if found else None, "address": row.address,
            # What allowing ends: the session this conversation is signed in with now.
            "replaces": {"label": held.label, "expires_at": held.expires_at} if held else None,
            "allowed_scopes": row.allowed_scopes, "allowed_hours": row.allowed_hours,
            "answered_by": row.answered_by.get_username() if row.answered_by else "", "answered_at": row.answered_at,
            "session": {"id": row.session.pk, "label": row.session.label, "expires_at": row.session.expires_at}
            if row.session else None}


def listed() -> dict:
    """The requests waiting for the user, oldest first: Waiting on you, and the notice on every page."""
    now = timezone.now()
    rows = pending(now).select_related("answered_by", "session").order_by("created", "pk")
    return {"requests": [payload(row, now) for row in rows]}
