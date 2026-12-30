"""A playground's chat (JSW-124, ``core.playground_chat``): each message a turn of one Claude session in the playground's
worktree, the first starting it and every later one resuming it; the turn holds the worktree; its rules go with every
turn; an agent sends one under the ``run`` scope; after Convert to issue the chat is kept, read only."""

import functools
import json

import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient

from core import go_on, playground_chat
from core.models import Event, Instance, Run, RunAsk
from core.run_again import BACKGROUND
from core.setup_runs import RunRefused, cancel_run, queue_executor, queue_revision, run_setup
from core.tests.test_agents import client, token_for
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures


@pytest.fixture
def playground(project, tmp_path):  # noqa: F811
    wt = tmp_path / "wts" / "worktree-playground-tab-layout"
    wt.mkdir(parents=True)
    return Instance.objects.create(project=project, kind="playground", branch="playground/tab-layout",
                                   worktree_path=str(wt), n=7, state="running", checked_at=timezone.now(),
                                   urls={"web": "http://127.0.0.1:20007/"})


def _say(api, row, message):
    return api.post(f"/api/v1/playgrounds/{row.pk}/chat/", {"message": message}, format="json")


@pytest.mark.django_db
def test_a_message_starts_the_session_and_the_next_resumes_it(playground, staff, fake_claude, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FAKE_RESULT", "Moved the tabs to the left; committed abc123 on playground/tab-layout.")
    r = _say(staff, playground, "Move the tabs to the left.")
    assert r.status_code == 201, r.json()
    first = Run.objects.get(pk=r.json()["id"])
    assert (first.kind, first.instance_id, first.checkout_path, first.revises_id, first.issue_key) == (
        "playground", playground.pk, playground.worktree_path, None, "")
    assert r.json()["message"] == "Move the tabs to the left." and r.json()["reply"] == ""
    # One turn at a time: the next waits for this one's reply.
    again = _say(staff, playground, "And make them blue.")
    assert again.status_code == 409 and f"turn {first.pk} is queued" in again.json()["error"]
    assert run_setup(first.pk)["status"] == "done"
    called = json.loads(fake_claude.read_text())
    argv = called["argv"]
    assert called["cwd"] == playground.worktree_path and called["stdin"] == "Move the tabs to the left.\n"
    assert "--session-id" in argv and "--resume" not in argv
    rules = argv[argv.index("--append-system-prompt") + 1]
    assert "playground/tab-layout" in rules and "Commit every change" in rules and "Never push" in rules
    assert "http://127.0.0.1:20007/" in rules and playground.worktree_path in rules
    first.refresh_from_db()
    assert (first.status, first.outcome, first.pr_url) == ("done", "", "")

    second = _say(staff, playground, "And make them blue.")
    assert second.status_code == 201, second.json()
    turn = Run.objects.get(pk=second.json()["id"])
    assert turn.revises_id == first.pk
    assert run_setup(turn.pk)["status"] == "done"
    argv = json.loads(fake_claude.read_text())["argv"]
    assert argv[argv.index("--resume") + 1] == first.session_id  # the same session, resumed
    assert "--append-system-prompt" in argv  # its rules again, on every turn
    assert json.loads(fake_claude.read_text())["stdin"] == "And make them blue.\n"  # the message alone, unframed

    chat = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()
    assert [(t["id"], t["message"], t["status"]) for t in chat["turns"]] == [
        (first.pk, "Move the tabs to the left.", "done"), (turn.pk, "And make them blue.", "done")]
    assert chat["turns"][0]["reply"].endswith("committed abc123 on playground/tab-layout.")
    assert chat["session_id"] == first.session_id and chat["live"] is None and chat["refusal"] == ""
    assert chat["playground"]["name"] == "tab-layout" and chat["playground"]["urls"] == playground.urls
    assert chat["count"] == 2
    queued = Event.objects.filter(type="run.queued", subject_id__in=[first.pk, turn.pk])
    assert sorted(e.payload["kind"] for e in queued) == ["playground", "playground"]


@pytest.mark.django_db
def test_a_cancelled_turn_leaves_the_session_to_the_next_message(playground, staff, fake_claude):  # noqa: F811
    first = playground_chat.say(playground, "Start.", by="s")
    run_setup(first.pk)
    first.refresh_from_db()
    never = playground_chat.say(playground, "This one is stopped before it starts.", by="s")
    cancel_run(never, by="s")
    third = playground_chat.say(playground, "Go on.", by="s")
    assert third.revises_id == first.pk  # the last turn that had a session, not the cancelled one
    run_setup(third.pk)
    third.refresh_from_db()
    assert third.session_id == first.session_id


@pytest.mark.django_db
@pytest.mark.parametrize("ended, why", [
    ({"status": "cancelled", "error": "cancelled by ada"}, "ada cancelled it"),
    ({"status": "failed", "outcome": "limit_stopped"}, "it met the usage limit"),
    ({"status": "failed", "error": "exit 1: API Error"}, "exit 1: API Error"),
])
def test_the_message_after_a_turn_that_stopped_says_that_it_did(playground, staff, fake_claude, ended, why):  # noqa: F811
    first = Run.objects.get(pk=_say(staff, playground, "Move the tabs.").json()["id"])
    run_setup(first.pk)
    finished = timezone.now().replace(hour=9, minute=30)
    Run.objects.filter(pk=first.pk).update(finished=finished, **ended)
    then = Run.objects.get(pk=_say(staff, playground, "Leave the tabs, look at the menu.").json()["id"])
    assert run_setup(then.pk)["status"] == "done"
    said = json.loads(fake_claude.read_text())["stdin"]
    # A new message, not asked to go on with what was stopped: the stop alone, then its words as they were written.
    assert said == (f"(From the app, not from the person: your last turn was stopped at {finished:%Y-%m-%d} 09:30 UTC: {why}. {BACKGROUND})\n\n"
                    "Leave the tabs, look at the menu.\n")
    assert "Continue where" not in said and then.note == "Leave the tabs, look at the menu."


@pytest.mark.django_db
def test_a_turn_holds_the_worktree(playground, staff, fake_claude):  # noqa: F811
    turn = playground_chat.say(playground, "Start.", by="s")
    from core.instance_ops import wipe_refusal

    assert f"run {turn.pk}" in wipe_refusal(playground)  # a Discard waits for the turn
    # No issue's skill runs in a playground, and no turn in an issue's worktree.
    with pytest.raises(RunRefused):
        queue_executor(playground, by="s")
    with pytest.raises(RunRefused, match="kind must be one of"):
        queue_executor(playground, by="s", kind="playground")
    run_setup(turn.pk)
    turn.refresh_from_db()
    # A turn's follow-up is the next message, never a revision of it.
    with pytest.raises(RunRefused, match="send the next message in its chat"):
        queue_revision(turn, by="s", note="again")


@pytest.mark.django_db
def test_its_asks_are_cards_answered_as_any_runs(playground, staff):  # noqa: F811
    turn = playground_chat.say(playground, "Start.", by="s")
    Run.objects.filter(pk=turn.pk).update(status="running", started=timezone.now(), heartbeat_at=timezone.now())
    ask = RunAsk.objects.create(setup_run=turn, kind="question", tool_name="AskUserQuestion",
                                input={"questions": [{"question": "Left or right?", "header": "Side",
                                                      "options": [{"label": "Left"}, {"label": "Right"}]}]},
                                expires_at=timezone.now() + timezone.timedelta(hours=1))
    chat = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()
    assert chat["live"] == turn.pk and chat["turns"][-1]["waiting"] == 1
    assert "is running" in chat["refusal"]
    r = staff.post(f"/api/v1/projects/app/runs/{turn.pk}/asks/{ask.pk}/answer/",
                   {"reply": "Left, please."}, format="json")
    assert r.status_code == 200, r.json()
    ask.refresh_from_db()
    assert ask.status == "answered"


@pytest.mark.django_db
def test_the_lead_sends_a_message_and_a_session_without_the_scope_is_refused(playground, fake_claude):  # noqa: F811
    token, session = token_for(scopes=("read", "run"), label="manager-1")
    r = _say(client(token), playground, "Try a darker header.")
    assert r.status_code == 201, r.json()
    turn = Run.objects.get(pk=r.json()["id"])
    assert turn.agent_session_id == session.pk and turn.requested_by.startswith("manager-1")
    run_setup(turn.pk)
    read = client(token).get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()
    assert read["turns"][-1]["reply"].startswith("Done.")
    # Without the run scope, and with a lane (a playground is on no issue): refused, nothing queued.
    reader, _ = token_for(scopes=("read",), label="manager-2")
    r = _say(client(reader), playground, "Again.")
    assert r.status_code == 403 and "no run scope" in r.json()["error"]
    laned, _ = token_for(scopes=("read", "run"), lane=["APP-1"], label="manager-3")
    r = _say(client(laned), playground, "Again.")
    assert r.status_code == 403 and "lane" in r.json()["error"]
    r = _say(__import__("rest_framework.test", fromlist=["APIClient"]).APIClient(), playground, "Again.")
    assert r.status_code == 403
    assert playground_chat.turns(playground).count() == 1


@pytest.mark.django_db
def test_refusals_say_why(playground, staff, tmp_path):  # noqa: F811
    assert _say(staff, playground, "   ").status_code == 409
    assert "longer than" in _say(staff, playground, "x" * (playground_chat.MESSAGE_MAX + 1)).json()["error"]
    unmade = Instance.objects.create(project=playground.project, kind="playground", branch="playground/other",
                                     worktree_path="pending:playground/other", state="absent", checked_at=timezone.now())
    assert _say(staff, unmade, "Hi.").json()["error"] == "its worktree isn't made yet"
    issue = Instance.objects.create(project=playground.project, kind="issue", branch="feature/APP-1-a", issue_key="APP-1",
                                    worktree_path=str(tmp_path), state="absent", checked_at=timezone.now())
    assert staff.get(f"/api/v1/playgrounds/{issue.pk}/chat/").status_code == 404  # no chat, never a playground
    assert _say(staff, issue, "Hi.").json()["error"] == "only a playground has a chat"
    Instance.objects.filter(pk=playground.pk).update(state="wiped", retired_at=timezone.now())
    playground.refresh_from_db()
    assert "wiped" in _say(staff, playground, "Hi.").json()["error"]
    assert staff.get("/api/v1/playgrounds/999999/chat/").status_code == 404


@pytest.mark.django_db
def test_after_convert_to_issue_the_chat_is_kept_read_only(playground, staff, fake_claude):  # noqa: F811
    turn = playground_chat.say(playground, "Start.", by="s")
    run_setup(turn.pk)
    # Convert to issue (JSW-123) makes the row an issue's, at the same path, on the renamed branch.
    Instance.objects.filter(pk=playground.pk).update(kind="issue", issue_key="APP-9", branch="feature/APP-9-tab-layout")
    playground.refresh_from_db()
    chat = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()
    assert [t["id"] for t in chat["turns"]] == [turn.pk] and "converted to an issue" in chat["refusal"]
    assert chat["playground"]["issue_key"] == "APP-9"
    assert _say(staff, playground, "More.").status_code == 409
    # The issue view's instance says it has a chat, which it shows.
    work = staff.get("/api/v1/issues/APP-9/work/").json()
    assert work["instances"][0]["chat_turns"] == 1
    assert "playground" not in work["runs"]  # an issue's runs by kind: the chat isn't one of them


@pytest.mark.django_db
def test_a_first_turn_that_made_no_session_starts_the_next_afresh(playground, staff, fake_claude, settings, tmp_path):  # noqa: F811
    # The first turn's claude never starts (its session id was chosen at the claim, but no conversation was written).
    real = settings.JSW_CLAUDE_BIN
    settings.JSW_CLAUDE_BIN = str(tmp_path / "no-such-claude")
    first = playground_chat.say(playground, "Start.", by="s")
    assert run_setup(first.pk)["status"] == "failed"
    first.refresh_from_db()
    assert first.session_id and not go_on.session_made(first)
    assert staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()["session_id"] is None
    # The next message starts a session of its own, never --resume on one claude doesn't have.
    settings.JSW_CLAUDE_BIN = real
    second = playground_chat.say(playground, "Start, again.", by="s")
    assert second.revises_id is None
    run_setup(second.pk)
    second.refresh_from_db()
    argv = json.loads(fake_claude.read_text())["argv"]
    assert "--resume" not in argv and argv[argv.index("--session-id") + 1] == second.session_id != first.session_id
    assert go_on.session_made(second)
    # A later turn that never starts doesn't end the chat either: the next resumes the last session claude made.
    settings.JSW_CLAUDE_BIN = str(tmp_path / "no-such-claude")
    third = playground_chat.say(playground, "Go on.", by="s")
    assert third.revises_id == second.pk
    run_setup(third.pk)
    settings.JSW_CLAUDE_BIN = real
    fourth = playground_chat.say(playground, "Go on, again.", by="s")
    assert fourth.revises_id == second.pk  # not the third, whose run made nothing
    run_setup(fourth.pk)
    argv = json.loads(fake_claude.read_text())["argv"]
    assert argv[argv.index("--resume") + 1] == second.session_id
    chat = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()
    assert chat["session_id"] == second.session_id and chat["refusal"] == ""


@pytest.mark.django_db
def test_no_turn_beside_a_convert_holding_the_worktree(playground, staff, fake_claude):  # noqa: F811
    convert = Run.objects.create(project=playground.project, kind="convert", status="running", requested_by="s",
                                 instance=playground, checkout_path=playground.worktree_path,
                                 note="mode=playground-to-issue")
    chat = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()
    assert chat["held_by"] == convert.pk
    assert chat["refusal"] == (f"a playground to issue run is running in this worktree (run {convert.pk}): "
                               "wait for it to end")
    assert _say(staff, playground, "Hi.").json()["error"] == chat["refusal"]
    Run.objects.filter(pk=convert.pk).update(status="done", outcome="not_converted", finished=timezone.now())
    chat = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()
    assert (chat["held_by"], chat["refusal"]) == (None, "")
    assert _say(staff, playground, "Hi.").status_code == 201


@pytest.mark.django_db
def test_a_fresh_message_starts_a_new_session_and_the_next_resumes_that(playground, staff, fake_claude):  # noqa: F811
    first = playground_chat.say(playground, "Start.", by="s")
    run_setup(first.pk)
    first.refresh_from_db()
    Run.objects.filter(pk=first.pk).update(activity={"context": 120000, "window": 1000000, "turns": 4})
    chat = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()
    # What the composer offers to resume: the session, its turns, its last context and the model's window.
    assert chat["resume"] == {"session_id": first.session_id, "turn": first.pk, "turns": 1, "context": 120000,
                              "window": 1000000, "limit": 900000, "state": "enough"}

    r = staff.post(f"/api/v1/playgrounds/{playground.pk}/chat/", {"message": "Something else.", "fresh": True},
                   format="json")
    assert r.status_code == 201, r.json()
    fresh = Run.objects.get(pk=r.json()["id"])
    assert fresh.revises_id is None  # resumes nothing: claude starts a new session
    run_setup(fresh.pk)
    argv = json.loads(fake_claude.read_text())["argv"]
    assert "--session-id" in argv and "--resume" not in argv
    fresh.refresh_from_db()
    assert fresh.session_id not in ("", first.session_id)

    # Without fresh, the next message resumes the newest session, not the first.
    third = playground_chat.say(playground, "Go on.", by="s")
    assert third.revises_id == fresh.pk
    chat = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()
    assert chat["resume"]["session_id"] == fresh.session_id and chat["resume"]["turns"] == 1
    assert chat["resume"]["context"] is None  # unmeasured, never made up


@pytest.mark.django_db
def test_fresh_is_a_yes_or_no_and_a_chat_with_no_session_offers_none(playground, staff, fake_claude):  # noqa: F811
    chat = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()
    assert chat["session_id"] is None and chat["resume"] is None
    r = staff.post(f"/api/v1/playgrounds/{playground.pk}/chat/", {"message": "Start.", "fresh": "yes"}, format="json")
    assert r.status_code == 409 and "fresh is true" in r.json()["error"]
    assert not playground_chat.turns(playground).exists()
    # Fresh with no session to resume is the same as the first message.
    first = playground_chat.say(playground, "Start.", by="s", fresh=True)
    assert first.revises_id is None


@pytest.mark.django_db
def test_a_page_that_cant_read_its_cookies_writes_with_the_sessions_token(playground):
    """In the Chrome extension's side panel (backlog 918) the browser sends our cookies but hides them from the page: the
    session's answer says the CSRF token, the one a write needs, to our own origin alone."""
    User.objects.create_user("p", password="pw-long-enough-1", is_staff=True)
    api = APIClient(enforce_csrf_checks=True)
    say = functools.partial(_say, api, playground, "Move the tabs.")
    login = {"username": "p", "password": "pw-long-enough-1"}
    token = api.get("/api/v1/auth/session/").json()["csrf_token"]
    signed_in = api.post("/api/v1/auth/login/", login, format="json", HTTP_X_CSRFTOKEN=token)
    assert signed_in.status_code == 200
    refused = say()
    assert refused.status_code == 403 and "CSRF" in refused.json()["error"]
    # A sign-in changes the token: read anew, it is the one that holds.
    session = api.get("/api/v1/auth/session/", HTTP_ORIGIN="http://127.0.0.1:20007")
    assert "Access-Control-Allow-Credentials" not in session and "Access-Control-Allow-Origin" not in session
    api.credentials(HTTP_X_CSRFTOKEN=session.json()["csrf_token"])
    assert say().status_code == 201
