"""Slice 4b: a setup run asks the human (``core.asks``, ``core/permit_mcp.py``, the two APIs).

The end-to-end test runs a fake ``claude`` that starts the real permit server from the run's MCP
config, against a live server: it asks a question and requests a permission, and the test answers
both the way the Setup tab does.
"""

import json
import sys
import threading
import time
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from core import asks, permit_mcp
from core.models import Event, Project, RunAsk, Run
from core.setup_runs import cancel_run, queue_run, run_setup

QUESTION = {"questions": [
    {"question": "Which port layout?", "header": "Ports", "multiSelect": False,
     "options": [{"label": "One block (Recommended)", "description": "24000 + 3N"}, {"label": "Keep the old bases"}]},
    {"question": "Which services share?", "header": "Shared", "multiSelect": True,
     "options": [{"label": "Kafka"}, {"label": "Postgres"}, {"label": "GPU"}]},
]}

FAKE = r'''#!PYTHON
import json, os, subprocess, sys
argv = sys.argv[1:]
config_path = argv[argv.index("--mcp-config") + 1]
mode = oct(os.stat(config_path).st_mode & 0o777)
server = json.load(open(config_path))["mcpServers"]["jsw"]
proc = subprocess.Popen([server["command"], *server["args"]], env={**os.environ, **server["env"]},
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
def rpc(n, method, params):
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}) + "\n")
    proc.stdin.flush()
    while True:
        msg = json.loads(proc.stdout.readline())
        if msg.get("id") == n:
            return msg
def say(event):
    print(json.dumps(event), flush=True)
rpc(1, "initialize", {"protocolVersion": "2025-06-18"})
tools = rpc(2, "tools/list", {})["result"]["tools"]
q = json.loads(rpc(3, "tools/call", {"name": "permit", "_meta": {"progressToken": 7}, "arguments": {
    "tool_name": "AskUserQuestion", "input": json.loads(os.environ["FAKE_QUESTION"]), "tool_use_id": "toolu_q"}})
    ["result"]["content"][0]["text"])
p = json.loads(rpc(4, "tools/call", {"name": "permit", "arguments": {
    "tool_name": "WebFetch", "input": {"url": "https://example.com"}, "tool_use_id": "toolu_p"}})
    ["result"]["content"][0]["text"])
proc.stdin.close(); proc.wait()
open(os.environ["FAKE_OUT"], "w").write(json.dumps({"mode": mode, "tools": [t["name"] for t in tools], "q": q, "p": p,
                                                   "allowed": argv[argv.index("--permission-prompt-tool") + 1]}))
say({"type": "result", "subtype": "success", "is_error": False, "result": "STACK DOC WRITTEN https://github.com/o/r/pull/9",
     "total_cost_usd": 0.1, "num_turns": 3})
'''


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "app"
    repo.mkdir()
    return Project.objects.create(slug="app", name="App", repo_path=str(repo), jira_key="APP")


@pytest.fixture
def staff():
    User.objects.create_user("s", password="pw-long-enough-1", is_staff=True)
    api = APIClient()
    api.login(username="s", password="pw-long-enough-1")
    return api


def _running(project) -> tuple[Run, str]:
    run = queue_run(project, "survey", by="s")
    token = asks.new_token(run)
    run.status = "running"
    run.save()
    return run, token


def _file(run, token, body):
    return APIClient().post(f"/api/v1/setup-runs/{run.pk}/asks/", body, format="json", HTTP_X_JSW_RUN_TOKEN=token)


# --- normalizing and answers ----------------------------------------------------------------------


def test_questions_are_normalized_and_bad_ones_refused():
    qs = asks.normalize_questions(QUESTION)
    assert [q["id"] for q in qs] == ["q1", "q2"] and qs[1]["multi"] is True
    assert qs[0]["options"][0] == {"label": "One block (Recommended)", "description": "24000 + 3N"}
    for bad, why in [({}, "1-4 questions"), ({"questions": [{"question": "x", "options": []}]}, "1-6 options"),
                     ({"questions": [{"question": "x", "options": [{"label": "a"}, {"label": "a"}]}]}, "duplicate"),
                     ({"questions": [{"question": "", "options": [{"label": "a"}]}]}, "needs text")]:
        with pytest.raises(asks.AskRefused, match=why):
            asks.normalize_questions(bad)


def test_answers_cover_every_question_with_its_own_options():
    qs = asks.normalize_questions(QUESTION)
    ok = [{"id": "q1", "pick": ["Keep the old bases"]}, {"id": "q2", "pick": ["Kafka", "Postgres"], "text": "and Redis"}]
    assert asks.validate_answers(qs, ok, "")[0][1] == {"id": "q2", "pick": ["Kafka", "Postgres"], "text": "and Redis"}
    assert asks.validate_answers(qs, [], "use your judgment") == ([], "use your judgment")
    for answers, why in [([{"id": "q1", "pick": ["Keep the old bases"]}], "every question"),
                         ([{"id": "q1", "pick": ["One block (Recommended)", "Keep the old bases"]}, ok[1]], "pick one"),
                         ([{"id": "q1", "pick": ["Nope"]}, ok[1]], "only from its options"),
                         ([{"id": "q1"}, ok[1]], "pick an option or write"), (None, "answer each question")]:
        with pytest.raises(asks.AskRefused, match=why):
            asks.validate_answers(qs, answers, "")


def test_the_permit_server_hands_answers_back_keyed_by_the_questions_text():
    row = {"status": "answered", "reply": "",
           "answers": [{"id": "q1", "pick": ["Keep the old bases"], "text": ""},
                       {"id": "q2", "pick": ["Kafka"], "text": "and Redis"}]}
    out = permit_mcp.question_allow(QUESTION, row)
    assert out["updatedInput"]["answers"] == {"Which port layout?": "Keep the old bases",
                                              "Which services share?": "Kafka, and Redis"}
    assert permit_mcp.question_allow(QUESTION, {"reply": "decide"})["updatedInput"]["response"] == "decide"


class FakeApi:
    def __init__(self, created=None, polls=(), error=None):
        self.created, self.polls, self.error = created, list(polls), error

    def create(self, body):
        if self.error:
            raise self.error
        return self.created

    def get(self, ask_id):
        return self.polls.pop(0)


def test_the_permit_server_denies_what_wasnt_allowed(monkeypatch):
    monkeypatch.setenv("JSW_PERMIT_POLL_S", "0")
    soon = (timezone.now() + timedelta(minutes=5)).isoformat()
    pending = {"id": 1, "status": "pending", "expires_at": soon}
    call = {"tool_name": "WebFetch", "input": {"url": "u"}}
    allowed = permit_mcp.run_permit(call, FakeApi(pending, [{"status": "allowed"}]))
    assert allowed == {"behavior": "allow", "updatedInput": {"url": "u"}}
    denied = permit_mcp.run_permit(call, FakeApi(pending, [{"status": "denied", "message": "The human denied this."}]))
    assert denied == {"behavior": "deny", "message": "The human denied this."}
    ended = permit_mcp.run_permit(call, FakeApi(error=permit_mcp.ApiError("x", http_status=409)))
    assert ended["message"] == permit_mcp.RUN_ENDED_MESSAGE
    gone = permit_mcp.run_permit({"tool_name": "AskUserQuestion", "input": QUESTION},
                                 FakeApi(error=permit_mcp.ApiError("x", http_status=403)))
    assert "assumed" in gone["message"]
    past = {"id": 1, "status": "pending", "expires_at": (timezone.now() - timedelta(minutes=5)).isoformat()}
    assert "in time" in permit_mcp.run_permit(call, FakeApi(past))["message"]


# --- the APIs -------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_only_the_runs_token_files_and_reads_its_asks(project):
    run, token = _running(project)
    for t in (None, "wrong"):
        kwargs = {"HTTP_X_JSW_RUN_TOKEN": t} if t else {}
        assert APIClient().post(f"/api/v1/setup-runs/{run.pk}/asks/", {"tool_name": "Bash"}, format="json",
                                **kwargs).status_code == 403
    r = _file(run, token, {"tool_name": "AskUserQuestion", "input": QUESTION, "tool_use_id": "toolu_1"})
    assert r.status_code == 201 and r.json()["status"] == "pending"
    ask = RunAsk.objects.get(pk=r.json()["id"])
    assert (ask.kind, ask.tool_use_id, len(ask.questions)) == ("question", "toolu_1", 2)
    assert APIClient().get(f"/api/v1/setup-runs/{run.pk}/asks/{ask.pk}/").status_code == 403
    assert APIClient().get(f"/api/v1/setup-runs/{run.pk}/asks/{ask.pk}/", HTTP_X_JSW_RUN_TOKEN=token).json()["status"] == "pending"
    assert _file(run, token, {"tool_name": "AskUserQuestion", "input": {"questions": []}}).status_code == 400
    assert asks.run_waiting(run.pk)
    assert Event.objects.filter(type="ask.created", project=project).exists()
    run.status = "done"
    run.save()
    assert _file(run, token, {"tool_name": "Bash", "input": {}}).status_code == 409


@pytest.mark.django_db
def test_staff_answer_a_question_and_decide_a_permission(project, staff):
    run, token = _running(project)
    q = _file(run, token, {"tool_name": "AskUserQuestion", "input": QUESTION}).json()
    p = _file(run, token, {"tool_name": "WebFetch", "input": {"url": "https://example.com"}}).json()
    base = f"/api/v1/projects/app/setup/runs/{run.pk}/asks"
    assert APIClient().post(f"{base}/{q['id']}/answer/", {"reply": "x"}, format="json").status_code == 403
    bad = staff.post(f"{base}/{q['id']}/answer/", {"answers": [{"id": "q1", "pick": ["Nope"]}]}, format="json")
    assert bad.status_code == 400 and "options" in bad.json()["error"]
    answers = [{"id": "q1", "pick": ["Keep the old bases"]}, {"id": "q2", "pick": ["Kafka"]}]
    r = staff.post(f"{base}/{q['id']}/answer/", {"answers": answers}, format="json")
    assert r.status_code == 200 and r.json()["status"] == "answered" and r.json()["decided_by"] == "human:s"
    assert staff.post(f"{base}/{q['id']}/answer/", {"reply": "again"}, format="json").status_code == 400  # once
    r = staff.post(f"{base}/{p['id']}/answer/", {"allow": False, "note": "no network"}, format="json")
    seen = APIClient().get(f"/api/v1/setup-runs/{run.pk}/asks/{p['id']}/", HTTP_X_JSW_RUN_TOKEN=token).json()
    assert r.json()["status"] == "denied" and seen["message"].startswith("The human denied this. Their note: no network")
    assert not asks.run_waiting(run.pk)
    follow = APIClient().get(f"/api/v1/projects/app/setup/runs/{run.pk}/stream/").json()
    assert [a["status"] for a in follow["asks"]] == ["answered", "denied"] and follow["run"]["waiting"] == 0


@pytest.mark.django_db
def test_an_ask_expires_in_time_and_with_its_run(project):
    run, token = _running(project)
    old = asks.file_ask(run, {"tool_name": "AskUserQuestion", "input": QUESTION})
    RunAsk.objects.filter(pk=old.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    assert not asks.paused(run.pk)  # the worker's step
    old.refresh_from_db()
    assert (old.status, old.decided_by) == ("expired", "timeout") and "assumed" in old.message
    live = asks.file_ask(run, {"tool_name": "WebFetch", "input": {}})
    assert asks.paused(run.pk) and asks.run_waiting(run.pk)
    cancel_run(run, by="s")
    live.refresh_from_db()
    assert (live.status, live.decided_by) == ("expired", "run cancelled")


@pytest.mark.django_db
def test_reads_leave_a_due_ask_pending_and_the_worker_or_the_sweep_expires_it(project, staff):
    """JSW-68 (review 02, R-12): a GET only reads. An ask past ``expires_at`` stays pending whoever looks (the run's
    pages, their stream, the permit server's poll); the worker's step expires it, and the liveness sweep for a worker
    that stopped stepping."""
    from core import liveness

    run, token = _running(project)
    Run.objects.filter(pk=run.pk).update(started=timezone.now(), heartbeat_at=timezone.now())
    ask = asks.file_ask(run, {"tool_name": "AskUserQuestion", "input": QUESTION})
    RunAsk.objects.filter(pk=ask.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    for url in (f"/api/v1/runs/{run.pk}/", f"/api/v1/projects/app/setup/runs/{run.pk}/stream/"):  # detail, follow
        r = staff.get(url)
        assert r.status_code == 200, url
        assert [a["status"] for a in r.json()["asks"]] == ["pending"], url
    polled = APIClient().get(f"/api/v1/setup-runs/{run.pk}/asks/{ask.pk}/", HTTP_X_JSW_RUN_TOKEN=token)
    assert polled.json()["status"] == "pending"
    assert asks.run_waiting(run.pk)  # the pure read: waiting on a card
    ask.refresh_from_db()
    assert ask.status == "pending" and not Event.objects.filter(type="ask.answered").exists()
    # The worker's step (``run_in_group``'s ``paused``, every heartbeat) expires it.
    assert asks.paused(run.pk) is False
    ask.refresh_from_db()
    assert (ask.status, ask.decided_by) == ("expired", "timeout")
    # A worker that stopped stepping: the sweep expires it within its minute, the run itself still beating.
    other = asks.file_ask(run, {"tool_name": "WebFetch", "input": {}})
    RunAsk.objects.filter(pk=other.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    assert liveness.sweep(project).get("asks") == [other.pk]
    other.refresh_from_db()
    assert (other.status, other.decided_by) == ("expired", "timeout")
    assert Run.objects.get(pk=run.pk).status == "running"
    assert Event.objects.filter(type="ask.answered", payload__status="expired").count() == 2


# --- end to end -----------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_a_run_asks_through_the_real_permit_server_and_gets_the_answers(project, tmp_path, settings, live_server,
                                                                        monkeypatch):
    script = tmp_path / "claude"
    script.write_text(FAKE.replace("#!PYTHON", "#!" + sys.executable))
    script.chmod(0o755)
    settings.JSW_CLAUDE_BIN, settings.JSW_DATA_ROOT = str(script), tmp_path / "data"
    settings.JSW_API_URL, settings.JSW_PERMIT_POLL_S = f"{live_server.url}/api/v1", 0.1
    out = tmp_path / "out.json"
    monkeypatch.setenv("FAKE_OUT", str(out))
    monkeypatch.setenv("FAKE_QUESTION", json.dumps(QUESTION))
    run = queue_run(project, "survey", by="s")
    result = {}

    def go():
        try:
            result.update(run_setup(run.pk))
        finally:
            connection.close()

    thread = threading.Thread(target=go)
    thread.start()

    def pending(kind):
        deadline = time.monotonic() + 60  # a loaded machine starts python and the permit server slowly
        while time.monotonic() < deadline:
            ask = RunAsk.objects.filter(setup_run=run, kind=kind, status="pending").first()
            if ask is not None:
                return ask
            time.sleep(0.05)
        raise AssertionError(f"no pending {kind}")

    try:
        asks.answer_question(pending("question"), by="ada", answers=[
            {"id": "q1", "pick": ["Keep the old bases"]}, {"id": "q2", "pick": ["Kafka", "Postgres"]}])
        asks.decide_permission(pending("permission"), by="ada", allow=True)
    finally:
        thread.join(60)
        if thread.is_alive():  # never leave the run's thread running into the database's teardown
            cancel_run(Run.objects.get(pk=run.pk), by="test")
            thread.join(30)
    assert result["status"] == "done"
    seen = json.loads(out.read_text())
    assert seen["mode"] == "0o600" and seen["tools"] == ["permit"] and seen["allowed"] == "mcp__jsw__permit"
    assert seen["q"]["updatedInput"]["answers"] == {"Which port layout?": "Keep the old bases",
                                                    "Which services share?": "Kafka, Postgres"}
    assert seen["p"] == {"behavior": "allow", "updatedInput": {"url": "https://example.com"}}
    assert not (tmp_path / "data" / "runs" / f"setup-{run.pk}" / "mcp.json").exists()  # its token is gone
    run.refresh_from_db()
    assert run.ask_token_hash and run.asks.count() == 2
