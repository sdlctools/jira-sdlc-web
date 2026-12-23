"""A station's pairing that renews itself, and whether it is ready (``core.stations``, ``core.agents.renew``,
``core.this_station``). As in test_stations.py, this very app is the station: the hub's calls go through its front door
from another machine's address."""

import json
import subprocess
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core import agents, station_sync, stations, this_station
from core.models import AgentSession, Event, Station
from core.tests.test_agents import token_for
from core.tests.test_setup_runs import staff  # noqa: F401 - a fixture
from core.tests.test_stations import LAN, _all_text, _db_text, off, station_app, station_code, station_token  # noqa: F401

pytestmark = pytest.mark.django_db
DAY = timedelta(days=1)
URL = f"http://{LAN}:8590"


@pytest.fixture
def pair(station_app):  # noqa: F811
    """A station paired ``age`` ago with a session of ``life``: its row."""

    def make(age=2 * DAY, life=7 * DAY, name="pc2") -> Station:
        _, code = station_code(label=f"{name}-hub")
        station = stations.add({"name": name, "url": URL, "code": code}, by="s")
        return aged(station, age, life)

    return make


def aged(station: Station, age, life=7 * DAY) -> Station:
    """The pairing made ``age`` ago, on both sides."""
    then = timezone.now() - age
    AgentSession.objects.filter(label=f"{station.name}-hub").update(created=then, expires_at=then + life, renewed_at=None)
    Station.objects.filter(pk=station.pk).update(paired_at=then, token_expires_at=then + life, renewed_at=None)
    return Station.objects.get(pk=station.pk)


def held(station) -> list[str]:
    return stations._read_tokens(station)


def works(station) -> bool:
    """The pull's way in: the file's first token, and its other one on a 401."""
    return stations.ask(station, "/status/version/", held(station)[0])[0] == 200


# --- the renewal -----------------------------------------------------------------------------------------------------


def test_a_token_a_day_old_is_traded_for_a_new_one_of_the_same_life(pair):
    station = pair()
    old = held(station)[0]
    station = stations.check(station)
    [new] = held(station)
    assert new != old and station.renew_error == "" and station.renewed_at is not None
    assert timedelta(days=6, hours=23) < station.token_expires_at - timezone.now() <= 7 * DAY
    assert off(new).get("/status/version/").status_code == 200
    assert off(old).get("/status/version/").status_code == 401  # gone at the new one's first use
    session = AgentSession.objects.get(label="pc2-hub")
    assert (session.role, session.scopes, session.lane, session.old_token_hash) == ("station", ["read"], [], "")
    assert session.expires_at == station.token_expires_at
    # Not again until that one is a day old, and then again: it never ends while the hub reaches it.
    assert held(stations.check(station)) == [new]
    for _ in range(8):
        then = timezone.now() - DAY
        Station.objects.update(renewed_at=then, token_expires_at=then + 7 * DAY)
        AgentSession.objects.update(renewed_at=then, expires_at=then + 7 * DAY)
        station = stations.check(Station.objects.get())
        assert station.token_expires_at - timezone.now() > timedelta(days=6, hours=23) and works(station)


@pytest.mark.parametrize(("age", "life", "due"), [
    (timedelta(hours=23), 7 * DAY, False), (DAY, 7 * DAY, True), (7 * DAY, 7 * DAY, False), (8 * DAY, 7 * DAY, False),
    (timedelta(hours=5), timedelta(hours=12), False), (timedelta(hours=6), timedelta(hours=12), True)])
def test_when_a_token_is_due(age, life, due):
    now = timezone.now()
    assert stations.renew_due(now - age + life, now - age, now) is due
    assert stations.renew_due(None, now - age, now) is False


def test_a_shorter_pairing_stays_as_short(pair):
    station = stations.check(pair(age=timedelta(hours=6), life=timedelta(hours=12)))
    assert timedelta(hours=11, minutes=59) < station.token_expires_at - timezone.now() <= timedelta(hours=12)


class Killed(BaseException):
    """The hub's process ends here."""


STEPS = ["renew", "save new", "first use", "save settled"]


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("step", STEPS)
def test_a_hub_killed_at_any_step_keeps_a_token_that_works_and_settles_it_next_time(pair, monkeypatch, step, when):
    station = pair()
    real_call, real_write = stations._call, stations._write_token
    writes = []

    def at(name, act):
        if name == step and when == "before":
            raise Killed
        answer = act()
        if name == step:
            raise Killed
        return answer

    def call(url, path, **kwargs):
        name = {"/api/v1/agent/renew/": "renew", "/api/v1/agent/me/": "first use"}.get(path)
        return at(name, lambda: real_call(url, path, **kwargs))

    def write(*args, **kwargs):
        writes.append(1)
        return at("save new" if len(writes) == 1 else "save settled", lambda: real_write(*args, **kwargs))

    monkeypatch.setattr(stations, "_call", call)
    monkeypatch.setattr(stations, "_write_token", write)
    with pytest.raises(Killed):
        stations.renew(station)
    monkeypatch.setattr(stations, "_call", real_call)
    monkeypatch.setattr(stations, "_write_token", real_write)

    station = Station.objects.get()
    assert works(station), "the file's tokens"
    station = stations.check(station)
    assert station.renew_error == "" and len(held(station)) == 1 and works(station)
    assert station.token_expires_at - timezone.now() > timedelta(days=6, hours=23)


@pytest.mark.parametrize("path", ["/api/v1/agent/renew/", "/api/v1/agent/me/"])
def test_an_answer_lost_on_the_way_leaves_one_that_works_and_the_next_check_settles_it(pair, monkeypatch, path):
    station = pair()
    real, lost = stations._call, []

    def call(url, asked, *, token=None, **kwargs):
        answer = real(url, asked, token=token, **kwargs)  # the station did it
        if asked == path and (path.endswith("renew/") or len(held(station)) == 2) and not lost:
            lost.append(1)
            return None, None, "no answer from the station: timed out"
        return answer

    monkeypatch.setattr(stations, "_call", call)
    station = stations.check(station)
    assert lost and station.renew_error.startswith("not ") and station.renewed_at is None and works(station)
    station = stations.check(station)
    assert station.renew_error == "" and station.renewed_at is not None and len(held(station)) == 1 and works(station)


def test_a_new_token_the_station_doesnt_know_puts_the_old_one_back(pair, monkeypatch):
    """Its database went back to a backup between the two calls."""
    station = pair()
    [old] = held(station)
    real = stations._call

    def call(url, path, *, token=None, **kwargs):
        if path == "/api/v1/agent/me/" and token != old:
            return 401, {"error": "unknown agent token"}, "unknown agent token"
        return real(url, path, token=token, **kwargs)

    monkeypatch.setattr(stations, "_call", call)
    station = stations.check(station)
    assert "refused the new token" in station.renew_error and held(station) == [old] and works(station)


def test_a_file_that_cant_be_written_keeps_the_old_token_and_says_so(pair, monkeypatch):
    station = pair()
    monkeypatch.setattr(stations, "_write_token", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "No space left")))
    station = stations.check(station)
    assert "No space left" in station.renew_error and station.health == "ok" and works(station)


def test_a_pull_that_holds_the_old_token_goes_on_through_a_renewal(pair):
    station = pair()
    [old] = held(station)
    stations.check(station)
    station = Station.objects.get()
    station_sync.handshake(station, old)
    assert isinstance(station_sync.read_page(station, old, 0)[0], list)


def test_the_station_keeps_both_tokens_until_the_new_one_is_used():
    old, session = station_token()
    _, first = agents.renew(old)
    _, second = agents.renew(old)  # the first answer was lost: asked again with the old one
    assert off(first).get("/status/version/").status_code == 401  # nobody had used it
    assert off(old).get("/status/version/").status_code == 200
    assert off(second).get("/status/version/").status_code == 200
    assert off(old).get("/status/version/").status_code == 401


def test_an_old_token_never_outlives_its_own_end():
    old, session = station_token()
    ends = timezone.now() + timedelta(hours=1)
    AgentSession.objects.filter(pk=session.pk).update(expires_at=ends, created=ends - 7 * DAY)
    agents.renew(old)
    assert off(old).get("/api/v1/agent/me/").json()["session"]["expires_at"].startswith(ends.isoformat()[:19])
    AgentSession.objects.filter(pk=session.pk).update(old_token_expires_at=timezone.now() - timedelta(seconds=1))
    assert off(old).get("/status/version/").status_code == 401
    with pytest.raises(agents.AgentRefused, match="expired"):
        agents.renew(old)


def test_a_renewal_is_never_longer_than_seven_days():
    token, session = station_token()
    AgentSession.objects.filter(pk=session.pk).update(expires_at=timezone.now() + 90 * DAY)  # a row tampered with
    session, _ = agents.renew(token)
    assert session.expires_at <= timezone.now() + 7 * DAY


def test_revoke_ends_both_tokens_at_once_and_the_hub_says_re_pair(pair):
    station = pair()
    [old] = held(station)
    session, new = agents.renew(old)
    agents.revoke(session, by="s")
    for token in (old, new):
        assert off(token).get("/status/version/").status_code == 401
        r = off(token).post("/api/v1/agent/renew/", {}, format="json")
        assert r.status_code == 401 and "revoked" in r.json()["error"]
    station = stations.check(station)
    assert (station.health, stations.readiness(station)["state"]) == ("refused", "unpaired")


def test_only_a_station_session_renews_and_only_its_own_token(staff):  # noqa: F811
    manager, _ = token_for(scopes=("read", "sync"), label="m")
    r = APIClient(HTTP_AUTHORIZATION=f"Bearer {manager}").post("/api/v1/agent/renew/", {}, format="json")
    assert r.status_code == 403 and "only a station's token renews" in r.json()["error"]
    assert staff.post("/api/v1/agent/renew/", {}, format="json").status_code == 403
    assert APIClient().post("/api/v1/agent/renew/", {}, format="json").status_code == 401
    assert off().post("/api/v1/agent/renew/", {}, format="json").status_code == 401
    token, session = station_token()
    r = off(token).post("/api/v1/agent/renew/", {"role": "lead", "scopes": ["merge"], "expires_hours": 9999}, format="json")
    assert r.status_code == 201
    assert (r.json()["session"]["role"], r.json()["session"]["scopes"]) == ("station", ["read"])


def test_a_station_past_its_tokens_end_needs_a_re_pair_and_the_re_pair_renews_from_then(pair):
    station = pair(age=8 * DAY)
    station = stations.check(station)
    assert station.health == "refused" and station.renewed_at is None
    assert stations.readiness(station)["state"] == "unpaired"
    _, code = station_code(label="again")
    station = stations.repair(station, code, by="s")
    assert stations.token_state(station) == "live" and station.renewed_at is None and station.renew_error == ""


@pytest.mark.parametrize("status", [404, 405])
def test_a_station_from_before_the_call_stays_paired_and_says_so(pair, station_app, status):  # noqa: F811
    station = pair()
    [old] = held(station)
    station_app.answers["/api/v1/agent/renew/"] = (status, None)
    station_app.answers["/api/v1/station/"] = (404, None)
    station = stations.check(station)
    assert "can't renew" in station.renew_error and held(station) == [old] and station.health == "ok"
    assert station.about == {} and stations.readiness(station) == {"state": "ready", "detail": ""}


def test_a_station_on_another_version_still_renews(pair, station_app):  # noqa: F811
    station = pair()
    station_app.answers["/status/version/"] = (200, {"api": 2, "events": 1})
    station = stations.check(station)
    assert station.renewed_at is not None and stations.readiness(station)["state"] == "version"


@pytest.mark.parametrize("answer", [
    (201, {"token": "t", "session": {"role": "manager", "expires_at": "2030-01-01T00:00:00Z"}}),
    (201, {"token": "t", "session": {"role": "station"}}), (201, {"session": {"role": "station"}}), (201, []), (200, None)])
def test_an_answer_that_isnt_a_station_token_changes_nothing(pair, station_app, answer):  # noqa: F811
    station = pair()
    before = held(station)
    station_app.answers["/api/v1/agent/renew/"] = answer
    station = stations.check(station)
    assert station.renew_error and held(station) == before and station.renewed_at is None


def test_two_checks_at_once_trade_once(pair):
    station = pair()
    with stations._token_lock("pc2"):
        assert stations.renew(station) == {}
    assert "agent.session_renewed" not in Event.objects.values_list("type", flat=True)


def test_an_instance_never_renews(pair, settings, tmp_path):
    station = pair()
    [old] = held(station)
    settings.JSW_INSTANCE, settings.JSW_INSTANCE_HOME = "7", str(tmp_path / "i7")
    stations._write_token("pc2", URL, old)
    station = stations.check(station)
    assert station.health == "ok" and station.renewed_at is None and held(station) == [old]


def test_no_token_leaves_its_file(pair, staff, caplog):  # noqa: F811
    station = pair()
    old = held(station)
    station = stations.check(station)
    page = staff.get("/api/v1/stations/").json()
    sessions = staff.get("/api/v1/agent/sessions/").json()
    said = _db_text() + _all_text(page, sessions) + caplog.text
    for token in (*old, *held(station)):
        assert token not in said
    path = stations.token_path("pc2")
    assert path.stat().st_mode & 0o777 == 0o600 and path.parent.stat().st_mode & 0o777 == 0o700
    event = Event.objects.get(type="station.renewed")
    assert event.payload == {"name": "pc2", "expires_at": station.token_expires_at.isoformat()}


def test_a_re_pair_during_a_check_keeps_its_own_token_and_dates(pair, monkeypatch):
    station = pair()
    real = stations.renew

    def renew(row):
        found = real(row)
        _, code = station_code(label="again")
        session, token = agents.exchange(code)
        stations._write_token("pc2", URL, token)
        Station.objects.update(paired_at=timezone.now(), token_expires_at=session.expires_at, renewed_at=None)
        return found

    monkeypatch.setattr(stations, "renew", renew)
    station = stations.check(station)
    assert station.renewed_at is None and not Event.objects.filter(type="station.renewed").exists() and works(station)


# --- what a station says of itself -----------------------------------------------------------------------------------


def dagster_says(settings, daemons):
    body = json.dumps({"data": {"instance": {"daemonHealth": {"allDaemonStatuses": daemons}}}}).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings.DAGSTER_GRAPHQL_URL = f"http://127.0.0.1:{server.server_port}/graphql"
    return server


def test_a_station_says_its_commits_its_dagster_and_its_last_update(settings, tmp_path):
    token, _ = station_token()
    found = off(token).get("/api/v1/station/").json()
    assert set(found) == {"repos", "dagster", "update"} and found["update"] is None
    head = subprocess.run(["git", "-C", str(settings.REPO_DIR), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert {r["repo"]: r["commit"] for r in found["repos"]}["jira-sdlc-web"] == head
    assert found["dagster"]["running"] is False and "no answer" in found["dagster"]["why"]

    server = dagster_says(settings, [{"daemonType": "SENSOR", "required": True, "healthy": True},
                                     {"daemonType": "BACKFILL", "required": False, "healthy": False}])
    assert this_station.dagster() == {"running": True, "why": ""}
    server.shutdown()
    server = dagster_says(settings, [{"daemonType": "SENSOR", "required": True, "healthy": False}])
    assert this_station.dagster()["running"] is False and "sensor" in this_station.dagster()["why"]
    server.shutdown()

    record = tmp_path / "last-update"
    settings.JSW_UPDATE_RECORD = record
    record.write_text("at=2026-12-23T07:00:00Z\nok=0\nkind=local\nreason=jira-sdlc-web: a=b is changed\nby=autostart\n")
    assert this_station.last_update() == {"at": "2026-12-23T07:00:00Z", "ok": False, "kind": "local",
                                          "reason": "jira-sdlc-web: a=b is changed", "by": "autostart"}
    # A character cut in two (a record from before whole ones were kept) costs that character, not the record.
    record.write_bytes(b"at=2026-12-23T07:00:00Z\nok=0\nkind=failed\nreason=Migrate failed: \xe2\x82\nby=hand\n")
    assert this_station.last_update() == {"at": "2026-12-23T07:00:00Z", "ok": False, "kind": "failed",
                                          "reason": "Migrate failed: \ufffd", "by": "hand"}
    settings.JSW_INSTANCE = "7"
    assert this_station.last_update() is None


# --- ready -----------------------------------------------------------------------------------------------------------


@pytest.fixture
def ready(pair, station_app, monkeypatch):  # noqa: F811
    """A station with all as it should be, which each test then breaks: ``ready(**about)`` checks it."""
    here = this_station.repos()
    monkeypatch.setattr(this_station, "repos", lambda: here)
    station = pair(age=timedelta(0))

    def make(**about) -> Station:
        station_app.answers["/api/v1/station/"] = (200, {
            "repos": here, "dagster": {"running": True, "why": ""}, "update": None, "new_field": 1, **about})
        return stations.check(Station.objects.get(pk=station.pk))

    make()
    Station.objects.update(pulled_at=timezone.now())
    return make


def state(station=None, **kwargs) -> tuple[str, str]:
    found = stations.readiness(station or Station.objects.get(), **kwargs)
    return found["state"], found["detail"]


def test_ready(staff, ready):  # noqa: F811
    assert state(ready()) == ("ready", "")
    assert state(ready(update={"at": "2026-12-23T07:00:00Z", "ok": True, "reason": "", "kind": "", "by": "hand"}))[0] == "ready"
    hub, row = staff.get("/api/v1/stations/").json()["stations"]
    assert row["ready"] == {"state": "ready", "detail": ""} and {r["state"] for r in row["repos"]} == {"same"}
    assert hub["ready"] is None and [r["commit"] for r in hub["repos"]] == [r["commit"] for r in row["repos"]]


def test_other_code_alone_is_still_ready_with_how_far_it_is(staff, ready):  # noqa: F811
    for repos in ([{**r, "commit": "0" * 40} for r in this_station.repos()], []):
        assert state(ready(repos=repos)) == ("ready", "")
        row = staff.get("/api/v1/stations/").json()["stations"][1]
        assert row["ready"]["state"] == "ready" and [r["state"] for r in row["repos"]] == ["unknown"] * len(repos)


def test_each_reason_it_isnt_and_the_first_one_wins(ready, station_app):  # noqa: F811
    failed = {"at": "2026-12-23T07:00:00Z", "ok": False, "kind": "failed", "reason": "Migrate failed", "by": "autostart"}
    stopped = {"running": False, "why": "no answer: refused"}
    other = [{**r, "commit": "0" * 40} for r in this_station.repos()]
    assert state(ready(update=failed)) == ("update", "Migrate failed")
    assert state(ready(update=failed, dagster=stopped)) == ("dagster", "no answer: refused")
    # Other code never hides a reason.
    assert state(ready(update=failed, repos=other)) == ("update", "Migrate failed")
    assert state(ready(dagster=stopped, repos=[])) == ("dagster", "no answer: refused")
    for version in ({"api": 1, "events": 9}, {"api": 9, "events": 1}):
        station_app.answers["/status/version/"] = (200, version)
        station = ready(update=failed, dagster=stopped)
        assert state(station)[0] == "version" and " 9" in state(station)[1]
    del station_app.answers["/status/version/"]
    station = ready(update=failed)
    stations.token_path("pc2").unlink()
    assert state(station)[0] == "unpaired" and state(stations.check(station))[0] == "unpaired"
    station_app.answers["/status/version/"] = (None, None)
    stations._write_token("pc2", URL, "x")
    assert state(stations.check(station))[0] == "off"


def test_off_by_its_pull_before_its_next_check(ready):
    ready()
    long_ago = timezone.now() - timedelta(minutes=5)
    Station.objects.update(pulled_at=long_ago, stale_since=timezone.now(), pull_error="no answer from http://…")
    assert state() == ("off", "no answer from http://…")
    # A blip shorter than that isn't "off".
    Station.objects.update(pulled_at=timezone.now(), stale_since=None)
    assert state()[0] == "ready"


def test_what_was_read_long_ago_says_nothing_about_now(ready):
    ready()
    assert state(now=timezone.now() + timedelta(hours=2))[0] == "unchecked"
    Station.objects.update(about=None)
    assert state()[0] == "unchecked"


def test_how_far_each_repo_is(tmp_path, monkeypatch):
    def git(*args):
        return subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q", "-b", "main")
    commits = []
    for n in range(3):
        git("commit", "-q", "--allow-empty", "-m", str(n))
        commits.append(git("rev-parse", "HEAD"))
    git("checkout", "-q", "-b", "side", commits[1])
    git("commit", "-q", "--allow-empty", "-m", "side")
    side = git("rev-parse", "HEAD")
    monkeypatch.setattr(this_station, "repo_paths", lambda: {"app": str(tmp_path)})

    def far(hub, station):
        git("checkout", "-q", hub)
        about = {"repos": [{"repo": "app", "commit": station, "branch": "main"}, {"repo": "other", "commit": station, "branch": ""}]}
        [found] = stations.versions(Station(about=about))
        return found["state"], found["behind"], found["ahead"]

    assert far(commits[2], commits[2]) == ("same", 0, 0)
    assert far(commits[2], commits[0]) == ("behind", 2, 0)
    assert far(commits[0], commits[2]) == ("ahead", 0, 2)
    assert far(side, commits[2]) == ("diverged", 1, 1)
    assert far(side, "f" * 40) == ("unknown", None, None)


def test_what_a_station_says_is_kept_only_in_the_shape_this_hub_knows():
    assert stations._about([]) == {} == stations._about({"repos": "x", "dagster": 1, "update": {"at": "never"}})
    odd = {"repos": [{"repo": "app", "commit": "--output=/tmp/x"}, {"repo": "app", "commit": "a" * 40 + "\n"}, 3,
                     {"repo": "app", "commit": "a" * 40, "x": 1}], "update": {"at": "2026-99-99T00:00:00Z"}}
    assert stations._about(odd) == {"repos": [{"repo": "app", "commit": "a" * 40, "branch": ""}]}


# --- checked again by its pull ---------------------------------------------------------------------------------------


def pull(station):
    return station_sync.pull(station.pk, seconds=0.2, wait=0, sleep=lambda s: None)


def test_a_station_back_is_checked_at_once_and_said_once(ready, monkeypatch):
    station = ready()
    Station.objects.update(health="down", refusal="no answer", pull_error="no answer", checked_at=timezone.now())
    Event.objects.all().delete()
    pull(station)
    assert state()[0] == "ready"
    [event] = Event.objects.filter(type="station.checked")
    assert event.payload["by"] == "pull"


def test_a_dagster_still_starting_is_looked_at_each_minute(ready):
    station = ready(dagster={"running": False, "why": "not yet"})
    now = timezone.now()
    assert not stations.look_again(station, was_away=False, now=now)
    assert stations.look_again(station, was_away=False, now=now + timedelta(seconds=61))
    assert not stations.look_again(ready(), was_away=False, now=now + timedelta(hours=1))


def test_a_check_that_fails_never_stops_the_pull(ready, monkeypatch):
    station = ready()
    Station.objects.update(pull_error="no answer")
    monkeypatch.setattr(stations, "check", lambda *a, **k: 1 / 0)
    assert pull(station)["ended"] == "time"
