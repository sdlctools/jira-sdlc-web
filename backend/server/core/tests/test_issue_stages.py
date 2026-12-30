"""JSW-57: an issue's stages, derived on each read from what the app records (runs, events, landings, resolutions, the
story machine's kept answer, QA's state, Jira's status), over each path the issue view shows."""

import os
from datetime import timedelta

import pytest
from django.db import transaction
from django.utils import timezone
from rest_framework.test import APIClient

from core import grants
from core.events import emit
from core.issue_work import issue_work
from core.models import (Instance, JiraIssue, JiraStatusChange, Landing, Project, QaSetting, Resolution, Run, RunAsk,
                         StationRun)
from core.tests import claude_files

T0 = timezone.now() - timedelta(days=1)
KEY = "APP-7"
PR = "https://github.com/o/app/pull/4"
MEMBER_PR = "https://github.com/o/web/pull/314"
LANDING_PR = "https://github.com/o/ws/pull/50"


def _at(minutes):
    return T0 + timedelta(minutes=minutes)


@pytest.fixture
def project(tmp_path):
    return Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), jira_key="APP",
                                  jira_url="x.atlassian.net")


@pytest.fixture
def members(tmp_path):
    return Project.objects.create(slug="ws", name="Workspace", repo_path=str(tmp_path), jira_key="APP",
                                  jira_url="x.atlassian.net", kind="submodules", members=["web"])


def _run(project, kind, *, at, key=KEY, **over):
    run = Run.objects.create(project=project, kind=kind, issue_key=key if kind != "assigner" else "",
                             issue_keys=[key] if kind == "assigner" else [], status=over.pop("status", "done"), **over)
    finished = over.get("finished", _at(at + 1) if run.status in ("done", "failed", "cancelled") else None)
    Run.objects.filter(pk=run.pk).update(created=_at(at), finished=finished)
    run.refresh_from_db()
    return run


def _approve(project, at, by="admin"):
    with transaction.atomic():
        event = emit("issue.approved", project, {"key": KEY, "by": by, "at": _at(at).isoformat()})
    event.created = _at(at)
    event.save(update_fields=["created"])


def _instance(project, **over):
    return Instance.objects.create(project=project, worktree_path=f"/w/{KEY}", branch=f"feature/{KEY}-x", issue_key=KEY,
                                   n=7, state="running", checked_at=timezone.now(), **over)


def _machine(instance, state, at, reason=""):
    """The story machine's kept answer for the issue (``repos.sh next``, JSW-93: the stages read it, where they read
    ``repos.sh gate`` before), read at ``at``. ``last``: ``merging`` with the member PR merged and the workspace's
    landing PR left (the machine's repo rows say so)."""
    from core.models import MachineAnswer

    repos = []
    if state == "last":
        state = "merging"
        repos = [{"repo": ".", "slug": "o/ws", "pr": 50, "state": "OPEN"},
                 {"repo": "web", "slug": "o/web", "pr": 314, "state": "MERGED"}]
    known = {"known": state, "known_reason": reason} if state != "unknown" else {}
    MachineAnswer.objects.update_or_create(project=instance.project, issue_key=instance.issue_key, defaults={
        "kind": "single", "state": state, **known, "answer": {"state": state, "reason": reason, "repos": repos},
        "read_at": _at(at)})
    instance.refresh_from_db()


def _landing(project, at, **over):
    landing = Landing.objects.create(project=project, issue_key=KEY, worktree_path=f"/w/{KEY}",
                                     branch=f"feature/{KEY}-x", status=over.pop("status", "done"),
                                     requested_by=over.pop("requested_by", "admin"), **over)
    Landing.objects.filter(pk=landing.pk).update(created=_at(at), finished=_at(at + 2))
    landing.refresh_from_db()
    return landing


def _stages(key=KEY):
    return {s["id"]: s for s in issue_work(key)["stages"]}


def _order(key=KEY):
    return [(s["id"], s["state"]) for s in issue_work(key)["stages"]]


def _built_and_approved(project, *, pr=PR):
    """Planned, approved, built (its PR), reviewed and approved."""
    JiraIssue.objects.create(project=project, key=KEY, summary="A change", status="In Review")
    _run(project, "assigner", at=0, requested_by="admin")
    _approve(project, 2)
    build = _run(project, "executor", at=10, requested_by="admin", pr_url=pr,
                 prs=[{"url": pr, "slug": pr.split("/")[3] + "/" + pr.split("/")[4], "number": int(pr.rsplit("/", 1)[1])}])
    review = _run(project, "reviewer", at=20, requested_by="manager-2 for admin", outcome="approved",
                  marker="APPROVED — the PR")
    return build, review


# --- single repo -------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_planned_issue_waits_for_its_approval(project):
    JiraIssue.objects.create(project=project, key=KEY, summary="A change", status="To Do")
    plan = _run(project, "assigner", at=0, requested_by="admin")

    assert _order() == [("planned", "done"), ("approved", "now"), ("executor", "next"), ("qa", "skipped"),
                        ("reviewer", "next"), ("pr_merged", "next"), ("done", "next")]
    stages = _stages()
    assert stages["planned"]["run"]["id"] == plan.pk and stages["planned"]["who"] == {"name": "admin", "kind": "user"}
    assert stages["approved"]["action"] == "approve"
    assert stages["qa"]["reason"] == "qa_off"  # QA is off by default: skipped, and why
    assert stages["executor"]["action"] == "" and stages["done"]["action"] == ""  # only the now stage acts


@pytest.mark.django_db
def test_the_stages_are_part_of_the_issue_work_read(project):
    _built_and_approved(project)
    body = APIClient().get(f"/api/v1/issues/{KEY}/work/").json()
    assert [s["id"] for s in body["stages"]][:3] == ["planned", "approved", "executor"]
    assert set(body["stages"][0]) >= {"id", "state", "tone", "at", "who", "count", "run", "landing", "prs", "doing",
                                      "action", "ask", "station", "reason", "note"}


@pytest.mark.django_db
def test_a_running_executor_is_now_and_names_its_card(project):
    JiraIssue.objects.create(project=project, key=KEY, summary="A change", status="In Progress")
    _run(project, "assigner", at=0)
    _approve(project, 2)
    build = _run(project, "executor", at=10, status="running", started=_at(10))
    ask = RunAsk.objects.create(setup_run=build, kind="question", status="pending")

    stages = _stages()
    assert stages["executor"]["state"] == "now"
    assert stages["executor"]["doing"] == "running" and stages["executor"]["run"]["role"] == "build"
    assert stages["executor"]["action"] == "answer" and stages["executor"]["ask"] == ask.pk
    assert stages["reviewer"]["state"] == "next"


@pytest.mark.django_db
def test_changes_requested_make_the_revision_next_then_the_approval_counts_both_runs(project):
    JiraIssue.objects.create(project=project, key=KEY, summary="A change", status="In Review")
    _run(project, "assigner", at=0)
    _approve(project, 2)
    _run(project, "executor", at=10, pr_url=PR)
    asked = _run(project, "reviewer", at=20, outcome="changes_requested", marker="CHANGES REQUESTED — the gate's row")

    stages = _stages()
    assert stages["executor"]["state"] == "now" and stages["executor"]["action"] == "revise"
    assert stages["executor"]["note"] == "CHANGES REQUESTED — the gate's row"
    assert stages["executor"]["run"]["id"] == asked.pk  # the verdict it revises
    assert stages["reviewer"]["state"] == "next" and stages["reviewer"]["count"] == 1

    _run(project, "executor", at=30, pr_url=PR)
    ok = _run(project, "reviewer", at=40, outcome="approved", marker="APPROVED — fixed", requested_by="admin")
    stages = _stages()
    assert stages["executor"]["state"] == "done" and stages["executor"]["count"] == 2
    assert stages["reviewer"]["state"] == "done" and stages["reviewer"]["count"] == 2
    assert stages["reviewer"]["run"]["id"] == ok.pk and stages["reviewer"]["who"]["name"] == "admin"
    assert stages["pr_merged"]["state"] == "now" and stages["pr_merged"]["action"] == "merge"
    assert [p["number"] for p in stages["pr_merged"]["prs"]] == [4]


@pytest.mark.django_db
def test_an_executor_run_after_the_approval_needs_the_reviewer_again(project):
    _built_and_approved(project)
    _run(project, "executor", at=30)
    stages = _stages()
    assert stages["reviewer"]["state"] == "now" and stages["reviewer"]["action"] == "start"
    assert stages["pr_merged"]["state"] == "next"


@pytest.mark.django_db
def test_a_stop_waits_to_go_on_and_only_a_failure_is_red(project):
    JiraIssue.objects.create(project=project, key=KEY, summary="A change", status="In Progress")
    _run(project, "assigner", at=0)
    _approve(project, 2)
    ran = {"session_id": "s1", "pid": 4_194_304}  # its process ran, and is gone
    _run(project, "executor", at=10, status="failed", outcome="limit_stopped", error="usage limit", limit_window="five_hour",
         limit_resets_at=_at(90), **ran)
    stage = _stages()["executor"]
    assert (stage["state"], stage["tone"], stage["action"], stage["note"]) == ("now", "", "resume", "")
    assert stage["stopped"] == {"why": "limit", "by": "", "resets_at": _at(90)}  # JSW-177, backlog 1119

    _run(project, "executor", at=12, status="cancelled", error="cancelled by ada", **ran)
    stage = _stages()["executor"]
    assert (stage["state"], stage["tone"], stage["action"], stage["note"]) == ("now", "", "continue", "")
    assert stage["stopped"] == {"why": "cancelled", "by": "ada", "resets_at": None}

    _run(project, "executor", at=15, status="failed", outcome="context_limit", error="reached its context limit", **ran)
    stages = _stages()  # no failure: the next round is the user's to start
    assert (stages["executor"]["state"], stages["executor"]["tone"], stages["executor"]["action"]) == ("now", "", "start")
    assert stages["executor"]["note"] == "reached its context limit"

    _run(project, "executor", at=20, status="failed", error="claude exited 1", **ran)
    stages = _stages()
    assert stages["executor"]["action"] == "start" and stages["executor"]["note"] == "claude exited 1"
    assert (stages["executor"]["tone"], stages["executor"]["stopped"], stages["executor"]["count"]) == ("failed", None, 4)


@pytest.mark.django_db
@pytest.mark.parametrize("stop", [{"status": "cancelled", "error": "cancelled by ada"},
                                  {"status": "failed", "outcome": "limit_stopped", "error": "usage limit"}], ids=["cancelled", "limit"])
@pytest.mark.parametrize(("gone", "action"), [("conversation", "start"), ("worktree", ""), ("worktree, a new one", "start"), ("", "goes on")])
def test_the_step_line_offers_to_go_on_only_where_the_rule_does(project, tmp_path, stop, gone, action):
    """JSW-177: never "Continue it" over a page that says why it can't."""
    JiraIssue.objects.create(project=project, key=KEY, summary="A change", status="In Progress")
    _run(project, "assigner", at=0)
    _approve(project, 2)
    row = {"project": project, "worktree_path": str(tmp_path / KEY), "branch": f"feature/{KEY}-x", "issue_key": KEY, "n": 7,
           "state": "stopped", "checked_at": timezone.now()}
    instance = Instance.objects.create(**row)
    os.makedirs(instance.worktree_path)
    run = _run(project, "executor", at=10, instance=instance, checkout_path=instance.worktree_path, session_id="s1", pid=4_194_304, **stop)
    claude_files.conversation(instance.worktree_path, "another" if gone == "conversation" else "s1")
    if gone.startswith("worktree"):
        Instance.objects.filter(pk=instance.pk).update(state="wiped", retired_at=_at(20))
        if "new" in gone:
            Instance.objects.create(**row)
    stage = _stages()["executor"]
    assert stage["action"] == {"goes on": "continue" if stop["status"] == "cancelled" else "resume"}.get(action, action)
    assert stage["run"]["id"] == run.pk and stage["stopped"] is not None and stage["tone"] == ""


@pytest.mark.django_db
def test_nothing_is_offered_while_a_cancelled_runs_process_still_ends(project):
    JiraIssue.objects.create(project=project, key=KEY, summary="A change", status="In Progress")
    _run(project, "assigner", at=0)
    _approve(project, 2)
    run = _run(project, "executor", at=10, status="cancelled", error="cancelled by ada", session_id="s1", pid=4_194_304)
    Run.objects.filter(pk=run.pk).update(finished=None, heartbeat_at=timezone.now())
    stage = _stages()["executor"]
    assert (stage["action"], stage["stopped"]["by"]) == ("", "ada")


@pytest.mark.django_db
def test_a_continuation_that_never_started_leaves_its_stage_where_it_stood(project):
    """JSW-177: cancelled in the queue, or its start failed. The run before it is what the stage shows."""
    JiraIssue.objects.create(project=project, key=KEY, summary="A change", status="In Progress")
    _run(project, "assigner", at=0)
    _approve(project, 2)
    built = _run(project, "executor", at=10, session_id="s1", pid=4_194_304)
    for at, status in ((12, "cancelled"), (13, "failed")):
        _run(project, "executor", at=at, status=status, error="cancelled by ada", revises=built)
    stages = _stages()
    assert (stages["executor"]["state"], stages["executor"]["run"]["id"], stages["executor"]["count"]) == ("done", built.pk, 1)
    # The first of all has none before it: it is shown, and started again, never continued.
    only = _run(project, "reviewer", at=20, status="cancelled", error="cancelled by ada")
    stage = _stages()["reviewer"]
    assert (stage["run"]["id"], stage["action"], stage["stopped"]["by"], stage["tone"]) == (only.pk, "start", "ada", "")


@pytest.mark.django_db
def test_a_landing_merges_the_pr_and_jira_done_ends_it(project):
    build, _ = _built_and_approved(project)
    instance = _instance(project)
    landing = _landing(project, 30, merged=[PR],
                       steps=[{"step": "merge", "ok": True, "detail": "o/app#4 merged into development",
                               "at": _at(31).isoformat()}])
    _machine(instance, "merged", 32)

    stages = _stages()
    assert stages["pr_merged"]["state"] == "done" and stages["pr_merged"]["landing"] == landing.pk
    assert stages["pr_merged"]["who"] == {"name": "admin", "kind": "user"}
    assert stages["done"]["state"] == "now" and stages["done"]["action"] == "done"

    issue = JiraIssue.objects.get(key=KEY)
    issue.status = "Done"
    issue.save()
    JiraStatusChange.objects.create(issue=issue, at=_at(40).isoformat(), from_status="In Review", to_status="Done")
    stages = _stages()
    assert stages["done"]["state"] == "done" and stages["done"]["at"] == _at(40)
    assert all(s["state"] != "now" for s in stages.values())


@pytest.mark.django_db
def test_a_live_landing_is_the_now_stage(project):
    _built_and_approved(project)
    landing = _landing(project, 30, status="running")
    stages = _stages()
    assert stages["pr_merged"]["state"] == "now" and stages["pr_merged"]["doing"] == "landing"
    assert stages["pr_merged"]["landing"] == landing.pk


@pytest.mark.django_db
def test_merged_outside_the_app_is_done_by_nobody_recorded(project):
    _built_and_approved(project)
    instance = _instance(project)
    _machine(instance, "merged", 30)
    Instance.objects.filter(pk=instance.pk).update(merged_outside_at=_at(30))

    stages = _stages()
    assert stages["pr_merged"]["state"] == "done" and stages["pr_merged"]["reason"] == "outside"
    assert stages["pr_merged"]["who"] is None and stages["pr_merged"]["at"] == _at(30)


@pytest.mark.django_db
def test_a_machine_read_before_the_latest_executor_run_is_about_earlier_work(project):
    _built_and_approved(project)
    instance = _instance(project)
    _machine(instance, "merged", 15)  # read before the reviewer, but after the executor: it still counts
    assert _stages()["pr_merged"]["state"] == "done"
    _run(project, "executor", at=30)
    assert _stages()["pr_merged"]["state"] == "next"


@pytest.mark.django_db
def test_done_in_jira_leaves_what_the_app_never_recorded_unknown(project):
    JiraIssue.objects.create(project=project, key=KEY, summary="Done by hand", status="Done")
    _run(project, "executor", at=10)
    stages = _stages()
    assert stages["planned"]["state"] == "unknown" and stages["approved"]["state"] == "unknown"
    assert stages["reviewer"]["state"] == "unknown" and stages["reviewer"]["reason"] == "not_recorded"
    assert stages["pr_merged"]["state"] == "unknown" and stages["done"]["state"] == "done"


# --- QA ------------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_qa_none_is_skipped_with_the_executors_reason(project):
    grants.set_grant(project, scope="qa", level="project", allow=True, value="reported", by="s")
    build, _ = _built_and_approved(project)
    Run.objects.filter(pk=build.pk).update(qa={"state": "none", "reason": "backend only"})
    stages = _stages()
    assert (stages["qa"]["state"], stages["qa"]["reason"], stages["qa"]["note"]) == ("skipped", "qa_none", "backend only")


@pytest.mark.django_db
def test_qa_with_no_browser_on_this_station_is_skipped(project):
    grants.set_grant(project, scope="qa", level="project", allow=True, value="reported", by="s")
    build, _ = _built_and_approved(project)
    Run.objects.filter(pk=build.pk).update(qa={"state": "no_browser", "plan": "docs/qa/APP-7.md", "station": "pc2"})
    stages = _stages()
    assert (stages["qa"]["reason"], stages["qa"]["note"]) == ("qa_no_browser", "pc2")


@pytest.mark.django_db
def test_a_qa_run_is_its_stage_and_a_failure_holds_only_when_required(project):
    grants.set_grant(project, scope="qa", level="project", allow=True, value="reported", by="s")
    QaSetting.objects.update_or_create(pk=1, defaults={"enabled": True})
    JiraIssue.objects.create(project=project, key=KEY, summary="A change", status="In Review")
    _run(project, "assigner", at=0)
    _approve(project, 2)
    build = _run(project, "executor", at=10, qa={"state": "queued", "plan": "docs/qa/APP-7.md"})
    qa = _run(project, "qa", at=12, status="running", started=_at(12), requested_by=f"run {build.pk}")
    stages = _stages()
    assert stages["qa"]["state"] == "now" and stages["qa"]["run"]["id"] == qa.pk
    assert stages["reviewer"]["state"] == "next"

    Run.objects.filter(pk=qa.pk).update(status="done", outcome="qa_passed", marker="QA PASSED 4/4", finished=_at(14))
    stages = _stages()
    assert stages["qa"]["state"] == "done" and stages["qa"]["who"] == {"name": f"run {build.pk}", "kind": "app"}
    assert stages["reviewer"]["state"] == "now"

    Run.objects.filter(pk=qa.pk).update(outcome="qa_failed", marker="QA FAILED 1/4: the badge")
    stages = _stages()
    assert (stages["qa"]["state"], stages["qa"]["tone"]) == ("done", "warning")  # reported: the reviewer goes on
    assert stages["reviewer"]["state"] == "now"

    grants.set_grant(project, scope="qa", level="issue", issue_key=KEY, allow=True, value="required", by="s")
    stages = _stages()
    assert (stages["qa"]["state"], stages["qa"]["tone"], stages["qa"]["action"]) == ("now", "failed", "qa")
    assert stages["reviewer"]["state"] == "next"


# --- members -------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_members_land_in_three_stages(members):
    _built_and_approved(members, pr=MEMBER_PR)
    instance = _instance(members)
    assert [s["id"] for s in issue_work(KEY)["stages"]][5:] == ["member_prs", "landing_review", "landing_pr", "done"]
    assert _stages()["member_prs"]["state"] == "now" and _stages()["member_prs"]["action"] == "merge"

    # The landing merged the member PR, then its reviewer run stopped: the machine reads landing.
    landing = _landing(members, 30, status="failed", merged=[MEMBER_PR], error="the reviewer couldn't start",
                       steps=[{"step": "merge", "ok": True, "detail": "o/web#314 merged into development",
                               "at": _at(31).isoformat()}])
    _machine(instance, "landing", 32)
    stages = _stages()
    assert stages["member_prs"]["state"] == "done" and stages["member_prs"]["landing"] == landing.pk
    assert [p["number"] for p in stages["member_prs"]["prs"]] == [314] and stages["member_prs"]["at"] == _at(31)  # parsed: every stage time is a datetime
    assert stages["landing_review"]["state"] == "now" and stages["landing_review"]["action"] == "merge"
    assert stages["landing_review"]["tone"] == "failed"
    assert stages["landing_pr"]["state"] == "next"

    # The user's Merge again: a landing whose reviewer opened the landing PR and approved it.
    landing2 = _landing(members, 40, status="failed", error="o/ws#50: not mergeable")
    _run(members, "reviewer", at=41, requested_by=f"landing {landing2.pk}", outcome="approved",
         marker="APPROVED — the landing PR", pr_url=LANDING_PR)
    _machine(instance, "last", 45)
    stages = _stages()
    assert stages["landing_review"]["state"] == "done" and stages["landing_review"]["count"] == 1
    assert stages["landing_pr"]["state"] == "now" and stages["landing_pr"]["action"] == "merge"
    assert [p["number"] for p in stages["landing_pr"]["prs"]] == [50]
    assert stages["reviewer"]["count"] == 1  # the landing's review is its own stage, not the reviewer's

    _landing(members, 50, merged=[LANDING_PR], requested_by="manager-2 for admin",
             steps=[{"step": "merge", "ok": True, "detail": "o/ws#50 merged into development", "at": _at(51).isoformat()}])
    _machine(instance, "merged", 52)
    stages = _stages()
    assert stages["landing_pr"]["state"] == "done" and [p["number"] for p in stages["landing_pr"]["prs"]] == [50]
    assert stages["landing_pr"]["who"] == {"name": "manager-2 for admin", "kind": "agent"}
    assert stages["member_prs"]["landing"] == landing.pk  # still the landing that merged the member PR
    assert stages["done"]["state"] == "now"


# --- a merge-conflict pause --------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_conflict_is_its_own_stage_where_it_paused_the_flow_then_done(members):
    _built_and_approved(members, pr=MEMBER_PR)
    instance = _instance(members)
    _machine(instance, "conflict", 30, reason="conflicts with origin/development in web: a.py")

    order = _order()
    assert order[5] == ("resolution", "now")  # after the approval, before the merge
    stages = _stages()
    assert stages["resolution"]["action"] == "resolve" and "a.py" in stages["resolution"]["note"]
    assert stages["member_prs"]["state"] == "next"  # paused: nothing merges

    resolver = _run(members, "executor", at=31, status="running", started=_at(31),
                    note="mode=resolve-conflicts\nresolve it", requested_by="admin")
    res = Resolution.objects.create(project=members, instance=instance, issue_key=KEY, worktree_path=f"/w/{KEY}",
                                    status="resolving", by="agent", started_by="admin", resolver_run=resolver)
    Resolution.objects.filter(pk=res.pk).update(created=_at(31))
    stages = _stages()
    assert stages["resolution"]["state"] == "now" and stages["resolution"]["doing"] == "running"
    assert stages["resolution"]["run"]["id"] == resolver.pk and stages["resolution"]["run"]["role"] == "resolve"
    assert stages["executor"]["count"] == 1  # the resolver is the resolution's, not the executor's

    Run.objects.filter(pk=resolver.pk).update(status="done", outcome="resolved", finished=_at(35))
    review = _run(members, "reviewer", at=36, note="mode=resolution-review\n", requested_by=f"resolution {res.pk}",
                  outcome="approved", marker="APPROVED — the resolution")
    Resolution.objects.filter(pk=res.pk).update(status="approved", review_run=review, finished=_at(38))
    _machine(instance, "in-review", 39)
    order = _order()
    assert order[5] == ("resolution", "done") and order[6] == ("member_prs", "now")
    stages = _stages()
    assert stages["resolution"]["run"]["id"] == review.pk and stages["resolution"]["who"]["name"] == "admin"
    assert stages["reviewer"]["count"] == 1  # the resolution review isn't the reviewer stage's


# --- another station's run ---------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_stations_waiting_run_says_answer_there(project):
    from core.models import Station, copy_writer

    JiraIssue.objects.create(project=project, key=KEY, summary="A change", status="In Progress")
    _run(project, "assigner", at=0)
    _approve(project, 2)
    station = Station.objects.create(name="pc2", url="http://10.0.0.2:8590", paired_at=timezone.now())
    with copy_writer():
        StationRun.objects.create(station=station, origin_id=12, project=project, project_slug="app", kind="executor",
                                  status="running", issue_key=KEY, waiting=1, created=_at(10),
                                  copied_at=timezone.now())
    stages = _stages()
    assert stages["executor"]["state"] == "now" and stages["executor"]["station"] == "pc2"
    assert stages["executor"]["action"] == "station" and stages["executor"]["run"]["id"] == 12


# --- after the review (run 239) ----------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_resolved_conflict_then_a_merging_landing_reads_through_the_api(members):
    """A landing step's time is an ISO string on the row: parsed, it places the resolution among the stages instead of
    failing the whole read (TypeError comparing it with a datetime)."""
    _built_and_approved(members, pr=MEMBER_PR)
    instance = _instance(members)
    res = Resolution.objects.create(project=members, instance=instance, issue_key=KEY, worktree_path=f"/w/{KEY}",
                                    status="approved", by="hand", started_by="admin", finished=_at(28))
    Resolution.objects.filter(pk=res.pk).update(created=_at(25))
    landing = _landing(members, 30, merged=[MEMBER_PR],
                       steps=[{"step": "merge", "ok": True, "detail": "o/web#314 merged into development",
                               "at": _at(31).isoformat()}])
    _machine(instance, "landing", 32)

    response = APIClient().get(f"/api/v1/issues/{KEY}/work/")
    assert response.status_code == 200
    stages = response.json()["stages"]
    assert [s["id"] for s in stages][4:7] == ["reviewer", "resolution", "member_prs"]  # where it paused the flow
    by_id = {s["id"]: s for s in stages}
    assert by_id["resolution"]["state"] == "done"
    assert by_id["member_prs"]["state"] == "done" and by_id["member_prs"]["landing"] == landing.pk
    assert by_id["member_prs"]["at"].startswith(_at(31).isoformat()[:19])


@pytest.mark.django_db
def test_a_step_time_that_cant_be_read_falls_back_to_the_landing_never_guessed(project):
    _built_and_approved(project)
    instance = _instance(project)
    landing = _landing(project, 30, merged=[PR], steps=[{"step": "merge", "ok": True, "detail": "o/app#4 merged",
                                                         "at": "not a time"}])
    _machine(instance, "merged", 33)
    stage = _stages()["pr_merged"]
    assert stage["state"] == "done" and stage["landing"] == landing.pk and stage["at"] == _at(32)  # its finish


@pytest.mark.django_db
def test_an_issue_merged_with_no_reviewer_run_recorded_isnt_asked_to_start_one(project):
    """Merged outside the app with no reviewer run the app knows of: the reviewer is not recorded, never "start the
    reviewer" on merged work; Jira's Done is what is left to do."""
    JiraIssue.objects.create(project=project, key=KEY, summary="Merged by hand", status="In Review")
    _run(project, "assigner", at=0)
    _approve(project, 2)
    _run(project, "executor", at=10, pr_url=PR)
    instance = _instance(project)
    _machine(instance, "merged", 20)
    Instance.objects.filter(pk=instance.pk).update(merged_outside_at=_at(20))

    stages = _stages()
    assert (stages["reviewer"]["state"], stages["reviewer"]["reason"], stages["reviewer"]["action"]) == \
        ("unknown", "not_recorded", "")
    assert stages["pr_merged"]["state"] == "done" and stages["pr_merged"]["reason"] == "outside"
    assert (stages["done"]["state"], stages["done"]["action"]) == ("now", "done")


@pytest.mark.django_db
def test_qa_on_with_nothing_recorded_on_merged_work_is_not_recorded_either(project):
    grants.set_grant(project, scope="qa", level="project", allow=True, value="reported", by="s")
    JiraIssue.objects.create(project=project, key=KEY, summary="Merged by hand", status="In Review")
    _run(project, "executor", at=10, pr_url=PR, qa={"state": "queued", "plan": "docs/qa/APP-7.md"})
    instance = _instance(project)
    _machine(instance, "merged", 20)
    stages = _stages()
    assert (stages["qa"]["state"], stages["qa"]["reason"]) == ("unknown", "not_recorded")
    assert stages["done"]["state"] == "now"


# --- after the re-review (run 246) ------------------------------------------------------------------------------


def _api_stages():
    response = APIClient().get(f"/api/v1/issues/{KEY}/work/")
    assert response.status_code == 200
    return {s["id"]: s for s in response.json()["stages"]}


def _asking(stages):
    return {sid: s["action"] for sid, s in stages.items() if s["action"]}


@pytest.mark.django_db
def test_changes_requested_then_merged_asks_for_no_revision(project):
    """The reviewer asked for changes, then the work merged (outside the app): no "Review the changes requested", no
    stage still to come before it; the reviewer is done with its last run (its outcome in its summary), Done is now."""
    JiraIssue.objects.create(project=project, key=KEY, summary="Merged anyway", status="In Review")
    _run(project, "assigner", at=0)
    _approve(project, 2)
    build = _run(project, "executor", at=10, pr_url=PR)
    review = _run(project, "reviewer", at=20, outcome="changes_requested", marker="CHANGES REQUESTED — a test")
    instance = _instance(project)
    _machine(instance, "merged", 30)
    Instance.objects.filter(pk=instance.pk).update(merged_outside_at=_at(30))

    stages = _api_stages()
    assert (stages["executor"]["state"], stages["executor"]["run"]["id"]) == ("done", build.pk)
    assert (stages["reviewer"]["state"], stages["reviewer"]["run"]["id"]) == ("done", review.pk)
    assert stages["reviewer"]["run"]["outcome"] == "changes_requested"
    assert stages["pr_merged"]["state"] == "done"
    assert _asking(stages) == {"done": "done"} and stages["done"]["state"] == "now"
    assert [s for s, v in stages.items() if v["state"] == "next"] == []


@pytest.mark.django_db
def test_a_revision_merged_without_a_new_review_asks_for_no_reviewer(project):
    """The executor ran again after the review asked for changes, then the user's Merge in the app landed it with no
    new review: no "Start the reviewer"; the reviewer is done with the review it had, Done is now."""
    JiraIssue.objects.create(project=project, key=KEY, summary="Revised, then merged", status="In Review")
    _run(project, "assigner", at=0)
    _approve(project, 2)
    _run(project, "executor", at=10, pr_url=PR)
    review = _run(project, "reviewer", at=20, outcome="changes_requested", marker="CHANGES REQUESTED — a test")
    revision = _run(project, "executor", at=30, pr_url=PR)
    instance = _instance(project)
    landing = _landing(project, 40, merged=[PR], steps=[{"step": "merge", "ok": True, "detail": "o/app#4 merged",
                                                         "at": _at(41).isoformat()}])
    _machine(instance, "merged", 43)

    stages = _api_stages()
    assert (stages["executor"]["state"], stages["executor"]["run"]["id"], stages["executor"]["count"]) == \
        ("done", revision.pk, 2)
    assert (stages["reviewer"]["state"], stages["reviewer"]["run"]["id"]) == ("done", review.pk)
    assert stages["pr_merged"]["state"] == "done" and stages["pr_merged"]["landing"] == landing.pk
    assert _asking(stages) == {"done": "done"} and stages["done"]["state"] == "now"


@pytest.mark.django_db
def test_member_prs_merged_after_changes_requested_leave_only_the_landing_to_ask(members):
    """With members, ``landing``: the member PRs merged after a review asked for changes. The stages before the merge ask
    for nothing; the landing's own stages are where the flow is."""
    JiraIssue.objects.create(project=members, key=KEY, summary="Members merged", status="In Review")
    _run(members, "assigner", at=0)
    _approve(members, 2)
    _run(members, "executor", at=10, pr_url=MEMBER_PR)
    _run(members, "reviewer", at=20, outcome="changes_requested", marker="CHANGES REQUESTED — a test")
    instance = _instance(members)
    _machine(instance, "landing", 30)

    stages = _api_stages()
    assert [stages[s]["state"] for s in ("executor", "reviewer", "member_prs")] == ["done", "done", "done"]
    assert stages["landing_review"]["state"] == "now"
    assert set(_asking(stages)) <= {"landing_review"} and stages["done"]["state"] == "next"


@pytest.mark.django_db
def test_a_failed_executor_and_a_required_qa_failure_ask_nothing_once_merged(project):
    grants.set_grant(project, scope="qa", level="project", allow=True, value="required", by="s")
    QaSetting.objects.update_or_create(pk=1, defaults={"enabled": True})
    JiraIssue.objects.create(project=project, key=KEY, summary="Merged by hand", status="In Review")
    _run(project, "assigner", at=0)
    _approve(project, 2)
    build = _run(project, "executor", at=10, pr_url=PR, qa={"state": "queued", "plan": "docs/qa/APP-7.md"})
    qa = _run(project, "qa", at=12, requested_by=f"run {build.pk}", outcome="qa_failed", marker="QA FAILED 1/4: x")
    _run(project, "reviewer", at=20, outcome="approved", marker="APPROVED — ok")
    failed = _run(project, "executor", at=30, status="failed", error="boom")
    instance = _instance(project)
    _machine(instance, "merged", 40)
    Instance.objects.filter(pk=instance.pk).update(merged_outside_at=_at(40))

    stages = _api_stages()
    assert (stages["executor"]["state"], stages["executor"]["run"]["id"]) == ("done", failed.pk)
    assert stages["qa"]["state"] == "done" and stages["qa"]["run"]["id"] == qa.pk
    assert _asking(stages) == {"done": "done"} and stages["done"]["state"] == "now"


# --- a converted issue (JSW-123) -----------------------------------------------------------------------------------


def _converted(project):
    """A playground's Convert to issue that made the issue: its run is the plan, and its PR the issue's."""
    JiraIssue.objects.create(project=project, key=KEY, summary="A change", status="In Review")
    run = Run.objects.create(project=project, kind="convert", issue_key=KEY, issue_keys=[KEY], status="done",
                             outcome="converted", marker=f"CONVERTED {KEY} {PR}", pr_url=PR,
                             prs=[{"url": PR, "slug": "o/app", "number": 4}], requested_by="admin")
    Run.objects.filter(pk=run.pk).update(created=_at(0), finished=_at(1))
    run.refresh_from_db()
    return run


@pytest.mark.django_db
def test_a_converted_issue_is_reviewed_next_then_revised_then_reviewed_again(project):
    """Its work was done in the playground: the convert run is its plan and the executor's first run, the approval is
    skipped, the reviewer is next (review run 646: it asked for an approval, then the executor, of done work)."""
    made = _converted(project)
    assert _order() == [("planned", "done"), ("approved", "skipped"), ("executor", "done"), ("qa", "skipped"),
                        ("reviewer", "now"), ("pr_merged", "next"), ("done", "next")]
    stages = _stages()
    assert stages["planned"]["run"]["id"] == made.pk and stages["planned"]["run"]["kind"] == "convert"
    assert stages["approved"]["reason"] == "converted" and stages["approved"]["action"] == ""
    assert (stages["executor"]["reason"], stages["executor"]["run"]["id"]) == ("converted", made.pk)
    assert [p["number"] for p in stages["executor"]["prs"]] == [4]
    assert stages["reviewer"]["action"] == "start"

    # The reviewer asks for changes: the executor's revision is next, never a reviewer stage with nothing to do.
    asked = _run(project, "reviewer", at=10, outcome="changes_requested", marker="CHANGES REQUESTED — finding 1")
    stages = _stages()
    assert stages["executor"]["state"] == "now" and stages["executor"]["action"] == "revise"
    assert stages["executor"]["run"]["id"] == asked.pk
    assert stages["reviewer"]["state"] == "next"

    # The revision: the reviewer again; then its approval leaves the merge.
    _run(project, "executor", at=20, pr_url=PR)
    stages = _stages()
    assert stages["executor"]["state"] == "done" and stages["executor"]["reason"] == ""
    assert stages["reviewer"]["state"] == "now" and stages["reviewer"]["action"] == "start"
    _run(project, "reviewer", at=30, outcome="approved", marker="APPROVED — fixed")
    stages = _stages()
    assert stages["reviewer"]["state"] == "done"
    assert stages["pr_merged"]["state"] == "now" and stages["pr_merged"]["action"] == "merge"


@pytest.mark.django_db
def test_a_converted_issue_approved_on_the_review_screen_reads_approved(project):
    _converted(project)
    _approve(project, 5)
    assert _stages()["approved"]["state"] == "done"


@pytest.mark.django_db
def test_a_stations_convert_run_is_the_plan_of_the_issue_it_made(project):
    """A station's convert run (its read-only copy) is a plan, as its assigner runs are, never a review."""
    from core.models import Station, copy_writer

    JiraIssue.objects.create(project=project, key=KEY, summary="A change", status="In Review")
    station = Station.objects.create(name="pc2", url="http://10.0.0.2:8590", paired_at=timezone.now())
    with copy_writer():
        StationRun.objects.create(station=station, origin_id=31, project=project, project_slug="app", kind="convert",
                                  status="done", issue_key="", issue_keys=[KEY], created=_at(0),
                                  finished=_at(1), copied_at=timezone.now())
    stages = _stages()
    assert stages["planned"]["state"] == "done" and stages["planned"]["run"]["role"] == "plan"
    assert stages["planned"]["station"] == "pc2"
    assert stages["reviewer"]["count"] == 0
    assert [r["id"] for r in APIClient().get(f"/api/v1/issues/{KEY}/work/").json()["station_runs"]] == [31]
