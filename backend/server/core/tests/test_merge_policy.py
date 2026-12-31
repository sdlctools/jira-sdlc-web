"""JSW-44: merge by policy, through the landing queue only.

An agent with the ``merge`` scope asks ``POST issues/<KEY>/merge/``; the project's setting (the ``merge`` grant, an
issue's overriding it) decides, every condition is checked and named when it fails, and the landing the Merge button
queues does the merge, with ``JSW_LANDING`` set for its ``gh.sh pr merge`` only. The fakes are ``test_landing``'s: the
plugin's real ``gh.sh`` over a fake ``gh``, and a fake ``repos.sh``.
"""

import json
import os
import subprocess

import pytest
from django.conf import settings

from core import grants, merge_policy
from core.landing import queue_landing as landings_queue_landing, run_landing
from core.machine import read_next
from core.models import Event, Grant, Instance, Landing
from core.serializers import InstanceSerializer
from core.tests.stack_doc import record_branches
from core.tests.test_agents import client, token_for
from core.tests.test_instances import home, staff  # noqa: F401 - fixtures
from core.tests.test_landing import _merges, _pr, _prs, _row, gh, project  # noqa: F401 - fixtures
from core.tests.test_resolutions import _reviewed_tip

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


HEAD = "a" * 40  # the fake next's head (12 hex) as GitHub resolves it


def _record(gh, run: str, verdict="approved", creator="bot"):  # noqa: F811
    """The ``jsw/review`` record on the PR's head (contracts/record-review.txt), naming ``run`` (``app:<id>`` or
    ``session:<id>``)."""
    (gh / f"review-{HEAD}.json").write_text(json.dumps({
        "state": "SUCCESS" if verdict == "approved" else "FAILURE", "createdAt": "2026-12-08T20:00:00Z",
        "description": f"v1 {verdict} · reviewer · run {run}", "creator": {"login": creator}}))


def _ready(project, gh, *, base="development", ci="green"):  # noqa: F811
    """DEM-1 approved on its tip by the app's reviewer run (its jsw/review record on the head names it), its PR open on
    that head into ``base``; ``ci`` the machine's reading of its CI gate (``repos.sh next``'s ci column, JSW-92)."""
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", {**_pr(".", 11), "base": base, "ci": ci})
    review, tip = _reviewed_tip(one, gh)
    _record(gh, f"app:{review.pk}")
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
    _setting(project, "approved-green")
    r = _agent().post(URL, {}, format="json")
    assert r.status_code == 201, r.json()
    landing = Landing.objects.get(pk=r.json()["id"])
    summary = "merged by manager-2 for s under agents when approved and green: APPROVED at `aaaaaaa`, CI green on 1 PR"
    assert landing.requested_by == "manager-2 for s" and landing.policy["summary"] == summary
    assert landing.policy["policy"] == "approved-green" and landing.policy["review_run"] == review.pk
    queued = Event.objects.get(type="landing.queued", subject_id=landing.pk).payload
    assert queued["by"] == "manager-2 for s" and queued["policy"]["summary"] == summary
    # JSW-116: the landing is the asking session's (its wait --mine watches it), and the answer carries its id.
    assert landing.agent_session is not None and landing.agent_session.label == "manager-2"
    assert queued["by_agent_session"] == landing.agent_session_id
    assert r.json()["agent_session"] == {"id": landing.agent_session_id, "label": "manager-2"}
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "done", landing.error
    assert json.loads((gh / "state.json").read_text())["o/app#11"] == "MERGED"  # by repos.sh merge, its landing entry
    log = (gh / "log").read_text()
    assert f"pr comment 11 -R o/app --body {summary} (landing {landing.pk}, jira-sdlc-web) token" in log
    assert [s["step"] for s in landing.steps if s["step"] == "comment"] == ["comment"]
    # Merged by the app's landing: never "merged outside the app".
    assert Instance.objects.get(pk=one.pk).merged_outside_at is None
    assert not Event.objects.filter(type="instance.merged_outside").exists()

@pytest.mark.django_db
def test_a_comment_that_cant_be_posted_doesnt_fail_a_landing_that_merged(project, gh):  # noqa: F811
    _ready(project, gh)
    _setting(project, "approved-green")
    (gh / "fail-comment").touch()
    landing = Landing.objects.get(pk=_agent().post(URL, {}, format="json").json()["id"])
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "done" and landing.merged == ["o/app#11"]
    comment, = [s for s in landing.steps if s["step"] == "comment"]
    assert comment["ok"] is False and "addComment" in comment["detail"]

@pytest.mark.django_db
def test_a_merge_by_policy_needs_an_app_reviewer_runs_record_the_users_merge_takes_any(project, gh, staff):  # noqa: F811
    """Review run 571, finding 5, the user's decision ("Yours accepts any"): an agent's merge by policy requires each
    open head's jsw/review approval to name a reviewer run the app started for the issue; one a session or an executor
    run recorded, or another issue's run, is refused. The user's own Merge (and user.sh merge) takes any approval
    recorded on the heads: repos.sh merge reads it."""
    from core.models import Run

    one, review, _ = _ready(project, gh)
    _setting(project, "approved")
    agent = _agent()
    _record(gh, "session:0b6a1c1e-7d3f-4a51-9e2b-5c8d0f1a2b3c")
    assert "is no reviewer run of the app for DEM-1" in _refused(agent.post(URL, {}, format="json"))
    executor = Run.objects.create(project=project, kind="executor", status="done", issue_key="DEM-1", checkout_path="/x")
    _record(gh, f"app:{executor.pk}")
    assert "is no reviewer run of the app for DEM-1" in _refused(agent.post(URL, {}, format="json"))
    other = Run.objects.create(project=project, kind="reviewer", status="done", issue_key="DEM-2", checkout_path="/x")
    _record(gh, f"app:{other.pk}")
    assert "is no reviewer run of the app for DEM-1" in _refused(agent.post(URL, {}, format="json"))
    _record(gh, f"app:{review.pk}", creator="someone")  # a look-alike: not the PAT's account
    assert "carries no jsw/review approval" in _refused(agent.post(URL, {}, format="json"))
    (gh / f"review-{HEAD}.json").unlink()
    assert "carries no jsw/review approval" in _refused(agent.post(URL, {}, format="json"))
    _record(gh, f"app:{review.pk}")
    r = agent.post(URL, {}, format="json")
    assert r.status_code == 201, r.json()
    assert Landing.objects.get().policy["review_run"] == review.pk
    Landing.objects.all().delete()
    _record(gh, "session:0b6a1c1e-7d3f-4a51-9e2b-5c8d0f1a2b3c")  # the user's Merge: any approval on the heads
    r = staff.post(f"/api/v1/projects/demo/instances/{one.pk}/landings/", {}, format="json")
    assert r.status_code == 201, r.json()
    run_landing(r.json()["id"])
    assert Landing.objects.get().status == "done"


@pytest.mark.django_db
def test_a_failing_a_running_or_no_check_is_refused_and_when_approved_needs_none(project, gh):  # noqa: F811
    """JSW-92: "CI green" is the machine's reading of the declared CI gate on each open head (``repos.sh next``'s ci,
    which keeps runs per workflow and event, item 162), never a count of the app's own."""
    _ready(project, gh, ci="red")
    _setting(project, "approved-green")
    agent = _agent()
    assert "o/app#11 on aaaaaaaaaaaa: its CI reads red" in _refused(agent.post(URL, {}, format="json"))
    _ready(project, gh, ci="pending")
    assert "its CI reads pending" in _refused(agent.post(URL, {}, format="json"))
    _ready(project, gh, ci="-")
    assert "no CI gate is declared for it" in _refused(agent.post(URL, {}, format="json"))
    _setting(project, "approved")  # a project without CI
    r = agent.post(URL, {}, format="json")
    assert r.status_code == 201, r.json()
    assert Landing.objects.get().policy["summary"] == (
        "merged by manager-2 for s under agents when approved: APPROVED at `aaaaaaa`")

@pytest.mark.django_db
def test_approved_and_green_takes_a_check_judged_after_the_land_while_a_member_is_open(project, gh):  # noqa: F811
    """JSW-178 (item 406): under "approved and checks are green" the workspace's PR may read after-land while a member PR of
    the set is open, and the record on the PRs says which check is judged later; every other must be green, and after-land
    with no member open, on a member, or with no check named, is refused."""
    record_branches(os.path.join(project.repo_path, "lib"))
    _ready(project, gh)
    _setting(project, "approved-green")
    agent = _agent()
    later = {**_pr(".", 11), "ci": "after-land", "checks": "after-land contracts.yml"}
    for prs, said in (
            ([later], "o/app#11 on aaaaaaaaaaaa: its CI reads after-land"),  # no member is open
            ([later, {**_pr("lib", 7, "o/lib"), "ci": "pending"}], "o/lib#7 on aaaaaaaaaaaa: its CI reads pending"),
            ([later, {**_pr("lib", 7, "o/lib"), "ci": "red"}], "o/lib#7 on aaaaaaaaaaaa: its CI reads red"),
            ([{**_pr(".", 11), "ci": "red"}, {**_pr("lib", 7, "o/lib"), "ci": "green"}], "o/app#11 on aaaaaaaaaaaa: its CI reads red"),
            ([{**_pr(".", 11), "ci": "after-land"}, {**_pr("lib", 7, "o/lib"), "ci": "green"}], "its CI reads after-land"),
            ([{**_pr(".", 11), "ci": "green"}, {**_pr("lib", 7, "o/lib"), "ci": "after-land", "checks": "after-land ci.yml"}],
             "o/lib#7 on aaaaaaaaaaaa: its CI reads after-land")):
        _prs(gh, "DEM-1", *prs)
        assert said in _refused(agent.post(URL, {}, format="json"))
    _prs(gh, "DEM-1", later, {**_pr("lib", 7, "o/lib"), "ci": "green"})
    r = agent.post(URL, {}, format="json")
    assert r.status_code == 201, r.json()
    policy = Landing.objects.get().policy
    assert policy["checks_green"] == 1
    assert policy["after_land"] == [{"slug": "o/app", "number": 11, "workflows": ["contracts.yml"]}]
    assert policy["summary"] == (
        "merged by manager-2 for s under agents when approved and green: APPROVED at `aaaaaaa`, CI green on 1 PR; "
        "contracts.yml on o/app#11 judged later, once the members have merged and before o/app#11 does")


@pytest.mark.django_db
def test_an_issue_the_machine_reads_in_conflict_is_refused_with_its_reason(project, gh):  # noqa: F811
    _ready(project, gh)
    _setting(project, "approved-green")
    (gh / "next-DEM-1.txt").write_text("key=DEM-1\nkind=single\nstate=conflict\naction=resolve\nwho=model\n"
                                       "reason=conflicts with origin/development in .: app.py\n")
    assert _refused(_agent().post(URL, {}, format="json")) == (
        "not merged: repos.sh next reads conflict: conflicts with origin/development in .: app.py")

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
    _ready(project, gh)
    _setting(project, "approved-green")
    landing = Landing.objects.get(pk=_agent().post(URL, {}, format="json").json()["id"])
    _prs(gh, "DEM-1", {**_pr(".", 11), "base": "main"})  # retargeted on GitHub while it was queued
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "failed" and "always the human" in landing.error and _merges(gh) == []


@pytest.mark.django_db
def test_a_queued_policy_landing_reads_the_setting_again_before_it_merges(project, gh):  # noqa: F811
    _ready(project, gh)
    _setting(project, "approved-green")
    landing = Landing.objects.get(pk=_agent().post(URL, {}, format="json").json()["id"])
    _setting(project, "you", level="issue", key="DEM-1")  # the user takes it back while it waits
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "failed" and _merges(gh) == []
    assert landing.error.startswith('not merged: the setting for DEM-1 is now "You merge"')
    assert landing.steps[-1]["ok"] is False


SESSION = "session:0b6a1c1e-7d3f-4a51-9e2b-5c8d0f1a2b3c"


@pytest.mark.django_db
def test_a_policy_landing_checks_the_app_reviewers_record_again_before_each_merge_call(project, gh, settings,  # noqa: F811
                                                                                        monkeypatch):
    """Review run 573: the provenance of the approval (an app reviewer run's record on each open head) is checked again
    when the landing runs, before every ``repos.sh merge`` call, never only when it was asked: a head approved outside
    the app while the landing waited, in the queue or on CI between calls, is refused unmerged. Review run 575: the root
    head this landing's own lander made carries no record of its own. The call that stops on the landing PR's CI names
    it (``landed=``, the contract's ``merge-landed-ci-pending``: what the real script prints there), and it is the
    lander's only when its parents are what this landing checked (or the base): a commit pushed under it isn't."""
    import time

    from core import landing as landing_mod
    from core.tests.test_contracts import cases
    from core.tests.test_landing import _answers, _merge_calls

    _, review, _ = _ready(project, gh)
    _setting(project, "approved")
    landing = Landing.objects.get(pk=_agent().post(URL, {}, format="json").json()["id"])
    _record(gh, SESSION)  # approved outside the app while the landing was queued
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "failed" and _merge_calls(gh) == [] and landing.merged == []
    assert landing.error.startswith("not merged: o/app#11 on aaaaaaaaaaaa: its approval (v1 approved · reviewer · run "
                                    "session:") and "is no reviewer run of the app for DEM-1" in landing.error
    settings.JSW_LANDING_CI_WAIT_S, settings.JSW_LANDING_CI_POLL_S = 30, 1
    real_sleep = time.sleep
    merge = cases("repos-merge")
    stopped, landed = merge["merge-ci-pending"], merge["merge-landed-ci-pending"]
    lander = next(line[7:] for line in landed.stdout.splitlines() if line.startswith("landed="))
    for case, meanwhile, under, ends, calls in (
            (stopped, SESSION, None, "failed", 1),  # the same head, approved outside the app meanwhile
            (landed, None, "f" * 40, "failed", 1),  # the lander's commit on one pushed under it, never checked
            (landed, None, HEAD, "done", 2)):  # the lander's commit on the head this landing checked
        Landing.objects.all().delete()
        for name in ("merge-log", "head-o_app-11"):
            (gh / name).unlink(missing_ok=True)
        _record(gh, f"app:{review.pk}")
        landing = Landing.objects.get(pk=_agent().post(URL, {}, format="json").json()["id"])
        _answers(gh, "DEM-1", (case.code, case.stdout))

        def on_ci(seconds, meanwhile=meanwhile, case=case):  # while it waits on the root's CI
            if seconds <= 0.05:  # subprocess's own wait for a child to exit, before any merge call on a busy machine
                return real_sleep(seconds)
            if meanwhile:
                _record(gh, meanwhile)  # a new approval outside the app
            if case is landed:
                (gh / "head-o_app-11").write_text(lander)  # the landing PR's head is the lander's commit now
            real_sleep(seconds)

        monkeypatch.setattr(time, "sleep", on_ci)
        monkeypatch.setattr(landing_mod, "_parents", lambda cwd, sha, under=under: [under] if sha == lander else None)
        run_landing(landing.pk)
        monkeypatch.setattr(time, "sleep", real_sleep)
        landing.refresh_from_db()
        assert (landing.status, len(_merge_calls(gh))) == (ends, calls), landing.error
        if case is landed:
            assert "acme/app#11" in landing.merged and any(s["step"] == "land" and lander in s["detail"]
                                                           for s in landing.steps)
        if meanwhile:
            assert "is no reviewer run of the app for DEM-1" in landing.error
        elif ends == "failed":
            # its first call merged the member before it waited on the root's CI: partly merged, never "not merged"
            assert landing.error.startswith("partly merged: acme/app#11 merged; ")
            assert f"It stopped on: o/app#11 on {lander} carries no jsw/review approval" in landing.error


@pytest.mark.django_db
def test_a_policy_landing_refuses_on_an_unknown_read(project, gh):  # noqa: F811
    """Review run 575: a read of ``repos.sh next`` that wasn't complete (``state=unknown``) names only the repos it could
    read, so a check on its rows would cover only those: the landing refuses, nothing merged."""
    from core.tests.test_landing import _merge_calls

    _ready(project, gh)
    _setting(project, "approved")
    landing = Landing.objects.get(pk=_agent().post(URL, {}, format="json").json()["id"])
    (gh / "next-DEM-1.txt").write_text(
        "key=DEM-1\nkind=single\nstory=-\nbranch=feature/DEM-1-x\nbase=development\nstate=unknown\naction=-\nwho=-\n"
        "code=-\nfrom=-\nrefresh=at-gates\nbehind=no\nblocked_by=-\nnotice=-\nreason=GitHub couldn't list web's PRs\n"
        "repo\tslug\tpr\tstate\tbase\thead\treview\tci\n.\to/app\t11\tOPEN\tdevelopment\taaaaaaaaaaaa\tsuccess\tgreen\n")
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "failed" and _merge_calls(gh) == []
    assert landing.error == ("not merged: repos.sh next reads unknown (GitHub couldn't list web's PRs), so not every "
                             "open head is known; this landing merged nothing; still open: o/app#11")


def test_the_lander_vouches_for_its_commit_only_on_what_was_checked_or_the_base(tmp_path):
    """Review run 575: the lander's commit stands in for a record only when each parent is a head this landing checked,
    or already on the base (no root work of its own, the base merged in): never on a commit pushed under it, nor when
    git can't read it."""
    from core.landing import lander_vouched

    def git(*args):
        return subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    git("init", "-q", "-b", "development")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base")
    base = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/development", base)
    tree = git("rev-parse", "HEAD^{tree}")

    def commit(message, *parents):
        ps = [a for p in parents for a in ("-p", p)]
        return git("-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", tree, *ps, "-m", message)

    checked = commit("checked", base)  # the root's head this landing checked
    pushed = commit("pushed", checked)  # a push under the lander's
    on_checked, on_pushed, on_base = commit("land", checked), commit("land", pushed), commit("land", base)
    two = commit("land two", checked, base)  # the lander merged the base in
    seen = {checked[:12]}
    assert lander_vouched(str(tmp_path), on_checked[:12], seen, "development")
    assert lander_vouched(str(tmp_path), two[:12], seen, "development")
    assert lander_vouched(str(tmp_path), on_base[:12], set(), "development")  # no root work of its own
    assert not lander_vouched(str(tmp_path), on_pushed[:12], seen, "development")
    assert not lander_vouched(str(tmp_path), on_checked[:12], set(), "development")  # its parent never checked
    assert not lander_vouched(str(tmp_path), "0123456789ab", seen, "development")  # git can't read it
    assert not lander_vouched(str(tmp_path), on_base[:12], set(), "-")  # no base to read


@pytest.mark.django_db
def test_a_landing_checked_without_ci_stops_once_the_setting_asks_for_green(project, gh):  # noqa: F811
    _ready(project, gh, ci="-")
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
    (gh / "next-DEM-1.txt").write_text("key=DEM-1\nkind=single\nstate=in-review\naction=review\nwho=model\n"
                                       "reason=no jsw/review success covers o/app#11's head\n")
    assert _refused(_agent().post(URL, {}, format="json")) == (
        "not merged: repos.sh next reads in-review: no jsw/review success covers o/app#11's head")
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
    assert landing.agent_session is None and r.json()["id"] == landing.pk  # no session's (JSW-116)
    assert Event.objects.get(type="landing.queued").payload["by_agent_session"] is None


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
    """JSW-93: the machine's read (``repos.sh next``) starting to read merged raises it, as the gate's did."""
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    read_next(project, "DEM-1")  # PR open
    _prs(gh, "DEM-1", _pr(".", 11), state="MERGED")  # by hand on GitHub
    read_next(project, "DEM-1")
    one.refresh_from_db()
    assert one.merged_outside_at is not None
    event = Event.objects.get(type="instance.merged_outside")
    assert event.payload == {"key": "DEM-1", "reason": "fake next reads merged"}
    assert InstanceSerializer(one).data["machine"]["outside_at"] is not None
    read_next(project, "DEM-1")  # read again: one event, kept
    assert Event.objects.filter(type="instance.merged_outside").count() == 1
    _prs(gh, "DEM-1", _pr(".", 12))  # new work: the card goes
    read_next(project, "DEM-1")
    one.refresh_from_db()
    assert one.merged_outside_at is None


@pytest.mark.django_db
def test_a_landing_of_the_app_that_merged_isnt_outside(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    Landing.objects.create(project=project, instance=one, issue_key="DEM-1", worktree_path=one.worktree_path,
                           branch=one.branch, status="failed", merged=["https://github.com/o/app/pull/11"])
    _prs(gh, "DEM-1", _pr(".", 11), state="MERGED")
    read_next(project, "DEM-1")
    one.refresh_from_db()
    assert one.merged_outside_at is None and not Event.objects.filter(type="instance.merged_outside").exists()


@pytest.mark.django_db
def test_the_sync_finds_a_hand_merge_of_an_approved_issue(project, gh):  # noqa: F811
    """JSW-93: the sync's machine read (``machine.read_project``, every tracked issue not merged yet) finds it, where
    the deleted ``repos.sh gate`` was read for the approved ones."""
    from core.machine import answer_of, read_project

    one, _, _ = _ready(project, gh)
    read_next(project, "DEM-1")  # the machine's last read, before the hand merge: approved
    assert answer_of(project, "DEM-1").state == "approved"
    _prs(gh, "DEM-1", _pr(".", 11), state="MERGED")  # merged on GitHub by hand
    assert "DEM-1" in read_project(project)["read"]
    one.refresh_from_db()
    assert answer_of(project, "DEM-1").state == "merged" and one.merged_outside_at is not None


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
