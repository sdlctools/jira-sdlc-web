"""Signing in by a link the user approves (backlog item 49, ``core.login_requests``)."""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from core import agents, login_requests
from core.actors import SCOPES as EVERY
from core.models import AgentSession, Event, LoginRequest, Project, Run
from core.setup_runs import agent_runs
from core.tests.test_agents import admin, client, lead_for, token_for

ASK = "/api/v1/agent/requests/"
STATE = ASK + "state/"
COLLECT = ASK + "collect/"
CONV = "conv-7"

pytestmark = pytest.mark.django_db


def signed_in_as(username="s", *, is_staff=True, **client_kw) -> APIClient:
    """A browser signed in as this user (no password: hashing one takes seconds)."""
    user = User.objects.get_or_create(username=username, defaults={"is_staff": is_staff})[0]
    api = APIClient(**client_kw)
    api.force_login(user)
    return api


@pytest.fixture
def staff() -> APIClient:
    return signed_in_as()


def jsw(conversation=CONV, **meta) -> APIClient:
    api = APIClient(**meta)
    if conversation:
        api.credentials(HTTP_X_JSW_CONVERSATION=conversation)
    return api


def ask(api=None, **body) -> tuple[dict, str]:
    r = (api or jsw()).post(ASK, body, format="json")
    assert r.status_code == 201, r.json()
    return r.json()["request"], r.json()["secret"]


def state(secret, **body) -> str:
    return jsw().post(STATE, {"secret": secret, **body}, format="json").json()["state"]


def collect(secret, api=None):
    return (api or jsw()).post(COLLECT, {"secret": secret}, format="json")


def answer(api, request, what="allow", **body):
    return api.post(f"{ASK}{request['id']}/{what}/", body, format="json")


def expire(request, **by):
    LoginRequest.objects.filter(public_id=request["id"]).update(
        expires_at=timezone.now() - timedelta(**(by or {"seconds": 1})))


def types() -> list[str]:
    return list(Event.objects.filter(subject_type="LoginRequest").order_by("id").values_list("type", flat=True))


# --- the whole way ---------------------------------------------------------------------------------------------------


def test_asked_allowed_and_collected_with_no_code_copied(staff):
    request, secret = ask(label="deploys", scopes=["read", "run"], lane=["APP-7"], hours=6)
    assert request["path"] == f"/allow/{request['id']}" and request["web"] == "http://127.0.0.1:8790"
    assert (request["scopes"], request["lane"], request["hours"], request["left_out"]) == (["read", "run"], ["APP-7"], 6, [])
    assert state(secret) == "pending"
    page = staff.get(f"{ASK}{request['id']}/").json()
    assert (page["state"], page["check"], page["label"], page["conversation_id"], page["address"]) == (
        "pending", request["check"], "deploys", CONV, "127.0.0.1")
    assert [r["id"] for r in staff.get(ASK).json()["requests"]] == [request["id"]]

    assert answer(staff, request).json()["state"] == "allowed"
    assert not AgentSession.objects.exists()  # made when it is collected, not before
    assert staff.get(ASK).json()["requests"] == []
    assert state(secret) == "allowed"
    got = collect(secret)
    assert got.status_code == 201, got.json()
    token, session = got.json()["token"], got.json()["session"]
    assert (session["name"], session["role"], session["scopes"], session["lane"], session["conversation_id"]) == (
        "deploys for s", "manager", ["read", "run"], ["APP-7"], CONV)
    life = AgentSession.objects.get().expires_at - timezone.now()
    assert timedelta(hours=5, minutes=59) < life <= timedelta(hours=6)
    assert client(token, CONV).get("/api/v1/agent/me/").json()["name"] == "deploys for s"
    # Bound to its conversation, as a start code's.
    assert client(token, "another").get("/api/v1/agent/me/").status_code == 401
    assert client(token).get("/api/v1/agent/me/").status_code == 401
    assert types() == ["agent.login_requested", "agent.login_allowed", "agent.login_collected"]


def test_no_secret_token_or_check_code_is_kept_listed_or_in_an_event(staff):
    request, secret = ask()
    answer(staff, request)
    token = collect(secret).json()["token"]
    row = LoginRequest.objects.get()
    assert len(row.secret_hash) == 64 and secret not in str(vars(row))
    said = json.dumps([e.payload for e in Event.objects.all()])
    shown = staff.get(f"{ASK}{request['id']}/").content.decode() + staff.get("/api/v1/agent/sessions/").content.decode()
    for hidden in (secret, token, row.secret_hash):
        assert hidden not in said and hidden not in shown
    assert request["check"] not in said


# --- the link is not enough --------------------------------------------------------------------------------------------


def test_the_link_opens_nothing_without_the_secret(staff):
    request, secret = ask()
    answer(staff, request)
    for guess in (request["id"], request["check"], "", None, 5, {"a": 1}, LoginRequest.objects.get().secret_hash):
        assert collect(guess).status_code == 404
        assert jsw().post(STATE, {"secret": guess}, format="json").status_code == 404
    # Nor is the secret from another conversation, or from none.
    assert collect(secret, jsw("another")).status_code == 403
    assert collect(secret, jsw("")).status_code == 403
    assert collect(secret).status_code == 201


def test_collected_once(staff):
    request, secret = ask()
    assert collect(secret).status_code == 409  # not answered yet
    answer(staff, request)
    assert collect(secret).status_code == 201
    again = collect(secret)
    assert again.status_code == 409 and "once" in again.json()["error"]
    assert state(secret) == "collected" and AgentSession.objects.count() == 1


def test_the_wait_never_carries_the_token(staff):
    """A wait whose connection is lost just as the user allows loses nothing: the token is a call of its own."""
    request, secret = ask()
    answer(staff, request)
    r = jsw().post(STATE, {"secret": secret, "wait": 5}, format="json")
    assert r.json() == {"state": "allowed"} and LoginRequest.objects.get().status == "allowed"
    assert collect(secret).status_code == 201


# --- only the user's own click ------------------------------------------------------------------------------------------


def test_no_agent_allows_denies_or_reads_a_request():
    request, secret = ask()
    manager = client(token_for(scopes=[s for s in EVERY if s != "plan"])[0])
    lead, _ = lead_for("conv-lead")
    agents.set_away({"on": True, "boxes": list(agents.AWAY_BOXES)}, by="s")
    for api in (manager, lead, jsw(), APIClient()):
        for call in (lambda a: answer(a, request), lambda a: answer(a, request, "deny"), lambda a: a.get(ASK),
                     lambda a: a.get(f"{ASK}{request['id']}/")):
            assert call(api).status_code == 403
    assert state(secret) == "pending"


def test_a_signed_in_user_who_is_not_staff_allows_nothing():
    request, _ = ask()
    assert answer(signed_in_as("guest", is_staff=False), request).status_code == 403


def test_a_get_or_a_click_with_no_csrf_token_allows_nothing(staff):
    request, secret = ask()
    assert staff.get(f"{ASK}{request['id']}/allow/").status_code == 405
    refused = answer(signed_in_as(enforce_csrf_checks=True), request)
    assert refused.status_code == 403 and "CSRF" in refused.json()["error"]
    assert state(secret) == "pending"


def test_allowed_by_someone_who_left_since_gives_nothing(staff):
    request, secret = ask()
    answer(staff, request)
    User.objects.filter(username="s").update(is_active=False)
    assert collect(secret).status_code == 403 and not AgentSession.objects.exists()


# --- what it can give ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("scopes", [["merge"], ["plan"], ["read", "plan"], ["root"], [], "read", [1]])
def test_a_request_never_asks_for_more_than_it_can_give(scopes):
    r = jsw().post(ASK, {"scopes": scopes}, format="json")
    assert r.status_code == 400 and not LoginRequest.objects.exists()


@pytest.mark.parametrize("body", [{"role": "lead"}, {"role": "station"}, {"hours": 0}, {"hours": 169}, {"hours": True},
                                  {"hours": "12"}, {"lane": ["nope"]}, {"label": "lead-9"}, {"label": "Lead 9"},
                                  {"label": "station"}])
def test_a_lead_a_station_and_nonsense_are_refused(body):
    assert jsw().post(ASK, body, format="json").status_code == 400


def test_every_scope_a_request_gives_is_a_managers():
    assert set(login_requests.SCOPES) == set(EVERY) - {"plan", "merge"}


def test_asking_again_leaves_out_what_a_request_cannot_give():
    request, _ = ask(scopes=["read", "run", "merge"], again=True)
    assert (request["scopes"], request["left_out"]) == (["read", "run"], ["merge"])
    assert jsw().post(ASK, {"scopes": ["merge"], "again": True}, format="json").status_code == 400


def test_allowed_with_less_never_with_more(staff):
    request, secret = ask(scopes=["read", "run", "answer"], hours=8)
    for more in ({"scopes": ["read", "command"]}, {"scopes": ["merge"]}, {"hours": 9}, {"hours": 0}, {"scopes": []}):
        assert answer(staff, request, **more).status_code == 400
    assert state(secret) == "pending"
    assert answer(staff, request, scopes=["read"], hours=2).status_code == 200
    session = collect(secret).json()["session"]
    assert session["scopes"] == ["read"]
    assert AgentSession.objects.get().expires_at < timezone.now() + timedelta(hours=2, seconds=1)


def test_a_label_from_outside_is_cut_to_plain_words():
    request, _ = ask(label="<b>Fix</b> \u202ethe LOGIN page, please and thank you")
    assert request["label"] == "b-fix-b-the-login-pa"
    assert agents.LABEL_RE.match(request["label"])
    assert ask(label="שלום")[0]["label"] == ""


# --- asking is bounded ---------------------------------------------------------------------------------------------------


def test_only_from_this_computer(staff):
    away = jsw(REMOTE_ADDR="10.0.0.3")
    assert away.post(ASK, {}, format="json").status_code == 401  # the front door
    # A caller the front door lets in (a live token) is refused by the views themselves.
    token, _ = token_for()
    away.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    request, secret = ask()
    answer(staff, request)
    for path, body in ((ASK, {}), (STATE, {"secret": secret}), (COLLECT, {"secret": secret})):
        assert away.post(path, body, format="json").status_code == 403, path
    # A header about the client says nothing.
    assert jsw(REMOTE_ADDR="10.0.0.3", HTTP_X_FORWARDED_FOR="127.0.0.1").post(ASK, {}, format="json").status_code == 401


def test_a_page_of_another_site_cannot_ask_with_a_form():
    for content_type in ("application/x-www-form-urlencoded", "text/plain", "multipart/form-data; boundary=x"):
        assert jsw().generic("POST", ASK, "label=x", content_type=content_type).status_code == 415


def test_nor_with_no_body_at_all():
    """No parser reads an empty body, so none refuses it: the call itself must say JSON. Refused before the throttle, or
    a page could use up the user's own ten a minute."""
    for content_type in ("", "text/plain", "application/x-www-form-urlencoded", "text/plain; application/json"):
        for _ in range(4):
            assert jsw().generic("POST", ASK, "", content_type=content_type).status_code == 415, content_type
    assert not LoginRequest.objects.exists()
    ask()


def test_a_request_waits_ten_minutes():
    ask()
    row = LoginRequest.objects.get()
    assert timedelta(minutes=9, seconds=59) < row.expires_at - row.created <= timedelta(minutes=10)


def test_few_wait_at_once_and_an_ended_one_makes_room():
    made = [ask(jsw(f"c-{n}")) for n in range(login_requests.MAX_PENDING)]
    assert len({r["check"] for r, _ in made}) == login_requests.MAX_PENDING
    refused = jsw().post(ASK, {}, format="json")
    assert refused.status_code == 409 and "wait for the user already" in refused.json()["error"]
    expire(made[0][0])
    ask()


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(connection.vendor != "postgresql", reason="SQLite has one writer, and no lock to try")
def test_few_wait_at_once_also_when_they_ask_together():
    """The count and the new row are one step: of eight asking at the same moment, five wait."""
    def one(n):
        try:
            login_requests.ask({}, conversation=f"c-{n}", address="127.0.0.1")
            return "asked"
        except agents.AgentRefused as exc:
            return exc.status
        finally:
            connection.close()

    with ThreadPoolExecutor(8) as pool:
        said = list(pool.map(one, range(8)))
    assert (said.count("asked"), said.count(409)) == (login_requests.MAX_PENDING, 3)
    assert login_requests.pending().count() == login_requests.MAX_PENDING


def test_asking_is_throttled_apart_from_the_users_sign_in():
    codes = [jsw(REMOTE_ADDR="127.0.0.1").post(ASK, {"scopes": ["nope"]}, format="json").status_code for _ in range(11)]
    assert codes == [400] * 10 + [429]
    assert APIClient().post("/api/v1/agent/exchange/", {"code": "x"}, format="json").status_code == 403


def test_asked_again_ends_the_request_before_it_and_only_its_own():
    first, secret = ask()
    other, other_secret = ask(jsw("another"))
    ask(replaces=secret)
    assert state(secret) == "ended"
    ask(replaces=other_secret)  # another conversation's: left alone
    assert state(other_secret) == "pending"
    assert Event.objects.get(type="agent.login_ended").payload["reason"] == "replaced"


# --- answers, ends and order ------------------------------------------------------------------------------------------------


def test_two_requests_at_once_are_answered_apart(staff):
    one, one_secret = ask(jsw("c-1"), label="one")
    two, two_secret = ask(jsw("c-2"), label="two")
    assert [r["label"] for r in staff.get(ASK).json()["requests"]] == ["one", "two"]
    answer(staff, two)
    answer(staff, one, "deny")
    assert (state(one_secret), state(two_secret)) == ("denied", "allowed")
    assert collect(one_secret, jsw("c-1")).status_code == 409
    assert collect(two_secret, jsw("c-2")).json()["session"]["label"] == "two"


@pytest.mark.parametrize("first, second", [("allow", "allow"), ("deny", "deny"), ("allow", "deny"), ("deny", "allow")])
def test_an_answer_stands(staff, first, second):
    request, secret = ask()
    assert answer(staff, request, first).status_code == 200
    r = answer(staff, request, second)
    assert r.status_code == 409 and "already, by s" in r.json()["error"]
    assert state(secret) == {"allow": "allowed", "deny": "denied"}[first]
    assert len(types()) == 2


def test_denied(staff):
    request, secret = ask()
    assert answer(staff, request, "deny").json()["state"] == "denied"
    assert state(secret) == "denied" and collect(secret).status_code == 409
    assert not AgentSession.objects.exists()


def test_ended_while_its_page_is_open(staff):
    request, secret = ask()
    expire(request)
    r = answer(staff, request)
    assert r.status_code == 409 and "ended" in r.json()["error"]
    assert staff.get(f"{ASK}{request['id']}/").json()["state"] == "ended" and state(secret) == "ended"
    assert types() == ["agent.login_requested"]  # a read records nothing
    assert (login_requests.end_due(), login_requests.end_due()) == (1, 0)
    assert Event.objects.get(type="agent.login_ended").payload["reason"] == "time"


def test_allowed_in_its_last_moment_still_leaves_time_to_collect(staff):
    request, secret = ask()
    LoginRequest.objects.update(expires_at=timezone.now() + timedelta(seconds=3))
    answer(staff, request)
    assert LoginRequest.objects.get().expires_at > timezone.now() + timedelta(seconds=100)
    expire(request)  # and past that it is over
    assert collect(secret).status_code == 409
    login_requests.end_due()
    assert Event.objects.get(type="agent.login_ended").payload["reason"] == "not collected"


@pytest.mark.django_db(transaction=True)
def test_the_wait_wakes_on_the_answer(staff):
    request, secret = ask()
    found = []
    waiting = threading.Thread(target=lambda: found.append((state(secret, wait=20), time.monotonic())))
    started = time.monotonic()
    waiting.start()
    time.sleep(0.5)
    answer(staff, request)
    waiting.join(20)
    assert found[0][0] == "allowed" and found[0][1] - started < 10
    assert jsw().post(STATE, {"secret": secret, "wait": 26}, format="json").status_code == 400


# --- a session's end, and asking again ------------------------------------------------------------------------------------------


def signed_in(staff, conversation=CONV, **body):
    request, secret = ask(jsw(conversation), **body)
    answer(staff, request)
    got = collect(secret, jsw(conversation)).json()
    return client(got["token"], conversation), AgentSession.objects.get(pk=got["session"]["id"])


def test_a_session_is_told_its_end_before_it_comes(staff):
    api, session = signed_in(staff)
    r = api.get("/api/v1/agent/me/")
    assert r.json()["session"]["ends_soon"] is False and "X-Jsw-Ends-In" not in r
    AgentSession.objects.filter(pk=session.pk).update(
        created=timezone.now() - timedelta(hours=11, minutes=40), expires_at=timezone.now() + timedelta(minutes=20))
    r = api.get("/api/v1/agent/me/")
    assert r.json()["session"]["ends_soon"] is True and 1100 < r.json()["session"]["ends_in_s"] <= 1200
    assert 1100 < int(api.get("/api/v1/projects/")["X-Jsw-Ends-In"]) <= 1200  # every call's answer says it
    # A lead has no end, a station's token renews by itself.
    lead, _ = lead_for("conv-lead")
    me = lead.get("/api/v1/agent/me/")
    assert me.json()["session"]["ends_in_s"] is None and "X-Jsw-Ends-In" not in me
    token, station = token_for("station", scopes=("read",))
    AgentSession.objects.filter(pk=station.pk).update(
        created=timezone.now() - timedelta(days=7), expires_at=timezone.now() + timedelta(minutes=5))
    assert "X-Jsw-Ends-In" not in client(token).get("/api/v1/projects/")


def test_a_short_session_is_told_in_its_last_quarter(staff):
    _, session = signed_in(staff, hours=1)
    assert not agents.ends_soon(session)
    assert agents.ends_soon(session, session.expires_at - timedelta(minutes=14))
    assert not agents.ends_soon(session, session.expires_at - timedelta(minutes=16))


def test_signed_in_again_keeps_the_label_and_the_runs_and_ends_the_session_before(staff, tmp_path):
    old_api, old = signed_in(staff, label="deploys")
    project = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), jira_key="APP")
    run = Run.objects.create(project=project, kind="executor", status="running", agent_session=old)
    request, secret = ask(label="deploys", again=True)
    page = staff.get(f"{ASK}{request['id']}/").json()
    assert page["replaces"]["label"] == "deploys"
    assert old_api.get("/api/v1/agent/me/").status_code == 200  # until the new token is handed over
    answer(staff, request)
    new = AgentSession.objects.get(pk=collect(secret).json()["session"]["id"])
    assert new.label == "deploys" and new.pk != old.pk
    refused = old_api.get("/api/v1/agent/me/")
    assert refused.status_code == 401 and "signed in again" in refused.json()["error"]
    old.refresh_from_db()
    assert agents.state(old) == "replaced"
    assert [r["id"] for r in agent_runs(new, live=True)] == [run.pk]


def test_after_the_end_the_same_works_with_the_old_token_still_sent(staff):
    api, old = signed_in(staff, label="deploys")
    AgentSession.objects.filter(pk=old.pk).update(expires_at=timezone.now() - timedelta(hours=1))
    assert api.get("/api/v1/agent/me/").status_code == 401
    request, secret = ask(api, label="deploys", again=True)
    answer(staff, request)
    assert collect(secret, api).status_code == 201


def test_a_sessions_runs_are_not_another_conversations(staff, tmp_path):
    _, one = signed_in(staff, "c-1")
    _, two = signed_in(staff, "c-2")
    project = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), jira_key="APP")
    Run.objects.create(project=project, kind="executor", status="running", agent_session=one)
    assert agent_runs(two, live=True) == []


def test_a_label_another_conversation_holds(staff):
    signed_in(staff, "c-1", label="deploys")
    r = jsw().post(ASK, {"label": "deploys"}, format="json")
    assert r.status_code == 409 and "--label" in r.json()["error"]
    # Taken between the asking and the collecting: the next free name, never a refusal the user can't mend.
    request, secret = ask(label="later")
    signed_in(staff, "c-2", label="later")
    answer(staff, request)
    assert collect(secret).json()["session"]["label"].startswith("manager-")


def test_the_live_lead_does_not_ask_for_a_managers_place():
    lead_for(CONV)
    r = jsw().post(ASK, {}, format="json")
    assert r.status_code == 409 and "live lead" in r.json()["error"]


def test_nor_does_a_conversation_that_became_the_lead_since(staff):
    request, secret = ask()
    answer(staff, request)
    lead_for(CONV)
    r = collect(secret)
    assert r.status_code == 403 and "live lead" in r.json()["error"]
    assert not AgentSession.objects.filter(role="manager").exists()


def test_a_plain_terminal_asks_again_by_the_name_it_has(staff):
    """No conversation to tell it by: its own name is no clash, its session before goes on to its end."""
    _, old = signed_in(staff, "", label="deploys")
    assert jsw("").post(ASK, {"label": "deploys"}, format="json").status_code == 409  # a new one by that name
    _, new = signed_in(staff, "", label="deploys", again=True)
    old.refresh_from_db()
    assert old.revoked_at is None and new.label.startswith("manager-")
    signed_in(staff, "c-1", label="other")
    assert jsw("").post(ASK, {"label": "other", "again": True}, format="json").status_code == 409


def test_revoking_a_replaced_session_says_what_took_its_place(staff):
    _, old = signed_in(staff, label="deploys")
    signed_in(staff, label="deploys", again=True)
    with pytest.raises(agents.AgentRefused, match="deploys was replaced by deploys already"):
        agents.revoke(old, by="s")


def test_the_liveness_job_records_the_requests_past_their_time():
    import sys
    from pathlib import Path

    from dagster import build_op_context

    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))  # the repository root, where pipeline/ is
    from pipeline.sync import sweep_liveness_all

    request, _ = ask()
    expire(request)
    sweep_liveness_all(build_op_context())
    assert LoginRequest.objects.get().status == "ended"


def test_the_links_address_is_an_instances_own(settings):
    settings.JSW_INSTANCE, settings.CSRF_TRUSTED_ORIGINS = "13", ["http://i13.localhost:23050"]
    assert ask()[0]["web"] == "http://i13.localhost:23050"


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(connection.vendor != "postgresql", reason="SQLite has one writer, and no lock to try")
def test_two_collects_at_once_give_one_token(staff):
    request, secret = ask()
    answer(staff, request)

    def one(_):
        try:
            login_requests.collect(secret, conversation=CONV)
            return "token"
        except agents.AgentRefused as exc:
            return exc.status
        finally:
            connection.close()

    with ThreadPoolExecutor(4) as pool:
        said = list(pool.map(one, range(4)))
    assert (said.count("token"), said.count(409)) == (1, 3)
    assert admin().agent_sessions.count() == 1
