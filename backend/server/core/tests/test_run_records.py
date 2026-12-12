"""JSW-128: a run's record comes from the world, never its final message's wording. An executor's and a reviewer's PRs
are their issue's on GitHub (``setup_runs.world_prs``), an assigner's issues the ones its account created in Jira
(``world_keys``, in ``test_assigner_runs``), a handover's brief and a job's output end with their mark, and ``jsw run
relink`` reads a finished run's record again."""

import re
from datetime import timedelta

import pytest
from django.utils import timezone

from core import backlog, jira_sync, jobs, lead_start, setup_runs, worker_proc
from core.models import BacklogItem, BacklogRequest, Event, JiraIssue, MachineAnswer, Run
from core.setup_runs import RunRefused, queue_assigner, queue_executor, run_setup
from core.tests.test_agents import lead_for, token_for, client
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

REAL_WORLD_PRS = setup_runs.world_prs  # the real read, before the world fixture stands in for it


def answer(state="in-review", rows=(), key="APP-7", reason="-"):
    """repos.sh next's answer for ``key`` (contract: repos-next), its repo rows ``(repo, slug, pr, state)``."""
    fields = {"key": key, "kind": "single", "story": "-", "branch": f"feature/{key}-a", "base": "development",
              "state": state, "action": "review", "who": "model", "code": "-", "from": "-", "refresh": "at-gates",
              "behind": "-", "blocked_by": "-", "notice": "-", "reason": reason}
    lines = [f"{k}={v}" for k, v in fields.items()] + ["repo\tslug\tpr\tstate\tbase\thead\treview\tci"]
    lines += [f"{repo}\t{slug}\t{pr}\t{st}\tdevelopment\t8b48c758838e\tnone\t-" for repo, slug, pr, st in rows]
    return "\n".join(lines) + "\n"


ROWS = (  # the root's first, as it prints them
    (".", "acme/parent", "4", "OPEN"),
    ("app", "acme/app", "11", "OPEN"),
    ("server", "acme/server", "-", "none"),  # takes no part: no PR
)


@pytest.fixture
def repos_sh(tmp_path, settings):
    """A fake ``repos.sh`` on ``JSW_REPOS_SH``: ``say(out, code)`` sets what its next call prints and exits with."""
    out, code = tmp_path / "next.out", tmp_path / "next.code"
    script = tmp_path / "fake-repos.sh"
    script.write_text(f'#!/usr/bin/env bash\ncat "{out}"\nexit "$(cat "{code}")"\n')
    script.chmod(0o755)
    settings.JSW_REPOS_SH = script

    def say(text, exit_code=0):
        out.write_text(text)
        code.write_text(str(exit_code))
    return say


# --- an executor's and a reviewer's PRs: GitHub's ------------------------------------------------------------------


@pytest.mark.django_db
def test_a_runs_prs_are_its_issues_on_github_the_members_first_and_the_read_stores_nothing(
        project, repos_sh):  # noqa: F811
    """Through the real read (review of run 680): a read only, never ``read_next``, which stores the answer and runs
    its follow-ups (a conflict first seen at a run's end would refuse the grant's resolver, never retried)."""
    run = Run(project=project, kind="executor", issue_key="APP-7")
    repos_sh(answer(rows=ROWS))
    assert REAL_WORLD_PRS(run) == [
        {"url": "https://github.com/acme/app/pull/11", "slug": "acme/app", "number": 11},
        {"url": "https://github.com/acme/parent/pull/4", "slug": "acme/parent", "number": 4}]  # the root's last
    repos_sh(answer(state="conflict", rows=ROWS), 0)
    assert len(REAL_WORLD_PRS(run)) == 2
    assert not MachineAnswer.objects.exists() and not Event.objects.filter(type="machine.answer").exists()
    repos_sh(answer(state="blocked", rows=ROWS), 3)  # blocked and stopped are complete reads too
    assert len(REAL_WORLD_PRS(run)) == 2
    assert REAL_WORLD_PRS(Run(project=project, kind="executor")) == []  # no issue: none


@pytest.mark.django_db
@pytest.mark.parametrize("out, code, said", [
    # The contract's unknown case: a repo row in error, exit 4. Never "no PR" for it.
    (answer(state="unknown", reason="GitHub: acme/app answered with errors",
            rows=((".", "acme/parent", "4", "OPEN"), ("app", "acme/app", "-", "error"))), 4,
     "unknown (exit 4): GitHub: acme/app answered with errors"),
    (answer(rows=((".", "acme/parent", "4", "OPEN"), ("app", "acme/app", "-", "error"))), 0, "app couldn't be read"),
    ("error=Jira has no issue APP-7\n", 1, "Jira has no issue APP-7"),
    ("", 0, "no answer: exit 0"),
    (answer(key="APP-8", rows=ROWS), 0, "no answer"),
])
def test_a_read_that_isnt_complete_is_no_record_never_no_pr(project, repos_sh, out, code, said):  # noqa: F811
    repos_sh(out, code)
    with pytest.raises(setup_runs.LinkError, match=re.escape(f"repos.sh next APP-7: {said}")):
        REAL_WORLD_PRS(Run(project=project, kind="executor", issue_key="APP-7"))


@pytest.mark.django_db
def test_github_unreadable_at_a_runs_end_keeps_no_pr_and_says_why(project, world):  # noqa: F811
    def down(_run):
        raise setup_runs.LinkError("repos.sh next APP-7: timed out")
    world.prs = down
    assert setup_runs.read_prs(Run(project=project, kind="executor", issue_key="APP-7")) == (
        [], "", f"{setup_runs.PRS_UNREAD}: repos.sh next APP-7: timed out")


@pytest.mark.django_db
def test_a_runs_end_beats_while_it_reads_its_prs_and_says_on_the_run_when_it_couldnt(
        project, instance, fake_claude, monkeypatch, synced, world):  # noqa: F811
    """Review of run 680, finding 1: repos.sh next runs after claude exited (minutes at its timeout), and a row that
    stops beating is lost after PROCESS_GONE_AFTER, its record with it. The read beats the row (the subprocesses it
    runs call the beat ``worker_proc.beating`` set); a read that fails leaves the run done, its error saying so."""
    monkeypatch.setenv("FAKE_CLAUDE", "executor")
    beats = []

    def read(run):
        beat = worker_proc._BEAT.get()
        assert beat is not None, "the run-end read must beat its row"
        Run.objects.filter(pk=run.pk).update(heartbeat_at=timezone.now() - timedelta(minutes=5))
        beat()
        beats.append(Run.objects.get(pk=run.pk).heartbeat_at)
        raise setup_runs.LinkError("repos.sh next APP-7: timed out")
    world.prs = read
    run = queue_executor(instance, by="s")
    assert run_setup(run.pk)["status"] == "done"
    assert beats and beats[0] > timezone.now() - timedelta(minutes=1)
    run.refresh_from_db()
    assert (run.prs, run.pr_url) == ([], "")
    assert run.error == f"{setup_runs.PRS_UNREAD}: repos.sh next APP-7: timed out"
    world.prs = [{"url": "https://github.com/o/r/pull/9", "slug": "o/r", "number": 9}]  # relink reads them, and
    setup_runs.relink(run, by="s")  # the error goes
    run.refresh_from_db()
    assert (run.pr_url, run.error) == ("https://github.com/o/r/pull/9", "")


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
    url = "/api/v1/projects/app/runs/{}/relink/"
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
def test_relink_keeps_a_runs_prs_when_github_answers_unknown(project, staff, repos_sh, monkeypatch):  # noqa: F811
    """Review of run 680, finding 3: an unknown read (exit 4, a repo row in error) is a 409, never "no PR": the run's
    recorded PRs stay."""
    monkeypatch.setattr("core.setup_runs.world_prs", REAL_WORLD_PRS)
    kept = [{"url": "https://github.com/acme/app/pull/11", "slug": "acme/app", "number": 11}]
    run = Run.objects.create(project=project, kind="executor", status="done", issue_key="APP-7",
                             started=timezone.now(), finished=timezone.now(), prs=kept, pr_url=kept[0]["url"])
    repos_sh(answer(state="unknown", reason="GitHub: acme/app answered with errors",
                    rows=((".", "acme/parent", "-", "none"), ("app", "acme/app", "-", "error"))), 4)
    r = staff.post(f"/api/v1/projects/app/runs/{run.pk}/relink/", {}, format="json")
    assert r.status_code == 409 and "couldn't be read from GitHub" in r.json()["error"]
    run.refresh_from_db()
    assert (run.prs, run.pr_url) == (kept, kept[0]["url"])
    assert not Event.objects.filter(type="run.relinked").exists()


@pytest.mark.django_db
def test_relink_never_erases_an_assigner_runs_kept_issues_when_jira_reads_none(project, staff, world):  # noqa: F811
    at = timezone.now() - timedelta(hours=2)
    run = Run.objects.create(project=project, kind="assigner", status="done", started=at, finished=at,
                             issue_keys=["APP-5"], keys_kept_at=at, marker="Assignment report", outcome="planned")
    world.keys = []  # its account changed since, say
    r = staff.post(f"/api/v1/projects/app/runs/{run.pk}/relink/", {}, format="json")
    assert r.status_code == 409 and "keeps APP-5" in r.json()["error"]
    run.refresh_from_db()
    assert (run.issue_keys, run.outcome) == (["APP-5"], "planned")


@pytest.mark.django_db
def test_the_request_line_is_no_part_of_the_requests_limit(project):  # noqa: F811
    """The backlog-request= line the app adds never pushes a request the app accepted (text_max) over its limit."""
    req = BacklogRequest.objects.create(project=project, title="R", text="x", by="s", status="draft")
    run = queue_assigner(project, by="s", request="x" * setup_runs.REQUEST_MAX, backlog_request=req)
    assert run.note.startswith(setup_runs.REQUEST_LINE.format(id=req.pk) + "\n")
    Run.objects.update(status="done")
    with pytest.raises(RunRefused, match=f"longer than {setup_runs.REQUEST_MAX}"):
        queue_assigner(project, by="s", request="x" * (setup_runs.REQUEST_MAX + 1), backlog_request=req)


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
