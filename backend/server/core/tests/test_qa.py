"""JSW-51: the ``qa`` run kind, ``/jira-sdlc:jira-task-qa`` run headless with Claude in Chrome after the executor.

The executor's report names its QA plan (``QA plan: <path>`` / ``QA: none, because …``); with the project's QA setting
on and this station running QA, its end queues a QA run in the same worktree; the QA run's marker is its outcome, its
evidence is its ``qa/`` folder, and under "QA required" the reviewer waits for it. The fakes are ``test_setup_runs``'s
``claude`` (``FAKE_RESULT``: its final lines) and a monkeypatched ``branch_heads`` for the worktree's tips.
"""

import json
import re
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core import grants, profiles, qa, resolutions, setup_runs, timeline
from core.issue_work import issue_work
from core.landing import latest_worktree_run
from core.models import Event, QaSetting, Resolution, Run, WorkerProfile
from core.setup_runs import (QA_PROMPT, RESUME_PROMPT, RunRefused, command, prompt, queue_executor, queue_resume,
                             queue_revision, run_setup)
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

PLAN = "docs/qa/APP-7.md"
HEADS = {".": "a" * 40}
REPORT = "QA plan: docs/qa/APP-7.md\nPR: https://github.com/o/r/pull/9"


@pytest.fixture
def qa_on(project, instance):  # noqa: F811
    """QA on for the project (reported), this station running QA, and the plan in the worktree."""
    grants.set_grant(project, scope="qa", level="project", allow=True, value="reported", by="s")
    QaSetting.objects.update_or_create(pk=1, defaults={"enabled": True})
    plan = instance.worktree_path + "/" + PLAN
    import os

    os.makedirs(os.path.dirname(plan), exist_ok=True)
    open(plan, "w").write("# QA plan\n")
    return plan


@pytest.fixture
def heads(monkeypatch):
    """The worktree's ``origin/<branch>`` tips, as ``landing.branch_heads`` and a run's end read them."""
    now = dict(HEADS)
    monkeypatch.setattr("core.landing.branch_heads", lambda _wt, _branch: dict(now))
    monkeypatch.setattr("core.setup_runs.reviewed_heads", lambda _run: dict(now))
    return now


def _executor(instance, monkeypatch, result=REPORT):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", "executor")
    monkeypatch.setenv("FAKE_RESULT", result)
    run = queue_executor(instance, by="s")
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    return run


def _qa_ends(run, monkeypatch, result):
    monkeypatch.setenv("FAKE_CLAUDE", "ok")
    monkeypatch.setenv("FAKE_RESULT", result)
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    return run


# --- the lines of the contract ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("text, expected", [
    ("Steps…\nQA PASSED 3/3", ("QA PASSED 3/3", "qa_passed")),
    ("`QA FAILED 1/3: the Save button does nothing`", ("QA FAILED 1/3: the Save button does nothing", "qa_failed")),
    ("**QA INCOMPLETE 2/3: the instance didn't come up**", ("QA INCOMPLETE 2/3: the instance didn't come up",
                                                           "qa_incomplete")),
    ("QA NOT NEEDED: backend only\n\n", ("QA NOT NEEDED: backend only", "qa_not_needed")),
    ("QA PASSED 2/3", ("", "")),  # not every step: no marker
    ("QA PASSED 0/0", ("", "")),
    ("QA PASSED", ("", "")),
    ("QA FAILED 1/3", ("", "")),  # no reason
    ("QA FAILED 1/3: x\nThanks!", ("", "")),  # not the last line
    ("", ("", "")),
])
def test_the_qa_marker_is_exactly_one_of_four_on_the_last_line(text, expected):
    assert qa.marker_of(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("PR: …\nQA plan: jira-sdlc-web/docs/qa/JSW-123.md", ("plan", "jira-sdlc-web/docs/qa/JSW-123.md")),
    ("- **QA plan: `docs/qa/APP-7.md`**", ("plan", "docs/qa/APP-7.md")),
    ("QA: none, because backend only (no UI)", ("none", "backend only (no UI)")),
    ("QA plan: a.md\nQA: none, because it changed its mind", ("none", "it changed its mind")),  # the last one
    ("- **QA: owed, because the run stopped before its plan**", ("owed", "the run stopped before its plan")),  # JSW-114
    ("The QA plan: is somewhere", ("", "")),
    ("no line", ("", "")),
])
def test_the_executors_line_is_read_from_its_report(text, expected):
    assert qa.plan_line(text) == expected


# --- queued after the executor ---------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_an_executor_run_with_a_plan_queues_a_qa_run_that_runs_with_chrome_and_never_edits(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads, settings):  # noqa: F811
    executor = _executor(instance, monkeypatch)
    run = Run.objects.get(kind="qa")
    assert executor.qa == {"state": "queued", "plan": PLAN, "run": run.pk}
    assert executor.heads == HEADS  # what it pushed: a QA: none would be for it
    assert (run.checkout_path, run.issue_key, run.requested_by, run.note) == (
        instance.worktree_path, "APP-7", f"run {executor.pk}", f"plan={PLAN}")
    assert (run.model, run.profile, run.team) == ("sonnet", None, "built-in")  # no team: the built-in default
    rules = [e["rule"] for e in run.allowed_tools]
    assert "mcp__claude-in-chrome__*" in rules and "Edit" not in rules
    argv = command(run, setup_runs.run_dir(run) / "mcp.json")
    assert "--chrome" in argv
    assert argv[argv.index("--disallowedTools") + 1:argv.index("--disallowedTools") + 3] == ["NotebookEdit", "Edit"]
    assert argv[argv.index("--model") + 1] == "sonnet"
    evidence = settings.JSW_DATA_ROOT / "runs" / f"setup-{run.pk}" / "qa"
    assert prompt(run) == f"/jira-sdlc:jira-task-qa plan={PLAN}\nevidence={evidence}\n"

    # Its marker is its outcome; its report is <evidence>/report.md; its end keeps the heads it checked.
    run = _qa_ends(run, monkeypatch, "1. pass — saved — evidence: 01.png\nQA PASSED 1/1")
    assert (run.outcome, run.marker, run.heads, run.pr_url) == ("qa_passed", "QA PASSED 1/1", HEADS, "")
    assert json.loads(fake_claude.read_text())["stdin"] == prompt(run)
    assert (evidence / "report.md").read_text().endswith("QA PASSED 1/1")
    assert Event.objects.filter(type="run.finished", subject_id=str(run.pk)).exists()
    # A QA run after the executor isn't a change: the latest worktree run (what an approval is read against) is still
    # the executor's.
    assert latest_worktree_run(instance).pk == executor.pk


@pytest.mark.django_db
def test_without_a_browser_on_the_station_no_qa_run_is_queued_and_the_issue_says_so(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads):  # noqa: F811
    QaSetting.objects.filter(pk=1).update(enabled=False)
    executor = _executor(instance, monkeypatch)
    assert not Run.objects.filter(kind="qa").exists()
    station = qa.station_name()
    assert executor.qa == {"state": "no_browser", "plan": PLAN, "station": station}
    skipped = Event.objects.get(type="run.qa_skipped")
    assert (skipped.payload["reason"], skipped.payload["station"], skipped.payload["key"]) == ("no_browser", station,
                                                                                                "APP-7")
    work = issue_work("APP-7")["qa"]
    assert (work["current"], work["executor"]["station"], work["mode"]) == ("no_browser", station, "reported")
    with pytest.raises(RunRefused, match=f"QA: no browser on {station}"):  # nor by hand
        queue_executor(instance, by="s", kind="qa")


@pytest.mark.django_db
@pytest.mark.parametrize("result, state", [
    ("QA: none, because the change is a script", {"state": "none", "reason": "the change is a script"}),
    ("PR: https://github.com/o/r/pull/9", {"state": "no_plan", "reason": "the executor named no QA plan"}),
    ("QA: owed, because the run ran out of time", {"state": "no_plan", "reason": "QA owed: the run ran out of time"}),
    ("QA plan: ../elsewhere.md", {"state": "no_plan", "plan": "../elsewhere.md",
                                  "reason": "the QA plan ../elsewhere.md isn't a path inside the worktree"}),
    ("QA plan: docs/qa/APP-8.md", {"state": "no_plan", "plan": "docs/qa/APP-8.md",
                                   "reason": "the QA plan docs/qa/APP-8.md isn't in the worktree"}),
])
def test_an_executor_run_without_a_usable_plan_queues_nothing_and_keeps_why(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads, result, state):  # noqa: F811
    executor = _executor(instance, monkeypatch, result)
    assert executor.qa == state and not Run.objects.filter(kind="qa").exists()
    assert not Event.objects.filter(type="run.qa_skipped").exists()


@pytest.mark.django_db
def test_with_qa_off_the_plan_is_kept_and_nothing_is_queued(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads):  # noqa: F811
    grants.set_grant(project, scope="qa", level="issue", issue_key="APP-7", allow=False, by="s")  # the issue's: off
    executor = _executor(instance, monkeypatch)
    assert executor.qa == {"state": "off", "plan": PLAN} and not Run.objects.filter(kind="qa").exists()


@pytest.mark.django_db
def test_a_rerun_after_a_revision_names_the_previous_run_and_the_head_it_checked(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads):  # noqa: F811
    executor = _executor(instance, monkeypatch)
    first = _qa_ends(Run.objects.get(kind="qa"), monkeypatch, "QA FAILED 1/2: the list is empty")
    assert first.outcome == "qa_failed"
    heads["."] = "b" * 40  # the fix the revision pushes
    monkeypatch.setenv("FAKE_CLAUDE", "executor")
    monkeypatch.setenv("FAKE_RESULT", REPORT)
    revision = queue_revision(executor, by="s", note="the list is empty")
    run_setup(revision.pk)
    second = Run.objects.filter(kind="qa").exclude(pk=first.pk).get()
    assert second.note == f"plan={PLAN}\nprevious={qa.evidence_dir(first)}\nsince={'a' * 40}"


@pytest.mark.django_db
def test_qa_runs_one_at_a_time_in_a_worktree_with_the_executor_and_the_reviewer(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads):  # noqa: F811
    queue_executor(instance, by="s", kind="qa")
    with pytest.raises(RunRefused, match="a jira-task-qa run is queued for this worktree"):
        queue_executor(instance, by="s", kind="reviewer")
    with pytest.raises(RunRefused, match="a jira-task-qa run is queued for this worktree"):
        queue_executor(instance, by="s")


@pytest.mark.django_db
def test_a_qa_run_stopped_on_the_usage_limit_resumes_in_its_session_and_writes_where_it_began(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads):  # noqa: F811
    run = queue_executor(instance, by="s", kind="qa")
    Run.objects.filter(pk=run.pk).update(status="failed", outcome="limit_stopped", session_id="sess-1",
                                         finished=timezone.now(), limit_resets_at=timezone.now() - timedelta(minutes=1))
    run.refresh_from_db()
    resume = queue_resume(run, by="s")
    assert (resume.kind, resume.revises_id, resume.limit_resume, resume.model) == ("qa", run.pk, True, "sonnet")
    assert prompt(resume).startswith(RESUME_PROMPT.format(note=resume.note, once="")[:40])
    assert qa.evidence_dir(resume) == qa.evidence_dir(run)
    resume = _qa_ends(resume, monkeypatch, "QA PASSED 2/2")
    assert resume.outcome == "qa_passed" and (qa.evidence_dir(run) / "report.md").is_file()
    follow = queue_revision(resume, by="s", note="Did you check the empty state?")
    assert prompt(follow) == QA_PROMPT.format(note="Did you check the empty state?")


@pytest.mark.django_db
def test_a_qa_run_gets_its_teams_qa_profile_else_sonnet(project, instance, qa_on):  # noqa: F811
    from core.teams import create_team

    assert profiles.resolve(project, "qa") == (None, "sonnet", "", "built-in")  # never the CLI's default
    own = WorkerProfile.objects.create(name="qa-sonnet", model="claude-sonnet-5-5", effort="low")
    create_team({"name": "main", "default": True, "roles": {"qa": own.pk}}, by="s")
    assert profiles.resolve(project, "qa") == (own, "claude-sonnet-5-5", "low", "main")


# --- QA required -----------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_under_qa_required_a_review_waits_for_a_pass_on_the_current_heads_and_then_carries_its_report(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads):  # noqa: F811
    grants.set_grant(project, scope="qa", level="project", allow=True, value="required", by="s")
    _executor(instance, monkeypatch)
    run = Run.objects.get(kind="qa")
    with pytest.raises(RunRefused, match=r"QA required for APP-7: a QA run is queued \(run \d+\): wait for its result"):
        queue_executor(instance, by="s", kind="reviewer")
    run = _qa_ends(run, monkeypatch, "QA FAILED 1/1: the form doesn't save")
    with pytest.raises(RunRefused, match=r"QA required for APP-7: the QA result for the root aaaaaaa is "
                                         r"QA FAILED 1/1: the form doesn't save \(run \d+\)"):
        queue_executor(instance, by="s", kind="reviewer")
    assert "QA FAILED" in issue_work("APP-7")["qa"]["hold"]
    run = _qa_ends(queue_executor(instance, by="s", kind="qa"), monkeypatch, "QA PASSED 1/1")
    review = queue_executor(instance, by="s", kind="reviewer", note="focus on the form")
    assert review.note == f"focus on the form\nqa-report={qa.evidence_dir(run) / 'report.md'}"
    assert issue_work("APP-7")["qa"]["hold"] == ""
    Run.objects.filter(pk=review.pk).update(status="done")
    heads["."] = "c" * 40  # a push since: the pass was for other code
    with pytest.raises(RunRefused, match=r"checked the root aaaaaaa, not the root ccccccc: run QA again"):
        queue_executor(instance, by="s", kind="reviewer")


STOPPED = {"cancelled": {"status": "cancelled", "error": "cancelled by ada"}, "failed": {"status": "failed", "error": "exit 3: boom"},
           "lost": {"status": "failed", "error": "lost: no heartbeat for 45 s (its Dagster run died?)"},
           "limit": {"status": "failed", "outcome": "limit_stopped", "limit_window": "five_hour"}, "finished": {}}


def _reviewed(instance, monkeypatch, how) -> Run:  # noqa: F811
    """A review let in by QA's pass, which then ended as ``how`` says."""
    _executor(instance, monkeypatch)
    _qa_ends(Run.objects.get(kind="qa"), monkeypatch, "QA PASSED 1/1")
    monkeypatch.setenv("FAKE_CLAUDE", "ok")
    review = queue_executor(instance, by="s", kind="reviewer")
    run_setup(review.pk)
    Run.objects.filter(pk=review.pk).update(**STOPPED[how])
    return Run.objects.get(pk=review.pk)


@pytest.mark.django_db
@pytest.mark.parametrize("how", STOPPED)
def test_under_qa_required_a_review_that_goes_on_waits_for_qa_on_newer_code_as_a_new_one_does(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads, how):  # noqa: F811
    grants.set_grant(project, scope="qa", level="project", allow=True, value="required", by="s")
    review = _reviewed(instance, monkeypatch, how)

    def goes_on():
        return queue_revision(review, by="s", note="Look at the form.") if how == "finished" else queue_resume(review, by="s")

    heads["."] = "c" * 40  # pushed since, and no QA has seen it
    with pytest.raises(RunRefused, match="QA required for APP-7: .*checked the root aaaaaaa, not the root ccccccc: run QA again"):
        goes_on()
    heads["."] = "a" * 40  # the code that QA passed: nothing more is asked
    assert goes_on().revises_id == review.pk


@pytest.mark.django_db
def test_a_review_that_waited_for_hours_is_asked_about_qa_again_as_it_starts(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads):  # noqa: F811
    grants.set_grant(project, scope="qa", level="project", allow=True, value="required", by="s")
    on = queue_resume(_reviewed(instance, monkeypatch, "limit"), by="s")
    heads["."] = "c" * 40  # pushed while it waited for the reset
    assert run_setup(on.pk)["status"] == "failed"
    on.refresh_from_db()
    assert on.error.startswith("QA required for APP-7: ") and on.pid is None


@pytest.mark.django_db
def test_under_qa_required_a_conflicts_own_review_starts_all_the_same(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads):  # noqa: F811
    """It judges how the conflict was resolved, before anybody can check the merged code: queued, and as it starts."""
    grants.set_grant(project, scope="qa", level="project", allow=True, value="required", by="s")
    res = Resolution.objects.create(project=project, instance=instance, issue_key="APP-7", status="reviewing", by="hand",
                                    worktree_path=instance.worktree_path)
    assert qa.review_refusal(instance).startswith("QA required for APP-7: ")  # what holds any other review
    review = resolutions.queue_review(res)
    monkeypatch.setenv("FAKE_CLAUDE", "ok")
    assert run_setup(review.pk)["status"] == "done", Run.objects.get(pk=review.pk).error


@pytest.mark.django_db
@pytest.mark.parametrize("how", STOPPED)
def test_a_qa_run_goes_on_only_with_the_code_it_had_looked_at(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads, how):  # noqa: F811
    """Its verdict is kept for the code at its end: over newer code it would let through what only its last steps had seen."""
    run = _qa_ends(queue_executor(instance, by="s", kind="qa"), monkeypatch, "QA INCOMPLETE 1/2: cut off")
    Run.objects.filter(pk=run.pk).update(**STOPPED[how])
    run.refresh_from_db()

    def goes_on():
        return queue_revision(run, by="s", note="And step 2.") if how == "finished" else queue_resume(run, by="s")

    heads["."] = "c" * 40
    moved = (f"the code of APP-7 moved since QA run {run.pk} looked at it (the root aaaaaaa then, the root ccccccc now): "
             "start a new QA run")
    with pytest.raises(RunRefused, match=re.escape(moved)):
        goes_on()
    shown = setup_runs.payload(run)  # and its page says so, with nothing to press
    assert (shown["go_on"]["refused"], shown["revisable"], shown["resumable"]) == (moved, False, False)
    heads["."] = "a" * 40
    assert setup_runs.payload(run)["go_on"]["refused"] == ""
    on = goes_on()
    heads["."] = "c" * 40  # pushed before it started
    assert run_setup(on.pk)["status"] == "failed"
    assert "moved since QA run" in Run.objects.get(pk=on.pk).error


@pytest.mark.django_db
def test_a_qa_run_keeps_the_code_it_began_with_for_when_nobody_reads_its_end(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads):  # noqa: F811
    run, seen = queue_executor(instance, by="s", kind="qa"), []
    monkeypatch.setattr("core.setup_runs._end", lambda run, *a, **k: seen.append(Run.objects.get(pk=run.pk).heads) or {"status": "running"})
    run_setup(run.pk)  # its worker dies before it records the end
    assert seen == [HEADS]


@pytest.mark.django_db
def test_under_qa_required_the_executors_qa_none_for_the_current_heads_lets_the_review_start(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads):  # noqa: F811
    grants.set_grant(project, scope="qa", level="project", allow=True, value="required", by="s")
    _executor(instance, monkeypatch, "QA: none, because docs only")
    assert queue_executor(instance, by="s", kind="reviewer").note == ""  # no report: none for these heads
    Run.objects.filter(kind="reviewer").update(status="done")
    heads["."] = "d" * 40
    with pytest.raises(RunRefused, match="the executor's QA: none was for other code"):
        queue_executor(instance, by="s", kind="reviewer")


@pytest.mark.django_db
def test_under_qa_required_an_executor_that_stopped_before_its_plan_holds_the_review_and_the_merge(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads):  # noqa: F811
    """JSW-114: a run out of time (or stopped on failing tests) before its QA plan says QA is still owed: never cleared,
    as a ``QA: none`` would be, so unfinished work can't reach the review or an agent's merge past "QA required"."""
    grants.set_grant(project, scope="qa", level="project", allow=True, value="required", by="s")
    _executor(instance, monkeypatch, "QA: owed, because the run stopped at its time limit before its plan")
    with pytest.raises(RunRefused, match="QA required for APP-7: QA owed: the run stopped at its time limit"):
        queue_executor(instance, by="s", kind="reviewer")
    assert not Run.objects.filter(kind__in=("reviewer", "qa")).exists()


@pytest.mark.django_db
def test_under_qa_reported_nothing_waits(project, instance, qa_on, fake_claude, monkeypatch, synced, heads):  # noqa: F811
    _executor(instance, monkeypatch)
    _qa_ends(Run.objects.get(kind="qa"), monkeypatch, "QA FAILED 1/1: broken")
    assert queue_executor(instance, by="s", kind="reviewer").kind == "reviewer"
    assert qa.merge_refusal(instance, None) == ""


@pytest.mark.django_db
def test_the_qa_setting_is_a_grant_with_a_value(project):  # noqa: F811
    assert qa.mode(project)[0] == "off"
    with pytest.raises(grants.GrantRefused, match="a qa allow needs its value: one of reported, required"):
        grants.set_grant(project, scope="qa", level="project", allow=True, by="s")
    with pytest.raises(grants.GrantRefused, match="a qa deny takes no value: it is off"):
        grants.set_grant(project, scope="qa", level="project", allow=False, value="required", by="s")
    grants.set_grant(project, scope="qa", level="project", allow=True, value="required", by="s")
    grants.set_grant(project, scope="qa", level="issue", issue_key="APP-7", allow=True, value="reported", by="s")
    assert (qa.mode(project)[0], qa.mode(project, "APP-7")[0], qa.mode(project, "APP-8")[0]) == (
        "required", "reported", "required")
    assert grants.grants_payload(project)["qa_modes"] == ["reported", "required"]


# --- the issue view and the timeline ---------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_issue_view_and_the_timeline_show_the_qa_run(
        project, instance, qa_on, fake_claude, monkeypatch, synced, heads):  # noqa: F811
    _executor(instance, monkeypatch)
    assert issue_work("APP-7")["qa"]["current"] == "run"
    run = _qa_ends(Run.objects.get(kind="qa"), monkeypatch, "QA NOT NEEDED: the plan says so")
    work = issue_work("APP-7")
    assert work["runs"]["qa"][0]["outcome"] == "qa_not_needed"
    assert (work["qa"]["run"]["id"], work["qa"]["run"]["marker"], work["qa"]["hold"]) == (
        run.pk, "QA NOT NEEDED: the plan says so", None)
    entry = next(e for e in timeline.entries(project, "APP-7") if e["detail"]["run"] == run.pk)
    assert (entry["detail"]["role"], entry["groups"], entry["detail"]["outcome"], entry["who"]["kind"]) == (
        "qa", ["reviews"], "qa_not_needed", "app")


# --- evidence --------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_evidence_endpoint_lists_and_serves_only_the_runs_qa_folder(
        project, instance, qa_on, settings, tmp_path):  # noqa: F811
    settings.JSW_DATA_ROOT = tmp_path / "data"
    run = queue_executor(instance, by="s", kind="qa")
    folder = qa.evidence_dir(run)
    (folder / "shots").mkdir(parents=True)
    (folder / "shots" / "01.png").write_bytes(b"\x89PNG fake")
    (folder / "flow.gif").write_bytes(b"GIF89a")
    (folder / "console.txt").write_text("TypeError: x is undefined")
    (folder / "report.md").write_text("1. pass\nQA PASSED 1/1")
    (folder / "page.html").write_text("<script>alert(1)</script>")
    (tmp_path / "secret.txt").write_text("not evidence")
    (folder / "link.txt").symlink_to(tmp_path / "secret.txt")
    api = APIClient()
    listed = api.get(f"/api/v1/runs/{run.pk}/qa/").json()
    assert [(f["name"], f["kind"]) for f in listed["files"]] == [
        ("console.txt", "text"), ("flow.gif", "image"), ("report.md", "text"), ("shots/01.png", "image")]
    assert listed["report"] == "1. pass\nQA PASSED 1/1"
    shot = api.get(f"/api/v1/runs/{run.pk}/qa/files/shots/01.png")
    assert (shot.status_code, shot["Content-Type"], b"".join(shot.streaming_content)) == (200, "image/png",
                                                                                         b"\x89PNG fake")
    text = api.get(f"/api/v1/runs/{run.pk}/qa/files/console.txt")
    assert text["Content-Type"] == "text/plain; charset=utf-8" and text["X-Content-Type-Options"] == "nosniff"
    for name in ("page.html", "link.txt", "../prompt.md", "..%2Fprompt.md", "nothing.png"):
        assert api.get(f"/api/v1/runs/{run.pk}/qa/files/{name}").status_code == 404, name
    executor = Run.objects.create(project=project, kind="executor", checkout_path=instance.worktree_path)
    assert api.get(f"/api/v1/runs/{executor.pk}/qa/").status_code == 404
    assert api.get("/api/v1/runs/99999/qa/").status_code == 404


# --- this station's setting ------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_stations_qa_setting_is_off_by_default_and_staff_set_it(staff):  # noqa: F811
    got = APIClient().get("/api/v1/qa-setting/").json()
    assert (got["enabled"], got["station"]) == (False, qa.station_name())
    assert "profile" not in got  # a QA run's profile is its team's (JSW-61)
    assert APIClient().put("/api/v1/qa-setting/", {"enabled": True}, format="json").status_code in (401, 403)
    r = staff.put("/api/v1/qa-setting/", {"enabled": True}, format="json")
    assert r.status_code == 200 and r.json()["enabled"] is True
    assert Event.objects.get(type="qa.setting_set").payload["changed"] == {"enabled": True}
    assert staff.put("/api/v1/qa-setting/", {"enabled": "yes"}, format="json").status_code == 400
    assert staff.put("/api/v1/qa-setting/", {"browser": True}, format="json").status_code == 400
    refused = staff.put("/api/v1/qa-setting/", {"profile": 1}, format="json")
    assert refused.status_code == 400 and "Settings → Teams" in refused.json()["error"]


@pytest.mark.django_db
def test_a_qa_run_by_hand_through_the_api(project, instance, qa_on, staff):  # noqa: F811
    url = f"/api/v1/projects/app/instances/{instance.pk}/runs/"
    r = staff.post(url, {"kind": "qa"}, format="json")
    assert r.status_code == 201 and r.json()["kind"] == "qa"
    assert APIClient().get(f"{url}?kind=qa").json()["latest"]["id"] == r.json()["id"]
    row = next(i for i in APIClient().get("/api/v1/projects/app/instances/").json()["instances"]
               if i["issue_key"] == "APP-7")
    assert row["last_qa"]["id"] == r.json()["id"]
