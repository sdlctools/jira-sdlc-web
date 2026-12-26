"""JSW-41, JSW-55: agents' identity: start codes, tokens, roles, scopes, lanes, one actor model; the lead conversation
(bound to its conversation, sharing the seat, handed over) and its away grant."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient

from core import agents, asks, grants, lead_start
from core.actors import GRANTED, SCOPES, USER_ONLY, Actor, refusal
from core.models import AgentSession, Event, Run
from core.tests.test_asks import QUESTION
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

SESSIONS = "/api/v1/agent/sessions/"
EXCHANGE = "/api/v1/agent/exchange/"
LEAD = "/api/v1/agent/lead/"
AWAY = "/api/v1/agent/lead/away/"
ME = "/api/v1/agent/me/"


def admin() -> User:
    return User.objects.get_or_create(username="s", defaults={"is_staff": True})[0]


def token_for(role="manager", *, lane=None, scopes=("read", "run", "answer"), label="") -> tuple[str, AgentSession]:
    session, code = agents.create({"role": role, "lane": lane or [], "scopes": list(scopes), "label": label},
                                  user=admin())
    session, token = agents.exchange(code)
    return token, session


def client(token: str, conversation: str = "") -> APIClient:
    """A caller with ``token``, from ``conversation`` (jsw's ``X-Jsw-Conversation``; "" sends none)."""
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}",
                    **({"HTTP_X_JSW_CONVERSATION": conversation} if conversation else {}))
    return api


def lead_for(conversation: str = "conv-1", label: str = "") -> tuple[APIClient, AgentSession]:
    """A lead conversation made and bound to ``conversation``: its client (it sends the id on every call) and row. Made
    past the gate (JSW-59): a predecessor with no brief is started without one."""
    session, code = agents.create_lead({"label": label, "without_brief": True}, user=admin())
    session, token = agents.exchange(code, conversation)
    return client(token, conversation), session


def away(on=True, boxes=(), until=None) -> AgentSession:
    return agents.set_away({"on": on, "boxes": list(boxes), "until": until}, by="s")


# --- the exchange --------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_staff_creates_a_session_whose_code_is_shown_once_and_works_once(staff):  # noqa: F811
    r = staff.post(SESSIONS, {"role": "manager", "lane": ["APP-7"], "scopes": ["read", "run"], "label": "manager-2"},
                   format="json")
    assert r.status_code == 201, r.json()
    code, session = r.json()["code"], r.json()["session"]
    assert (session["name"], session["state"], session["lane"]) == ("manager-2 for s", "waiting", ["APP-7"])
    row = AgentSession.objects.get()
    assert code not in (row.code_hash, row.token_hash) and len(row.code_hash) == 64
    listed = staff.get(SESSIONS).json()
    assert code not in str(listed) and "seat" not in listed

    out = APIClient().post(EXCHANGE, {"code": code}, format="json")
    assert out.status_code == 201, out.json()
    token = out.json()["token"]
    assert out.json()["session"]["state"] == "live"
    me = client(token).get("/api/v1/agent/me/").json()
    assert (me["kind"], me["name"]) == ("agent", "manager-2 for s")
    assert AgentSession.objects.get().last_call == "GET /api/v1/agent/me/"
    # Single use.
    again = APIClient().post(EXCHANGE, {"code": code}, format="json")
    assert again.status_code == 403 and "works once" in again.json()["error"]
    # Neither the code nor the token is in an event.
    for event in Event.objects.filter(subject_type="AgentSession"):
        assert code not in str(event.payload) and token not in str(event.payload)
    assert [e.type for e in Event.objects.filter(subject_type="AgentSession").order_by("id")] == [
        "agent.session_created", "agent.session_started"]


@pytest.mark.django_db
def test_a_code_expires_after_ten_minutes():
    session, code = agents.create({"role": "manager"}, user=admin())
    AgentSession.objects.filter(pk=session.pk).update(code_expires_at=timezone.now() - timedelta(seconds=1))
    r = APIClient().post(EXCHANGE, {"code": code}, format="json")
    assert r.status_code == 403 and "expired" in r.json()["error"]
    assert APIClient().post(EXCHANGE, {"code": "nope"}, format="json").status_code == 403


@pytest.mark.django_db
def test_a_revoked_or_expired_or_unknown_token_gets_401_even_on_a_read(staff, project):  # noqa: F811
    token, session = token_for(label="m1")
    assert client(token).get("/api/v1/projects/").status_code == 200
    r = staff.post(f"{SESSIONS}{session.pk}/revoke/", format="json")
    assert r.status_code == 200 and r.json()["session"]["state"] == "revoked"
    for path in ("/api/v1/projects/", "/api/v1/agent/me/", "/api/v1/projects/app/instances/", "/api/v1/auth/session/"):
        refused = client(token).get(path)
        assert refused.status_code == 401, path
        assert refused.json() == {"error": "m1's session was revoked"}
        assert refused["WWW-Authenticate"].startswith("Bearer")
    assert staff.post(f"{SESSIONS}{session.pk}/revoke/", format="json").status_code == 409

    token, session = token_for(label="m2")
    AgentSession.objects.filter(pk=session.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    assert client(token).get("/api/v1/projects/").json() == {"error": "m2's session expired"}
    assert client("not-a-token").post("/api/v1/projects/app/instances/").status_code == 401
    assert client(token).get("/api/v1/auth/session/").json() == {"error": "m2's session expired"}
    bad = client("not-a-token").get("/api/v1/auth/session/")
    assert (bad.status_code, bad.json()) == (401, {"error": "unknown agent token"})
    # A live token: the session says who it is, never staff.
    live, _ = token_for(label="m3")
    me = client(live).get("/api/v1/auth/session/").json()
    assert (me["authenticated"], me["username"], me["is_staff"]) == (True, "m3 for s", False)


@pytest.mark.django_db
def test_creating_checks_role_scopes_lane_and_label():
    for body, reason in (({"role": "boss"}, "role must be"),
                         ({"role": "manager", "scopes": ["plan"]}, "plan is the lead conversation's"),
                         ({"role": "manager", "scopes": ["approve"]}, "unknown scope approve"),
                         ({"role": "lead"}, "a lead is made in the Lead view"),
                         ({"role": "manager", "lane": ["nope"]}, "not an issue key"),
                         ({"role": "manager", "expires_hours": 0}, "expires_hours"),
                         ({"role": "manager", "label": "Has Space"}, "label")):
        with pytest.raises(agents.AgentRefused, match=reason):
            agents.create(body, user=admin())
    first, _ = agents.create({"role": "manager", "lane": "app-1, APP-2"}, user=admin())
    assert (first.label, first.lane, first.scopes) == ("manager-1", ["APP-1", "APP-2"], ["read"])
    assert (first.expires_at - first.created).total_seconds() == pytest.approx(12 * 3600, abs=5)
    with pytest.raises(agents.AgentRefused, match="called manager-1 already"):
        agents.create({"role": "manager", "label": "manager-1"}, user=admin())


@pytest.mark.django_db
def test_only_staff_manage_sessions(project):  # noqa: F811
    token, _ = token_for(scopes=[s for s in SCOPES if s != "plan"])
    assert client(token).post(SESSIONS, {"role": "manager"}, format="json").json() == {
        "error": "manager-1 can't change settings: that is the user's"}
    assert APIClient().get(SESSIONS).status_code == 403


# --- the scope table ------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_staff_session_may_do_every_scope_and_nobody_none():
    staff_actor, nobody = Actor("staff", admin()), Actor("none")
    for scope in (*SCOPES, *GRANTED, *USER_ONLY):
        assert refusal(staff_actor, scope, "APP-1") == "", scope
        assert refusal(nobody, scope, "APP-1") == "staff session required", scope


@pytest.mark.django_db
def test_an_agent_has_only_its_scopes_and_never_the_users(project):  # noqa: F811
    _, session = token_for(scopes=("read", "run"))
    agent = Actor("agent", None, session)
    assert refusal(agent, "run", "APP-1") == ""
    for scope in ("answer", "sync", "command", "merge", "backlog"):
        assert refusal(agent, scope, "APP-1") == f"manager-1 has no {scope} scope"
    assert refusal(agent, "plan") == "manager-1 has no plan scope"
    assert refusal(agent, "relay", "APP-1") == "manager-1 has no answer scope"
    _, every = token_for(scopes=[s for s in SCOPES if s != "plan"], label="all")
    full = Actor("agent", None, every)
    assert refusal(full, "relay", "APP-1") == ""
    for scope, what in USER_ONLY.items():
        assert refusal(full, scope, "APP-1") == f"all can't {what}: that is the user's"
    # Done and wipe: only with the user's grant for the issue (the issue's, else the project's).
    assert "needs the user's wipe grant" in refusal(full, "wipe", "APP-1", project)
    assert refusal(agent, "wipe", "APP-1", project) == "manager-1 has no command scope"
    grants.set_grant(project, scope="wipe", level="project", allow=True, by="s")
    assert refusal(full, "wipe", "APP-1", project) == ""
    grants.set_grant(project, scope="wipe", level="issue", issue_key="APP-1", allow=False, by="s")
    assert "needs the user's wipe grant" in refusal(full, "wipe", "APP-1", project)
    assert refusal(full, "wipe", "APP-2", project) == ""
    assert "needs the user's done grant" in refusal(full, "done", "APP-2", project)
    grants.set_grant(project, scope="done", level="issue", issue_key="APP-2", allow=True, by="s")
    assert refusal(full, "done", "APP-2", project) == ""


@pytest.mark.django_db
def test_a_lane_bounds_a_managers_issue_actions_and_no_lane_is_any_issue():
    _, laned = token_for(lane=["APP-7"], label="m-lane")
    _, free = token_for(label="m-free")
    assert refusal(Actor("agent", None, laned), "run", "APP-7") == ""
    assert refusal(Actor("agent", None, laned), "run", "APP-8") == "APP-8 isn't in m-lane's lane (APP-7)"
    assert refusal(Actor("agent", None, laned), "run", "") == "this isn't in m-lane's lane (APP-7)"
    assert refusal(Actor("agent", None, free), "run", "APP-8") == ""


# --- through the API ------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_manager_queues_a_reviewer_in_its_lane_and_is_refused_outside_it_on_approve_and_on_plan(
        project, instance, fake_claude, synced):  # noqa: F811
    token, _ = token_for(lane=["APP-7"], label="manager-2")
    api = client(token)
    r = api.post(f"/api/v1/projects/app/instances/{instance.pk}/runs/", {"kind": "reviewer"}, format="json")
    assert r.status_code == 201, r.json()
    run = Run.objects.get(pk=r.json()["id"])
    assert run.requested_by == "manager-2 for s"
    queued = Event.objects.filter(subject_type="Run", subject_id=run.pk).order_by("id").first()
    assert queued.type.endswith("queued") and queued.payload["by"] == "manager-2 for s"

    other = instance.__class__.objects.create(project=project, worktree_path=instance.worktree_path + "-8",
                                              branch="feature/APP-8-b", issue_key="APP-8", n=13, state="absent",
                                              checked_at=timezone.now())
    r = api.post(f"/api/v1/projects/app/instances/{other.pk}/runs/", {"kind": "reviewer"}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "APP-8 isn't in manager-2's lane (APP-7)"})
    r = api.post("/api/v1/projects/app/issues/APP-7/review/approve/", format="json")
    assert (r.status_code, r.json()) == (403, {"error": "manager-2 can't approve an issue: that is the user's"})
    r = api.post("/api/v1/projects/app/assigner/", {"request": "plan it"}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "manager-2 has no plan scope"})
    r = api.post(f"/api/v1/projects/app/instances/{instance.pk}/landings/", format="json")
    assert r.status_code == 403 and "that is the user's" in r.json()["error"]
    r = api.post(f"/api/v1/projects/app/instances/{instance.pk}/ops/", {"action": "start"}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "manager-2 has no command scope"})


@pytest.mark.django_db
def test_an_agent_answers_a_question_card_never_a_permission_card(project, instance):  # noqa: F811
    token, _ = token_for(lane=["APP-7"])
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-7", status="running",
                             instance=instance, checkout_path=instance.worktree_path)
    question = asks.file_ask(run, {"tool_name": "AskUserQuestion", "input": QUESTION})
    permission = asks.file_ask(run, {"tool_name": "WebFetch", "input": {"url": "https://example.com"}})
    base = f"/api/v1/projects/app/runs/{run.pk}/asks"
    r = client(token).post(f"{base}/{permission.pk}/answer/", {"allow": True}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "manager-1 can't answer a permission card: that is the user's"})
    answers = [{"id": "q1", "pick": ["Keep the old bases"]}, {"id": "q2", "pick": ["Kafka"]}]
    r = client(token).post(f"{base}/{question.pk}/answer/", {"answers": answers}, format="json")
    assert r.status_code == 200, r.json()
    question.refresh_from_db()
    assert question.decided_by == "manager-1 for s"  # the agent, never "human:"
    event = Event.objects.filter(type="ask.answered", subject_id=question.pk).get()
    assert event.payload["by"] == "manager-1 for s"


@pytest.mark.django_db
def test_a_question_card_on_a_run_without_an_issue_is_planning_or_the_users(project, staff):  # noqa: F811
    """An assigner's questions steer the plan: ``plan``, so the lead conversation's. An onboarding run's are the
    user's. Neither run has an issue, which must never pass as "any issue" for a manager with no lane."""
    answers = [{"id": "q1", "pick": ["Keep the old bases"]}, {"id": "q2", "pick": ["Kafka"]}]
    assigner = Run.objects.create(project=project, kind="assigner", status="running")
    survey = Run.objects.create(project=project, kind="survey", status="running")

    def card(run):
        ask = asks.file_ask(run, {"tool_name": "AskUserQuestion", "input": QUESTION})
        return f"/api/v1/projects/app/runs/{run.pk}/asks/{ask.pk}/answer/"

    free, _ = token_for(scopes=("read", "run", "answer"), label="m-free")
    lead, _ = lead_for(label="lead-1")
    assigner_card, survey_card = card(assigner), card(survey)
    r = client(free).post(assigner_card, {"answers": answers}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "m-free has no plan scope"})
    for api, name in ((client(free), "m-free"), (lead, "lead-1")):
        r = api.post(survey_card, {"answers": answers}, format="json")
        assert (r.status_code, r.json()) == (403, {"error": f"{name} can't change settings: that is the user's"})
    # The lead answers the assigner's card with no seat to take; the onboarding card stays the user's.
    r = lead.post(assigner_card, {"answers": answers}, format="json")
    assert r.status_code == 200, r.json()
    assert staff.post(survey_card, {"answers": answers}, format="json").status_code == 200


# --- the lead conversation (JSW-55) ---------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_lead_conversation_is_made_in_the_lead_view_and_bound_to_its_conversation(staff):  # noqa: F811
    r = staff.post(LEAD, {}, format="json")
    assert r.status_code == 201, r.json()
    code, made = r.json()["code"], r.json()["session"]
    assert r.json()["command"] == lead_start.line_for(AgentSession.objects.get(), code)
    assert r.json()["command"].endswith(f"'/jira-sdlc:lead {code}'")  # no predecessor: nothing after the code
    assert (made["role"], made["state"], made["expires_at"], made["scopes"]) == (
        "lead", "waiting", None, list(agents.LEAD_SCOPES))
    assert tuple(agents.LEAD_SCOPES) == SCOPES
    view = staff.get(LEAD).json()
    assert view["lead"] is None and [w["id"] for w in view["waiting"]] == [made["id"]] and code not in str(view)
    # A lead's code needs the conversation it is exchanged from, and isn't used up by a call without one.
    r = APIClient().post(EXCHANGE, {"code": code}, format="json")
    assert r.status_code == 403 and "from inside its Claude Code conversation" in r.json()["error"]
    r = APIClient().post(EXCHANGE, {"code": code}, format="json", HTTP_X_JSW_CONVERSATION="conv 1")
    assert r.status_code == 400 and "conversation id" in r.json()["error"]
    r = APIClient().post(EXCHANGE, {"code": code}, format="json", HTTP_X_JSW_CONVERSATION="conv-1")
    assert r.status_code == 201, r.json()
    token = r.json()["token"]
    assert (r.json()["session"]["conversation_id"], r.json()["session"]["holds_seat"]) == ("conv-1", True)
    me = client(token, "conv-1").get(ME).json()
    assert (me["name"], me["session"]["conversation_id"], me["session"]["state"]) == ("lead-1 for s", "conv-1", "live")
    assert me["session"]["away"]["on"] is False and me["session"]["away"]["in_force"] == []
    view = staff.get(LEAD).json()
    assert (view["lead"]["id"], view["waiting"], view["past"]) == (made["id"], [], [])
    assert view["lead"]["conversation"] is None  # its transcript isn't synced
    types = [e.type for e in Event.objects.filter(type__startswith="agent.").order_by("id")]
    assert types == ["agent.session_created", "agent.session_started", "agent.lead_seat_taken"]
    for event in Event.objects.filter(type__startswith="agent."):
        assert code not in str(event.payload) and token not in str(event.payload)
    assert Event.objects.get(type="agent.session_started").payload["conversation"] == "conv-1"
    # No clock: a lead has no expiry. Nobody but staff makes one, or reads the view.
    assert AgentSession.objects.get().expires_at is None
    assert client(token, "conv-1").post(LEAD, {}, format="json").json() == {
        "error": "lead-1 can't change settings: that is the user's"}
    assert client(token, "conv-1").get(LEAD).status_code == 403 and APIClient().get(LEAD).status_code == 403


@pytest.mark.django_db
def test_the_leads_token_is_refused_from_another_conversation_or_from_none(project):  # noqa: F811
    session, code = agents.create_lead({}, user=admin())
    _, token = agents.exchange(code, "conv-1")
    assert client(token, "conv-1").get("/api/v1/projects/").status_code == 200
    for conversation, said in (("conv-2", "this call comes from conversation conv-2"),
                               ("", "this call comes from no conversation")):
        for path in ("/api/v1/projects/", ME, "/api/v1/auth/session/"):
            r = client(token, conversation).get(path)
            assert r.status_code == 401, (conversation, path)
            assert "lead-1 is bound to conversation conv-1" in r.json()["error"] and said in r.json()["error"]
    r = client(token, "conv-2").post("/api/v1/projects/app/backlog/items/1/triage/", format="json")
    assert r.status_code == 401
    # A manager exchanged from a conversation is bound to it too; one exchanged from none is bound to none.
    made, code = agents.create({"role": "manager", "label": "m-bound"}, user=admin())
    _, bound = agents.exchange(code, "conv-9")
    assert client(bound, "conv-9").get(ME).json()["session"]["conversation_id"] == "conv-9"
    assert client(bound).get(ME).status_code == 401
    free, _ = token_for(label="m-free")
    assert client(free).get(ME).status_code == 200 and client(free, "conv-2").get(ME).status_code == 200


@pytest.mark.django_db
def test_binding_a_new_lead_hands_over_and_a_code_never_exchanged_ends_nothing(staff):  # noqa: F811
    first, old = lead_for("conv-1")
    away(True, ["merge"])
    # A new lead conversation's code, while it isn't exchanged, ends nobody.
    r = staff.post(LEAD, {"without_brief": True}, format="json")
    code = r.json()["code"]
    assert first.get(ME).status_code == 200 and agents.live_lead().pk == old.pk
    assert staff.get(LEAD).json()["lead"]["id"] == old.pk
    # Bound: the previous lead ends in the same transaction, and its token says the handover.
    r = APIClient().post(EXCHANGE, {"code": code}, format="json", HTTP_X_JSW_CONVERSATION="conv-2")
    assert r.status_code == 201, r.json()
    new = AgentSession.objects.get(pk=r.json()["session"]["id"])
    gone = first.get(ME)
    assert gone.status_code == 401
    assert gone.json() == {"error": "lead-1's lead conversation was handed over to lead-2 (conversation conv-2): "
                                    "this conversation no longer acts as the lead"}
    old.refresh_from_db()
    assert (old.ended_how, old.revoked_by, old.away_on, new.previous_id) == ("handover", "handover to lead-2", False, old.pk)
    assert agents.live_lead().pk == new.pk
    view = staff.get(LEAD).json()
    assert (view["lead"]["id"], view["lead"]["previous"]) == (new.pk, {"id": old.pk, "label": "lead-1"})
    assert view["lead"]["away"]["boxes"]["merge"] is False  # the grant was the other conversation's
    past = view["past"][0]
    assert (past["id"], past["state"], past["ended_how"], past["next"]) == (
        old.pk, "handed_over", "handover", {"id": new.pk, "label": "lead-2"})
    assert past["exchanged_at"] and past["revoked_at"]
    types = [e.type for e in Event.objects.filter(type__startswith="agent.").order_by("id")]
    assert types[-4:] == ["agent.session_started", "agent.away_off", "agent.lead_handed_over", "agent.lead_seat_taken"]
    handed = Event.objects.get(type="agent.lead_handed_over")
    assert (handed.subject_id, handed.payload["to"], handed.payload["to_conversation"]) == (old.pk, "lead-2", "conv-2")
    assert staff.post(f"{SESSIONS}{old.pk}/revoke/", format="json").status_code == 409
    # A revoke ends the lead with no next one: the user plans alone again.
    r = staff.post(f"{SESSIONS}{new.pk}/revoke/", format="json")
    assert r.status_code == 200 and r.json()["session"]["ended_how"] == "revoked"
    assert agents.live_lead() is None and staff.get(LEAD).json()["lead"] is None
    assert Event.objects.filter(type="agent.lead_seat_taken").order_by("-id").first().payload["holder"] == "user"
    assert client("x", "conv-2").get(ME).status_code == 401


@pytest.mark.django_db
def test_the_lead_views_conversation_is_the_transcript_read_models(project, staff):  # noqa: F811
    from core.models import Conversation, ModelPrice

    _, lead = lead_for("conv-1")
    ModelPrice.objects.update_or_create(model="claude-opus-5-5", defaults={
        "input": 5, "cache_read": 0.5, "cache_write_5m": 6.25, "cache_write_1h": 10, "output": 25})
    first = Conversation.objects.create(
        project=project, provider="claude-code", session_id="conv-1", skill="jira-sdlc:lead", first_ts="2026-11-29T10:00",
        models_used=["claude-opus-5-5"], tokens_in=1_000_000, tokens_out=100_000, tokens_cache_read=2_000_000,
        tokens_cache_write=500_000)
    assert staff.get(LEAD).json()["lead"]["conversation"] == {"id": first.pk, "project": "app", "cost_usd": 13.5}
    # A second skill of the session whose tokens weren't measured: unmeasured is not zero.
    Conversation.objects.create(project=project, provider="claude-code", session_id="conv-1", skill="other",
                                first_ts="2026-11-29T11:00", models_used=["claude-opus-5-5"])
    assert staff.get(LEAD).json()["lead"]["conversation"] == {"id": first.pk, "project": "app", "cost_usd": None}


@pytest.mark.django_db
def test_the_lead_and_the_user_plan_together_with_no_seat_to_take(project, staff, monkeypatch):  # noqa: F811
    monkeypatch.setattr("core.backlog.plan", lambda req, by, profile=None, team=None, agent=None: req)  # the planning itself is tested apart
    monkeypatch.setattr("core.views.save_edits", lambda project, key, data, by: {"key": key, "by": by})
    lead, session = lead_for(label="lead-1")
    # The lead's plan writes, each recorded as the lead conversation's.
    made = lead.post("/api/v1/projects/app/backlog/items/", {"title": "Finding", "what": "w", "why": "y"}, format="json")
    item = made.json()["id"]
    r = lead.post(f"/api/v1/projects/app/backlog/items/{item}/triage/", format="json")
    assert (r.status_code, r.json()["status"]) == (200, "triaged")
    assert r.json()["history"][-1]["payload"]["by"] == "lead-1 for s"
    r = lead.post("/api/v1/projects/app/backlog/requests/", {"items": [item], "title": "R"}, format="json")
    assert (r.status_code, r.json()["by"]) == (201, "lead-1 for s")
    req = r.json()["id"]
    assert lead.patch(f"/api/v1/projects/app/backlog/requests/{req}/", {"title": "R2"}, format="json").status_code == 200
    assert lead.post(f"/api/v1/projects/app/backlog/requests/{req}/plan/", {}, format="json").status_code == 200
    r = lead.patch("/api/v1/projects/app/issues/APP-7/review/", {"summary": "x", "base": {}}, format="json")
    assert (r.status_code, r.json()) == (200, {"key": "APP-7", "by": "lead-1 for s"})
    # The user is never refused while their lead is live: the same actions, as themselves.
    theirs = staff.post("/api/v1/projects/app/backlog/items/", {"title": "Mine", "what": "w", "why": "y"}, format="json").json()["id"]
    assert staff.post(f"/api/v1/projects/app/backlog/items/{theirs}/triage/", format="json").status_code == 200
    r = staff.post("/api/v1/projects/app/backlog/requests/", {"items": [theirs], "title": "U"}, format="json")
    assert (r.status_code, r.json()["by"]) == (201, "s")
    assert staff.post(f"/api/v1/projects/app/backlog/requests/{r.json()['id']}/plan/", {}, format="json").status_code == 200
    assert staff.post(f"/api/v1/projects/app/backlog/requests/{req}/discard/", format="json").status_code != 403
    r = staff.patch("/api/v1/projects/app/issues/APP-7/review/", {"summary": "x", "base": {}}, format="json")
    assert (r.status_code, r.json()) == (200, {"key": "APP-7", "by": "s"})
    # A second lead is refused plan, with the reason: a manager, and a lead row that isn't the live conversation.
    manager, _ = token_for(label="mgr")
    r = client(manager).post(f"/api/v1/projects/app/backlog/items/{item}/reopen/", format="json")
    assert (r.status_code, r.json()) == (403, {"error": "mgr has no plan scope"})
    other, code = agents.create_lead({"without_brief": True}, user=admin())
    other.exchanged_at, other.conversation_id = timezone.now(), "conv-7"   # live, yet never bound through the seat
    assert refusal(Actor("agent", None, other), "plan") == (
        "lead-2 isn't the lead: the lead conversation is lead-1 (conversation conv-1)")
    agents.revoke(session, by="s")
    assert "there is none" in refusal(Actor("agent", None, other), "plan")
    assert staff.post("/api/v1/projects/app/backlog/items/", {"title": "Alone", "what": "w", "why": "y"}, format="json").status_code == 201


# --- away mode (JSW-55) ---------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_only_staff_set_away_mode_and_each_switch_is_an_event(staff):  # noqa: F811
    assert staff.put(AWAY, {"on": True}, format="json").json() == {
        "error": "no lead conversation is live: away mode is a live lead's"}
    lead, session = lead_for()
    r = lead.put(AWAY, {"on": True, "boxes": ["merge"]}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "lead-1 can't change settings: that is the user's"})
    view = staff.get(LEAD).json()
    assert [(b["box"], b["available"], b["risky"]) for b in view["boxes"]] == [
        ("merge", True, False), ("done", True, False), ("wipe", True, False), ("approve", True, False),
        ("answer", True, False), ("permission", True, True), ("land-story", True, False)]  # JSW-73: settable now
    assert view["lead"]["away"] == {"on": False, "until": None, "ended": False, "in_force": [], "set_by": "",
                                    "set_at": None, "boxes": dict.fromkeys(agents.AWAY_BOXES, False)}
    for body, reason in (({"on": "yes"}, "on must be"), ({"boxes": "merge"}, "boxes must be"),
                         ({"boxes": ["settings"]}, "unknown box settings"),
                         ({"on": True, "until": "soon"}, "ISO 8601"),
                         ({"on": True, "until": "2020-01-01T00:00:00Z"}, "in the past")):
        r = staff.put(AWAY, body, format="json")
        assert r.status_code == 400 and reason in r.json()["error"], body
    until = (timezone.now() + timedelta(hours=2)).isoformat()
    r = staff.put(AWAY, {"on": True, "boxes": ["merge", "answer"], "until": until}, format="json")
    assert r.status_code == 200, r.json()
    grant = r.json()["lead"]["away"]
    assert (grant["on"], grant["in_force"], grant["set_by"]) == (True, ["merge", "answer"], "s")
    assert lead.get(ME).json()["session"]["away"]["in_force"] == ["merge", "answer"]  # whoami carries it
    staff.put(AWAY, {"boxes": ["merge", "done"]}, format="json")
    staff.put(AWAY, {"on": False}, format="json")
    off = staff.get(LEAD).json()["lead"]["away"]
    assert (off["on"], off["until"], off["in_force"], off["boxes"]["done"]) == (False, None, [], True)
    events = [(e.type, e.payload) for e in Event.objects.filter(type__startswith="agent.away").order_by("id")]
    assert [t for t, _ in events] == ["agent.away_on", "agent.away_changed", "agent.away_off"]
    assert events[0][1]["boxes"] == ["merge", "answer"] and events[0][1]["by"] == "s"
    assert (events[1][1]["added"], events[1][1]["removed"]) == (["done"], ["answer"])


@pytest.mark.django_db
def test_away_mode_ends_by_itself_at_its_until(staff):  # noqa: F811
    lead, session = lead_for()
    away(True, ["merge"], (timezone.now() + timedelta(hours=1)).isoformat())
    actor = Actor("agent", None, AgentSession.objects.get(pk=session.pk))
    assert refusal(actor, "merge", "APP-1") == ""
    AgentSession.objects.filter(pk=session.pk).update(away_until=timezone.now() - timedelta(minutes=1))
    # Inert from that moment, before anything records it.
    reason = refusal(Actor("agent", None, AgentSession.objects.get(pk=session.pk)), "merge", "APP-1")
    assert "away mode ended at" in reason and '"Merge by policy" box is no longer in force' in reason
    assert not Event.objects.filter(type="agent.away_expired").exists()
    assert agents.expire_away() == 1 and agents.expire_away() == 0
    expired = Event.objects.get(type="agent.away_expired")
    assert (expired.subject_id, expired.payload["boxes"]) == (session.pk, ["merge"])
    grant = lead.get(ME).json()["session"]["away"]
    assert (grant["on"], grant["ended"], grant["in_force"], grant["boxes"]["merge"]) == (False, True, [], True)
    # Switched on again: no end unless one is given.
    again = staff.put(AWAY, {"on": True}, format="json").json()["lead"]["away"]
    assert (again["on"], again["until"], again["ended"], again["in_force"]) == (True, None, False, ["merge"])


@pytest.mark.django_db
def test_whoami_and_the_lead_view_show_a_grant_past_its_until_as_ended_and_the_liveness_job_records_it(staff):  # noqa: F811
    """JSW-68 (review 02, J-13): a GET only reads. Both show the grant ended without writing; the liveness job (each
    minute) switches it off, with its event."""
    import sys
    from pathlib import Path

    from dagster import build_op_context

    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))  # the repository root, where pipeline/ is
    from pipeline.sync import sweep_liveness_all

    lead, session = lead_for()
    away(True, ["merge"], (timezone.now() + timedelta(hours=1)).isoformat())
    AgentSession.objects.filter(pk=session.pk).update(away_until=timezone.now() - timedelta(minutes=1))
    mine = lead.get(ME).json()["session"]["away"]
    shown = staff.get(LEAD).json()["lead"]["away"]
    for grant in (mine, shown):
        assert (grant["on"], grant["ended"], grant["in_force"]) == (False, True, [])
    assert AgentSession.objects.get(pk=session.pk).away_on is True  # nothing written by either read
    assert not Event.objects.filter(type="agent.away_expired").exists()
    sweep_liveness_all(build_op_context())
    assert AgentSession.objects.get(pk=session.pk).away_on is False
    expired = Event.objects.get(type="agent.away_expired")
    assert (expired.subject_id, expired.payload["boxes"]) == (session.pk, ["merge"])
    assert lead.get(ME).json()["session"]["away"]["ended"] is True


def _lead_view_queries(staff, n: int) -> int:  # noqa: F811
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from core.models import LeadHandover

    for i in range(n):
        _, session = lead_for(f"conv-{i}")  # each one hands over to the next: a predecessor, with its brief
        for version in (1, 2):
            LeadHandover.objects.create(session=session, version=version, text=f"brief {i}.{version}", how="lead",
                                        by=session.label)
    with CaptureQueriesContext(connection) as seen:
        assert staff.get(LEAD).status_code == 200
    return len(seen.captured_queries)


@pytest.mark.django_db
@pytest.mark.parametrize("n", [2, 6])
def test_the_lead_views_queries_dont_grow_with_its_leads(staff, n):  # noqa: F811
    """JSW-68: measured (review 02 left them unmeasured). Each lead's brief, its predecessor's and the current
    instructions were read per row (3 queries a lead); now prefetched or read once."""
    assert _lead_view_queries(staff, n) == 14


@pytest.mark.django_db
@pytest.mark.parametrize("n", [2, 6])
def test_the_agents_pages_queries_dont_grow_with_its_leads(staff, n):  # noqa: F811
    """JSW-68: Settings → Agents shows each lead's start state too; it read it per lead (6 queries a lead)."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from core.models import LeadHandover

    for i in range(n):
        _, session = lead_for(f"conv-{i}")
        LeadHandover.objects.create(session=session, version=1, text=f"brief {i}", how="lead", by=session.label)
        token_for(label=f"m{i}")
    with CaptureQueriesContext(connection) as seen:
        assert staff.get("/api/v1/agent/sessions/").status_code == 200
    assert len(seen.captured_queries) == 7


@pytest.mark.django_db
def test_each_away_box_gates_its_action_and_names_itself(project):  # noqa: F811
    _, session = lead_for()
    lead = lambda: Actor("agent", None, AgentSession.objects.get(pk=session.pk))  # noqa: E731
    off = {"merge": 'lead-1 can\'t merge an issue\'s PR by policy: away mode is off, and that needs its "Merge by policy" box',
           "approve": 'lead-1 can\'t approve an issue: away mode is off, and that needs its "Approve an issue" box',
           "answer": 'lead-1 can\'t answer a run\'s question card as the lead: away mode is off, and that needs its '
                     '"Answer question cards" box',
           "permission": 'lead-1 can\'t answer a permission card: away mode is off, and that needs its '
                         '"Answer permission cards" box'}
    for scope, reason in off.items():
        assert refusal(lead(), scope, "APP-1", project).startswith(reason), scope
    for scope, title in (("done", "Done"), ("wipe", "Wipe")):
        assert refusal(lead(), scope, "APP-1", project) == (
            f"lead-1 can't {scope} APP-1: that needs the user's {scope} grant for it, or away mode's \"{title}\" box "
            "in force (the user's, in the Lead view)")
    # What the lead does with the user present needs no box.
    for scope in ("read", "run", "sync", "command", "plan", "relay"):
        assert refusal(lead(), scope, "APP-1", project) == "", scope
    # On, with one box ticked: that one only; the others name their own box.
    away(True, ["approve"])
    assert refusal(lead(), "approve", "APP-1", project) == ""
    assert refusal(lead(), "merge", "APP-1", project) == (
        "lead-1 can't merge an issue's PR by policy: away mode's \"Merge by policy\" box isn't ticked (the user's, in "
        "the Lead view)")
    away(True, list(agents.AWAY_BOXES))
    for scope in agents.AWAY_BOXES:
        assert refusal(lead(), scope, "APP-1", project) == "", scope
    # Never grantable, whatever the boxes say.
    for scope in ("land", "merge-screen", "grant", "settings"):
        assert refusal(lead(), scope, "APP-1", project) == f"lead-1 can't {USER_ONLY[scope]}: that is the user's"
    # The user's own grant for the issue still answers Done and wipe: an allow with the box off, a deny over the box.
    grants.set_grant(project, scope="wipe", level="issue", issue_key="APP-1", allow=False, by="s")
    assert refusal(lead(), "wipe", "APP-1", project) == (
        "lead-1 can't wipe APP-1: that needs the user's wipe grant for it")
    assert refusal(lead(), "wipe", "APP-2", project) == ""
    away(False)
    grants.set_grant(project, scope="done", level="issue", issue_key="APP-2", allow=True, by="s")
    assert refusal(lead(), "done", "APP-2", project) == ""
    # A manager's answer and merge are its scopes: the boxes are the lead's. Its approve stays the user's.
    _, manager = token_for(scopes=("read", "answer", "merge"), label="mgr")
    assert refusal(Actor("agent", None, manager), "answer", "APP-1") == ""
    assert refusal(Actor("agent", None, manager), "merge", "APP-1") == ""
    assert refusal(Actor("agent", None, manager), "approve", "APP-1") == "mgr can't approve an issue: that is the user's"


@pytest.mark.django_db
def test_the_lead_uses_a_box_through_the_api_and_each_use_is_an_event(project, instance, staff, monkeypatch):  # noqa: F811
    monkeypatch.setattr("core.views.approve", lambda project, key, by: ({"key": key, "by": by}, True))
    lead, session = lead_for()
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-7", status="running",
                             instance=instance, checkout_path=instance.worktree_path)
    answers = [{"id": "q1", "pick": ["Keep the old bases"]}, {"id": "q2", "pick": ["Kafka"]}]
    base = f"/api/v1/projects/app/runs/{run.pk}/asks"
    approve = "/api/v1/projects/app/issues/APP-7/review/approve/"

    def card(tool="AskUserQuestion", data=QUESTION):
        return asks.file_ask(run, {"tool_name": tool, "input": data})

    # The user present (away off): the lead is refused each, and relays the user's own answer to a question card.
    question, permission = card(), card("WebFetch", {"url": "https://example.com"})
    r = lead.post(f"{base}/{question.pk}/answer/", {"answers": answers}, format="json")
    assert r.status_code == 403 and '"Answer question cards" box' in r.json()["error"]
    r = lead.post(f"{base}/{permission.pk}/answer/", {"allow": True}, format="json")
    assert r.status_code == 403 and '"Answer permission cards" box' in r.json()["error"]
    r = lead.post(approve, format="json")
    assert r.status_code == 403 and '"Approve an issue" box' in r.json()["error"]
    r = lead.post("/api/v1/issues/APP-7/merge/", {}, format="json")
    assert r.status_code == 403 and '"Merge by policy" box' in r.json()["error"]
    r = lead.post(f"/api/v1/projects/app/instances/{instance.pk}/ops/", {"action": "wipe"}, format="json")
    assert r.status_code == 403 and "away mode's \"Wipe\" box" in r.json()["error"]
    assert not Event.objects.filter(type="agent.away_used").exists()
    r = lead.post(f"{base}/{question.pk}/answer/", {"answers": answers, "relayed": True}, format="json")
    assert r.status_code == 200, r.json()
    question.refresh_from_db()
    assert question.decided_by == "human:s (relayed by lead-1)"
    answered = Event.objects.filter(type="ask.answered", subject_id=question.pk).get()
    assert (answered.payload["by"], answered.payload["relayed"]) == ("s (relayed by lead-1)", True)
    # A permission card is never relayed: relayed is a question card's.
    r = lead.post(f"{base}/{permission.pk}/answer/", {"allow": True, "relayed": True}, format="json")
    assert r.status_code == 403

    # Away, the boxes ticked: each is allowed, recorded as the lead's, with its use as an event.
    away(True, ["answer", "permission", "approve"])
    question = card()
    r = lead.post(f"{base}/{question.pk}/answer/", {"answers": answers}, format="json")
    assert r.status_code == 200, r.json()
    question.refresh_from_db()
    assert question.decided_by == "lead-1 for s"
    r = lead.post(f"{base}/{permission.pk}/answer/", {"allow": True, "scope": "run"}, format="json")
    assert r.status_code == 400 and "an agent decides this call only" in r.json()["error"]
    r = lead.post(f"{base}/{permission.pk}/answer/", {"allow": False}, format="json")
    assert r.status_code == 200, r.json()
    permission.refresh_from_db()
    assert (permission.status, permission.decided_by) == ("denied", "lead-1 for s")
    assert permission.message.startswith("The lead denied this, for the human while they are away.")
    r = lead.post(approve, format="json")
    assert (r.status_code, r.json()) == (201, {"key": "APP-7", "by": "lead-1 for s"})
    used = [(e.payload["box"], e.payload["key"], e.payload["call"], e.payload["by"])
            for e in Event.objects.filter(type="agent.away_used").order_by("id")]
    assert used == [("answer", "APP-7", f"POST {base}/{question.pk}/answer/", "lead-1 for s"),
                    ("permission", "APP-7", f"POST {base}/{permission.pk}/answer/", "lead-1 for s"),
                    ("permission", "APP-7", f"POST {base}/{permission.pk}/answer/", "lead-1 for s"),
                    ("approve", "APP-7", f"POST {approve}", "lead-1 for s")]
    assert all(e.issue_key == "APP-7" for e in Event.objects.filter(type="agent.away_used"))
    # Merge: the box lets the lead ask; the project's setting ("You merge", the default) still decides.
    r = lead.post("/api/v1/issues/APP-7/merge/", {}, format="json")
    assert r.status_code == 403 and '"Merge by policy" box isn\'t ticked' in r.json()["error"]
    away(True, ["merge"])
    r = lead.post("/api/v1/issues/APP-7/merge/", {}, format="json")
    assert r.status_code == 409 and '"You merge"' in r.json()["error"]
    # A staff session's answer to a card is its own, as ever; a manager relays too.
    question = card()
    manager, _ = token_for(lane=["APP-7"], label="mgr")
    r = client(manager).post(f"{base}/{question.pk}/answer/", {"answers": answers, "relayed": True}, format="json")
    assert r.status_code == 200, r.json()
    question.refresh_from_db()
    assert question.decided_by == "human:s (relayed by mgr)"


@pytest.mark.django_db
def test_an_agents_backlog_item_names_it_and_its_role(project):  # noqa: F811
    """JSW-100 (D5): adding an item is the ``backlog`` scope, granted on purpose: a manager without it is refused, one
    whose start code ticked it adds, recorded as its session from the token (never the body); the lead holds it; a
    station never; editing stays staff's or the lead's."""
    plain, _ = token_for(label="manager-1")
    refused = client(plain).post("/api/v1/projects/app/backlog/items/", {"title": "Flaky test"}, format="json")
    assert (refused.status_code, refused.json()) == (403, {"error": "manager-1 has no backlog scope"})
    token, session = token_for(label="manager-2", scopes=("read", "backlog"))
    r = client(token).post("/api/v1/projects/app/backlog/items/",
                           {"title": "Flaky test", "added_by": {"kind": "staff"}}, format="json")
    assert r.status_code == 201, r.json()
    assert (r.json()["by"], r.json()["source"], r.json()["added_by_user"]) == ("manager-2 for s", "manager", "")
    assert r.json()["added_by"] == {"kind": "agent", "run": None, "session": {
        "id": session.pk, "label": "manager-2", "role": "manager", "name": "manager-2 for s", "conversation": None}}
    item = r.json()["id"]
    r = client(token).post(f"/api/v1/projects/app/backlog/items/{item}/triage/", format="json")
    assert (r.status_code, r.json()) == (403, {"error": "manager-2 has no plan scope"})
    r = client(token).patch(f"/api/v1/projects/app/backlog/items/{item}/", {"title": "x"}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "manager-2 for s adds and tags items; editing one is staff's or the lead's"})
    lead, lead_session = lead_for()
    assert "backlog" in lead_session.scopes
    r = lead.post("/api/v1/projects/app/backlog/items/", {"title": "The lead's"}, format="json")
    assert (r.status_code, r.json()["source"], r.json()["added_by"]["kind"]) == (201, "lead", "agent")
    assert r.json()["added_by"]["session"]["conversation"] == "conv-1"
    assert lead.patch(f"/api/v1/projects/app/backlog/items/{item}/", {"title": "Edited"}, format="json").json()[
        "title"] == "Edited"
    station, code = agents.create({"role": "station"}, user=admin())
    _, station_token = agents.exchange(code)
    r = client(station_token).post("/api/v1/projects/app/backlog/items/", {"title": "x"}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "station-1 is a station: it reads (read), never backlog"})
    r = client(station_token).patch(f"/api/v1/projects/app/backlog/items/{item}/", {"title": "x"}, format="json")
    assert r.status_code == 403 and "never backlog" in r.json()["error"]
