"""JSW-44: merge by policy, through the landing queue only.

An agent with the ``merge`` scope asks ``POST issues/<KEY>/merge/``; the project's setting (the ``merge`` grant, an
issue's overriding it) decides, every condition is checked and named when it fails, and the landing the Merge button
queues does the merge, with ``JSW_LANDING`` set for its ``gh.sh pr merge`` only. The fakes are ``test_landing``'s: the
plugin's real ``gh.sh`` over a fake ``gh``, and a fake ``repos.sh gate``.
"""

import json
import os
import subprocess

import pytest
from django.conf import settings
from django.utils import timezone

from core import grants, merge_policy, resolutions
from core.landing import queue_landing as landings_queue_landing, remember_gate, run_landing
from core.models import Event, Grant, Instance, Landing, Resolution
from core.serializers import InstanceSerializer
from core.tests.test_agents import client, token_for
from core.tests.test_instances import home, staff  # noqa: F401 - fixtures
from core.tests.test_landing import _merges, _pr, _prs, _row, gh, project  # noqa: F401 - fixtures
from core.tests.test_resolutions import _a_push, _reviewed_tip, _view_head

URL = "/api/v1/issues/DEM-1/merge/"


_AGENTS: dict = {}


def landings_queue(instance):
    """The Merge button's landing (a staff session's): no policy."""
    return landings_queue_landing(instance, by="s")


@pytest.fixture(autouse=True)
def _fresh_agents():
    _AGENTS.clear()


def _agent(scopes=("read", "merge"), lane=None, label="manager-2"):
    """An agent's API client, one live session per label (a label is unique among live sessions)."""
    if label not in _AGENTS:
        token, _ = token_for(scopes=scopes, lane=lane, label=label)
        _AGENTS[label] = client(token)
    return _AGENTS[label]


def _setting(project, value, *, level="project", key=""):  # noqa: F811
    """The project's (or an issue's) merge setting: ``you`` is a deny."""
    return grants.set_grant(project, scope="merge", level=level, issue_key=key, allow=value != "you",
                            value=None if value == "you" else value, by="s")


def _ci(gh, sha, *conclusions):  # noqa: F811
    """GitHub Actions on ``sha``: one workflow run, one job per conclusion (None: still running)."""
    (gh / f"runs-{sha}.json").write_text(json.dumps({"workflow_runs": [
        {"id": 7, "workflow_id": 1, "name": "CI", "status": "completed", "conclusion": "success"}]}))
    (gh / "jobs-7.json").write_text(json.dumps({"jobs": [
        {"name": f"job-{i}", "status": "completed" if c else "in_progress", "conclusion": c or "",
         "html_url": f"https://github.com/o/app/actions/runs/7/job/{i}"} for i, c in enumerate(conclusions)]}))


def _ready(project, gh, *, base="development"):  # noqa: F811
    """DEM-1 approved on its tip, its PR open on that head into ``base``."""
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", {**_pr(".", 11), "base": base})
    review, tip = _reviewed_tip(one, gh)
    return one, review, tip


def _refused(r, status=409):
    assert r.status_code == status, r.json()
    assert not Landing.objects.exists()
    return r.json()["error"]


# --- the setting ---------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_under_you_merge_an_agents_merge_is_refused(project, gh):  # noqa: F811
    one, _, tip = _ready(project, gh)
    _ci(gh, tip, "success")
    agent = _agent()
    assert _refused(agent.post(URL, {}, format="json")).startswith(
        'the setting for DEM-1 is "You merge": an agent\'s merge is refused')  # the default: no grant
    _setting(project, "you")
    assert "the project's, set by s" in _refused(agent.post(URL, {}, format="json"))


@pytest.mark.django_db
def test_an_agent_needs_the_merge_scope_and_the_issue_in_its_lane(project, gh):  # noqa: F811
    _ready(project, gh)
    _setting(project, "approved")
    assert _refused(_agent(scopes=("read", "run"), label="m-run").post(URL, {}, format="json"), 403) == (
        "m-run has no merge scope")
    assert "isn't in m-lane's lane" in _refused(_agent(lane=["DEM-2"], label="m-lane").post(URL, {}, format="json"), 403)
    # The Merge button's landing stays the user's: an agent merges by policy only.
    one = _row(project, "DEM-1")
    r = _agent().post(f"/api/v1/projects/demo/instances/{one.pk}/landings/", {}, format="json")
    assert r.status_code == 403 and "POST issues/<KEY>/merge/" in r.json()["error"]


@pytest.mark.django_db
def test_the_issues_setting_overrides_the_projects_either_way(project, gh):  # noqa: F811
    _ready(project, gh)
    _setting(project, "approved")
    _setting(project, "you", level="issue", key="DEM-1")
    assert merge_policy.grants.merge_policy(project, "DEM-1")[0] == "you"
    assert merge_policy.grants.merge_policy(project, "DEM-2")[0] == "approved"
    assert "the issue's, set by s" in _refused(_agent().post(URL, {}, format="json"))
    _setting(project, "you")
    _setting(project, "approved", level="issue", key="DEM-1")
    assert grants.merge_policy(project, "DEM-1")[0] == "approved" and grants.merge_policy(project, "DEM-2")[0] == "you"
    assert _agent().post(URL, {}, format="json").status_code == 201


@pytest.mark.django_db
def test_the_setting_is_a_grant_with_a_value(project, staff):  # noqa: F811
    with pytest.raises(grants.GrantRefused, match="needs its value"):
        grants.set_grant(project, scope="merge", level="project", allow=True, by="s")
    with pytest.raises(grants.GrantRefused, match="takes no value"):
        grants.set_grant(project, scope="merge", level="project", allow=False, value="approved", by="s")
    with pytest.raises(grants.GrantRefused, match="takes no value"):
        grants.set_grant(project, scope="resolve-conflicts", level="project", value="approved", by="s")
    r = staff.post("/api/v1/projects/demo/grants/", {"scope": "merge", "level": "project", "allow": True,
                                                      "value": "approved-green"}, format="json")
    assert r.status_code == 201 and r.json()["grant"]["value"] == "approved-green"
    merge = next(s for s in r.json()["scopes"] if s["scope"] == "merge")
    assert merge["effective"]["value"] == "approved-green" and r.json()["merge_policies"] == ["approved-green", "approved"]
    assert Event.objects.filter(type="grant.set").last().payload["value"] == "approved-green"
    # An agent never sets it: a grant is the user's.
    r = _agent().post("/api/v1/projects/demo/grants/", {"scope": "merge", "level": "project", "allow": True,
                                                         "value": "approved"}, format="json")
    assert r.status_code == 403


# --- when approved and checks are green ----------------------------------------------------------------------------


@pytest.mark.django_db
def test_an_approved_green_issue_lands_and_the_record_names_the_agent_and_the_checks(project, gh):  # noqa: F811
    one, review, tip = _ready(project, gh)
    _ci(gh, tip, "success", "success", "skipped")
    _setting(project, "approved-green")
    r = _agent().post(URL, {}, format="json")
    assert r.status_code == 201, r.json()
    landing = Landing.objects.get(pk=r.json()["id"])
    summary = (f"merged by manager-2 for s under agents when approved and green: APPROVED at `{tip[:7]}`, "
               "2 checks green")
    assert landing.requested_by == "manager-2 for s" and landing.policy["summary"] == summary
    assert landing.policy["policy"] == "approved-green" and landing.policy["review_run"] == review.pk
    queued = Event.objects.get(type="landing.queued", subject_id=landing.pk).payload
    assert queued["by"] == "manager-2 for s" and queued["policy"]["summary"] == summary
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "done", landing.error
    log = (gh / "log").read_text()
    assert f"pr merge 11 -R o/app --merge --match-head-commit {tip} token landing={landing.pk}" in log
    assert f"pr comment 11 -R o/app --body {summary} (landing {landing.pk}, jira-sdlc-web) token" in log
    assert [s["step"] for s in landing.steps if s["step"] == "comment"] == ["comment"]
    # Merged by the app's landing: never "merged outside the app".
    assert Instance.objects.get(pk=one.pk).merged_outside_at is None
    assert not Event.objects.filter(type="instance.merged_outside").exists()


@pytest.mark.django_db
def test_a_comment_that_cant_be_posted_doesnt_fail_a_landing_that_merged(project, gh):  # noqa: F811
    _, _, tip = _ready(project, gh)
    _ci(gh, tip, "success")
    _setting(project, "approved-green")
    (gh / "fail-comment").touch()
    landing = Landing.objects.get(pk=_agent().post(URL, {}, format="json").json()["id"])
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "done" and _merges(gh) == ["11 o/app"]
    comment, = [s for s in landing.steps if s["step"] == "comment"]
    assert comment["ok"] is False and "addComment" in comment["detail"]


@pytest.mark.django_db
def test_a_failing_a_running_or_no_check_is_refused_and_when_approved_needs_none(project, gh):  # noqa: F811
    _, _, tip = _ready(project, gh)
    _setting(project, "approved-green")
    agent = _agent()
    _ci(gh, tip, "success", "failure")
    assert _refused(agent.post(URL, {}, format="json")) == (
        f"not merged: o/app#11 has failing checks on {tip[:7]}: job-1")
    _ci(gh, tip, "success", None)
    assert "1 check(s) still running" in _refused(agent.post(URL, {}, format="json"))
    (gh / f"runs-{tip}.json").unlink()
    assert f"o/app#11 has no checks on {tip[:7]}" in _refused(agent.post(URL, {}, format="json"))
    (gh / "actions-error").write_text("HTTP 403: Resource not accessible by personal access token\n")
    assert "checks can't be read, so they aren't known green" in _refused(agent.post(URL, {}, format="json"))
    _setting(project, "approved")  # a project without CI
    r = agent.post(URL, {}, format="json")
    assert r.status_code == 201, r.json()
    assert Landing.objects.get().policy["summary"] == (
        f"merged by manager-2 for s under agents when approved: APPROVED at `{tip[:7]}`")


@pytest.mark.django_db
def test_a_pr_moved_past_the_reviewed_head_is_refused(project, gh):  # noqa: F811
    one, review, tip = _ready(project, gh)
    _setting(project, "approved-green")
    pushed = _a_push(one)
    _view_head(gh, pushed)  # GitHub has a push the reviewer never saw
    _ci(gh, pushed, "success")
    assert _refused(_agent().post(URL, {}, format="json")).startswith(
        f"not merged: the PR moved since the approval (reviewer run {review.pk})")


@pytest.mark.django_db
def test_an_issue_paused_on_a_conflict_is_refused(project, gh):  # noqa: F811
    _, _, tip = _ready(project, gh)
    _ci(gh, tip, "success")
    _setting(project, "approved-green")
    (gh / "paused-DEM-1").write_text("conflicts with origin/development in .: app.py")
    assert _refused(_agent().post(URL, {}, format="json")) == (
        "not merged: paused by a merge conflict (conflicts with origin/development in .: app.py)")


@pytest.mark.django_db
def test_a_base_of_main_or_anything_but_the_base_is_refused(project, gh):  # noqa: F811
    _, _, tip = _ready(project, gh, base="main")
    _ci(gh, tip, "success")
    _setting(project, "approved-green")
    assert _refused(_agent().post(URL, {}, format="json")) == (
        "not merged: o/app#11 targets main: into main it is always the human, never a merge by policy")
    _prs(gh, "DEM-1", {**_pr(".", 11), "base": "release/sprint-1.2.0"})
    assert "a merge by policy goes only into development" in _refused(_agent().post(URL, {}, format="json"))


@pytest.mark.django_db
def test_a_policy_landing_never_merges_into_main_even_when_the_base_moved_after_it_was_asked(project, gh):  # noqa: F811
    _, _, tip = _ready(project, gh)
    _ci(gh, tip, "success")
    _setting(project, "approved-green")
    landing = Landing.objects.get(pk=_agent().post(URL, {}, format="json").json()["id"])
    _prs(gh, "DEM-1", {**_pr(".", 11), "base": "main"})  # retargeted on GitHub while it was queued
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "failed" and "always the human" in landing.error and _merges(gh) == []


@pytest.mark.django_db
def test_a_queued_policy_landing_reads_the_setting_again_before_it_merges(project, gh):  # noqa: F811
    _, _, tip = _ready(project, gh)
    _ci(gh, tip, "success")
    _setting(project, "approved-green")
    landing = Landing.objects.get(pk=_agent().post(URL, {}, format="json").json()["id"])
    _setting(project, "you", level="issue", key="DEM-1")  # the user takes it back while it waits
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "failed" and _merges(gh) == []
    assert landing.error.startswith('not merged: the setting for DEM-1 is now "You merge"')
    assert landing.steps[-1]["ok"] is False


@pytest.mark.django_db
def test_a_landing_checked_without_ci_stops_once_the_setting_asks_for_green(project, gh):  # noqa: F811
    _ready(project, gh)
    _setting(project, "approved")
    landing = Landing.objects.get(pk=_agent().post(URL, {}, format="json").json()["id"])
    _setting(project, "approved-green")
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "failed" and _merges(gh) == [] and "(no CI read): ask again" in landing.error
    # Still allowed as it was asked: it merges.
    _setting(project, "approved")
    Landing.objects.all().delete()
    landing = Landing.objects.get(pk=_agent(label="manager-3").post(URL, {}, format="json").json()["id"])
    _setting(project, "approved-green")
    _setting(project, "approved", level="issue", key="DEM-1")  # the issue's setting is what counts
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "done", landing.error


@pytest.mark.django_db
def test_a_staff_landing_is_never_held_to_the_setting(project, gh):  # noqa: F811
    one, _, _ = _ready(project, gh)
    landing = landings_queue(one)
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "done" and merge_policy.setting_refusal(landing.pk) == ""


@pytest.mark.django_db
def test_the_landings_own_conditions_are_named(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _setting(project, "approved")
    assert _refused(_agent().post(URL, {}, format="json")) == "not merged: the reviewer hasn't run in this worktree"
    assert _refused(_agent().post("/api/v1/issues/DEM-9/merge/", {}, format="json"), 404) == (
        "DEM-9 has no live worktree in demo")
    assert _refused(_agent().post(URL, {"instance": "x"}, format="json"), 400) == "instance must be an instance id"
    assert one.pk  # the row the refusals were about


@pytest.mark.django_db
def test_a_staff_sessions_merge_is_the_merge_buttons(project, gh, staff):  # noqa: F811
    _ready(project, gh)  # no setting at all: "You merge" is about agents
    r = staff.post(URL, {}, format="json")
    assert r.status_code == 201, r.json()
    landing = Landing.objects.get()
    assert landing.requested_by == "s" and landing.policy == {}


# --- only the landing queue merges -------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_run_calling_gh_sh_pr_merge_itself_is_refused(project, gh):  # noqa: F811
    """What a skill run or a session would do: the plugin's gh.sh, with no JSW_LANDING (the app's runs never get it)."""
    env = {k: v for k, v in os.environ.items() if k != "JSW_LANDING"}
    done = subprocess.run(["bash", str(settings.JSW_GH_SH), "pr", "merge", "11", "-R", "o/app", "--merge"],
                          cwd=project.repo_path, env=env, capture_output=True, text=True)
    assert done.returncode == 5
    assert done.stderr.startswith("jst-gh: gh pr merge refused: merges go through the app (jsw merge)")
    assert not (gh / "log").exists() or "pr merge" not in (gh / "log").read_text()  # gh never ran


@pytest.mark.django_db
def test_a_pr_merged_outside_the_app_raises_the_card(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    remember_gate(one.pk, {"phase": "review", "reason": "PR open", "rows": []})
    remember_gate(one.pk, {"phase": "merged", "reason": "PR merged", "rows": []})  # by hand on GitHub
    one.refresh_from_db()
    assert one.merged_outside_at is not None
    event = Event.objects.get(type="instance.merged_outside")
    assert event.payload == {"key": "DEM-1", "reason": "PR merged"}
    assert InstanceSerializer(one).data["gate"]["outside_at"] is not None
    remember_gate(one.pk, {"phase": "merged", "reason": "PR merged", "rows": []})  # read again: one event, kept
    assert Event.objects.filter(type="instance.merged_outside").count() == 1
    remember_gate(one.pk, {"phase": "review", "reason": "a new PR", "rows": []})  # new work: the card goes
    one.refresh_from_db()
    assert one.merged_outside_at is None


@pytest.mark.django_db
def test_a_landing_of_the_app_that_merged_isnt_outside(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    Landing.objects.create(project=project, instance=one, issue_key="DEM-1", worktree_path=one.worktree_path,
                           branch=one.branch, status="failed", merged=["https://github.com/o/app/pull/11"])
    remember_gate(one.pk, {"phase": "merged", "reason": "PR merged", "rows": []})
    one.refresh_from_db()
    assert one.merged_outside_at is None and not Event.objects.filter(type="instance.merged_outside").exists()


@pytest.mark.django_db
def test_the_instance_sync_finds_a_hand_merge_of_an_approved_issue(project, gh):  # noqa: F811
    from core.instances import read_approved_gates

    one, _, _ = _ready(project, gh)
    _prs(gh, "DEM-1", _pr(".", 11), state="MERGED")  # merged on GitHub by hand
    assert read_approved_gates(project)["read"] >= 1
    one.refresh_from_db()
    assert one.gate_phase == "merged" and one.merged_outside_at is not None


@pytest.mark.django_db
def test_a_paused_policy_landing_isnt_carried_on_after_the_resolution(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    paused = Landing.objects.create(project=project, instance=one, issue_key="DEM-1", worktree_path=one.worktree_path,
                                    branch=one.branch, status="paused", requested_by="manager-2 for s",
                                    policy={"summary": "merged by manager-2 for s under agents when approved"})
    res = Resolution.objects.create(project=project, instance=one, issue_key="DEM-1", worktree_path=one.worktree_path,
                                    status="approved", by="agent")
    assert resolutions.resume(res) == []
    paused.refresh_from_db()
    assert paused.status == "cancelled" and "ask again" in paused.error and paused.finished <= timezone.now()
    assert Landing.objects.count() == 1


def test_the_policies_are_labelled():
    assert grants.MERGE_LABELS == {"you": "You merge", "approved-green": "agents when approved and green",
                                   "approved": "agents when approved"}
    assert set(grants.MERGE_POLICIES) < set(grants.MERGE_LABELS) and "merge" in grants.SETTABLE
    assert Grant._meta.get_field("value").max_length >= max(map(len, grants.MERGE_POLICIES))


@pytest.mark.django_db
def test_under_qa_required_an_agents_merge_waits_for_qa_on_the_approved_heads(project, gh):  # noqa: F811
    """JSW-51: "QA required" adds a condition by name, checked against the heads the approval covers; the human's
    Merge isn't held by it."""
    from core.models import Run

    one, review, tip = _ready(project, gh)
    _setting(project, "approved")
    grants.set_grant(project, scope="qa", level="project", allow=True, value="required", by="s")
    agent = _agent()
    assert _refused(agent.post(URL, {}, format="json")) == f"not merged: QA required for DEM-1: no QA result for the root {tip[:7]}"
    failed = Run.objects.create(project=project, kind="qa", status="done", issue_key="DEM-1", outcome="qa_failed",
                                marker="QA FAILED 1/2: the list is empty", checkout_path=one.worktree_path,
                                instance=one, heads=dict(review.heads))
    assert _refused(agent.post(URL, {}, format="json")) == (
        f"not merged: QA required for DEM-1: the QA result for the root {tip[:7]} is QA FAILED 1/2: the list is empty "
        f"(run {failed.pk})")
    Run.objects.create(project=project, kind="qa", status="done", issue_key="DEM-1", outcome="qa_passed",
                       marker="QA PASSED 2/2", checkout_path=one.worktree_path, instance=one, heads=dict(review.heads))
    r = agent.post(URL, {}, format="json")  # a QA run after the approval isn't a run "since" it: it pushes nothing
    assert r.status_code == 201, r.json()
    landing = Landing.objects.get()
    assert landing.policy["qa"] == "required" and landing.policy["summary"].endswith(", QA cleared")


# --- the landing PR's CI (JSW-60) ----------------------------------------------------------------------------------
#
# With member repos the workspace's landing PR opens during the landing (the reviewer's ``repos.sh land``), after the
# merge was asked for: under "approved and green" the landing reads its CI before merging it, waiting while it runs.

LANDING_HEAD = "a" * 40  # the fake gh's head for a PR with no view file


class _Clock:
    """``landing``'s clock and sleep: no test sleeps for real. ``on_sleep`` sees the clock after each sleep."""

    def __init__(self, on_sleep=None):
        self.now, self.slept, self.on_sleep = 1000.0, [], on_sleep

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds
        if self.on_sleep:
            self.on_sleep(self)


def _landing_pr_ready(project, gh, monkeypatch, settings, *, policy="approved-green"):  # noqa: F811
    """DEM-1 with a member: its member PR merged (gate reads ``land``), approved on its tip, the setting ``policy``;
    the landing's reviewer opens the landing PR o/ws#9 and approves it."""
    from core import landing as landings
    from core.models import Run

    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr("web", 5, slug="o/web"), _pr(".", 9, slug="o/ws"), state="none")
    (gh / "state.json").write_text(json.dumps({"o/web#5": "MERGED"}))
    _, tip = _reviewed_tip(one, gh)
    _setting(project, policy)
    settings.JSW_LANDING_CI_WAIT_S, settings.JSW_LANDING_CI_POLL_S = 60, 20

    def reviewer_lands(run, beat):
        known = json.loads((gh / "state.json").read_text())
        known["o/ws#9"] = "OPEN"
        (gh / "state.json").write_text(json.dumps(known))
        Run.objects.filter(pk=run.pk).update(status="done", outcome="approved", marker="APPROVED — landing ready",
                                             finished=timezone.now())
        run.refresh_from_db()
        return run

    monkeypatch.setattr(landings, "wait_run", reviewer_lands)
    return one, tip


def _ask_and_land(monkeypatch, clock=None):
    from core import landing as landings

    r = _agent().post(URL, {}, format="json")
    assert r.status_code == 201, r.json()
    monkeypatch.setattr(landings, "time", clock or _Clock())
    run_landing(r.json()["id"])
    return Landing.objects.get(pk=r.json()["id"])


def _ci_reads(gh):  # noqa: F811
    return (gh / "log").read_text().count(f"actions/runs?head_sha={LANDING_HEAD}")


@pytest.mark.django_db
def test_the_landing_pr_merges_once_its_checks_are_green_and_its_comment_counts_them(project, gh, monkeypatch,  # noqa: F811
                                                                                     settings):
    _, tip = _landing_pr_ready(project, gh, monkeypatch, settings)
    _ci(gh, LANDING_HEAD, "success", "success")
    landing = _ask_and_land(monkeypatch)
    assert landing.status == "done", landing.error
    assert _merges(gh) == ["9 o/ws"]
    ci = [s for s in landing.steps if s["step"] == "ci"]
    assert [(s["ok"], s["detail"]) for s in ci] == [(True, "o/ws#9: 2 check(s) green on aaaaaaa")]
    summary = (f"merged by manager-2 for s under agents when approved and green: APPROVED at `{tip[:7]}`, "
               "2 checks green (2 on the landing PR)")
    assert landing.policy["summary"] == summary
    assert landing.policy["landing_pr"] == {"slug": "o/ws", "number": 9, "head": LANDING_HEAD, "checks_green": 2}
    assert f"pr comment 9 -R o/ws --body {summary} (landing {landing.pk}, jira-sdlc-web) token" in (gh / "log").read_text()


@pytest.mark.django_db
def test_a_landing_pr_with_failing_checks_or_none_isnt_merged(project, gh, monkeypatch, settings):  # noqa: F811
    _landing_pr_ready(project, gh, monkeypatch, settings)
    _ci(gh, LANDING_HEAD, "success", "failure")
    landing = _ask_and_land(monkeypatch)
    assert landing.status == "failed" and _merges(gh) == []
    assert landing.error == "not merged: o/ws#9 has failing checks on aaaaaaa: job-1"
    assert landing.steps[-1] == {**landing.steps[-1], "step": "ci", "ok": False}
    assert "pr comment" not in (gh / "log").read_text()


@pytest.mark.django_db
def test_a_landing_pr_with_no_checks_isnt_merged(project, gh, monkeypatch, settings):  # noqa: F811
    _landing_pr_ready(project, gh, monkeypatch, settings)
    landing = _ask_and_land(monkeypatch)
    assert landing.status == "failed" and _merges(gh) == []
    assert landing.error.startswith('not merged: o/ws#9 has no checks on aaaaaaa: under "when approved and checks are '
                                    'green" a PR needs green CI')


@pytest.mark.django_db
def test_a_landing_pr_whose_checks_cant_be_read_isnt_merged(project, gh, monkeypatch, settings):  # noqa: F811
    _landing_pr_ready(project, gh, monkeypatch, settings)
    (gh / "actions-error").write_text("HTTP 403: Resource not accessible by personal access token\n")
    landing = _ask_and_land(monkeypatch)
    assert landing.status == "failed" and _merges(gh) == []
    assert landing.error == ("not merged: o/ws#9's checks can't be read, so they aren't known green: CI: actions runs: "
                             "HTTP 403: Resource not accessible by personal access token")
    assert _ci_reads(gh) == 1  # an error is never waited on as if it were running


@pytest.mark.django_db
def test_the_landing_waits_for_running_checks_and_merges_once_they_pass(project, gh, monkeypatch, settings):  # noqa: F811
    _landing_pr_ready(project, gh, monkeypatch, settings)
    _ci(gh, LANDING_HEAD, "success", None)

    def ends_after_30_s(clock):
        if clock.now >= 1030:
            _ci(gh, LANDING_HEAD, "success", "success")

    clock = _Clock(ends_after_30_s)
    landing = _ask_and_land(monkeypatch, clock)
    assert landing.status == "done", landing.error
    assert _merges(gh) == ["9 o/ws"] and _ci_reads(gh) == 3  # at 0 s, 20 s (still running), 40 s
    assert sum(clock.slept) == 40 and max(clock.slept) <= 10  # it beats every 10 s while it waits
    ci = [s["detail"] for s in landing.steps if s["step"] == "ci"]
    assert ci == ["o/ws#9: 1 check(s) still running on aaaaaaa, waiting up to 1 min", "o/ws#9: 2 check(s) green on aaaaaaa"]


@pytest.mark.django_db
def test_checks_still_running_past_the_bound_stop_the_landing_unmerged(project, gh, monkeypatch, settings):  # noqa: F811
    _landing_pr_ready(project, gh, monkeypatch, settings)
    _ci(gh, LANDING_HEAD, "success", None)
    clock = _Clock()
    landing = _ask_and_land(monkeypatch, clock)
    assert landing.status == "failed" and _merges(gh) == []
    assert landing.error == ("not merged: o/ws#9 has 1 check(s) still running on aaaaaaa (job-1) after 1 min (the "
                             "landing's bound, JSW_LANDING_CI_WAIT_S): ask again once they end")
    assert sum(clock.slept) == 60 and _ci_reads(gh) == 4  # at 0, 20, 40 and 60 s


@pytest.mark.django_db
def test_the_humans_merge_isnt_held_to_the_landing_prs_ci(project, gh, monkeypatch, settings):  # noqa: F811
    one, _ = _landing_pr_ready(project, gh, monkeypatch, settings, policy="you")
    landing = landings_queue(one)  # the Merge button: no checks on the landing PR at all, and it merges
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "done", landing.error
    assert _merges(gh) == ["9 o/ws"] and _ci_reads(gh) == 0
    assert not [s for s in landing.steps if s["step"] == "ci"]


@pytest.mark.django_db
def test_a_merge_when_approved_reads_no_ci_of_the_landing_pr(project, gh, monkeypatch, settings):  # noqa: F811
    _landing_pr_ready(project, gh, monkeypatch, settings, policy="approved")  # a project without CI
    landing = _ask_and_land(monkeypatch)
    assert landing.status == "done", landing.error
    assert _merges(gh) == ["9 o/ws"] and _ci_reads(gh) == 0
    assert landing.policy["summary"].endswith("under agents when approved: APPROVED at `" + landing.policy["heads"][0] + "`")
