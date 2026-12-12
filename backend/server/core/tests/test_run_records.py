"""JSW-128: a run's record comes from the world, never its final message's wording. An executor's and a reviewer's PRs
are their issue's on GitHub (``setup_runs.world_prs``), an assigner's issues the ones its account created in Jira
(``world_keys``, in ``test_assigner_runs``), a handover's brief and a job's output end with their mark, and ``jsw run
relink`` reads a finished run's record again."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from core import backlog, jira_sync, jobs, lead_start, setup_runs
from core.models import BacklogItem, BacklogRequest, Event, JiraIssue, Run
from core.tests.test_agents import lead_for, token_for, client
from core.tests.test_executor_runs import instance  # noqa: F401 - fixtures
from core.tests.test_setup_runs import project, staff  # noqa: F401 - fixtures

REAL_WORLD_PRS = setup_runs.world_prs  # the real read, before the world fixture stands in for it
REPOS = [  # repos.sh next's repo rows, as parse_next gives them: the root's first, as it prints them
    {"repo": ".", "slug": "acme/parent", "pr": 4, "state": "OPEN"},
    {"repo": "app", "slug": "acme/app", "pr": 11, "state": "OPEN"},
    {"repo": "server", "slug": "acme/server", "pr": None, "state": "none"},  # takes no part: no PR
]


def read_next(answer=None, error=""):
    return lambda _project, key, by="": SimpleNamespace(answer={"key": key, "repos": REPOS, **(answer or {})},
                                                        error=error)


# --- an executor's and a reviewer's PRs: GitHub's ------------------------------------------------------------------


@pytest.mark.django_db
def test_a_runs_prs_are_its_issues_on_github_the_members_first(project, monkeypatch):  # noqa: F811
    run = Run(project=project, kind="executor", issue_key="APP-7")
    monkeypatch.setattr("core.machine.read_next", read_next())
    assert REAL_WORLD_PRS(run) == [
        {"url": "https://github.com/acme/app/pull/11", "slug": "acme/app", "number": 11},
        {"url": "https://github.com/acme/parent/pull/4", "slug": "acme/parent", "number": 4}]  # the root's last
    monkeypatch.setattr("core.machine.read_next", read_next(error="Jira has no issue APP-7"))
    with pytest.raises(setup_runs.LinkError, match="no issue APP-7"):
        REAL_WORLD_PRS(run)
    assert REAL_WORLD_PRS(Run(project=project, kind="executor")) == []  # no issue: none


@pytest.mark.django_db
def test_github_unreadable_at_a_runs_end_keeps_no_pr_and_the_run_goes_on(project, world):  # noqa: F811
    def down(_run):
        raise setup_runs.LinkError("repos.sh next APP-7: timed out")
    world.prs = down
    assert setup_runs.read_prs(Run(project=project, kind="executor", issue_key="APP-7")) == ([], "")


# --- the marks: a handover's brief, a job's output -------------------------------------------------------------------


def test_a_handovers_brief_and_a_jobs_output_keep_their_place_over_a_late_reply():
    """F7: a late reply to a background task's notice never replaces a handover's brief or a job's output."""
    def picked(kind, *texts):
        return setup_runs.report_result(Run(kind=kind), [{"type": "result", "result": t} for t in texts])["result"]

    brief = "## Intent\nThe landing queue first.\n\nEND OF HANDOVER BRIEF"
    output = "Two callers of the old route.\n**END OF JOB OUTPUT**"
    reply = "The watcher ended; nothing else to do."
    assert picked("handover", brief, reply) == brief
    assert picked("agent", output, reply) == output and picked("manager", output, reply) == output
    assert picked("agent", "Two callers.", reply) == reply  # without its mark: the last, as before
    assert picked("handover", output, reply) == reply  # a job's mark is no brief's
    assert lead_start.late_text(brief + "\n") == "## Intent\nThe landing queue first."  # stored without its mark


def test_a_jobs_runs_are_asked_for_their_mark():
    assert setup_runs.RUN_MARKS["job"] in jobs.JOB_FRAME and setup_runs.RUN_MARKS["job"] in jobs.AGENT_PROMPT


# --- the creator, synced -----------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_sync_keeps_each_issues_creator_and_reads_an_accounts_issues_by_day(project, monkeypatch):  # noqa: F811
    found = {"key": "APP-5", "fields": {"summary": "S", "created": "2026-12-12T15:27:00.000+0200",
                                        "creator": {"displayName": "Assigner", "accountId": "712020:abc"}}}
    asked = []

    def search(_project, jql, role=None):
        asked.append((jql, role))
        return [found]
    monkeypatch.setattr(jira_sync, "search", search)
    monkeypatch.setattr(jira_sync, "transitions", lambda _p, _k: [])
    from datetime import date

    issues = jira_sync.created_by_role(project, "assigner", date(2026, 12, 11), date(2026, 12, 14))
    assert [i.key for i in issues] == ["APP-5"]
    assert asked == [('project = APP AND creator = currentUser() AND created >= "2026-12-11" '
                      'AND created < "2026-12-14" ORDER BY created ASC', "assigner")]
    issue = JiraIssue.objects.get(key="APP-5")
    assert (issue.creator, issue.creator_account) == ("Assigner", "712020:abc")
    assert "creator" in jira_sync.FIELDS.split(",")


# --- jsw run relink -------------------------------------------------------------------------------------------------


def planning_request(project, run):  # noqa: F811
    item = BacklogItem.objects.create(project=project, title="A finding", by="s", status="in_request")
    req = BacklogRequest.objects.create(project=project, title="R", text="Plan it.", by="s", status="planning", run=run)
    item.request = req
    item.save()
    return req, item


@pytest.mark.django_db
def test_relink_reads_a_stuck_assigner_runs_issues_from_jira_and_plans_its_request(project, world):  # noqa: F811
    """Run 665's shape: it created its issue, ended done without the report's line before JSW-128 and was read as
    waiting for a reply (marker "", keys [], kept never): relink reads Jira and the request is planned."""
    at = timezone.now() - timedelta(hours=2)
    run = Run.objects.create(project=project, kind="assigner", status="done", started=at,
                             finished=at + timedelta(minutes=3), marker="")
    req, item = planning_request(project, run)
    world.keys = ["APP-126"]
    api, _lead = lead_for()
    r = api.post(f"/api/v1/projects/app/runs/{run.pk}/relink/", {}, format="json")
    assert r.status_code == 200, r.json()
    body = r.json()
    assert (body["id"], body["issue_keys"], body["outcome"]) == (run.pk, ["APP-126"], "unmarked")
    assert body["relinked"] == {"kind": "assigner", "was": [], "now": ["APP-126"],
                                "request": {"id": req.pk, "status": "planned"}}
    req.refresh_from_db()
    item.refresh_from_db()
    assert (req.status, req.issue_keys, item.status, item.issue_keys) == ("planned", ["APP-126"], "planned",
                                                                            ["APP-126"])
    relinked = Event.objects.get(type="run.relinked")
    assert relinked.payload["by"].startswith("lead") and relinked.payload["now"] == ["APP-126"]


@pytest.mark.django_db
def test_relink_reads_an_executors_prs_from_github(project, instance, staff, world):  # noqa: F811
    """Run 262's shape (JSW-61): its report named "web PR #67 and plugin PR #320" with no URL, so it recorded none."""
    run = Run.objects.create(project=project, kind="executor", status="done", issue_key="APP-7", instance=instance,
                             started=timezone.now(), finished=timezone.now(), report="web PR #67 and plugin PR #320")
    world.prs = [{"url": f"https://github.com/{slug}/pull/{n}", "slug": slug, "number": n}
                 for slug, n in (("acme/plugin", 320), ("acme/web", 67))]
    body = staff.post(f"/api/v1/projects/app/runs/{run.pk}/relink/", {}, format="json").json()
    assert body["pr_url"] == "https://github.com/acme/web/pull/67" and [p["number"] for p in body["prs"]] == [320, 67]
    assert body["relinked"]["was"] == [] and len(body["relinked"]["now"]) == 2
    run.refresh_from_db()
    assert run.pr_url == "https://github.com/acme/web/pull/67"


@pytest.mark.django_db
def test_relink_refuses_a_live_run_another_kind_an_unreadable_world_and_a_session_without_plan(
        project, staff, world):  # noqa: F811
    live = Run.objects.create(project=project, kind="executor", status="running", issue_key="APP-7",
                              started=timezone.now())
    url = f"/api/v1/projects/app/runs/{{}}/relink/"
    r = staff.post(url.format(live.pk), {}, format="json")
    assert (r.status_code, r.json()["error"]) == (409, f"run {live.pk} is running: relink reads a finished run")
    survey = Run.objects.create(project=project, kind="survey", status="done", finished=timezone.now())
    assert "relink reads an assigner's issues" in staff.post(url.format(survey.pk), {}, format="json").json()["error"]
    done = Run.objects.create(project=project, kind="assigner", status="done", started=timezone.now(),
                              finished=timezone.now())

    def down(_run):
        raise jira_sync.JiraError("jira.sh exited 3: 401")
    world.keys = down
    r = staff.post(url.format(done.pk), {}, format="json")
    assert r.status_code == 409 and "couldn't be read from Jira: jira.sh exited 3" in r.json()["error"]
    token, _session = token_for(scopes=("read", "run"))  # a manager: no plan scope
    assert client(token).post(url.format(done.pk), {}, format="json").status_code == 403
    assert staff.post(url.format(99999), {}, format="json").status_code == 404
    assert not Event.objects.filter(type="run.relinked").exists()


@pytest.mark.django_db
def test_an_old_waiting_run_is_read_by_the_sweep_and_its_request_planned(project, world):  # noqa: F811
    """After the deploy, a planning request whose run ended done with no line and no keys read (run 665 before its
    relink) is read by the catch-up, past the grace: its issue plans it."""
    at = timezone.now() - timedelta(hours=2)
    run = Run.objects.create(project=project, kind="assigner", status="done", started=at,
                             finished=at + timedelta(minutes=3))
    req, _item = planning_request(project, run)
    world.keys = ["APP-126"]
    assert backlog.advance(project) == 1
    req.refresh_from_db()
    assert (req.status, req.issue_keys) == ("planned", ["APP-126"])
