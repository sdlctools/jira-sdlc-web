"""JSW-45 (stations N0): the front door off loopback, the station role, the hub's registry.

The registry's tests make this very app the station: the hub's calls (``core.stations._call``) go through Django's test
client from a LAN address (``REMOTE_ADDR`` 10.0.0.3), so every one of them passes the station's front door as a real
hub's would.
"""

import json
import os
import stat
from pathlib import Path
from datetime import timedelta

import pytest
from django.conf import settings as django_settings
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone
from rest_framework.test import APIClient

from core import agents, front_door, stations
from core.actors import GRANTED, SCOPES, USER_ONLY, Actor, refusal
from core.models import AgentSession, Event, Run, Station
from core.tests.test_setup_runs import project, staff  # noqa: F401 - fixtures

LAN = "10.0.0.3"
HUB_LAN = "10.0.0.2"


def admin() -> User:
    return User.objects.get_or_create(username="s", defaults={"is_staff": True})[0]


def station_code(**data) -> tuple[AgentSession, str]:
    return agents.create({"role": "station", **data}, user=admin())


def station_token(**data) -> tuple[str, AgentSession]:
    session, code = station_code(**data)
    session, token = agents.exchange(code)
    return token, session


def off(token: str | None = None, address: str = HUB_LAN) -> APIClient:
    """A client calling from another machine."""
    api = APIClient(REMOTE_ADDR=address)
    if token is not None:
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return api


# Every kind of URL the app serves: DRF's, the plain views, status/*, admin/, the schema and its docs.
EVERY_KIND = ["/api/v1/overview/", "/api/v1/active/", "/api/v1/events/", "/api/v1/agent/me/", "/api/v1/stations/",
              "/api/v1/runs/1/", "/api/v1/runs/1/stream/", "/api/v1/events/stream/?after=0", "/status/health/",
              "/status/version/", "/admin/", "/admin/login/", "/api/schema/", "/api/docs/"]


# --- the front door ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("address", ["127.0.0.1", "127.8.9.10", "::1", "::ffff:127.0.0.1"])
def test_loopback_addresses(address):
    assert front_door.is_loopback(address)


@pytest.mark.parametrize("address", [LAN, "0.0.0.0", "::", "", None, "localhost", "::ffff:10.0.0.3", "garbage"])
def test_anything_else_is_not_loopback(address):
    assert not front_door.is_loopback(address)


@pytest.mark.django_db
@pytest.mark.parametrize("path", EVERY_KIND)
def test_off_loopback_without_a_token_every_url_is_a_401(path):
    r = off().get(path)
    assert r.status_code == 401, (path, r.status_code)
    assert r.json() == {"error": front_door.NEEDED}
    assert r["WWW-Authenticate"] == 'Bearer realm="jsw"'


@pytest.mark.django_db
def test_a_forwarded_for_header_is_never_believed():
    r = off().get("/status/health/", HTTP_X_FORWARDED_FOR="127.0.0.1", HTTP_X_REAL_IP="127.0.0.1")
    assert r.status_code == 401


@pytest.mark.django_db
def test_no_client_address_is_refused():
    assert APIClient(REMOTE_ADDR="").get("/status/health/").status_code == 401


@pytest.mark.django_db
def test_loopback_behaves_as_today():
    api = APIClient()  # the test client's 127.0.0.1
    assert api.get("/status/health/").status_code == 200
    assert api.get("/status/version/").status_code == 200
    assert api.get("/api/v1/active/").status_code == 200
    assert APIClient(REMOTE_ADDR="::1").get("/api/v1/overview/").status_code == 200
    # A bad token is still a 401 on loopback, as before (DRF's and the plain views' own check).
    assert APIClient(HTTP_AUTHORIZATION="Bearer nope").get("/api/v1/active/").status_code == 401


@pytest.mark.django_db
def test_off_loopback_a_live_token_reads_and_a_revoked_or_expired_one_is_a_401():
    token, session = station_token()
    for path in ("/status/version/", "/status/health/", "/api/v1/active/", "/api/v1/agent/me/", "/api/v1/stations/"):
        assert off(token).get(path).status_code == 200, path
    assert AgentSession.objects.get(pk=session.pk).last_call == "GET /api/v1/stations/"

    expired_token, expired = station_token(label="old")
    AgentSession.objects.filter(pk=expired.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    r = off(expired_token).get("/api/v1/active/")
    assert r.status_code == 401 and r.json() == {"error": "old's session expired"}
    assert off(expired_token).get("/status/health/").status_code == 401

    agents.revoke(session, by="s")
    r = off(token).get("/status/version/")
    assert r.status_code == 401 and "revoked" in r.json()["error"]
    assert off(token).get("/api/v1/runs/1/").status_code == 401

    assert off("unknown").get("/api/v1/active/").json() == {"error": "unknown agent token"}
    malformed = APIClient(REMOTE_ADDR=HUB_LAN, HTTP_AUTHORIZATION="Bearer two tokens")
    assert malformed.get("/api/v1/active/").status_code == 401


@pytest.mark.django_db
def test_off_loopback_a_staff_session_is_let_in(staff):  # noqa: F811
    staff.defaults["REMOTE_ADDR"] = HUB_LAN
    assert staff.get("/api/v1/active/").status_code == 200
    assert staff.get("/status/version/").status_code == 200
    # A signed-in user who isn't staff isn't.
    User.objects.create_user("u", password="pw-long-enough-1")
    plain = APIClient(REMOTE_ADDR=HUB_LAN)
    plain.login(username="u", password="pw-long-enough-1")
    assert plain.get("/api/v1/active/").status_code == 401


@pytest.mark.django_db
def test_off_loopback_the_exchange_and_the_staff_login_stay_open():
    session, code = station_code()
    r = off().post("/api/v1/agent/exchange/", {"code": code}, format="json")
    assert r.status_code == 201 and r.json()["session"]["role"] == "station"
    # The login answers (here a bad password), not the front door's 401.
    r = off().post("/api/v1/auth/login/", {"username": "s", "password": "wrong"}, format="json")
    assert r.status_code == 400
    # Only their POST: a GET of either path is the front door's.
    assert off().get("/api/v1/agent/exchange/").status_code == 401
    assert off().get("/api/v1/auth/login/").status_code == 401


@pytest.mark.django_db
def test_off_loopback_a_refusal_carries_the_csrf_cookie_so_the_login_can_follow():
    User.objects.create_user("t", password="pw-long-enough-1", is_staff=True)
    client = Client(REMOTE_ADDR=HUB_LAN, enforce_csrf_checks=True)
    refused = client.get("/api/v1/auth/session/")
    assert refused.status_code == 401
    csrf = refused.cookies[django_settings.CSRF_COOKIE_NAME].value
    r = client.post("/api/v1/auth/login/", json.dumps({"username": "t", "password": "pw-long-enough-1"}),
                    content_type="application/json", HTTP_X_CSRFTOKEN=csrf)
    assert r.status_code == 200, r.content
    assert client.get("/api/v1/active/").status_code == 200


# --- the station role ----------------------------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("scope", ["run", "answer", "plan", "merge", "command"])
def test_a_station_session_cant_be_given_more_than_read_and_sync(scope):
    with pytest.raises(agents.AgentRefused, match="a station reads"):
        agents.create({"role": "station", "scopes": ["read", scope]}, user=admin())


@pytest.mark.django_db
def test_a_station_has_no_lane_and_is_never_the_lead(staff):  # noqa: F811
    with pytest.raises(agents.AgentRefused, match="a station has no lane"):
        agents.create({"role": "station", "lane": ["APP-1"]}, user=admin())
    token, session = station_token()
    assert session.scopes == ["read"] and session.lane == [] and session.label == "station-1"
    r = off(token).post("/api/v1/agent/lead/", {}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "station-1 can't change settings: that is the user's"})
    r = off(token).put("/api/v1/agent/lead/away/", {"on": True}, format="json")
    assert r.status_code == 403 and agents.live_lead() is None
    assert refusal(Actor("agent", None, session), "plan") == "station-1 is a station: it reads (read), never plan"
    # JSW-100: read only; sync (a statuscheck, a refresh queued) and backlog are never a station's.
    for scope in ("sync", "backlog"):
        with pytest.raises(agents.AgentRefused, match=f"a station reads: read only, never {scope}"):
            agents.create({"role": "station", "scopes": ["read", scope]}, user=admin())
    # The page creates one as any other role.
    r = staff.post("/api/v1/agent/sessions/", {"role": "station", "label": "hub-read"}, format="json")
    assert r.status_code == 201 and r.json()["session"]["scopes"] == ["read"]


@pytest.mark.django_db
def test_a_station_session_is_refused_every_scope_but_read_even_if_its_row_says_otherwise():
    _, session = station_token()
    AgentSession.objects.filter(pk=session.pk).update(scopes=list(SCOPES))  # a row tampered with
    session.refresh_from_db()
    actor = Actor("agent", None, session)
    for scope in SCOPES:
        allowed = refusal(actor, scope, "APP-1") == ""
        assert allowed == (scope == "read"), scope
    for scope in (*GRANTED, *USER_ONLY):
        assert refusal(actor, scope, "APP-1") != "", scope


# --- the registry: this app as its own station ---------------------------------------------------------------------


@pytest.fixture
def station_app(monkeypatch):
    """The hub's calls answered by this app, from a LAN address: through its front door. ``calls`` lists them."""
    calls: list[tuple[str, str, bool]] = []
    answers: dict[str, tuple[int | None, object]] = {}

    def call(url, path, *, token=None, body=None, timeout=None):
        calls.append((url, path, token is not None))
        if path in answers:
            status, found = answers[path]
            return status, found, (found or {}).get("error", "") if isinstance(found, dict) else ""
        client = Client(REMOTE_ADDR=HUB_LAN)
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
        if body is not None:
            r = client.post(path, json.dumps(body), content_type="application/json", **headers)
        else:
            r = client.get(path, **headers)
        found = r.json() if r.content else None
        error = found.get("error", "") if isinstance(found, dict) else ""
        return r.status_code, found, error

    monkeypatch.setattr(stations, "_call", call)
    call.calls, call.answers = calls, answers
    return call


def _all_text(*parts) -> str:
    return "\n".join(json.dumps(p, default=str) for p in parts)


def _db_text() -> str:
    rows = [list(Station.objects.values()), list(Event.objects.values()), list(AgentSession.objects.values())]
    return _all_text(*rows)


@pytest.mark.django_db
def test_adding_a_station_shows_it_live_with_its_version_and_keeps_its_token_write_only(staff, station_app):  # noqa: F811
    session, code = station_code(label="pc2-hub")
    r = staff.post("/api/v1/stations/", {"name": "pc2", "kind": "pc", "url": f"http://{LAN}:8590/api/v1/",
                                         "code": code}, format="json")
    assert r.status_code == 201, r.json()
    row = r.json()["station"]
    assert (row["name"], row["url"], row["health"], row["refusal"]) == ("pc2", f"http://{LAN}:8590", "ok", "")
    assert (row["api_version"], row["events_version"]) == (1, 1)
    assert row["token_state"] == "live" and row["session"] == "pc2-hub for s" and row["live_runs"] == 0
    assert row["last_seen_at"] and row["token_expires_at"]
    # Every check call went with the token, through the front door.
    assert [p for _, p, t in station_app.calls if t] == ["/status/version/", "/status/health/", "/api/v1/agent/me/",
                                                         "/api/v1/active/", "/api/v1/station/"]

    path = stations.token_path("pc2")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert path.parent == stations.stations_dir() and str(path.parent).endswith("xdg-config/jira-sdlc/stations")
    token = json.loads(path.read_text())["token"]
    assert AgentSession.objects.get(pk=session.pk).token_hash == agents._hash(token)

    listed = staff.get("/api/v1/stations/").json()
    assert [s["name"] for s in listed["stations"]] == ["this hub", "pc2"] and listed["stations"][0]["hub"]
    assert [k for k in listed["kinds"] if k["offered"]] == [{"kind": "pc", "offered": True}]
    # The token is in no answer, no event and no row; the code neither.
    for secret in (token, code):
        assert secret not in _all_text(r.json(), listed) and secret not in _db_text()
    assert [e.type for e in Event.objects.filter(subject_type="Station").order_by("id")] == [
        "station.added", "station.checked"]


@pytest.mark.django_db
def test_the_token_is_in_no_log_line(staff, station_app, caplog):  # noqa: F811
    _, code = station_code()
    caplog.set_level("DEBUG")
    staff.post("/api/v1/stations/", {"name": "pc2", "url": f"http://{LAN}:8590", "code": code}, format="json")
    token = json.loads(stations.token_path("pc2").read_text())["token"]
    station = Station.objects.get()
    stations.check(station)
    stations.check_all()
    assert token not in caplog.text and code not in caplog.text


@pytest.mark.django_db
def test_a_version_mismatch_is_shown_on_its_row_with_its_reason(staff, station_app):  # noqa: F811
    _, code = station_code()
    station_app.answers["/status/version/"] = (200, {"api": 2, "events": 1})
    r = staff.post("/api/v1/stations/", {"name": "pc2", "url": f"http://{LAN}:8590", "code": code}, format="json")
    row = r.json()["station"]
    assert r.status_code == 201 and row["api_version"] == 2
    assert row["refusal"].startswith("version mismatch: the station speaks api 2 and events 1, this hub api 1")
    assert row["live_runs"] is None  # refused on a mismatch: nothing more read
    assert "/api/v1/active/" not in [p for _, p, _ in station_app.calls]
    event = Event.objects.filter(type="station.checked").latest("id")
    assert event.payload["refusal"] == row["refusal"]


@pytest.mark.django_db
def test_a_station_whose_token_was_revoked_says_re_pair_and_a_re_pair_fixes_it(staff, station_app):  # noqa: F811
    session, code = station_code()
    staff.post("/api/v1/stations/", {"name": "pc2", "url": f"http://{LAN}:8590", "code": code}, format="json")
    station = Station.objects.get()
    old = stations.token_path("pc2").read_text()
    agents.revoke(session, by="s")
    r = staff.post(f"/api/v1/stations/{station.pk}/check/")
    row = r.json()["station"]
    assert (row["health"], row["refusal"]) == ("refused", "the station refused its token (station-1's session was "
                                                          "revoked): re-pair it")
    _, new_code = station_code(label="station-2")
    r = staff.post(f"/api/v1/stations/{station.pk}/repair/", {"code": new_code}, format="json")
    assert r.status_code == 200, r.json()
    row = r.json()["station"]
    assert (row["health"], row["refusal"], row["session"]) == ("ok", "", "station-2 for s")
    assert stations.token_path("pc2").read_text() != old and Station.objects.get().pk == station.pk
    assert Event.objects.filter(type="station.repaired").count() == 1


@pytest.mark.django_db
def test_the_token_states_expires_soon_and_expired(staff, station_app):  # noqa: F811
    _, code = station_code(expires_hours=12)
    staff.post("/api/v1/stations/", {"name": "pc2", "url": f"http://{LAN}:8590", "code": code}, format="json")
    station = Station.objects.get()
    now = timezone.now()
    assert stations.token_state(station, now) == "live"
    assert stations.token_state(station, now + timedelta(hours=9, minutes=30)) == "expires_soon"  # under 3 h left
    assert stations.token_state(station, now + timedelta(hours=12, minutes=1)) == "expired"
    # A short token isn't "soon" from the start: at most half its life.
    hour = Station.objects.get()
    hour.paired_at, hour.token_expires_at = now, now + timedelta(hours=1)
    assert stations.token_state(hour, now + timedelta(minutes=20)) == "live"
    assert stations.token_state(hour, now + timedelta(minutes=31)) == "expires_soon"
    Station.objects.filter(pk=station.pk).update(token_expires_at=now - timedelta(minutes=1))
    assert staff.get("/api/v1/stations/").json()["stations"][1]["token_state"] == "expired"
    stations.token_path("pc2").unlink()
    assert staff.get("/api/v1/stations/").json()["stations"][1]["token_state"] == "missing"
    assert stations.check(Station.objects.get()).refusal == "no token file for pc2 on this hub: re-pair it"


@pytest.mark.django_db
def test_live_runs_are_the_stations_own_count(staff, station_app, project):  # noqa: F811
    _, code = station_code()
    Run.objects.create(project=project, kind="executor", status="running", issue_key="APP-1")
    Run.objects.create(project=project, kind="executor", status="done", issue_key="APP-2")
    r = staff.post("/api/v1/stations/", {"name": "pc2", "url": f"http://{LAN}:8590", "code": code}, format="json")
    assert r.json()["station"]["live_runs"] == 1
    assert staff.get("/api/v1/stations/").json()["stations"][0]["live_runs"] == 1  # the hub's, in process


@pytest.mark.django_db
def test_removing_a_station_deletes_its_row_and_its_token_file(staff, station_app):  # noqa: F811
    _, code = station_code()
    staff.post("/api/v1/stations/", {"name": "pc2", "url": f"http://{LAN}:8590", "code": code}, format="json")
    station = Station.objects.get()
    r = staff.delete(f"/api/v1/stations/{station.pk}/")
    assert r.status_code == 200 and not Station.objects.exists()
    assert not stations.token_path("pc2").exists()
    assert Event.objects.filter(type="station.removed", subject_id=station.pk).count() == 1


@pytest.mark.django_db
def test_adding_refuses_a_bad_name_kind_url_or_code_and_a_code_that_isnt_a_stations(staff, station_app):  # noqa: F811
    def add(**data):
        return staff.post("/api/v1/stations/", {"name": "pc2", "url": f"http://{LAN}:8590", "code": "x", **data},
                          format="json")

    assert add(name="PC 2!").json()["fields"] == {"name": "up to 20 lowercase letters, digits and dashes"}
    assert add(kind="cluster").json()["error"] == "a cluster station isn't offered yet: pc only"
    assert add(kind="nope").status_code == 400
    for url in ("ftp://x", "http://", f"http://{LAN}:8590/admin/", f"http://u:p@{LAN}:8590", "nonsense"):
        assert "fields" in add(url=url).json(), url
    assert add(code="").json()["fields"] == {"code": "required"}
    r = add(code="not-a-code")
    assert r.status_code == 400 and r.json()["error"].startswith("the station refused the code: this start code")
    manager, code = agents.create({"role": "manager"}, user=admin())
    r = add(code=code)
    assert r.status_code == 400 and "opened a manager session (manager-1 for s)" in r.json()["error"]
    assert not Station.objects.exists() and not stations.token_path("pc2").exists()
    station_app.answers["/api/v1/agent/exchange/"] = (None, None)
    assert add(code="y").status_code == 502
    _, ok = station_code()
    station_app.answers.clear()
    assert add(code=ok).status_code == 201
    _, again = station_code(label="other")
    assert add(code=again).status_code == 409


@pytest.mark.django_db
def test_agents_cant_change_stations_and_a_check_needs_sync(staff, station_app):  # noqa: F811
    from core.tests.test_agents import token_for

    _, code = station_code()
    staff.post("/api/v1/stations/", {"name": "pc2", "url": f"http://{LAN}:8590", "code": code}, format="json")
    station = Station.objects.get()
    reader, _ = station_token(label="reader", scopes=["read"])
    syncer, _ = token_for(scopes=("read", "sync"), label="syncer")  # a manager: a station never syncs (JSW-100)
    api = APIClient(HTTP_AUTHORIZATION=f"Bearer {reader}")
    assert api.post("/api/v1/stations/", {"name": "x"}, format="json").status_code == 403
    assert api.delete(f"/api/v1/stations/{station.pk}/").status_code == 403
    assert api.post(f"/api/v1/stations/{station.pk}/repair/", {"code": "x"}, format="json").status_code == 403
    assert api.post(f"/api/v1/stations/{station.pk}/check/").status_code == 403
    assert APIClient(HTTP_AUTHORIZATION=f"Bearer {syncer}").post(
        f"/api/v1/stations/{station.pk}/check/").status_code == 200
    assert APIClient().post(f"/api/v1/stations/{station.pk}/check/").status_code == 403


@pytest.mark.django_db
def test_an_unreachable_station_is_down_with_its_reason(staff, station_app):  # noqa: F811
    _, code = station_code()
    staff.post("/api/v1/stations/", {"name": "pc2", "url": f"http://{LAN}:8590", "code": code}, format="json")
    station_app.answers["/status/version/"] = (None, None)
    seen = Station.objects.get().last_seen_at
    station = stations.check(Station.objects.get())
    assert station.health == "down" and station.last_seen_at == seen


@pytest.mark.django_db
def test_an_instance_keeps_its_station_tokens_in_its_own_home(settings, tmp_path):
    settings.JSW_INSTANCE, settings.JSW_INSTANCE_HOME = "7", str(tmp_path / "i7")
    assert stations.stations_dir() == tmp_path / "i7" / "stations"
    assert not str(stations.stations_dir()).startswith(os.environ["XDG_CONFIG_HOME"])


def test_the_entry_point_is_the_apis_origin():
    assert stations.entry_point("http://10.0.0.3:8590/") == "http://10.0.0.3:8590"
    assert stations.entry_point(" https://pc2.lan/api/v1 ") == "https://pc2.lan"
    assert stations.entry_point("http://[fe80::1]:8590") == "http://[fe80::1]:8590"


# --- the review's fixes (JSW-45, hub run 173) ----------------------------------------------------------------------


@pytest.mark.django_db
def test_the_login_throttle_keys_on_remote_addr_never_a_rotated_forwarded_for():
    User.objects.create_user("t", password="pw-long-enough-1", is_staff=True)
    answers = [APIClient(REMOTE_ADDR=HUB_LAN).post("/api/v1/auth/login/", {"username": "t", "password": "wrong"},
                                                   format="json", HTTP_X_FORWARDED_FOR=f"192.0.2.{i}")
               for i in range(1, 12)]
    assert [r.status_code for r in answers[:10]] == [400] * 10
    assert answers[10].status_code == 429


@pytest.mark.django_db
def test_the_exchange_throttle_keys_on_remote_addr_never_a_rotated_forwarded_for():
    answers = [off().post("/api/v1/agent/exchange/", {"code": f"wrong-{i}"}, format="json",
                          HTTP_X_FORWARDED_FOR=f"198.51.100.{i}") for i in range(1, 12)]
    assert [r.status_code for r in answers[:10]] == [403] * 10
    assert answers[10].status_code == 429


def test_the_hub_never_follows_a_redirect_so_the_token_goes_to_the_entry_point_only():
    """A station answering 302 to another host: the hub doesn't call it (``_OPENER`` is the real one here)."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    seen: list[tuple[str, str | None]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            if self.path == "/elsewhere/":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"api": 1, "events": 1}')
                return
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/elsewhere/")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}"
        status, found, error = stations._call(url, "/status/version/", token="the-station-token")
    finally:
        server.shutdown()
        server.server_close()
    assert (status, found) == (None, None)
    assert error == (f"{url}/status/version/ answered 302, a redirect to {url}/elsewhere/: not followed "
                     "(the token goes to the entry point only)")
    assert [path for path, _ in seen] == ["/status/version/"]  # never the redirect's target


@pytest.mark.django_db
def test_a_redirecting_station_is_down_with_the_redirect_as_its_reason(staff, station_app):  # noqa: F811
    _, code = station_code()
    staff.post("/api/v1/stations/", {"name": "pc2", "url": f"http://{LAN}:8590", "code": code}, format="json")
    reason = f"http://{LAN}:8590/status/version/ answered 302, a redirect to http://elsewhere/: not followed"
    original = station_app

    def redirected(url, path, *, token=None, body=None):
        if path == "/status/version/":
            return None, None, reason
        return original(url, path, token=token, body=body)

    stations._call = redirected  # the station_app fixture's monkeypatch restores the real one
    station = stations.check(Station.objects.get())
    assert (station.health, station.refusal) == ("down", reason)


@pytest.mark.django_db
def test_an_instance_without_its_home_is_refused_never_the_main_apps_folder(settings, staff, station_app):  # noqa: F811
    from core.instance_guard import InstanceRefused

    settings.JSW_INSTANCE, settings.JSW_INSTANCE_HOME = "7", ""
    with pytest.raises(InstanceRefused, match="instance 7 has no JSW_INSTANCE_HOME"):
        stations.stations_dir()
    session, code = station_code()
    r = staff.post("/api/v1/stations/", {"name": "pc2", "url": f"http://{LAN}:8590", "code": code}, format="json")
    assert r.status_code == 403 and r.json()["reason"] == "instance"
    # Refused before the code was traded, and nothing written anywhere.
    assert AgentSession.objects.get(pk=session.pk).exchanged_at is None and station_app.calls == []
    assert not (Path(os.environ["XDG_CONFIG_HOME"]) / "jira-sdlc" / "stations").exists()
    assert not Station.objects.exists()


@pytest.mark.django_db
def test_the_migration_takes_sync_from_live_stations_and_gives_live_leads_backlog():
    """JSW-100: rows from before keep what they were made with; the migration brings the live ones to the new rules."""
    from importlib import import_module

    from django.apps import apps

    rights = import_module("core.migrations.0051_backlog_added_by_station_read_lead_backlog").rights
    _, station = station_token(label="old-station")
    _, gone = station_token(label="gone-station")
    old = ["read", "run", "answer", "sync", "command", "plan", "merge"]
    lead, _ = agents.create_lead({"label": "old-lead", "without_brief": True}, user=admin())
    manager, _ = agents.create({"role": "manager", "scopes": ["read", "sync"]}, user=admin())
    AgentSession.objects.filter(pk__in=(station.pk, gone.pk)).update(scopes=["read", "sync"])
    AgentSession.objects.filter(pk=gone.pk).update(revoked_at=timezone.now())
    AgentSession.objects.filter(pk=lead.pk).update(scopes=old)
    rights(apps, None)
    scopes = dict(AgentSession.objects.values_list("label", "scopes"))
    assert scopes["old-station"] == ["read"] and scopes["gone-station"] == ["read", "sync"]
    assert scopes["old-lead"] == [*old, "backlog"] and scopes[manager.label] == ["read", "sync"]
