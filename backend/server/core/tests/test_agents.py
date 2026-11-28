"""JSW-41: agents' identity: start codes, tokens, roles, scopes, lanes, the lead seat, one actor model."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient

from core import agents, asks, backlog, grants
from core.actors import GRANTED, SCOPES, USER_ONLY, Actor, refusal
from core.models import AgentSession, Event, Run
from core.tests.test_asks import QUESTION
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

SESSIONS = "/api/v1/agent/sessions/"
EXCHANGE = "/api/v1/agent/exchange/"
SEAT = "/api/v1/agent/lead-seat/"


def admin() -> User:
    return User.objects.get_or_create(username="s", defaults={"is_staff": True})[0]


def token_for(role="manager", *, lane=None, scopes=("read", "run", "answer"), label="") -> tuple[str, AgentSession]:
    session, code = agents.create({"role": role, "lane": lane or [], "scopes": list(scopes), "label": label},
                                  user=admin())
    session, token = agents.exchange(code)
    return token, session


def client(token: str) -> APIClient:
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return api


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
    assert code not in str(listed) and listed["seat"]["holder"] == "user"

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
                         ({"role": "manager", "scopes": ["plan"]}, "plan is the lead seat's"),
                         ({"role": "manager", "scopes": ["approve"]}, "unknown scope approve"),
                         ({"role": "lead", "lane": ["APP-1"]}, "a lead has no lane"),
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
    token, _ = token_for(scopes=SCOPES[:-2] + ("merge",))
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
    for scope in ("answer", "sync", "command", "merge"):
        assert refusal(agent, scope, "APP-1") == f"manager-1 has no {scope} scope"
    assert refusal(agent, "plan") == "manager-1 has no plan scope"
    _, every = token_for(scopes=[s for s in SCOPES if s != "plan"], label="all")
    full = Actor("agent", None, every)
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
    """An assigner's questions steer the plan: ``plan``, so the lead seat's holder only. An onboarding run's are the
    user's. Neither run has an issue, which must never pass as "any issue" for a manager with no lane."""
    answers = [{"id": "q1", "pick": ["Keep the old bases"]}, {"id": "q2", "pick": ["Kafka"]}]
    assigner = Run.objects.create(project=project, kind="assigner", status="running")
    survey = Run.objects.create(project=project, kind="survey", status="running")

    def card(run):
        ask = asks.file_ask(run, {"tool_name": "AskUserQuestion", "input": QUESTION})
        return f"/api/v1/projects/app/runs/{run.pk}/asks/{ask.pk}/answer/"

    free, _ = token_for(scopes=("read", "run", "answer"), label="m-free")
    lead, _ = token_for("lead", scopes=("read", "answer", "plan"), label="lead-1")
    assigner_card, survey_card = card(assigner), card(survey)
    r = client(free).post(assigner_card, {"answers": answers}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "m-free has no plan scope"})
    r = client(lead).post(assigner_card, {"answers": answers}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "the lead seat is the user's"})
    for token, name in ((free, "m-free"), (lead, "lead-1")):
        r = client(token).post(survey_card, {"answers": answers}, format="json")
        assert (r.status_code, r.json()) == (403, {"error": f"{name} can't change settings: that is the user's"})
    # The seat's holder answers the assigner's card; the onboarding card stays the user's, who answers it.
    assert client(lead).post(SEAT, format="json").status_code == 200
    r = client(lead).post(assigner_card, {"answers": answers}, format="json")
    assert r.status_code == 200, r.json()
    assert client(lead).post(survey_card, {"answers": answers}, format="json").status_code == 403
    assert staff.post(survey_card, {"answers": answers}, format="json").status_code == 200


@pytest.mark.django_db
def test_staff_edit_an_issue_under_review_while_an_agent_holds_the_seat(project, staff, monkeypatch):  # noqa: F811
    """An issue's review edit isn't planning for a staff session; an agent still needs plan and the seat."""
    monkeypatch.setattr("core.views.save_edits", lambda project, key, data, by: {"key": key, "by": by})
    url = "/api/v1/projects/app/issues/APP-7/review/"
    lead, _ = token_for("lead", scopes=("read", "plan"), label="lead-1")
    manager, _ = token_for(label="mgr")
    assert client(lead).patch(url, {"summary": "x", "base": {}}, format="json").json() == {
        "error": "the lead seat is the user's"}
    assert client(manager).patch(url, {"summary": "x", "base": {}}, format="json").json() == {
        "error": "mgr has no plan scope"}
    assert client(lead).post(SEAT, format="json").status_code == 200
    r = staff.patch(url, {"summary": "x", "base": {}}, format="json")
    assert (r.status_code, r.json()) == (200, {"key": "APP-7", "by": "s"})
    r = client(lead).patch(url, {"summary": "x", "base": {}}, format="json")
    assert (r.status_code, r.json()) == (200, {"key": "APP-7", "by": "lead-1 for s"})


@pytest.mark.django_db
def test_a_lead_plans_a_request_only_while_it_holds_the_seat(project, staff, monkeypatch):  # noqa: F811
    monkeypatch.setattr("core.backlog.plan", lambda req, by, profile=None: req)  # the planning itself is tested apart
    item = backlog.triage(backlog.add(project, {"title": "Finding", "what": "w", "why": "y"}, by="s"), by="s")
    req = backlog.make_request(project, [item.pk], title="R", by="s")
    plan = f"/api/v1/projects/app/backlog/requests/{req.pk}/plan/"
    token, lead = token_for("lead", scopes=("read", "plan"), label="lead-1")
    api = client(token)
    assert api.post(plan, {}, format="json").json() == {"error": "the lead seat is the user's"}
    assert api.get(SEAT).json()["holder"] == "user"

    r = api.post(SEAT, format="json")
    assert r.json()["holder"] == "agent" and r.json()["label"] == "lead-1"
    assert api.post(plan, {}, format="json").status_code == 200
    # The user's own lead action is refused until they take the seat back.
    r = staff.post(plan, {}, format="json")
    assert (r.status_code, r.json()["error"]) == (403, "the lead seat is lead-1's: take it back on Settings → Agents")
    assert staff.post(f"/api/v1/projects/app/backlog/items/{item.pk}/reopen/", format="json").status_code != 403
    assert staff.post(SEAT, format="json").json()["holder"] == "user"
    assert api.post(plan, {}, format="json").json() == {"error": "the lead seat is the user's"}
    assert staff.post(plan, {}, format="json").status_code == 200
    # A revoked holder's seat is the user's again.
    api.post(SEAT, format="json")
    agents.revoke(lead, by="s")
    assert agents.seat_holder() is None
    # A manager can't take the seat, nor a lead without plan; a lead without the seat acts as a manager with no lane.
    manager_token, _ = token_for(label="mgr")
    assert client(manager_token).post(SEAT, format="json").status_code == 403
    no_plan, _ = token_for("lead", scopes=("read", "run"), label="lead-3")
    r = client(no_plan).post(SEAT, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "lead-3 has no plan scope: the seat is for planning"})
    assert agents.seat_holder() is None
    other_token, other = token_for("lead", scopes=("read", "run", "plan"), label="lead-2")
    assert refusal(Actor("agent", None, other), "run", "ANY-1") == ""
    assert "seat" in refusal(Actor("agent", None, other), "plan")


@pytest.mark.django_db
def test_an_agents_backlog_item_names_it_and_its_role(project):  # noqa: F811
    token, _ = token_for(label="manager-2")
    r = client(token).post("/api/v1/projects/app/backlog/items/", {"title": "Flaky test"}, format="json")
    assert r.status_code == 201, r.json()
    assert (r.json()["by"], r.json()["source"], r.json()["added_by_user"]) == ("manager-2 for s", "manager", "")
    item = r.json()["id"]
    r = client(token).post(f"/api/v1/projects/app/backlog/items/{item}/triage/", format="json")
    assert (r.status_code, r.json()) == (403, {"error": "manager-2 has no plan scope"})
