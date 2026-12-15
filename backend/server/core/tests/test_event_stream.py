"""The outbox's readers (JSW-42): the filters, the pushed wait, the events stream, a run's own stream and its record.

Runs on SQLite locally and on Postgres in CI (``settings_pytest_pg``): there the wait and the stream wake on
``LISTEN jsw_events``, and the tests that need a commit another connection sees use ``transaction=True``.
"""

import json
import threading
import time
from unittest import mock

import pytest
from django.core.signals import request_finished
from django.db import close_old_connections, connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from core import events, setup_runs, stream_views
from core.events import emit
from core.models import Event, Instance, InstanceOp, Project, Run, RunAsk


@pytest.fixture
def project(tmp_path):
    return Project.objects.create(slug="app", name="App", repo_path=str(tmp_path / "app"), jira_key="APP")


@pytest.fixture
def quick(monkeypatch):
    """The streams' clocks, short: a quiet stream says its heartbeat within a moment, a run's stream reads soon."""
    monkeypatch.setattr(stream_views, "HEARTBEAT_S", 0.2)
    monkeypatch.setattr(stream_views, "TAIL_S", 0.02)
    monkeypatch.setattr(stream_views, "STATUS_S", 0.05)


def _emit(type_, subject, payload=None):
    with transaction.atomic():
        return emit(type_, subject, payload)


def _messages(response, *, until, limit=200):
    """The server-sent messages a streaming response gives, parsed (``{id, event, data}``; a comment is
    ``{comment}``), read until ``until(messages)`` says enough; then the stream is closed, as a client going away."""
    messages, buffer = [], ""
    try:
        for chunk in response.streaming_content:
            buffer += chunk.decode() if isinstance(chunk, bytes) else chunk
            while "\n\n" in buffer:
                block, buffer = buffer.split("\n\n", 1)
                message = {}
                for line in block.split("\n"):
                    field, _, value = line.partition(": ")
                    if field == "":
                        message.setdefault("comment", value)
                    elif field == "data":
                        message["data"] = json.loads(value)
                    elif field in ("id", "event", "retry"):
                        message[field] = value
                messages.append(message)
            if until(messages) or len(messages) >= limit:
                break
    finally:
        # A client going away, without closing the test's database connection: the test client's wrapper of a stream
        # disconnects and connects close_old_connections around its own close, which would connect it back mid-way.
        request_finished.disconnect(close_old_connections)
        try:
            with mock.patch("django.test.client.close_old_connections", lambda **kwargs: None):
                response.close()
        finally:
            request_finished.connect(close_old_connections)
    return messages


def _data(messages):
    return [m["data"] for m in messages if "data" in m and "event" not in m]


# --- emit and the filters ------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_an_event_knows_its_issue(project):
    instance = Instance.objects.create(project=project, worktree_path="/wt", branch="feature/APP-7-a", issue_key="APP-7",
                                       state="absent", checked_at=timezone.now())
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-8")
    op = InstanceOp.objects.create(instance=instance, action="start")
    ask = RunAsk.objects.create(setup_run=run, kind="question", tool_name="AskUserQuestion", input={})
    assert _emit("run.started", run).issue_key == "APP-8"  # its subject's
    assert _emit("instance_op.started", op).issue_key == "APP-7"  # its instance's
    assert _emit("ask.created", ask).issue_key == "APP-8"  # its run's
    # Neither an op nor an ask has a project of its own: theirs is their instance's, their run's.
    assert _emit("instance_op.queued", op).project_id == project.pk
    assert _emit("ask.answered", ask).project_id == project.pk
    assert _emit("issue.approved", project, {"key": "APP-9"}).issue_key == "APP-9"  # the payload's
    assert _emit("project.registered", project).issue_key == ""


@pytest.mark.django_db
def test_the_filters(project):
    other = Project.objects.create(slug="other", name="O", repo_path="/o")
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-7")
    review = Run.objects.create(project=project, kind="reviewer", issue_key="APP-8")
    survey = Run.objects.create(project=project, kind="survey")
    ids = {
        "queued": _emit("run.queued", run).pk,
        "synced": _emit("project.git_synced", project, {"commits": 1}).pk,
        "finished": _emit("run.finished", review, {"status": "done"}).pk,
        "setup": _emit("setup_run.finished", survey).pk,
        "other": _emit("project.registered", other).pk,
    }
    api = APIClient()

    def read(query):
        r = api.get(f"/api/v1/events/?{query}")
        assert r.status_code == 200, r.content
        assert r["X-Events-Version"] == str(events.EVENTS_VERSION)
        return [e["id"] for e in r.json()["results"]]

    # A sync's heartbeat is hidden unless asked for.
    assert read("") == [ids["queued"], ids["finished"], ids["setup"], ids["other"]]
    assert ids["synced"] in read("include=sync")
    # A prefix is its family only: run.* isn't setup_run.*.
    assert read("types=run.*") == [ids["queued"], ids["finished"]]
    assert read("types=run.finished,setup_run.*") == [ids["finished"], ids["setup"]]
    assert read(f"subject=Run:{review.pk}") == [ids["finished"]]
    assert read("issue=APP-7") == [ids["queued"]]
    assert read("project=other") == [ids["other"]]
    assert read(f"after={ids['finished']}") == [ids["setup"], ids["other"]]
    body = api.get("/api/v1/events/?issue=APP-8").json()["results"][0]
    assert (body["project_slug"], body["issue_key"], body["subject_type"]) == ("app", "APP-8", "Run")
    for bad in ("subject=Run", "types=run*", "types=,", "include=everything", "after=-1", "wait=61"):
        assert api.get(f"/api/v1/events/?{bad}").status_code == 400, bad
        if not bad.startswith("wait"):
            assert api.get(f"/api/v1/events/stream/?{bad}").status_code == 400, bad


# --- the pushed wait ---------------------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_a_client_waiting_on_run_events_answers_within_a_second_of_the_runs_end(project):
    """A jsw-style client: ``events/?wait=30&types=run.*`` from the newest event, answered once the run ends (here by
    the run engine's own end of a broken run), not when the 30 s are up. On Postgres it wakes on NOTIFY."""
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-7", status="running",
                             started=timezone.now())
    _emit("project.git_synced", project)  # a heartbeat meanwhile doesn't answer it
    cursor = events.latest_id()
    ended = {}

    def end_it():
        time.sleep(0.6)
        _emit("instances.refresh_requested", project, {"by": "s"})  # nor does another family
        time.sleep(0.3)
        setup_runs._fail(run, "the worker broke")
        ended["at"] = time.monotonic()

    worker = threading.Thread(target=end_it)
    worker.start()
    started = time.monotonic()
    r = APIClient().get(f"/api/v1/events/?wait=30&types=run.*&after={cursor}")
    answered = time.monotonic()
    worker.join()
    assert r.status_code == 200
    assert [e["type"] for e in r.json()["results"]] == ["run.finished"]
    assert answered - started < 5 and answered - ended["at"] < 1.0


@pytest.mark.django_db(transaction=True)
def test_the_listener_listens_on_postgres():
    with events.Listener() as listener:
        assert listener.listening == (connection.vendor == "postgresql")
        began = time.monotonic()
        listener.wait(0.2)  # nothing commits: it returns at its timeout
        assert time.monotonic() - began < 2


@pytest.mark.django_db
def test_a_wait_with_nothing_new_returns_empty_at_its_end(project):
    began = time.monotonic()
    r = APIClient().get(f"/api/v1/events/?wait=1&after={events.latest_id()}")
    assert r.status_code == 200 and r.json()["results"] == [] and 0.9 < time.monotonic() - began < 5


# --- the events stream -------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_stream_sends_every_event_in_id_order_and_resumes_after_a_reconnect(project, quick):
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-7")
    first = [_emit("run.queued", run).pk, _emit("project.git_synced", project).pk, _emit("run.started", run).pk]
    api = APIClient()
    r = api.get("/api/v1/events/stream/?after=0")
    assert r.status_code == 200 and r["Content-Type"] == "text/event-stream"
    got = _messages(r, until=lambda m: any("comment" in x and x["comment"] == "heartbeat" for x in m))
    # It opens with its cursor (N1): a drop before the first event resumes from there, not from now.
    assert (got[0]["retry"], got[0]["event"], got[0]["id"]) == (str(stream_views.RETRY_MS), "ready", "0")
    assert got[0]["data"] == {"after": 0, "version": events.EVENTS_VERSION}
    sent = _data(got)
    assert [e["id"] for e in sent] == [first[0], first[2]]  # the heartbeat sync is left out
    assert [m["id"] for m in got if "id" in m and "event" not in m] == [str(first[0]), str(first[2])]
    assert sent[0]["type"] == "run.queued" and sent[0]["project_slug"] == "app" and sent[0]["issue_key"] == "APP-7"
    # Gone, then back with Last-Event-ID: what was emitted meanwhile, and nothing twice.
    later = [_emit("run.finished", run, {"status": "done"}).pk, _emit("landing.queued", project, {"key": "APP-7"}).pk]
    r = api.get("/api/v1/events/stream/?after=0", HTTP_LAST_EVENT_ID=str(first[2]))
    assert [e["id"] for e in _data(_messages(r, until=lambda m: len(_data(m)) >= 2))] == later
    # With a filter, and from now when no cursor is given: its ready id is now, and resuming from it loses nothing.
    r = api.get("/api/v1/events/stream/?types=run.*&include=sync")
    got = _messages(r, until=lambda m: any(x.get("comment") == "heartbeat" for x in m))
    assert _data(got) == [] and got[0]["id"] == str(later[-1])
    after_drop = _emit("run.cancelled", run, {"by": "s", "was": "running"}).pk
    r = api.get("/api/v1/events/stream/?types=run.*", HTTP_LAST_EVENT_ID=got[0]["id"])
    assert [e["id"] for e in _data(_messages(r, until=lambda m: bool(_data(m))))] == [after_drop]


@pytest.mark.django_db
def test_a_bad_agent_token_is_refused_by_the_streams_as_by_every_endpoint(project):
    """JSW-41: a bearer token that opens no live agent session is a 401, a read included; no token reads as before."""
    run = Run.objects.create(project=project, kind="executor")
    api = APIClient()
    for path in ("/api/v1/events/stream/", f"/api/v1/runs/{run.pk}/", f"/api/v1/runs/{run.pk}/stream/"):
        r = api.get(path, HTTP_AUTHORIZATION="Bearer not-a-token")
        assert r.status_code == 401 and "error" in r.json() and r["WWW-Authenticate"].startswith("Bearer"), path
    assert api.get(f"/api/v1/runs/{run.pk}/").status_code == 200


@pytest.mark.django_db(transaction=True)
def test_a_quiet_stream_gives_djangos_connection_back(project, quick):
    """N2: between its reads a stream holds no Django connection, only its LISTEN one (on Postgres)."""
    r = APIClient().get("/api/v1/events/stream/")
    _messages(r, until=lambda m: any(x.get("comment") == "heartbeat" for x in m))
    assert connection.connection is None

@pytest.mark.django_db(transaction=True)
def test_the_stream_sends_an_event_committed_while_it_waits(project, quick, monkeypatch):
    monkeypatch.setattr(stream_views, "HEARTBEAT_S", 5.0)  # it wakes on the commit, not on a heartbeat
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-7")
    r = APIClient().get(f"/api/v1/events/stream/?types=run.*&after={events.latest_id()}")
    threading.Timer(0.3, lambda: _emit("run.finished", run, {"status": "done"})).start()
    began = time.monotonic()
    sent = _data(_messages(r, until=lambda m: bool(_data(m))))
    assert [e["type"] for e in sent] == ["run.finished"] and time.monotonic() - began < 3


# --- a run's own stream and its record ---------------------------------------------------------------------------


def _line(event: dict) -> str:
    return json.dumps(event) + "\n"


TEXT = {"type": "assistant", "message": {"content": [{"type": "text", "text": "Reading the repo."}]}}
TOOL = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Bash",
                                                      "input": {"command": "git status"}}]}}
QUIET = {"type": "rate_limit_event"}  # a line that gives the transcript nothing


@pytest.fixture
def stream_run(project, settings, tmp_path):
    settings.JSW_DATA_ROOT = tmp_path / "data"
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-7", status="done")
    folder = setup_runs.run_dir(run)
    folder.mkdir(parents=True)
    (folder / "stream.jsonl").write_text(_line(QUIET) + _line(TEXT) + _line(TOOL) + '{"half": ')
    return run


@pytest.mark.django_db
def test_a_finished_runs_stream_is_its_lines_then_its_end(stream_run, quick):
    api = APIClient()
    got = _messages(api.get(f"/api/v1/runs/{stream_run.pk}/stream/"), until=lambda m: any(x.get("event") == "end" for x in m))
    lines = _data(got)
    assert [(m["line"], m["entries"][0]["kind"]) for m in lines] == [(2, "text"), (3, "tool")]  # no entries: no message
    assert [m["id"] for m in got if "id" in m] == ["0", "2", "3"]  # it opens with its cursor (N1)
    end = [m for m in got if m.get("event") == "end"][0]["data"]
    assert end == {"status": "done", "line": 3, "offset": lines[-1]["offset"]}  # the half-written line waits
    # Resumed after line 2: only what came after.
    got = _messages(api.get(f"/api/v1/runs/{stream_run.pk}/stream/", HTTP_LAST_EVENT_ID="2"),
                    until=lambda m: any(x.get("event") == "end" for x in m))
    assert [m["line"] for m in _data(got)] == [3]
    assert api.get("/api/v1/runs/999999/stream/").status_code == 404
    # The JSON follow says how many lines it read, so a reader can go from one to the other.
    followed = setup_runs.read_stream(stream_run, 0)
    assert (followed["lines"], followed["offset"]) == (3, lines[-1]["offset"])


@pytest.mark.django_db(transaction=True)
def test_a_live_runs_stream_follows_its_file_until_it_ends(stream_run, quick):
    Run.objects.filter(pk=stream_run.pk).update(status="running")
    path = setup_runs.run_dir(stream_run) / "stream.jsonl"

    def work():
        time.sleep(0.3)
        with open(path, "a") as f:
            f.write("}\n" + _line(TEXT))  # the half line ends (not JSON: skipped), then a new one
        time.sleep(0.3)
        Run.objects.filter(pk=stream_run.pk).update(status="done")

    threading.Thread(target=work).start()
    got = _messages(APIClient().get(f"/api/v1/runs/{stream_run.pk}/stream/?after=3"),
                    until=lambda m: any(x.get("event") == "end" for x in m))
    assert [m["line"] for m in _data(got)] == [5]


@pytest.mark.django_db
def test_the_events_stream_carries_the_lines_of_the_runs_it_names(stream_run, quick):
    """F1: the web UI's one connection per tab: the outbox's events and its run panels' lines on one stream."""
    other = Run.objects.create(project=stream_run.project, kind="executor", status="done")
    got = _messages(APIClient().get(f"/api/v1/events/stream/?runs={stream_run.pk}:2,{other.pk},999999"),
                    until=lambda m: sum(x.get("event") == "run_end" for x in m) == 3)
    lines = [m["data"] for m in got if m.get("event") == "line"]
    assert [(x["run"], x["line"]) for x in lines] == [(stream_run.pk, 3)]  # after line 2
    assert all("id" not in m for m in got if m.get("event") in ("line", "run_end"))  # the cursor stays the outbox's
    ends = {m["data"]["run"]: m["data"]["status"] for m in got if m.get("event") == "run_end"}
    assert ends == {stream_run.pk: "done", other.pk: "done", 999999: "gone"}
    for bad in ("x", "1:a", ",".join(str(i) for i in range(stream_views.MAX_RUNS + 1))):
        assert APIClient().get(f"/api/v1/events/stream/?runs={bad}").status_code == 400


@pytest.mark.django_db(transaction=True)
def test_the_events_stream_follows_a_live_runs_lines_until_it_ends(stream_run, quick):
    Run.objects.filter(pk=stream_run.pk).update(status="running")
    path = setup_runs.run_dir(stream_run) / "stream.jsonl"

    def work():
        time.sleep(0.3)
        with open(path, "a") as f:
            f.write("}\n" + _line(TEXT))
        time.sleep(0.3)
        Run.objects.filter(pk=stream_run.pk).update(status="done")

    threading.Thread(target=work).start()
    got = _messages(APIClient().get(f"/api/v1/events/stream/?runs={stream_run.pk}:3"),
                    until=lambda m: any(x.get("event") == "run_end" for x in m))
    assert [m["data"]["line"] for m in got if m.get("event") == "line"] == [5]


@pytest.mark.django_db
def test_a_finished_runs_record_has_its_report_and_prs(project):
    report = ("PR: https://github.com/o/r/pull/9 (In Review), and the member's https://github.com/o/web/pull/12**.\n"
              "Again https://github.com/o/r/pull/9/files; the issue https://jira.example/browse/APP-7, a compare "
              "https://github.com/o/r/compare/a...b")
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-7", status="done", outcome="",
                             report=report, prs=setup_runs.prs_in(report), cost_usd=1.5,
                             usage={"turns": 3}, issue_keys=[])
    RunAsk.objects.create(setup_run=run, kind="question", tool_name="AskUserQuestion", input={})
    body = APIClient().get(f"/api/v1/runs/{run.pk}/").json()
    assert body["report"] == report and body["usage"] == {"turns": 3} and len(body["asks"]) == 1
    assert body["prs"] == [{"url": "https://github.com/o/r/pull/9", "slug": "o/r", "number": 9},
                           {"url": "https://github.com/o/web/pull/12", "slug": "o/web", "number": 12}]
    assert body["cost_usd"] == 1.5 and "own_cost_usd" in body and body["issue_keys"] == []
    assert body["created"].endswith("Z") and "T" in body["created"]  # ISO 8601, as DRF gives it
    assert APIClient().get("/api/v1/runs/999999/").status_code == 404


def test_prs_in_reads_a_pr_once_and_nothing_else():
    assert setup_runs.prs_in("") == []
    assert setup_runs.prs_in("https://github.com/o/r/pull/12 https://github.com/O/R/pull/12 https://github.com/o/r/pull/123") == [
        {"url": "https://github.com/o/r/pull/12", "slug": "o/r", "number": 12},
        {"url": "https://github.com/o/r/pull/123", "slug": "o/r", "number": 123}]


@pytest.mark.django_db
def test_the_migration_gives_the_events_already_kept_their_issue_and_project(project):
    from importlib import import_module

    from django.apps import apps

    instance = Instance.objects.create(project=project, worktree_path="/wt", branch="b", issue_key="APP-7",
                                       state="absent", checked_at=timezone.now())
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-8")
    op = InstanceOp.objects.create(instance=instance, action="start")
    ask = RunAsk.objects.create(setup_run=run, kind="question", tool_name="AskUserQuestion", input={})
    for e in (_emit("run.started", run), _emit("instance_op.started", op), _emit("ask.created", ask),
              _emit("issue.approved", project, {"key": "APP-9"})):
        Event.objects.filter(pk=e.pk).update(issue_key="")
    Event.objects.filter(subject_type__in=["InstanceOp", "RunAsk"]).update(project=None)  # as before JSW-42
    import_module("core.migrations.0032_outbox_contract_and_run_report").backfill_issue_keys(apps, None)
    kept = {e.subject_type: (e.issue_key, e.project_id) for e in Event.objects.all()}
    assert kept == {"Run": ("APP-8", project.pk), "InstanceOp": ("APP-7", project.pk), "RunAsk": ("APP-8", project.pk),
                    "Project": ("APP-9", project.pk)}
