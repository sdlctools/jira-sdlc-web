"""Teams (JSW-61, ``core.teams``): a station's teams, its default, a request's team chosen at Plan it and switched
after, the resolution a run's profile goes through, and the migration from a project's role defaults."""

import pytest
from rest_framework.test import APIClient

from core import backlog, setup_runs
from core.issue_work import issue_work
from core.models import BacklogRequest, Event, JiraIssue, Run, Team, WorkerProfile
from core.profiles import update_profile
from core.setup_runs import queue_executor, queue_revision
from core.station_sync import copy_fields
from core.teams import TeamRefused, change_request_team, create_team, request_of, resolve, update_team
from core.tests.test_backlog import triaged
from core.tests.test_executor_runs import instance  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

TEAMS = "/api/v1/teams/"
REQUESTS = "/api/v1/projects/app/backlog/requests/"


def seeded(name: str) -> WorkerProfile:
    return WorkerProfile.objects.get(name=name)


def team(name: str, default: bool = False, **roles) -> Team:
    return create_team({"name": name, "default": default, "roles": {r: seeded(p).pk for r, p in roles.items()}}, by="s")


def planned(project, keys, team_=None) -> BacklogRequest:  # noqa: F811
    """A request planned into ``keys``, with ``team_``."""
    return BacklogRequest.objects.create(project=project, title="R", by="s", status="planned", issue_keys=keys,
                                         team=team_)


# --- resolution -----------------------------------------------------------------------------------


@pytest.mark.django_db
def test_resolution_the_requests_team_then_the_stations_default_then_the_built_in(project):  # noqa: F811
    assert resolve(project, "executor", issue_key="APP-7") == (None, "opus", "high", "built-in")
    assert resolve(project, "reviewer") == (None, "sonnet", "high", "built-in")
    assert resolve(project, "qa") == (None, "sonnet", "", "built-in")
    assert resolve(project, "survey") == (None, "", "", "")  # no role: the CLI's default, no team
    station = team("station", default=True, executor="fable-high")
    assert resolve(project, "executor", issue_key="APP-7") == (seeded("fable-high"), "claude-fable-5-2", "high", "station")
    assert resolve(project, "reviewer", issue_key="APP-7") == (None, "sonnet", "high", "station")  # unset: built-in
    own = team("own", executor="opus-high", reviewer="sonnet-high")
    planned(project, ["APP-7"], own)
    assert resolve(project, "executor", issue_key="APP-7")[::3] == (seeded("opus-high"), "own")
    assert resolve(project, "reviewer", issue_key="APP-7")[::3] == (seeded("sonnet-high"), "own")
    assert resolve(project, "executor", issue_key="APP-8")[3] == "station"  # not the request's issue
    # A sub-task takes its parent's request's team.
    JiraIssue.objects.create(project=project, key="APP-9", summary="sub", status="To Do", parent_key="APP-7")
    assert resolve(project, "executor", issue_key="APP-9")[3] == "own"
    # A request with no team: the station's default.
    planned(project, ["APP-20"])
    assert resolve(project, "executor", issue_key="APP-20")[3] == "station"
    update_team(station, {"default": False}, by="s")
    assert resolve(project, "executor", issue_key="APP-20")[3] == "built-in"
    assert station.pk  # kept


@pytest.mark.django_db
def test_a_run_records_its_team_and_the_picked_profile_and_the_revision_win(project, instance, fake_claude,  # noqa: F811
                                                                              monkeypatch):
    monkeypatch.setattr(setup_runs, "after_run", lambda run: None)
    own = team("own", executor="opus-high")
    planned(project, ["APP-7"], own)
    run = queue_executor(instance, by="s")
    assert (run.profile, run.model, run.effort, run.team) == (seeded("opus-high"), "claude-opus-5-5", "high", "own")
    assert setup_runs.payload(run)["team"] == "own"
    assert Event.objects.get(type="run.queued").payload["team"] == "own"
    Run.objects.all().delete()
    picked = queue_executor(instance, by="s", profile=seeded("fable-medium"))  # the run's own pick wins, no team
    assert (picked.profile, picked.team) == (seeded("fable-medium"), "")
    monkeypatch.setenv("FAKE_CLAUDE", "executor")
    setup_runs.run_setup(picked.pk)
    picked.refresh_from_db()
    update_team(own, {"roles": {"executor": seeded("sonnet-high").pk}}, by="s")
    revision = queue_revision(picked, by="s", note="again")  # a revision keeps its run's
    assert (revision.profile, revision.team) == (seeded("fable-medium"), "")


# --- a request's team -----------------------------------------------------------------------------


@pytest.mark.django_db
def test_plan_stores_the_team_chosen_else_the_stations_default(project, staff):  # noqa: F811
    default = team("station", default=True, assigner="fable-high")
    other = team("other", assigner="opus-high")
    req = backlog.make_request(project, [i.pk for i in triaged(project)], title="R", by="s")
    got = staff.post(f"{REQUESTS}{req.pk}/plan/", {"team": other.pk}, format="json").json()
    assert got["team"] == {"id": other.pk, "name": "other"} and got["team_changes"] == []
    run = Run.objects.get(pk=got["run"])
    assert (run.profile, run.team) == (seeded("opus-high"), "other")
    assert Event.objects.get(type="backlog_request.planning").payload["team"] == "other"
    Run.objects.all().delete()
    req2 = backlog.make_request(project, [i.pk for i in triaged(project)], title="R2", by="s")
    got = staff.post(f"{REQUESTS}{req2.pk}/plan/", {}, format="json").json()  # none named: the station's default
    assert got["team"]["name"] == "station" and Run.objects.get(pk=got["run"]).team == "station"
    assert default.pk
    req3 = backlog.make_request(project, [i.pk for i in triaged(project)], title="R3", by="s")
    bad = staff.post(f"{REQUESTS}{req3.pk}/plan/", {"team": 999}, format="json")
    assert bad.status_code == 400 and "no team 999" in bad.json()["error"]
    assert BacklogRequest.objects.get(pk=req3.pk).status == "draft"


@pytest.mark.django_db
def test_a_team_switch_applies_to_runs_not_yet_queued_and_is_recorded(project, instance, staff):  # noqa: F811
    first = team("first", executor="opus-high", reviewer="opus-high")
    second = team("second", executor="fable-medium", reviewer="sonnet-high")
    req = planned(project, ["APP-7"], first)
    queued = queue_executor(instance, by="s")
    assert queued.team == "first"
    # A draft has no team to switch; a planned one does, through the API, with plan's rights.
    draft = backlog.make_request(project, [i.pk for i in triaged(project)], title="D", by="s")
    assert staff.post(f"{REQUESTS}{draft.pk}/team/", {"team": second.pk}, format="json").status_code == 409
    assert APIClient().post(f"{REQUESTS}{req.pk}/team/", {"team": second.pk}, format="json").status_code in (401, 403)
    assert staff.post(f"{REQUESTS}{req.pk}/team/", {"team": 999}, format="json").status_code == 400
    switched = staff.post(f"{REQUESTS}{req.pk}/team/", {"team": second.pk}, format="json")
    assert switched.status_code == 200 and switched.json()["team"] == {"id": second.pk, "name": "second"}
    change = switched.json()["team_changes"]
    assert [(c["by"], c["from"], c["to"]) for c in change] == [("s", "first", "second")] and change[0]["at"]
    # The queued run keeps its profile; the next one takes the new team's.
    queued.refresh_from_db()
    assert (queued.profile, queued.team) == (seeded("opus-high"), "first")
    Run.objects.filter(pk=queued.pk).update(status="done")
    review = queue_executor(instance, by="s", kind="reviewer")
    assert (review.profile, review.team) == (seeded("sonnet-high"), "second")
    # The same team again changes nothing.
    change_request_team(req, second, by="s")
    assert Event.objects.filter(type="backlog_request.team_changed").count() == 1
    # The issue view shows the request, its team and the switch.
    shown = issue_work("APP-7")["request"]
    assert (shown["id"], shown["team"]["name"], shown["team_changes"][0]["to"]) == (req.pk, "second", "second")
    assert issue_work("APP-7")["runs"]["executor"][0]["team"] == "first"


@pytest.mark.django_db
def test_request_of_finds_the_newest_live_request_naming_the_issue(project):  # noqa: F811
    assert request_of(project, "APP-7") is None
    old = planned(project, ["APP-7"])
    assert request_of(project, "APP-7") == old
    BacklogRequest.objects.create(project=project, title="F", by="s", status="failed", issue_keys=["APP-7"])
    assert request_of(project, "APP-7") == old  # a failed request decides nothing


# --- the teams themselves -------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_teams_api_lists_creates_edits_and_moves_the_default(staff):  # noqa: F811
    anon = APIClient()
    empty = anon.get(TEAMS).json()
    # JSW-62: the fifth seat, a job's manager.
    assert (empty["teams"], empty["default"], empty["roles"]) == ([], None, ["assigner", "executor", "reviewer", "qa",
                                                                           "manager"])
    assert empty["builtin"] == {"assigner": {"model": "opus", "effort": "high"},
                                "executor": {"model": "opus", "effort": "high"},
                                "reviewer": {"model": "sonnet", "effort": "high"}, "qa": {"model": "sonnet", "effort": ""},
                                "manager": {"model": "opus", "effort": "high"}}
    assert anon.post(TEAMS, {"name": "x"}, format="json").status_code in (401, 403)
    made = staff.post(TEAMS, {"name": "alpha", "default": True, "roles": {"executor": seeded("opus-high").pk}},
                      format="json")
    assert made.status_code == 201
    alpha = made.json()
    assert (alpha["default"], alpha["roles"]["executor"]["name"], alpha["roles"]["qa"]) == (True, "opus-high", None)
    beta = staff.post(TEAMS, {"name": "beta"}, format="json").json()
    moved = staff.patch(f"{TEAMS}{beta['id']}/", {"default": True, "roles": {"qa": seeded("sonnet-high").pk}},
                        format="json")
    assert moved.status_code == 200 and moved.json()["default"] is True
    listed = anon.get(TEAMS).json()
    assert listed["default"] == beta["id"] and [t["name"] for t in listed["teams"] if t["default"]] == ["beta"]
    assert staff.patch(f"{TEAMS}{beta['id']}/", {"default": False}, format="json").json()["default"] is False
    assert anon.get(TEAMS).json()["default"] is None
    renamed = staff.patch(f"{TEAMS}{alpha['id']}/", {"name": "gamma", "roles": {"executor": None}}, format="json").json()
    assert (renamed["name"], renamed["roles"]["executor"]) == ("gamma", None)
    assert [(e.type, e.payload.get("team"), e.payload.get("from")) for e in
            Event.objects.filter(type="team.default_set").order_by("id")] == [
        ("team.default_set", "alpha", None), ("team.default_set", "beta", "alpha"), ("team.default_set", None, "beta")]
    assert Event.objects.filter(type="team.created").count() == 2
    assert Event.objects.filter(type="team.updated").last().payload["changed"] == ["executor", "name"]
    assert Team.objects.filter(is_default=True).count() == 0


@pytest.mark.django_db
def test_teams_are_checked(staff):  # noqa: F811
    team("alpha")
    update_profile(seeded("fable-high"), {"retired": True}, by="s")
    for data, field in (({"name": "Alpha"}, "name"), ({"name": "alpha"}, "name"), ({"name": "built-in"}, "name"),
                        ({}, "name"), ({"name": "b", "roles": {"deployer": seeded("opus-high").pk}}, "roles"),
                        ({"name": "b", "roles": {"qa": seeded("fable-high").pk}}, "roles"),
                        ({"name": "b", "roles": {"qa": 999}}, "roles"), ({"name": "b", "roles": []}, "roles"),
                        ({"name": "b", "default": "yes"}, "default"), ({"name": "b", "colour": "red"}, "body")):
        with pytest.raises(TeamRefused) as refused:
            create_team(data, by="s")
        assert field in refused.value.fields, data
    bad = staff.post(TEAMS, {"name": "b", "roles": {"qa": seeded("fable-high").pk}}, format="json")
    assert bad.status_code == 400 and "fable-high is retired" in bad.json()["fields"]["roles"]


@pytest.mark.django_db
def test_retiring_a_profile_a_team_holds_is_refused_through_the_api(staff):  # noqa: F811
    team("alpha", reviewer="sonnet-high")
    refused = staff.patch(f"/api/v1/profiles/{seeded('sonnet-high').pk}/", {"retired": True}, format="json")
    assert refused.status_code == 400 and "in team(s) alpha" in refused.json()["error"]
    assert not seeded("sonnet-high").retired


def test_a_stations_copied_run_keeps_its_team_by_name():
    assert copy_fields({"team": "own", "status": "done"}, "app")["team"] == "own"
    assert copy_fields({"status": "done"}, "app")["team"] == ""  # a station from before teams


# --- the migration --------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_the_migration_turns_each_projects_role_defaults_into_a_team():
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    before, after = [("core", "0042_lead_brief_on_the_line")], [("core", "0043_teams")]
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    executor.migrate(before)
    try:
        old = executor.loader.project_state(before).apps
        Project, Profile = old.get_model("core", "Project"), old.get_model("core", "WorkerProfile")
        ProjectProfile, QaSetting = old.get_model("core", "ProjectProfile"), old.get_model("core", "QaSetting")
        Request = old.get_model("core", "BacklogRequest")
        opus = Profile.objects.create(name="m-opus", model="opus", effort="high")
        sonnet = Profile.objects.create(name="m-sonnet", model="sonnet")
        haiku = Profile.objects.create(name="m-haiku", model="haiku")
        gone = Profile.objects.create(name="m-gone", model="x", retired=True)
        QaSetting.objects.update_or_create(pk=1, defaults={"enabled": True, "profile": haiku})
        app = Project.objects.create(slug="App_One", name="A", repo_path="/a", jira_key="APP")
        web = Project.objects.create(slug="web", name="W", repo_path="/w", jira_key="WEB")
        bare = Project.objects.create(slug="bare", name="B", repo_path="/b", jira_key="BAR")
        only = Project.objects.create(slug="only-landing", name="L", repo_path="/l", jira_key="LAN")
        ProjectProfile.objects.create(project=app, role="executor", profile=opus)
        ProjectProfile.objects.create(project=app, role="landing", profile=sonnet)  # dropped
        ProjectProfile.objects.create(project=web, role="reviewer", profile=sonnet)
        ProjectProfile.objects.create(project=web, role="qa", profile=opus)
        ProjectProfile.objects.create(project=web, role="assigner", profile=gone)  # retired: passed over already
        ProjectProfile.objects.create(project=only, role="manager", profile=sonnet)
        for project in (app, web, bare):
            Request.objects.create(project=project, title="R", by="s", status="planned")

        executor = MigrationExecutor(connection)
        executor.migrate(after)
        new = executor.loader.project_state(after).apps
        Team, Request = new.get_model("core", "Team"), new.get_model("core", "BacklogRequest")
        teams = {t.name: t for t in Team.objects.all()}
        assert set(teams) == {"app_one", "web"}  # a project with nothing a run read gets none
        assert (teams["app_one"].executor_id, teams["app_one"].assigner_id, teams["app_one"].reviewer_id,
                teams["app_one"].qa_id) == (opus.pk, None, None, haiku.pk)  # its QA: the station's QA profile
        assert (teams["web"].reviewer_id, teams["web"].qa_id, teams["web"].assigner_id) == (sonnet.pk, opus.pk, None)
        assert not any(t.is_default for t in teams.values())  # the user picks the station's default
        assert {r.project.slug: (r.team.name if r.team_id else None) for r in Request.objects.select_related("team")} == {
            "App_One": "app_one", "web": "web", "bare": None}
    finally:
        MigrationExecutor(connection).migrate(leaves)
