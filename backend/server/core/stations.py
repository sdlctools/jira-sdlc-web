"""The hub's stations (JSW-45, stations N0): the registry, the token files, the check.

A **station** is one entry point URL and a token, whatever is behind it: a PC on the LAN (``pc``) now; a ``cluster`` or a
``service`` later (listed, not offered yet). Each station owns its own rows; the hub reads it (and with N1 keeps
read-only copies, pulled by cursor). The hub is a station too: listed first, read in process (it answered this very
request, from loopback, with no token).

**Pairing.** On the station, a staff user creates a ``station`` session on Settings → Agents (``core.agents``: ``read``
only, no lane, 7 days by default and at most) and reads its start code to the hub's user, who adds the
station here (``add``: a name, a kind, the entry point, the code). The hub trades the code at the station's
``POST agent/exchange/`` (open off loopback, ``core.front_door``) and keeps the token **write-only**: ``0600`` in a
``0700`` ``<config>/jira-sdlc/stations/`` (``$XDG_CONFIG_HOME``, else ``~/.config``; an instance: its home's
``stations/``, JSW-29, and an instance without its home is refused, never sent to the main app's folder), one
``<name>.json`` per station, ``{url, token}``. The token is never in the database, an API
answer, an event, a log line or the UI; the row keeps only when it expires. A code that opens anything but a station
session is refused (the hub needs no more than a read). A token close to its end (``expires_soon``: under a quarter of
its life, at least an hour but never more than half of it) or past it (``expired``) is said on the row; ``repair`` trades a new code and replaces
the file, the row kept.

**The check** (``check``: on demand, ``POST stations/<id>/check/``, and every 15 minutes with ``sync_instances``), with
the token, each a GET with a short timeout:

| call | what it records |
| -- | -- |
| ``status/version/`` | ``{api, events}``: the handshake, as ``jsw`` does it; a mismatch with this hub's is the row's ``refusal``, said and not hidden, and nothing more is read |
| ``status/health/`` | ``health``: ``ok``, ``down`` (no answer, or not a 200), ``refused`` (a 401: the token, re-pair) |
| ``agent/me/`` | the station session's ``expires_at`` and its name |
| ``active/`` | ``live_runs``: the runs it has queued or running (its own read; no copies yet, that is N1) |
| ``station/`` | ``about``: its repos' commits, its Dagster, its last update (``core.this_station``); ``{}`` from a station whose version has no such read |

``last_seen_at`` is the last call it answered (any HTTP answer).

**The pairing renews itself** (``renew``, at the end of a check): once a token is a day old, or half its life if that is
shorter, the hub trades it at the station's ``agent/renew/`` for a new one, for as long again. The order is what makes
it safe: the new token is on disk, beside the old one, before it is first used, and the station keeps the old one until
then; the old one leaves the file once the new one answered. A crash, a lost answer or two trades at once leave a file
with one that works, which the next check settles. Every reader (``ask``) tries the file again on a 401, so a pull that
holds the old token goes on. An instance never renews (``core.instance_guard``), and a station from before the call says
404: it is paired as before, its ``renew_error`` saying so.

**Ready** (``readiness``): one answer from all of it, ``ready`` or the first reason it isn't: ``off``, ``unpaired``,
``version`` (another API or events version, or any repo at another commit than this hub's, ``versions`` saying how
far), ``dagster``, ``update``. A station back after it was away, or whose Dagster was still starting, is checked again
by its pull (``look_again``), so the line follows it within a minute or so, not at the next quarter hour.

**N1 (JSW-46): the copies.** ``core.station_sync`` pulls each station's outbox by cursor and keeps read-only copies of
its events and runs (``StationEvent``, ``StationRun``); this module is its registry side. A station is **stale**
(``is_stale``) when its pull has stopped, or hasn't had an answer for ``JSW_STATION_STALE_S`` (2 minutes by default):
its row and every copied run from it say so. A pull stops (``pull_stopped``, its reason on the row) on an expired or
refused token or a version mismatch, and never retries on its own: a re-pair, or a check that reads the station
cleanly again, clears it. ``web_url`` is optional: the station's UI as this hub's browser reaches it (its frontend
stays on loopback, so a tunnel or a LAN bind of its own); a copied run links to its issue there. Every call goes to the entry point directly: no proxy,
and **no redirect followed** (a 3xx is no answer, its ``Location`` the reason), so the token is never sent anywhere
else. Every add, re-pair, removal and check emits an event
(``station.added``, ``station.repaired``, ``station.renewed``, ``station.removed``, ``station.checked``); none carries a code or a token.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.debug import sensitive_variables

from . import instance_guard, jst_config, this_station
from .agents import LABEL_RE, MAX_HOURS
from .credential_profiles import config_home
from .events import EVENTS_VERSION, emit
from .liveness import LIVE
from .models import Run, Station
from .version import API_VERSION

log = logging.getLogger(__name__)

TIMEOUT_S = 5.0
OFFERED_KINDS = ("pc",)
SOON_MIN = timedelta(hours=1)
# A token this old is traded for a new one (half its life, when that is shorter): one of 7 days always has 6 left when
# its station is turned off.
RENEW_AFTER = timedelta(days=1)
# How often a station that answers its pull, but wasn't all up at its last check, is checked again; and how old a check
# may be before it says nothing about now (three of the schedule's).
LOOK_AGAIN = timedelta(seconds=60)
CHECK_OLD = timedelta(minutes=45)
MISMATCH = "version mismatch: "
COMMIT_RE = re.compile(r"[0-9a-f]{40,64}")


class StationRefused(ValueError):
    def __init__(self, message: str, status: int = 400, fields: dict[str, str] | None = None):
        super().__init__(message)
        self.status = status
        self.fields = fields or {}


# --- the token files -------------------------------------------------------------------------------------------------


def stations_dir() -> Path:
    """``<config>/jira-sdlc/stations``; an instance's home ``stations/`` (JSW-29: never the main app's files). An
    instance without its home is refused (``InstanceRefused``, a 403), never sent to the main app's folder."""
    n = instance_guard.instance()
    if n is None:
        return config_home() / "stations"
    home = str(getattr(settings, "JSW_INSTANCE_HOME", "") or "").strip()
    if not home:
        raise instance_guard.InstanceRefused(
            f"instance {n} has no JSW_INSTANCE_HOME, so its station tokens have no folder of their own (never the "
            f"main app's): start it with ./stack start --instance {n}, which writes it")
    return Path(home) / "stations"


def token_path(name: str) -> Path:
    if not isinstance(name, str) or not LABEL_RE.match(name):
        raise StationRefused("a station's name: up to 20 lowercase letters, digits and dashes")
    return stations_dir() / f"{name}.json"


@sensitive_variables("token", "old", "text")
def _write_token(name: str, url: str, token: str, old: str = "") -> None:
    """The station's token file; ``old``: the token before it, kept until this one has answered (``renew``)."""
    path = token_path(name)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    text = json.dumps({"url": url, "token": token, **({"old_token": old} if old else {})}) + "\n"
    jst_config._write_atomic(path, text, 0o600)
    folder = os.open(path.parent, os.O_RDONLY)  # the rename too, before the new token is used: a power cut keeps it
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


@sensitive_variables("data", "token", "old")
def _read_tokens(station: Station) -> list[str]:
    """The tokens its file holds, the one to use first: two while a renewal isn't settled; none with no file, another
    URL's or an unreadable one."""
    try:
        data = json.loads(token_path(station.name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict) or data.get("url") != station.url:
        return []
    token, old = data.get("token"), data.get("old_token")
    if not isinstance(token, str) or not token:
        return []
    return [token, old] if isinstance(old, str) and old else [token]


def _read_token(station: Station) -> str | None:
    """The station's token, or None: no file, not this station's URL, or unreadable."""
    return next(iter(_read_tokens(station)), None)


@contextlib.contextmanager
def _token_lock(name: str, *, wait: bool = True):
    """The station's token file is this process's to change; yields False when another holds it (``wait=False``). The
    system lets it go when a process dies."""
    folder = token_path(name).parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(folder / f".{name}.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(fd)


def _has_token(station: Station) -> bool:
    return _read_token(station) is not None


def _remove_token(name: str) -> None:
    try:
        token_path(name).unlink()
    except FileNotFoundError:
        pass


# --- calling a station -----------------------------------------------------------------------------------------------


def entry_point(value) -> str:
    """An entry point as kept: ``http(s)://host[:port]``, a trailing ``/`` or ``/api/v1`` dropped."""
    text = str(value or "").strip()
    try:
        parts = urllib.parse.urlsplit(text)
        port = parts.port
    except ValueError:
        parts, port = None, None
    path = (parts.path if parts else "").rstrip("/")
    if (parts is None or parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment or path not in ("", "/api/v1")):
        raise StationRefused("the entry point is the station's API origin: http://<address>:<port>",
                             fields={"url": "http://<address>:<port>, as http://10.0.0.3:8590"})
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect isn't followed: the token goes to the entry point and nowhere else (urllib would send it on, even to
    another host). The 3xx comes back as an ``HTTPError``, which ``_call`` reads as no answer, with its reason."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# No proxy: a station is reached directly (a proxy in between would see its token). No redirect either (above).
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


@sensitive_variables("token", "headers")
def _call(url: str, path: str, *, token: str | None = None, body: dict | None = None,
          timeout: float = TIMEOUT_S) -> tuple[int | None, object, str]:
    """``(status, json or None, error)``: status None when nothing answered (``error`` says why). ``timeout`` is longer
    for a long-poll (``core.station_sync``)."""
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url + path, data=data, headers=headers, method="POST" if body is not None else "GET")
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as exc:
        if 300 <= exc.code < 400:
            where = str(exc.headers.get("Location") or "?")[:200]
            return None, None, (f"{url}{path} answered {exc.code}, a redirect to {where}: not followed (the token "
                                "goes to the entry point only)")
        status, raw = exc.code, exc.read()
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return None, None, f"no answer from {url}: {reason}"
    try:
        found = json.loads(raw) if raw else None
    except ValueError:
        found = None
    error = found.get("error") if isinstance(found, dict) and isinstance(found.get("error"), str) else ""
    return status, found, error or (f"{path} answered {status}" if status >= 400 else "")


@sensitive_variables("token", "other", "again", "answer")
def ask(station: Station, path: str, token: str, **kwargs) -> tuple[int | None, object, str]:
    """``_call`` to the station with ``token``; refused (a 401), once more with each other token its file holds now: a
    renewal replaced it meanwhile, or the new one never became the station's (``renew``)."""
    answer = _call(station.url, path, token=token, **kwargs)
    if answer[0] == 401:
        for other in _read_tokens(station):
            if other != token:
                again = _call(station.url, path, token=other, **kwargs)
                if again[0] != 401:
                    return again
    return answer


@sensitive_variables("code", "found", "token")
def _exchange(url: str, code) -> tuple[str, dict]:
    """Trade a start code at the station: ``(token, its session)``. Only a station session is kept."""
    if not isinstance(code, str) or not code.strip():
        raise StationRefused("the station's start code is required (Settings → Agents on the station)",
                             fields={"code": "required"})
    status, found, error = _call(url, "/api/v1/agent/exchange/", body={"code": code.strip()})
    if status is None:
        raise StationRefused(error, 502)
    if status != 201 or not isinstance(found, dict) or not isinstance(found.get("token"), str):
        raise StationRefused(f"the station refused the code: {error or f'it answered {status}'}")
    session = found.get("session") if isinstance(found.get("session"), dict) else {}
    if session.get("role") != "station":
        # Its token isn't kept: the session is still live on the station, so it is said.
        raise StationRefused(f"that code opened a {session.get('role') or 'non-station'} session "
                             f"({session.get('name') or '?'}): pair with a station session's code, and revoke that one "
                             "on the station's Settings → Agents")
    return found["token"], session


def web_url(value) -> str:
    """A station's web address as kept: ``""``, or ``http(s)://host[:port][/path]`` with no trailing ``/``."""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parts = urllib.parse.urlsplit(text)
        parts.port  # noqa: B018 - a bad port raises here
    except ValueError:
        parts = None
    if (parts is None or parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment or len(text) > 200):
        raise StationRefused("the web address is the station's UI as your browser reaches it: http://<address>:<port>",
                             fields={"web_url": "http://<address>:<port>, as http://10.0.0.3:8790"})
    return text.rstrip("/")


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _expiry(session: dict):
    value = session.get("expires_at")
    return parse_datetime(value) if isinstance(value, str) else None


# --- the registry ----------------------------------------------------------------------------------------------------


def _checked_name(value) -> str:
    name = str(value or "").strip().lower()
    if not LABEL_RE.match(name):
        raise StationRefused("a station's name: up to 20 lowercase letters, digits and dashes, from a letter or digit",
                             fields={"name": "up to 20 lowercase letters, digits and dashes"})
    if Station.objects.filter(name=name).exists():
        raise StationRefused(f"a station is called {name} already", 409, {"name": "taken"})
    return name


def _checked_kind(value) -> str:
    kind = str(value or "pc").strip()
    if kind not in dict(Station.KINDS):
        raise StationRefused(f"kind must be one of {', '.join(dict(Station.KINDS))}", fields={"kind": "unknown"})
    if kind not in OFFERED_KINDS:
        raise StationRefused(f"a {kind} station isn't offered yet: pc only", fields={"kind": "not offered yet"})
    return kind


@sensitive_variables("data", "token", "code")
def add(data, *, by: str) -> Station:
    """Add a station: trade its code, keep the token's file, then check it."""
    if not isinstance(data, dict):
        raise StationRefused("body must be an object")
    stations_dir()  # an instance without its home is refused before any code is traded
    name = _checked_name(data.get("name"))
    kind = _checked_kind(data.get("kind"))
    url = entry_point(data.get("url"))
    web = web_url(data.get("web_url"))
    token, session = _exchange(url, data.get("code"))
    _write_token(name, url, token)
    try:
        with transaction.atomic():
            station = Station.objects.create(
                name=name, kind=kind, url=url, web_url=web, added_by=by[:40], paired_at=timezone.now(),
                session_label=str(session.get("name") or "")[:40], token_expires_at=_expiry(session))
            emit("station.added", station, {"name": name, "kind": kind, "url": url, "by": by,
                                            "expires_at": _iso(station.token_expires_at)})
    except Exception:
        _remove_token(name)
        raise
    return check(station, by=by)


@sensitive_variables("token", "code")
def repair(station: Station, code, *, by: str) -> Station:
    """A new start code for the station: its token file replaced, the row kept."""
    stations_dir()  # as add's: refused before the code is traded
    token, session = _exchange(station.url, code)
    with _token_lock(station.name):  # a renewal under way would write over it
        _write_token(station.name, station.url, token)
    with transaction.atomic():
        station = Station.objects.select_for_update().get(pk=station.pk)
        station.paired_at, station.session_label = timezone.now(), str(session.get("name") or "")[:40]
        station.token_expires_at, station.refusal = _expiry(session), ""
        station.renewed_at, station.renew_error = None, ""
        station.pull_stopped = ""  # a new token: the pull starts again (JSW-46)
        station.save(update_fields=["paired_at", "session_label", "token_expires_at", "refusal", "renewed_at",
                                    "renew_error", "pull_stopped"])
        emit("station.repaired", station, {"name": station.name, "by": by,
                                           "expires_at": _iso(station.token_expires_at)})
    return check(station, by=by)


def set_web_url(station: Station, value, *, by: str) -> Station:
    """Its web address (JSW-46): where a copied run's link opens; ``""`` for none."""
    web = web_url(value)
    with transaction.atomic():
        station = Station.objects.select_for_update().get(pk=station.pk)
        station.web_url = web
        station.save(update_fields=["web_url"])
        emit("station.edited", station, {"name": station.name, "web_url": web, "by": by})
    return station


def remove(station: Station, *, by: str) -> None:
    """Remove the station: its row and its token file. (Its session on the station is the station's to revoke.)"""
    with _token_lock(station.name):  # a renewal under way would write it again
        _remove_token(station.name)
    with transaction.atomic():
        emit("station.removed", station, {"name": station.name, "url": station.url, "by": by})
        station.delete()


def _int(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# --- the renewal -----------------------------------------------------------------------------------------------------


def _token_since(station: Station):
    return max(t for t in (station.paired_at, station.renewed_at) if t is not None)


def renew_due(ends, since, now) -> bool:
    return ends is not None and now < ends and now - since >= min(RENEW_AFTER, (ends - since) / 2)


@sensitive_variables("tokens", "token", "fresh", "found", "me")
def renew(station: Station) -> dict:
    """Trade its token for a new one: the row's fields to save (``check`` saves them), ``{}`` when another process is
    at it. The order of the writes is the module's rule: a new token is on disk before anything uses it."""
    with _token_lock(station.name, wait=False) as mine:
        tokens = _read_tokens(station) if mine else []
        if not tokens:
            return {}
        token = tokens[0]
        if len(tokens) > 1:  # a trade cut short: whichever works is the one to go on from
            status, me, error = _call(station.url, "/api/v1/agent/me/", token=token)
            if status == 401:
                token = tokens[1]
            elif status != 200:
                return {"renew_error": f"not settled: {error or f'agent/me/ answered {status}'}"[:300]}
            _write_token(station.name, station.url, token)
        status, found, error = _call(station.url, "/api/v1/agent/renew/", token=token, body={})
        if status in (404, 405):
            return {"renew_error": "its version can't renew the pairing yet: update it, or re-pair it before it ends"}
        session = found.get("session") if isinstance(found, dict) else None
        fresh = found.get("token") if isinstance(found, dict) else None
        if status != 201 or not isinstance(session, dict) or not isinstance(fresh, str) or not fresh:
            return {"renew_error": f"not renewed: {error or f'agent/renew/ answered {status}'}"[:300]}
        ends, now = _expiry(session), timezone.now()
        if session.get("role") != "station" or ends is None:
            return {"renew_error": "not renewed: the station answered with something other than a station's session"}
        _write_token(station.name, station.url, fresh, old=token)
        status, me, error = _call(station.url, "/api/v1/agent/me/", token=fresh)  # its first use: the old one is gone
        if status == 401:
            _write_token(station.name, station.url, token)
            return {"renew_error": f"not renewed: the station refused the new token ({error})"[:300]}
        if status != 200:  # not known: both stay in the file, and the next check settles it
            return {"renew_error": f"not settled: {error or f'agent/me/ answered {status}'}"[:300]}
        _write_token(station.name, station.url, fresh)
        return {"token_expires_at": ends, "renewed_at": now, "renew_error": ""}


# --- the check -------------------------------------------------------------------------------------------------------


def _text(value, size: int) -> str:
    return value[:size] if isinstance(value, str) else ""


def _about(found) -> dict:
    """What ``station/`` answered, as kept: only what this hub knows, each part the shape it expects or left out."""
    if not isinstance(found, dict):
        return {}
    about: dict = {}
    if isinstance(found.get("repos"), list):
        rows = [r for r in found["repos"][:50] if isinstance(r, dict)]
        about["repos"] = [{"repo": _text(r.get("repo"), 80), "commit": r["commit"], "branch": _text(r.get("branch"), 200)}
                          for r in rows if _text(r.get("repo"), 80) and COMMIT_RE.fullmatch(_text(r.get("commit"), 65))]
    if isinstance(found.get("dagster"), dict):
        about["dagster"] = {"running": found["dagster"].get("running") is True, "why": _text(found["dagster"].get("why"), 200)}
    update = found.get("update")
    if isinstance(update, dict) and _time(update.get("at")):
        about["update"] = {"at": update["at"], "ok": update.get("ok") is True, "kind": _text(update.get("kind"), 20),
                           "reason": _text(update.get("reason"), 600), "by": _text(update.get("by"), 20)}
    return about


def _time(value):
    try:
        return parse_datetime(value) if isinstance(value, str) and len(value) <= 40 else None
    except ValueError:
        return None


@sensitive_variables("token")
def check(station: Station, *, by: str = "schedule", quiet: bool = False) -> Station:
    """Read the station now: the handshake, its health, its session's expiry, its live runs, what it says of itself; then
    renew its token when that is due. ``quiet``: no event when nothing a reader would see changed."""
    now = timezone.now()
    paired, before = station.paired_at, _seen(station)
    found = {"checked_at": now, "refusal": "", "health": ""}
    accepted = False
    token = _read_token(station)
    if token is None:
        found.update(health="refused", refusal=f"no token file for {station.name} on this hub: re-pair it")
    else:
        status, version, error = ask(station, "/status/version/", token)
        if status is not None:
            found["last_seen_at"] = now
        if status is None:
            found.update(health="down", refusal=error)
        elif status == 401:
            found.update(health="refused", refusal=f"the station refused its token ({error}): re-pair it")
        elif status != 200 or not isinstance(version, dict):
            found.update(health="down", refusal=f"status/version/ answered {status}: {error}".rstrip(": "))
        else:
            accepted = True
            api, events = _int(version.get("api")), _int(version.get("events"))
            found.update(api_version=api, events_version=events)
            if (api, events) != (API_VERSION, EVENTS_VERSION):
                found["refusal"] = (f"{MISMATCH}the station speaks api {api} and events {events}, this hub "
                                    f"api {API_VERSION} and events {EVENTS_VERSION}: update the older one")
            status, _, error = ask(station, "/status/health/", token)
            found["health"] = "ok" if status == 200 else "refused" if status == 401 else "down"
            if status != 200 and not found["refusal"]:
                found["refusal"] = error or "status/health/ didn't answer"
            if not found["refusal"]:
                status, me, _ = ask(station, "/api/v1/agent/me/", token)
                session = me.get("session") if status == 200 and isinstance(me, dict) else None
                if isinstance(session, dict):
                    found["token_expires_at"] = _expiry(session) or station.token_expires_at
                    found["session_label"] = str(session.get("name") or station.session_label)[:40]
                status, active, _ = ask(station, "/api/v1/active/", token)
                found["live_runs"] = _int(active.get("live_runs")) if status == 200 and isinstance(active, dict) else None
                status, about, _ = ask(station, "/api/v1/station/", token)
                found["about"] = _about(about) if status == 200 else {} if status == 404 else None
    # Renewed on another version too: a pairing outlives the days its two sides differ. Never by an instance, whose
    # trade would be a write to the real station (JSW-126).
    ends = found.get("token_expires_at", station.token_expires_at)
    if accepted and not instance_guard.is_instance() and renew_due(ends, _token_since(station), now):
        try:
            found.update(renew(station))
        except OSError as exc:  # its file couldn't be written: what the check read still counts
            found["renew_error"] = f"not renewed: {exc}"[:300]
    # Read cleanly: a pull stopped on the token or a version mismatch may start again (JSW-46).
    if found["health"] == "ok" and not found["refusal"]:
        found["pull_stopped"] = ""
    with transaction.atomic():
        locked = Station.objects.select_for_update().filter(pk=station.pk).first()
        if locked is None:  # removed meanwhile: nothing to record
            return station
        station = locked
        if station.paired_at != paired:  # re-paired meanwhile: what was read of the token before it isn't this one's
            for key in ("token_expires_at", "session_label", "renewed_at", "renew_error"):
                found.pop(key, None)
        for key, value in found.items():
            setattr(station, key, value)
        station.save(update_fields=list(found))
        if "renewed_at" in found:
            emit("station.renewed", station, {"name": station.name, "expires_at": _iso(station.token_expires_at)})
        if not quiet or _seen(station) != before:
            emit("station.checked", station, {"name": station.name, "health": station.health,
                                              "api": station.api_version, "events": station.events_version,
                                              "refusal": station.refusal, "live_runs": station.live_runs, "by": by})
    return station


def _seen(station: Station) -> tuple:
    return station.health, station.refusal, station.api_version, station.events_version, station.about


def look_again(station: Station, *, was_away: bool, now=None) -> bool:
    """Whether a station that is answering its pull is to be checked now, not at the next quarter hour: it was away, or
    its last check, a minute ago or more, found it (or its Dagster) not up."""
    if was_away:
        return True
    dagster = (station.about or {}).get("dagster")
    waiting = station.health != "ok" or (dagster is not None and not dagster["running"])
    return waiting and (station.checked_at is None or (now or timezone.now()) - station.checked_at >= LOOK_AGAIN)


def check_all(*, by: str = "schedule") -> dict:
    """Every station, one by one (the schedule's): each one's health, or its error."""
    results = {}
    for station in Station.objects.order_by("name"):
        try:
            station = check(station, by=by)
            results[station.name] = station.refusal or station.health
        except Exception as exc:  # one station's failure never stops the others
            log.warning("station %s: check failed: %s", station.name, exc)
            results[station.name] = f"error: {exc}"
    return results


# --- what the page reads ---------------------------------------------------------------------------------------------


def token_state(station: Station, now=None) -> str:
    """``missing`` (no token file), ``expired``, ``expires_soon``, ``live``, or ``unknown`` (no expiry read)."""
    now = now or timezone.now()
    if not _has_token(station):
        return "missing"
    if station.token_expires_at is None:
        return "unknown"
    left = station.token_expires_at - now
    if left <= timedelta(0):
        return "expired"
    life = station.token_expires_at - _token_since(station)
    if left <= min(max(SOON_MIN, life / 4), life / 2):
        return "expires_soon"
    return "live"


def is_stale(station: Station, now=None) -> bool:
    """Its copies may be behind (JSW-46): its pull stopped, was found stale, or hasn't had an answer for
    ``JSW_STATION_STALE_S``."""
    now = now or timezone.now()
    if station.pull_stopped or station.stale_since is not None:
        return True
    seen = station.pulled_at or station.paired_at
    return seen is None or now - seen > timedelta(seconds=settings.JSW_STATION_STALE_S)


def pull_payload(station: Station, now=None) -> dict:
    """Its pull (JSW-46): the cursor, the last answer, why it failed or stopped, and whether its copies are stale."""
    return {"web_url": station.web_url, "cursor": station.cursor, "pulled_at": station.pulled_at,
            "pull_error": station.pull_error, "pull_stopped": station.pull_stopped,
            "stale": is_stale(station, now), "stale_after_s": settings.JSW_STATION_STALE_S}


# --- ready -----------------------------------------------------------------------------------------------------------


def versions(station: Station) -> list[dict]:
    """How far each of its repos is from this hub's: ``state`` ``same``, ``behind``, ``ahead``, ``diverged`` (both), or
    ``unknown``: this hub's clone doesn't have that commit (newer than its last fetch, or never pushed). Read from this
    hub's own clones; nothing is fetched."""
    theirs = (station.about or {}).get("repos") or []
    paths = this_station.repo_paths() if theirs else {}
    return [{"repo": r["repo"], "commit": r["commit"][:7], "branch": r["branch"],
             **_distance(paths[r["repo"]], this_station.head(paths[r["repo"]]), r["commit"])}
            for r in theirs if r["repo"] in paths]


def _distance(path: str, ours: str | None, theirs: str) -> dict:
    if ours == theirs:
        return {"state": "same", "behind": 0, "ahead": 0}
    counted = this_station.git(path, "rev-list", "--left-right", "--count", f"{ours}...{theirs}") if ours else None
    if not counted:
        return {"state": "unknown", "behind": None, "ahead": None}
    behind, ahead = (int(n) for n in counted.split())
    return {"state": "diverged" if behind and ahead else "behind" if behind else "ahead", "behind": behind, "ahead": ahead}


def readiness(station: Station, now=None, repos: list[dict] | None = None) -> dict:
    """``{state, detail}``: ``ready``, or the first reason it isn't, in this order: ``off``, ``unpaired``, ``version``,
    ``dagster``, ``update``; ``unchecked`` before it was read, or when that is too long ago. ``detail`` is that reason
    in the words it was read with, "" when the state says it all (how far a version is: ``versions``)."""
    now = now or timezone.now()
    stale = is_stale(station, now)
    if station.pull_error and stale and not station.pull_stopped:
        return {"state": "off", "detail": station.pull_error}
    # An answer to its pull since a check found it down: it is back, and about to be checked again.
    back = station.pulled_at and station.checked_at and station.pulled_at > station.checked_at and not station.pull_error
    if station.health == "down" and not back:
        return {"state": "off", "detail": station.refusal}
    if token_state(station, now) in ("missing", "expired"):
        return {"state": "unpaired", "detail": ""}
    other_version = station.refusal.startswith(MISMATCH) or station.pull_stopped.startswith(MISMATCH)
    if station.health == "refused" or (station.pull_stopped and not other_version):
        return {"state": "unpaired", "detail": station.pull_stopped or station.refusal}
    if other_version:
        return {"state": "version", "detail": station.refusal or station.pull_stopped}
    old = stale and (station.checked_at is None or now - station.checked_at > CHECK_OLD)
    if station.health != "ok" or station.about is None or old:
        return {"state": "unchecked", "detail": station.refusal}
    repos = versions(station) if repos is None else repos
    if not repos or any(r["state"] != "same" for r in repos):
        return {"state": "version", "detail": ""}
    dagster, update = station.about.get("dagster"), station.about.get("update")
    if dagster and not dagster["running"]:
        return {"state": "dagster", "detail": dagster["why"]}
    if update and not update["ok"]:
        return {"state": "update", "detail": update["reason"]}
    return {"state": "ready", "detail": ""}


def payload(station: Station, now=None) -> dict:
    """One station's row (never its token)."""
    repos = versions(station)
    return {**pull_payload(station, now), "ready": readiness(station, now, repos), "repos": repos,
            "update": (station.about or {}).get("update"), "renewed_at": station.renewed_at,
            "renew_error": station.renew_error,
            "id": station.pk, "name": station.name, "kind": station.kind, "url": station.url, "hub": False,
            "added_by": station.added_by, "created": station.created, "paired_at": station.paired_at,
            "session": station.session_label, "token_expires_at": station.token_expires_at,
            "token_state": token_state(station, now), "checked_at": station.checked_at,
            "last_seen_at": station.last_seen_at, "health": station.health, "api_version": station.api_version,
            "events_version": station.events_version, "refusal": station.refusal, "live_runs": station.live_runs}


def live_runs() -> int:
    return Run.objects.filter(status__in=LIVE).count()


def hub_payload(now=None) -> dict:
    """This hub, as a station: read in process (it is answering this request), from loopback, with no token."""
    now = now or timezone.now()
    origin = urllib.parse.urlsplit(settings.JSW_API_URL)
    return {"id": None, "name": "this hub", "kind": "pc", "url": f"{origin.scheme}://{origin.netloc}", "hub": True,
            "added_by": "", "created": None, "paired_at": None, "session": "", "token_expires_at": None,
            "token_state": "none", "checked_at": now, "last_seen_at": now, "health": "ok", "api_version": API_VERSION,
            "events_version": EVENTS_VERSION, "refusal": "", "live_runs": live_runs(),
            # Its own code, which every station's is compared with, and its own last update.
            "ready": None, "update": this_station.last_update(), "renewed_at": None, "renew_error": "",
            "repos": [{**r, "commit": r["commit"][:7], "state": "same", "behind": 0, "ahead": 0}
                      for r in this_station.repos()],
            # The hub reads itself in process: nothing pulled, never stale.
            "web_url": "", "cursor": None, "pulled_at": None, "pull_error": "", "pull_stopped": "", "stale": False,
            "stale_after_s": settings.JSW_STATION_STALE_S}


def stations_payload() -> dict:
    """Settings → Stations: the hub first, then every station by name; the kinds and which are offered."""
    now = timezone.now()
    return {"stations": [hub_payload(now), *(payload(s, now) for s in Station.objects.order_by("name"))],
            "kinds": [{"kind": k, "offered": k in OFFERED_KINDS} for k, _ in Station.KINDS],
            "version": {"api": API_VERSION, "events": EVENTS_VERSION}}
