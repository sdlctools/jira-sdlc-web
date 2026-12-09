"""JSW-48: an issue's and a project's timeline, every recorded step read from the rows and the outbox."""

from datetime import timedelta

import pytest
from django.db import transaction
from django.utils import timezone
from rest_framework.test import APIClient

from core import liveness, timeline
from core.events import emit
from core.liveness import COPIED_LIVE
from core.models import (BacklogItem, BacklogRequest, Instance, JiraIssue, JiraStatusChange, Landing, Project,
                         MachineAnswer, Resolution, Run, RunAsk)

T0 = timezone.now() - timedelta(days=1)


@pytest.fixture
def project(tmp_path):
    return Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), jira_key="APP",
                                  jira_url="x.atlassian.net")


def _at(minutes):
    return T0 + timedelta(minutes=minutes)


def _run(project, kind, key="", *, at, **over):
    run = Run.objects.create(project=project, kind=kind, issue_key=key, status=over.pop("status", "done"), **over)
    Run.objects.filter(pk=run.pk).update(created=_at(at))  # auto_now_add: set after
    run.refresh_from_db()
    return run


def _created(model, row, at):
    model.objects.filter(pk=row.pk).update(created=_at(at))
    row.refresh_from_db()
    return row


def _get(path):
    return APIClient().get(path)


def _story(project):
    """JSW-44's issue as it was recorded: planned from the backlog, approved, built, reviewed (changes asked, then the
    fix, then approved), landed (its merges, the landing PR's review) and Done in Jira."""
    issue = JiraIssue.objects.create(project=project, key="APP-44", summary="Merge by policy", status="Done")
    item = _created(BacklogItem, BacklogItem.objects.create(project=project, title="Agents merge", by="admin",
                                                            status="planned", issue_keys=["APP-44"]), 0)
    req = _created(BacklogRequest, BacklogRequest.objects.create(project=project, title="Merge by policy", by="admin",
                                                                 status="planned", issue_keys=["APP-44"]), 1)
    plan = _run(project, "assigner", issue_keys=["APP-44"], requested_by="admin", cost_usd=1.5, at=2)
    with transaction.atomic():
        approved = emit("issue.approved", project, {"key": "APP-44", "by": "admin", "at": _at(3).isoformat()})
    approved.created = _at(3)
    approved.save(update_fields=["created"])
    build = _run(project, "executor", "APP-44", requested_by="manager-2 for admin", cost_usd=4.0,
                 pr_url="https://github.com/o/app/pull/4", at=10)
    asked = _run(project, "reviewer", "APP-44", requested_by="manager-2 for admin", cost_usd=1.0,
                 outcome="changes_requested", marker="CHANGES REQUESTED — the gate's row", at=20)
    fix = _run(project, "executor", "APP-44", requested_by="admin", cost_usd=5.5, revises=build, at=30)
    ok = _run(project, "reviewer", "APP-44", requested_by="admin", cost_usd=0.5, outcome="approved",
              marker="APPROVED — both PRs", at=40)
    landing = _created(Landing, Landing.objects.create(
        project=project, issue_key="APP-44", worktree_path="/w/APP-44", branch="feature/APP-44-x", status="done",
        requested_by="admin", merged=["https://github.com/o/app/pull/4"],
        steps=[{"step": "gate", "ok": True, "detail": "review: 1 open", "at": _at(50).isoformat()},
               {"step": "merge", "ok": True, "detail": "o/app#4 merged into development", "at": _at(51).isoformat()},
               {"step": "review", "ok": True, "detail": "reviewer run queued", "at": _at(52).isoformat()}]), 50)
    landing_review = _run(project, "reviewer", "APP-44", requested_by=f"landing {landing.pk}", outcome="approved",
                          marker="APPROVED — the landing PR", at=52)
    for at, before, after in ((9, "To Do", "In Progress"), (15, "In Progress", "In Review"),
                              (25, "In Review", "In Progress"), (35, "In Progress", "In Review"),
                              (55, "In Review", "Done")):
        JiraStatusChange.objects.create(issue=issue, at=_at(at).isoformat(), from_status=before, to_status=after)
    return {"item": item, "request": req, "plan": plan, "approved": approved, "build": build, "asked": asked,
            "fix": fix, "ok": ok, "landing": landing, "landing_review": landing_review}


@pytest.mark.django_db
def test_an_issue_reads_end_to_end_from_the_request_to_done(project):
    rows = _story(project)
    _run(project, "executor", "APP-45", at=12)  # another issue's run isn't this one's

    body = _get("/api/v1/issues/APP-44/timeline/?order=oldest&limit=100").json()

    steps = [(e["kind"], e["detail"].get("role") or e["detail"].get("to") or "") for e in body["results"]]
    assert steps == [
        ("backlog_item", ""), ("backlog_request", ""), ("run", "plan"), ("approved", ""),
        ("status", "In Progress"), ("run", "build"), ("status", "In Review"), ("run", "review"),
        ("status", "In Progress"), ("run", "build"), ("status", "In Review"), ("run", "review"),
        ("landing", ""), ("run", "landing_review"), ("status", "Done")]
    by_id = {e["id"]: e for e in body["results"]}
    review = by_id[f"run:{rows['asked'].pk}"]
    assert (review["detail"]["outcome"], review["detail"]["marker"]) == ("changes_requested",
                                                                         "CHANGES REQUESTED — the gate's row")
    assert review["groups"] == ["reviews"] and review["who"] == {"name": "manager-2 for admin", "kind": "agent"}
    assert review["station"] == "hub"
    # The fix is a revision: its own cost is its session's total less the run it resumed.
    fix = by_id[f"run:{rows['fix'].pk}"]
    assert (fix["detail"]["revises"], fix["cost_usd"], fix["detail"]["session_cost_usd"]) == (rows["build"].pk, 1.5, 5.5)
    landing = by_id[f"landing:{rows['landing'].pk}"]
    assert [s["step"] for s in landing["detail"]["steps"]] == ["gate", "merge", "review"]
    assert "review_run" not in landing["detail"] and landing["who"]["kind"] == "user"  # the run names its landing (JSW-88)
    lr = by_id[f"run:{rows['landing_review'].pk}"]
    assert lr["groups"] == ["reviews", "landings"] and lr["who"] == {"name": f"landing {rows['landing'].pk}",
                                                                     "kind": "app"}
    assert lr["detail"]["landing"] == rows["landing"].pk
    done = body["results"][-1]
    assert done["detail"] == {"from": "In Review", "to": "Done", "done": True} and done["who"] is None
    assert by_id[f"event:{rows['approved'].pk}"]["who"] == {"name": "admin", "kind": "user"}
    # The planning run is counted once, with the issues it made; the approval and the status steps ran nowhere.
    assert by_id[f"run:{rows['plan'].pk}"]["issue_keys"] == ["APP-44"]
    assert by_id[f"event:{rows['approved'].pk}"]["station"] is None
    assert (body["count"], body["issue"], body["stations"]) == (15, "APP-44", ["hub"])


@pytest.mark.django_db
def test_a_usage_limit_stop_and_its_resume_show_as_such_not_as_a_failure(project):
    resets = timezone.now() + timedelta(hours=2)
    stopped = _run(project, "executor", "APP-7", status="failed", outcome="limit_stopped", limit_window="five_hour",
                   limit_resets_at=resets, cost_usd=2.0, session_id="s", at=0)
    resume = _run(project, "executor", "APP-7", status="queued", revises=stopped, limit_resume=True, not_before=resets,
                  session_id="s", at=5)

    results = _get("/api/v1/issues/APP-7/timeline/?order=oldest").json()["results"]

    first, second = (e["detail"] for e in results)
    assert (first["interrupted"], first["status"], first["limit"]["window"]) == ("limit", "failed", "five_hour")
    assert results[0]["groups"] == ["runs", "stops"]
    assert (second["revises"], second["limit_resume"], second["interrupted"]) == (stopped.pk, True, "")
    assert second["not_before"] is not None and results[1]["groups"] == ["runs", "stops"]
    assert resume.pk == results[1]["source"]["id"]


@pytest.mark.django_db
def test_the_live_run_shows_its_activity_quiet_and_waiting_on_you(project, settings):
    settings.JSW_RUN_QUIET_MIN = 10
    activity = {"at": _at(0).isoformat(), "tool": "Bash: Run the suite", "turns": 12, "context": None, "cost_usd": None}
    _run(project, "executor", "APP-8", status="running", started=timezone.now() - timedelta(minutes=40),
                 last_line_at=timezone.now() - timedelta(minutes=25), activity=activity, at=0)
    asking = _run(project, "reviewer", "APP-9", status="running", started=timezone.now() - timedelta(minutes=40),
                  last_line_at=timezone.now() - timedelta(minutes=25), at=0)
    RunAsk.objects.create(setup_run=asking, kind="question")

    q = _get("/api/v1/issues/APP-8/timeline/").json()["results"][0]
    a = _get("/api/v1/issues/APP-9/timeline/").json()["results"][0]

    assert (q["detail"]["quiet_min"], q["detail"]["waiting"]) == (25, 0)
    # Unmeasured is unknown, never 0: the context and the cost so far stay null, and the run's own cost too.
    assert q["detail"]["activity"] == activity and q["cost_usd"] is None
    assert (a["detail"]["quiet_min"], a["detail"]["waiting"]) == (None, 1)


@pytest.mark.django_db
def test_an_unknown_cost_is_null_never_zero(project):
    before = _run(project, "executor", "APP-3", at=0)  # its cost was never read
    _run(project, "executor", "APP-3", revises=before, cost_usd=3.0, at=5)
    costs = [e["cost_usd"] for e in _get("/api/v1/issues/APP-3/timeline/?order=oldest").json()["results"]]
    assert costs == [None, None]


@pytest.mark.django_db
def test_interruptions_a_pause_its_resolution_and_the_wipe_are_recorded_steps(project):
    _run(project, "executor", "APP-5", status="failed", error="lost: no heartbeat for 10 min", at=0)
    _run(project, "executor", "APP-5", status="cancelled", error="cancelled by admin", at=1)
    _run(project, "executor", "APP-5", status="failed", error=COPIED_LIVE, at=2)
    resolver = _run(project, "executor", "APP-5", note="mode=resolve-conflicts\nThe app paused APP-5", at=3)
    review = _run(project, "reviewer", "APP-5", note="mode=resolution-review\n…", requested_by="resolution 1", at=4)
    res = Resolution.objects.create(project=project, issue_key="APP-5", worktree_path="/w/APP-5", status="approved",
                                    by="agent", started_by="admin", conflict="conflicts with origin/development in .",
                                    resolver_run=resolver, review_run=review)
    _created(Resolution, res, 3)
    now = timezone.now()
    Instance.objects.create(project=project, worktree_path="/w/APP-5", issue_key="APP-5", n=4, state="wiped",
                            checked_at=now, retired_at=now, retired_by="admin")
    Instance.objects.create(project=project, worktree_path="/w/APP-5", issue_key="APP-5", n=5, state="running",
                            checked_at=now)
    MachineAnswer.objects.create(project=project, issue_key="APP-5", kind="single", state="conflict", known="conflict",
                                 known_reason="conflicts in web: a.py", read_at=now)  # the pause is the machine's

    results = _get("/api/v1/issues/APP-5/timeline/?order=oldest").json()["results"]

    runs = [e for e in results if e["kind"] == "run"]
    assert [e["detail"]["interrupted"] for e in runs] == ["lost", "cancelled", "copied", "", ""]
    assert runs[1]["detail"]["cancelled_by"] == "admin"
    assert [e["detail"]["role"] for e in runs[3:]] == ["resolve", "resolution_review"]
    assert runs[3]["detail"]["resolution"] == res.pk and runs[3]["groups"] == ["runs", "pauses"]
    resolution = next(e for e in results if e["kind"] == "resolution")
    assert (resolution["detail"]["status"], resolution["who"]["name"]) == ("approved", "admin")
    kinds = [e["kind"] for e in results if e["kind"] in ("wiped", "paused")]
    assert sorted(kinds) == ["paused", "wiped"]
    wiped = next(e for e in results if e["kind"] == "wiped")
    assert wiped["who"] == {"name": "admin", "kind": "user"} and wiped["groups"] == ["worktree"]


@pytest.mark.django_db
def test_the_project_timeline_filters_by_issue_kind_and_station_and_pages(project):
    _story(project)
    _run(project, "executor", "APP-45", requested_by="admin", at=60)

    newest = _get("/api/v1/projects/app/timeline/?limit=5").json()
    assert newest["count"] == 16 and len(newest["results"]) == 5 and newest["next"] is not None
    assert newest["results"][0]["issue_keys"] == ["APP-45"]  # newest first
    assert newest["issues"] == ["APP-44", "APP-45"] and newest["stations"] == ["hub"]
    second = APIClient().get(newest["next"]).json()
    assert len(second["results"]) == 5 and second["results"][0]["id"] not in {e["id"] for e in newest["results"]}

    only = _get("/api/v1/projects/app/timeline/?issue=APP-45").json()
    assert [e["issue_keys"] for e in only["results"]] == [["APP-45"]]
    reviews = _get("/api/v1/projects/app/timeline/?kinds=reviews").json()["results"]
    assert [e["detail"]["role"] for e in reviews] == ["landing_review", "review", "review"]
    landings = _get("/api/v1/projects/app/timeline/?kinds=landings,stops").json()["results"]
    assert {e["kind"] for e in landings} == {"landing", "run"}
    assert _get("/api/v1/projects/app/timeline/?station=hub").json()["count"] == 8  # the runs and the landing
    assert _get("/api/v1/projects/app/timeline/?station=pc2").json()["count"] == 0


@pytest.mark.django_db
def test_a_bad_filter_is_a_400_and_an_unknown_issue_a_404(project):
    assert _get("/api/v1/projects/app/timeline/?kinds=nope").status_code == 400
    assert _get("/api/v1/projects/app/timeline/?order=sideways").json() == {"order": "must be newest or oldest"}
    assert _get("/api/v1/issues/ZZZ-1/timeline/").status_code == 404
    assert _get("/api/v1/issues/APP-1/timeline/").json()["count"] == 0  # its project is known by the prefix


def test_the_station_is_the_hub_for_the_hubs_own_rows():
    assert timeline.station_of(object()) == "hub"


@pytest.mark.django_db
def test_a_run_another_station_ran_is_on_the_timeline_with_its_station(project):
    """JSW-46: a station's run, from its read-only copy: its station, its id there, its cost, the link to it."""
    from core.models import Station, StationRun, copy_writer

    _run(project, "executor", "APP-45", requested_by="admin", at=60)
    pc2 = Station.objects.create(name="pc2", url="http://10.0.0.3:8590", paired_at=_at(0), web_url="http://10.0.0.3:8790")
    with copy_writer():
        StationRun.objects.create(station=pc2, origin_id=12, project=project, project_slug="app", kind="reviewer",
                                  issue_key="APP-45", status="done", outcome="approved", requested_by="executor",
                                  own_cost_usd=0.9, cost_usd=0.9, created=_at(70), finished=_at(80), copied_at=_at(80))
    shown = _get("/api/v1/issues/APP-45/timeline/?order=oldest").json()
    assert [(e["station"], e["detail"]["kind"]) for e in shown["results"]] == [("hub", "executor"), ("pc2", "reviewer")]
    copy = shown["results"][1]
    assert (copy["detail"]["station_run"], copy["detail"]["role"], copy["cost_usd"], copy["groups"]) == (
        "pc2:12", "review", 0.9, ["reviews"])
    assert copy["detail"]["link"] == "http://10.0.0.3:8790/issues/APP-45" and copy["source"]["type"] == "StationRun"
    assert shown["stations"] == ["hub", "pc2"]
    assert _get("/api/v1/projects/app/timeline/?station=pc2").json()["count"] == 1


@pytest.mark.django_db
def test_a_qa_run_another_station_ran_is_qa_on_the_timeline_as_the_hubs_own(project):
    """JSW-51 x JSW-46: a station's copied QA run takes QA's role (not a review's), as the hub's own QA run does."""
    from core.models import Station, StationRun, copy_writer

    _run(project, "qa", "APP-45", requested_by="run 7", at=60)
    pc2 = Station.objects.create(name="pc2", url="http://10.0.0.3:8590", paired_at=_at(0), web_url="http://10.0.0.3:8790")
    with copy_writer():
        StationRun.objects.create(station=pc2, origin_id=13, project=project, project_slug="app", kind="qa",
                                  issue_key="APP-45", status="done", outcome="qa_passed", requested_by="run 12",
                                  created=_at(70), finished=_at(80), copied_at=_at(80))
    shown = _get("/api/v1/issues/APP-45/timeline/?order=oldest").json()["results"]
    assert [(e["station"], e["detail"]["kind"], e["detail"]["role"], e["groups"]) for e in shown] == [
        ("hub", "qa", "qa", ["reviews"]), ("pc2", "qa", "qa", ["reviews"])]
    assert shown[1]["detail"]["outcome"] == "qa_passed" and shown[1]["who"]["kind"] == "app"


@pytest.mark.parametrize("name,kind", [("admin", "user"), ("manager-2 for admin", "agent"), ("landing 10", "app"),
                                       ("resolution 3", "app"), ("grant 2", "app"), ("", "unknown"), ("liveness", "app")])
def test_who_names_an_agent_the_app_or_a_user(name, kind):
    assert timeline.who(name) == {"name": name, "kind": kind}


@pytest.mark.django_db
def test_a_run_and_a_landing_lost_while_queued_show_as_lost_under_stops(project):
    """core.liveness finishes a queued row that never started, or that Dagster stopped holding, with a reason that
    isn't "lost: …": the timeline asks liveness (``was_lost``), never the text."""
    old = timezone.now() - liveness.QUEUED_LOST_AFTER - timedelta(minutes=1)
    never = _run(project, "executor", "APP-6", status="queued", at=0)
    Run.objects.filter(pk=never.pk).update(created=old)
    dropped = Landing.objects.create(project=project, issue_key="APP-6", worktree_path="/w/APP-6", branch="feature/APP-6-x",
                                     status="queued", requested_by="admin", dagster_seen_at=old)
    gone = _run(project, "reviewer", "APP-6", status="running", started=old, heartbeat_at=old, at=1)
    assert set(liveness.expire(project.runs.all())) == {never.pk, gone.pk}
    assert set(liveness.expire(project.landings.all())) == {dropped.pk}
    never.refresh_from_db()
    dropped.refresh_from_db()
    assert never.error.startswith(liveness.NEVER_STARTED) and dropped.error.startswith(liveness.NOT_HELD)

    stops = _get("/api/v1/issues/APP-6/timeline/?kinds=stops").json()["results"]

    by_id = {e["id"]: e for e in stops}
    assert set(by_id) == {f"run:{never.pk}", f"run:{gone.pk}", f"landing:{dropped.pk}"}
    assert by_id[f"run:{never.pk}"]["detail"]["interrupted"] == "lost"
    assert by_id[f"run:{gone.pk}"]["detail"]["interrupted"] == "lost"
    assert by_id[f"landing:{dropped.pk}"]["detail"]["lost"] is True
    assert by_id[f"landing:{dropped.pk}"]["groups"] == ["landings", "stops"]


@pytest.mark.django_db
def test_liveness_says_what_it_finished_as_lost_and_nothing_else():
    def row(status, error):
        return Run(status=status, error=error)

    for reason in ("lost: no heartbeat for 45 s (its Dagster run died?)", "never started within 10 min (is Dagster running?)",
                   "Dagster hasn't held it for 10 min (its run ended before it started, or Dagster stopped)"):
        assert liveness.was_lost(row("failed", reason))
    assert not liveness.was_lost(row("failed", "boom"))
    assert not liveness.was_lost(row("cancelled", "lost: no heartbeat for 45 s"))  # a cancel stays a cancel
    assert not liveness.was_lost(row("done", ""))
