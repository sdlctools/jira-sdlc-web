"""JSW-46 (stations N1): the hub's read-only copies of a station's events and runs, pulled by cursor.

The station here is a fake outbox (``FakeStation``) answering the hub's calls (``core.stations._call``): its events
as ``events/`` gives them, its runs as ``runs/<id>/`` does, a token it checks, and a switch to stop answering. The real
app's answers to those two reads are checked against it once (``test_the_fake_answers_as_the_app_does``).
"""

import json
import re
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from core import station_sync, stations
from core.models import CopyRefused, Event, Run, Station, StationEvent, StationRun, copy_writer
from core.station_copies import RECENT
from core.tests.test_setup_runs import project, staff  # noqa: F401 - fixtures

URL = "http://10.0.0.3:8590"
TOKEN = "jsw_station_token_for_tests_only"


class FakeStation:
    """A station's outbox and runs, as its API answers them."""

    def __init__(self):
        self.events: list[dict] = []
        self.runs: dict[int, dict] = {}
        self.version = {"api": 1, "events": 1}
        self.down = False
        self.refuse = None  # a status every call answers (401, 403), or None
        self.calls: list[str] = []

    def emit(self, type_, subject_type="Run", subject_id=1, key="APP-1", payload=None, slug="app"):
        event = {"id": len(self.events) + 1, "type": type_, "project": 1, "project_slug": slug, "issue_key": key,
                 "subject_type": subject_type, "subject_id": subject_id, "payload": payload or {},
                 "created": timezone.now().isoformat()}
        self.events.append(event)
        return event

    def run(self, run_id, **fields):
        base = {"id": run_id, "kind": "executor", "status": "running", "issue_key": "APP-1", "issue_keys": [],
                "requested_by": "s", "outcome": "", "pr_url": "", "cost_usd": None, "session_cost_usd": None,
                "own_cost_usd": None, "report": "", "prs": [], "asks": [], "error": "",
                "profile": {"id": 1, "name": "opus-high"}, "model": "claude-opus-5-5", "effort": "high",
                "created": timezone.now().isoformat(), "started": timezone.now().isoformat(), "finished": None,
                "activity": {}, "last_line_at": None, "limit": None}
        self.runs[run_id] = {**self.runs.get(run_id, base), **fields}
        return self.runs[run_id]

    def __call__(self, url, path, *, token=None, body=None, timeout=stations.TIMEOUT_S):
        self.calls.append(path)
        if self.down:
            return None, None, f"no answer from {url}: [Errno 111] Connection refused"
        if self.refuse is not None:
            return self.refuse, {"error": "station-1's session was revoked"}, "station-1's session was revoked"
        if token != TOKEN:
            return 401, {"error": "no such token"}, "no such token"
        if path == "/status/version/":
            return 200, self.version, ""
        parts = urlsplit(path)
        if parts.path == "/api/v1/events/":
            query = {k: v[0] for k, v in parse_qs(parts.query).items()}
            after, limit = int(query.get("after", 0)), int(query.get("limit", 50))
            found = [e for e in self.events if e["id"] > after]
            page = found[:limit]
            return 200, {"count": len(found), "next": "more" if len(found) > limit else None, "previous": None,
                         "results": page}, ""
        if (m := re.fullmatch(r"/api/v1/runs/(\d+)/", parts.path)) is not None:
            run = self.runs.get(int(m.group(1)))
            return (200, run, "") if run is not None else (404, {"error": "no run"}, "no run")
        return 404, None, f"{path} answered 404"


@pytest.fixture
def station_app(monkeypatch):
    fake = FakeStation()
    monkeypatch.setattr(stations, "_call", fake)
    return fake


@pytest.fixture
def pc2(station_app):
    now = timezone.now()
    stations._write_token("pc2", URL, TOKEN)
    return Station.objects.create(name="pc2", url=URL, paired_at=now, token_expires_at=now + timedelta(hours=12),
                                  health="ok", last_seen_at=now)


def pull_until_caught_up(station, wait=0) -> list[dict]:
    """Pages until the station has nothing more: what each stored."""
    stored = []
    while True:
        done, more = station_sync.pull_once(Station.objects.get(pk=station.pk), wait, handshaken=bool(stored))
        stored.append(done)
        if not more:
            return stored


def copied_ids(station) -> list[int]:
    return list(StationEvent.objects.filter(station=station).order_by("origin_id").values_list("origin_id", flat=True))


# --- the cursor ------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_cursor_copies_every_event_once_across_a_page_boundary_and_a_restart(pc2, station_app, monkeypatch):
    monkeypatch.setattr(station_sync, "PAGE", 3)
    for i in range(7):
        station_app.emit("backlog_item.added", "BacklogItem", i + 1, key="")
    stored = pull_until_caught_up(pc2)
    assert [s["stored"] for s in stored] == [3, 3, 1]  # a page with next is read to its end first
    assert copied_ids(pc2) == [1, 2, 3, 4, 5, 6, 7] and Station.objects.get().cursor == 7

    # A restart: a new pull resumes from the cursor, and only the new events come.
    station_app.emit("backlog_item.added", "BacklogItem", 8, key="")
    result = station_sync.pull(pc2.pk, seconds=1, wait=0, sleep=lambda s: None)
    assert result["ended"] == "time" and result["events"] == 1
    assert copied_ids(pc2) == list(range(1, 9))

    # A replay (the cursor set back, as a hub restored from an older backup would be) can't double one.
    Station.objects.filter(pk=pc2.pk).update(cursor=2)
    pull_until_caught_up(pc2)
    assert copied_ids(pc2) == list(range(1, 9)) and Station.objects.get().cursor == 8


@pytest.mark.django_db
def test_a_stations_own_copy_announcements_are_skipped_so_two_apps_reading_each_other_never_echo(pc2, station_app):
    station_app.emit("station.events_copied", "Station", 1, key="", payload={"name": "hub", "count": 3})
    station_app.emit("station.run_copied", "StationRun", 1, key="APP-1", payload={"station": "hub", "run": 4})
    station_app.emit("station.pull_state", "Station", 1, key="", payload={"state": "stale"})
    stored = pull_until_caught_up(pc2)
    # Nothing copied, so nothing announced here either; the cursor is past them all.
    assert stored[-1]["stored"] == 0 and not StationEvent.objects.exists() and Station.objects.get().cursor == 3
    assert not Event.objects.filter(type="station.events_copied").exists()
    station_app.emit("station.checked", "Station", 1, key="", payload={"name": "hub"})  # its registry's: copied
    pull_until_caught_up(pc2)
    assert copied_ids(pc2) == [4]


@pytest.mark.django_db
def test_a_page_whose_run_cant_be_read_isnt_stored_and_is_read_again_with_nothing_lost(pc2, station_app, monkeypatch):
    station_app.run(12)
    station_app.emit("run.queued", subject_id=12, payload={"kind": "executor", "key": "APP-1"})
    real = station_app.__call__

    def runs_down(url, path, **kwargs):
        if path.startswith("/api/v1/runs/"):
            return None, None, "no answer from the station: timed out"
        return real(url, path, **kwargs)

    monkeypatch.setattr(stations, "_call", runs_down)
    with pytest.raises(station_sync.Offline):
        station_sync.pull_once(Station.objects.get(), 0)
    assert Station.objects.get().cursor == 0 and not StationEvent.objects.exists() and not StationRun.objects.exists()

    monkeypatch.setattr(stations, "_call", station_app)
    pull_until_caught_up(pc2)
    assert copied_ids(pc2) == [1] and StationRun.objects.get().origin_id == 12


@pytest.mark.django_db
def test_a_stored_page_is_one_transaction_with_the_cursor(pc2, station_app, monkeypatch):
    station_app.run(12)
    station_app.emit("run.queued", subject_id=12)

    def broken(*args, **kwargs):
        raise RuntimeError("the hub's database went away mid-page")

    monkeypatch.setattr(station_sync, "_copy_run", broken)
    with pytest.raises(RuntimeError):
        station_sync.pull_once(Station.objects.get(), 0)
    assert Station.objects.get().cursor == 0 and not StationEvent.objects.exists()


# --- the copies ------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_runs_copy_has_its_fields_and_its_global_id_and_follows_each_event(pc2, station_app, project, staff):  # noqa: F811
    station_app.run(12, status="queued")
    station_app.emit("run.queued", subject_id=12, payload={"kind": "executor", "key": "APP-1"})
    pull_until_caught_up(pc2)
    copy = StationRun.objects.get()
    assert (copy.station_id, copy.origin_id, copy.kind, copy.status, copy.issue_key) == (pc2.pk, 12, "executor", "queued", "APP-1")
    assert (copy.project, copy.project_slug, copy.profile, copy.model) == (project, "app", "opus-high", "claude-opus-5-5")

    # A card: an ask's event names the run by its payload; the copy is read again.
    station_app.run(12, status="running", asks=[{"id": 4, "kind": "question", "status": "pending", "tool_name": "AskUserQuestion",
                                                  "questions": [{"question": "Which base?", "options": []}],
                                                  "input": {}, "created": timezone.now().isoformat()}])
    station_app.emit("ask.created", "RunAsk", 4, payload={"run": 12, "kind": "question", "tool_name": "AskUserQuestion"})
    pull_until_caught_up(pc2)
    copy = StationRun.objects.get()
    assert copy.waiting == 1 and copy.asks[0]["questions"] == ["Which base?"] and copy.asks[0]["status"] == "pending"

    # Its end: outcome, cost and report, from a fresh read.
    station_app.run(12, status="done", outcome="completed", session_cost_usd=1.25, own_cost_usd=0.75,
                    report="Implemented it.", finished=timezone.now().isoformat(),
                    prs=[{"url": "https://github.com/o/app/pull/3", "slug": "o/app", "number": 3}],
                    asks=[{**station_app.runs[12]["asks"][0], "status": "answered"}])
    station_app.emit("run.finished", subject_id=12, payload={"status": "done", "outcome": "completed"})
    pull_until_caught_up(pc2)
    copy = StationRun.objects.get()
    assert (copy.status, copy.outcome, copy.cost_usd, copy.own_cost_usd, copy.report) == ("done", "completed", 1.25, 0.75,
                                                                                          "Implemented it.")
    assert copy.waiting == 0 and copy.prs[0]["number"] == 3 and StationRun.objects.count() == 1

    # The issue view: the copy, read only, with its station's badge and its global id.
    shown = staff.get("/api/v1/issues/APP-1/work/").json()["station_runs"]
    assert [(r["global_id"], r["station"]["name"], r["read_only"], r["outcome"]) for r in shown] == [
        ("pc2:12", "pc2", True, "completed")]
    assert shown[0]["link"] == ""  # no web address for pc2: no link
    # Each copy said so on the hub's own outbox, for the hub's screens.
    types = list(Event.objects.filter(type__startswith="station.").values_list("type", flat=True))
    assert types.count("station.run_copied") == 3 and types.count("station.events_copied") == 3
    copied = Event.objects.filter(type="station.run_copied").last()
    assert (copied.issue_key, copied.project_id, copied.payload["station"]) == ("APP-1", project.pk, "pc2")


@pytest.mark.django_db
def test_a_station_run_shows_on_active_with_its_badge_waiting_on_the_station(pc2, station_app, project, staff):  # noqa: F811
    station_app.run(12, asks=[{"id": 4, "kind": "question", "status": "pending", "tool_name": "AskUserQuestion",
                               "questions": [{"question": "Which base?"}], "input": {}, "created": None}])
    station_app.emit("run.started", subject_id=12)
    pull_until_caught_up(pc2)
    Run.objects.create(project=project, kind="executor", status="running", issue_key="APP-2")  # the hub's own

    rows = staff.get("/api/v1/active/").json()["rows"]
    mine = next(r for r in rows if r["station"] is not None)
    assert (mine["key"], mine["station"]["name"], mine["station"]["stale"]) == ("APP-1", "pc2", False)
    assert (mine["live"], mine["waiting_on"], mine["group"]) == ("waiting", "station", "waiting")
    assert mine["latest_run"]["started"] and "context_levels" not in mine["latest_run"]  # its station's aren't copied
    assert mine["latest_run"]["id"] == 12 and mine["project"]["slug"] == "app" and mine["read_only"]
    assert next(r for r in rows if r["key"] == "APP-2")["station"] is None

    # Ended: still shown (outcome and cost) for a day, then not.
    station_app.run(12, status="done", outcome="completed", session_cost_usd=2.0, finished=timezone.now().isoformat())
    station_app.emit("run.finished", subject_id=12)
    pull_until_caught_up(pc2)
    mine = next(r for r in staff.get("/api/v1/active/").json()["rows"] if r["station"] is not None)
    assert (mine["live"], mine["group"], mine["latest_run"]["outcome"], mine["latest_run"]["cost_usd"]) == (
        "", "rest", "completed", 2.0)
    with copy_writer():
        StationRun.objects.update(finished=timezone.now() - RECENT - timedelta(minutes=1))
    assert not [r for r in staff.get("/api/v1/active/").json()["rows"] if r["station"] is not None]


@pytest.mark.django_db
def test_an_issue_only_a_station_names_has_its_view(pc2, station_app, staff):  # noqa: F811
    station_app.run(5, issue_key="OTHER-9")
    station_app.emit("run.queued", subject_id=5, key="OTHER-9", slug="other")
    pull_until_caught_up(pc2)
    r = staff.get("/api/v1/issues/OTHER-9/work/")
    assert r.status_code == 200, r.json()
    work = r.json()
    assert work["project"]["slug"] == "other" and work["station_runs"][0]["id"] == 5 and work["runs"]["executor"] == []
    assert staff.get("/api/v1/issues/NOPE-1/work/").status_code == 404


@pytest.mark.django_db
def test_a_web_address_makes_the_link_to_the_stations_own_page(pc2, station_app, staff):  # noqa: F811
    r = staff.patch(f"/api/v1/stations/{pc2.pk}/", {"web_url": "http://10.0.0.3:8790/"}, format="json")
    assert r.status_code == 200, r.json()
    assert r.json()["station"]["web_url"] == "http://10.0.0.3:8790"
    assert staff.patch(f"/api/v1/stations/{pc2.pk}/", {"web_url": "ftp://x"}, format="json").status_code == 400
    assert staff.patch(f"/api/v1/stations/{pc2.pk}/", {"url": "http://evil"}, format="json").status_code == 400
    assert Event.objects.filter(type="station.edited").count() == 1
    station_app.run(12)
    station_app.emit("run.queued", subject_id=12)
    pull_until_caught_up(pc2)
    shown = staff.get("/api/v1/issues/APP-1/work/").json()["station_runs"][0]
    assert shown["link"] == "http://10.0.0.3:8790/issues/APP-1"


# --- offline, stale, stopped -----------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_station_that_stops_answering_turns_stale_after_the_threshold_and_catches_up_when_back(pc2, station_app, staff, settings):  # noqa: F811
    settings.JSW_STATION_STALE_S = 120
    station_app.run(12)
    station_app.emit("run.started", subject_id=12)
    pull_until_caught_up(pc2)
    station_app.down = True
    result = station_sync.pull(pc2.pk, seconds=1, wait=0, sleep=lambda s: None)
    station = Station.objects.get()
    assert result["offline"] >= 1 and station.pull_error.startswith("no answer from") and station.stale_since is None
    assert not stations.is_stale(station)  # within the threshold: not yet

    Station.objects.filter(pk=pc2.pk).update(pulled_at=timezone.now() - timedelta(seconds=121))
    station_sync.pull(pc2.pk, seconds=1, wait=0, sleep=lambda s: None)
    station = Station.objects.get()
    assert station.stale_since is not None and stations.is_stale(station)
    stale = Event.objects.filter(type="station.pull_state").last()
    assert (stale.payload["state"], stale.payload["reason"]) == ("stale", station.pull_error)
    # The row and every copied run from it show stale.
    assert staff.get("/api/v1/stations/").json()["stations"][1]["stale"] is True
    assert staff.get("/api/v1/issues/APP-1/work/").json()["station_runs"][0]["station"]["stale"] is True
    assert next(r for r in staff.get("/api/v1/active/").json()["rows"] if r["station"])["station"]["stale"] is True
    # Only one stale event while it stays down.
    station_sync.pull(pc2.pk, seconds=1, wait=0, sleep=lambda s: None)
    assert Event.objects.filter(type="station.pull_state", payload__state="stale").count() == 1

    # Back: it catches up from the cursor, and is no longer stale.
    station_app.down = False
    station_app.run(12, status="done", outcome="completed")
    station_app.emit("run.finished", subject_id=12)
    station_sync.pull(pc2.pk, seconds=1, wait=0, sleep=lambda s: None)
    station = Station.objects.get()
    assert (station.stale_since, station.pull_error, station.cursor) == (None, "", 2)
    assert not stations.is_stale(station) and StationRun.objects.get().status == "done"
    assert Event.objects.filter(type="station.pull_state").last().payload["state"] == "pulling"


@pytest.mark.django_db
def test_a_station_never_pulled_turns_stale_too(pc2, settings):
    settings.JSW_STATION_STALE_S = 120
    Station.objects.filter(pk=pc2.pk).update(paired_at=timezone.now() - timedelta(minutes=5))
    assert stations.is_stale(Station.objects.get())


@pytest.mark.parametrize("case, reason", [
    ("revoked", "the station refused its token (station-1's session was revoked): re-pair it"),
    ("forbidden", "the station refused the handshake (station-1's session was revoked): re-pair it with a station session's code"),
    ("expired", "its token expired at"),
    ("mismatch", "version mismatch: the station speaks api 2 and events 1, this hub api 1 and events 1"),
    ("no file", "no token file for pc2 on this hub: re-pair it"),
])
@pytest.mark.django_db
def test_a_bad_token_or_a_version_mismatch_stops_the_pull_with_its_reason_and_no_retry(pc2, station_app, staff, case, reason):  # noqa: F811
    if case == "revoked":
        station_app.refuse = 401
    elif case == "forbidden":
        station_app.refuse = 403
    elif case == "expired":
        Station.objects.filter(pk=pc2.pk).update(token_expires_at=timezone.now() - timedelta(minutes=1))
    elif case == "mismatch":
        station_app.version = {"api": 2, "events": 1}
    else:
        stations.token_path("pc2").unlink()
    result = station_sync.pull(pc2.pk, seconds=5, wait=0, sleep=lambda s: pytest.fail("a stop never sleeps to retry"))
    station = Station.objects.get()
    assert result["ended"] == "stopped" and station.pull_stopped.startswith(reason)
    assert staff.get("/api/v1/stations/").json()["stations"][1]["pull_stopped"] == station.pull_stopped
    assert stations.is_stale(station)
    event = Event.objects.filter(type="station.pull_state").get()
    assert (event.payload["state"], event.payload["reason"]) == ("stopped", station.pull_stopped)
    # Stopped: a pull asked again reads nothing, and the sensor launches none (pipeline/stations.py's filter).
    calls = len(station_app.calls)
    assert station_sync.pull(pc2.pk, seconds=5, wait=0)["ended"] == "stopped" and len(station_app.calls) == calls
    assert not Station.objects.filter(pull_stopped="").exists()


@pytest.mark.django_db
def test_a_re_pair_or_a_clean_check_starts_a_stopped_pull_again(pc2, station_app, monkeypatch):
    Station.objects.filter(pk=pc2.pk).update(pull_stopped="version mismatch: …")
    real = stations._call

    def check_answers(url, path, **kwargs):
        if path in ("/status/health/",):
            return 200, {"status": "ok"}, ""
        if path in ("/api/v1/agent/me/", "/api/v1/active/"):
            return 200, {}, ""
        return real(url, path, **kwargs)

    monkeypatch.setattr(stations, "_call", check_answers)
    stations.check(Station.objects.get())
    assert Station.objects.get().pull_stopped == ""

    station_app.version = {"api": 2, "events": 1}
    Station.objects.filter(pk=pc2.pk).update(pull_stopped="x")
    stations.check(Station.objects.get())
    assert Station.objects.get().pull_stopped == "x"  # the check found the mismatch: still stopped


# --- one writer per row ----------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_nothing_but_the_station_sync_writes_a_copy(pc2, station_app):
    station_app.run(12)
    station_app.emit("run.queued", subject_id=12)
    pull_until_caught_up(pc2)
    copy, event = StationRun.objects.get(), StationEvent.objects.get()
    copy.status = "cancelled"
    for write in (copy.save, event.save, copy.delete, lambda: StationRun.objects.update(status="cancelled"),
                  lambda: StationEvent.objects.all().delete(),
                  lambda: StationRun.objects.bulk_create([StationRun(station=pc2, origin_id=99, kind="executor",
                                                                     status="queued", copied_at=timezone.now())])):
        with pytest.raises(CopyRefused):
            write()
    assert StationRun.objects.get().status == "running" and StationRun.objects.count() == 1


@pytest.mark.django_db
def test_the_hubs_write_endpoints_never_reach_a_copied_run(pc2, station_app, project, staff):  # noqa: F811
    station_app.run(12, asks=[{"id": 4, "kind": "question", "status": "pending", "tool_name": "AskUserQuestion",
                               "questions": [{"question": "Which base?"}], "input": {}, "created": None}])
    station_app.emit("run.started", subject_id=12)
    pull_until_caught_up(pc2)
    before = list(StationRun.objects.values())
    assert not Run.objects.filter(pk=12).exists()  # the hub has no run of that id: the copy's isn't one
    for path, body in (("/api/v1/projects/app/runs/12/cancel/", {}),
                       ("/api/v1/projects/app/runs/12/revise/", {"note": "again"}),
                       ("/api/v1/projects/app/runs/12/resume/", {}),
                       ("/api/v1/projects/app/runs/12/asks/4/answer/", {"answers": [{"id": "q0", "pick": "a"}]}),
                       ("/api/v1/projects/app/setup/runs/12/cancel/", {})):
        r = staff.post(path, body, format="json")
        assert r.status_code == 404, (path, r.status_code, r.content[:200])
    assert list(StationRun.objects.values()) == before
    # The same endpoints do reach a run of the hub's own: the 404s above are the copy's id naming none of them.
    own = Run.objects.create(project=project, kind="executor", status="running", issue_key="APP-1")
    assert staff.post(f"/api/v1/projects/app/runs/{own.pk}/cancel/", {}, format="json").status_code == 200
    assert list(StationRun.objects.values()) == before


@pytest.mark.django_db
def test_the_admin_lists_the_copies_read_only(pc2, station_app):
    station_app.run(12)
    station_app.emit("run.queued", subject_id=12)
    pull_until_caught_up(pc2)
    User.objects.create_superuser("root", password="pw-long-enough-1")
    admin = Client()
    admin.login(username="root", password="pw-long-enough-1")
    copy = StationRun.objects.get()
    assert admin.get("/admin/core/stationrun/").status_code == 200
    assert admin.post(f"/admin/core/stationrun/{copy.pk}/change/", {"status": "cancelled"}).status_code == 403
    assert admin.post(f"/admin/core/stationrun/{copy.pk}/delete/", {"post": "yes"}).status_code == 403
    assert admin.get("/admin/core/stationevent/add/").status_code == 403
    assert StationRun.objects.get().status == "running"


@pytest.mark.django_db
def test_removing_a_station_deletes_its_copies(pc2, station_app, staff):  # noqa: F811
    station_app.run(12)
    station_app.emit("run.queued", subject_id=12)
    pull_until_caught_up(pc2)
    assert staff.delete(f"/api/v1/stations/{pc2.pk}/").status_code == 200
    assert not StationRun.objects.exists() and not StationEvent.objects.exists()


@pytest.mark.django_db
def test_the_token_is_in_no_copy_no_event_no_answer_and_no_log_line(pc2, station_app, staff, caplog):  # noqa: F811
    caplog.set_level("DEBUG")
    station_app.run(12)
    station_app.emit("run.queued", subject_id=12)
    pull_until_caught_up(pc2)
    station_app.down = True
    station_sync.pull(pc2.pk, seconds=1, wait=0, sleep=lambda s: None)
    station_app.refuse, station_app.down = 401, False
    station_sync.pull(pc2.pk, seconds=1, wait=0, sleep=lambda s: None)
    rows = [list(m.objects.values()) for m in (StationRun, StationEvent, Event, Station)]
    answers = [staff.get(p).json() for p in ("/api/v1/stations/", "/api/v1/active/", "/api/v1/issues/APP-1/work/")]
    assert TOKEN not in json.dumps([rows, answers], default=str) and TOKEN not in caplog.text


# --- the fake against the app ----------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_fake_answers_as_the_app_does(project, station_app):  # noqa: F811
    """The two reads the pull relies on, from the real app: an outbox page's shape (``next`` with more) and a run's
    ``runs/<id>/`` keys that ``copy_fields`` reads."""
    from core import events
    from django.db import transaction

    run = Run.objects.create(project=project, kind="executor", status="running", issue_key="APP-1")
    with transaction.atomic():
        events.emit("run.started", run, {"session_id": ""})
        events.emit("run.finished", run, {"status": "done"})
    client = Client()
    page = client.get("/api/v1/events/?after=0&limit=1&wait=0").json()
    assert set(page) >= {"count", "next", "results"} and page["next"]
    assert set(page["results"][0]) >= {"id", "type", "project_slug", "issue_key", "subject_type", "subject_id",
                                       "payload", "created"}
    detail = client.get(f"/api/v1/runs/{run.pk}/").json()
    fake = station_app.run(1)
    read = {k for k in fake if k != "id"}
    assert read <= set(detail), read - set(detail)
