"""JSW-33: a paused merge conflict is resolved by the agent or by hand, reviewed, and the flow resumes; grants answer
the pause's question ahead of time.

The fake gate and ``conflicts`` are ``test_landing``'s (``FAKE_GATE``): ``$HOME/gh/paused-<KEY>`` pauses the gate,
``sensitive-<KEY>`` gives its ``sensitive=`` line, ``unknown-<KEY>`` makes it a ``stop`` that couldn't read the state.
A run is never really started here: the tests queue it, then finish it as its skill would (status, outcome, marker)
and call ``resolutions.run_ended``, as ``setup_runs.after_run`` does.
"""

import json
import subprocess
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core import conflicts, grants, landing as landings, resolutions
from core.landing import LandingRefused, queue_landing, refusal, run_landing
from core.models import Event, Grant, Instance, Landing, Resolution, Run
from core.serializers import InstanceSerializer
from core.setup_runs import reviewed_heads
from core.tests.test_instances import GIT, _git, home, staff  # noqa: F401 - fixtures
from core.tests.test_landing import _approve, _merges, _pr, _prs, _row, gh, project  # noqa: F401 - fixtures

REASON = "conflicts with origin/development in the root: core/landing.py"


def _pause(gh, key="DEM-1", reason=REASON, sensitive=""):  # noqa: F811
    (gh / f"paused-{key}").write_text(reason)
    if sensitive:
        (gh / f"sensitive-{key}").write_text(sensitive)
    (gh / f"conflicts-{key}.tsv").write_text(
        f".\torigin/development\tconflict\tcore/landing.py\t{sensitive.replace('.:', '') or '-'}\t-\n")


def _resolve(gh, key="DEM-1"):  # noqa: F811
    (gh / f"paused-{key}").unlink()
    (gh / f"conflicts-{key}.tsv").write_text(".\torigin/development\tclean\t-\t-\t-\n")


def _finish(run, *, outcome, marker, status="done"):
    run.status, run.outcome, run.marker, run.finished = status, outcome, marker, timezone.now()
    run.save()
    resolutions.run_ended(run)
    run.refresh_from_db()
    return run


def _read(instance):
    """The worktree's conflicts and gate read again, as the sync or Refresh does."""
    conflicts.check_instance(instance, [], gate=True)
    instance.refresh_from_db()
    return instance


def _card(instance):
    instance.refresh_from_db()
    return InstanceSerializer(instance).data["merge"]


# --- grants ------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_an_issue_grant_overrides_the_project_both_ways_and_expired_or_cleared_is_none(project):  # noqa: F811
    s = "resolve-conflicts"
    assert grants.resolve(project, s, "DEM-1") is None
    p = grants.set_grant(project, scope=s, level="project", allow=True, by="admin")
    assert grants.allows(project, s, "DEM-1") == p and grants.allows(project, s, "DEM-2") == p
    deny = grants.set_grant(project, scope=s, level="issue", issue_key="DEM-1", allow=False, by="admin")
    assert grants.resolve(project, s, "DEM-1") == deny and grants.allows(project, s, "DEM-1") is None
    assert grants.allows(project, s, "DEM-2") == p  # another issue keeps the project's
    # The other way: the project denies, an issue allows.
    p2 = grants.set_grant(project, scope=s, level="project", allow=False, by="admin")
    allow = grants.set_grant(project, scope=s, level="issue", issue_key="DEM-1", allow=True, by="admin")
    assert grants.allows(project, s, "DEM-1") == allow and grants.allows(project, s, "DEM-2") is None
    # Setting replaces: the old one is cleared, kept for the record, never read.
    p.refresh_from_db(), deny.refresh_from_db()
    assert p.cleared_by == "admin" and deny.cleared_at is not None and grants.state(deny) == "cleared"
    assert grants.current(project, s, "project") == p2
    # Expired is none: it falls back to the project's (a deny here), and shows as expired in the history.
    Grant.objects.filter(pk=allow.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    assert grants.resolve(project, s, "DEM-1") == p2 and grants.allows(project, s, "DEM-1") is None
    allow.refresh_from_db()
    history = grants.grants_payload(project, "DEM-1")["history"]
    assert {g["id"]: g["state"] for g in history}[allow.pk] == "expired"
    grants.clear_grant(p2, by="admin")
    assert grants.resolve(project, s, "DEM-1") is None
    with pytest.raises(grants.GrantRefused, match="cleared already"):
        grants.clear_grant(p2, by="admin")
    types = list(Event.objects.filter(subject_type="Grant").values_list("type", flat=True))
    assert types.count("grant.set") == 4 and types.count("grant.cleared") == 3


@pytest.mark.django_db
def test_grants_refuse_what_isnt_settable_and_the_api_is_staffs(project, staff):  # noqa: F811
    with pytest.raises(grants.GrantRefused, match="can't be granted yet"):
        grants.set_grant(project, scope="answer-recommended", level="project", by="admin")  # known, not settable
    with pytest.raises(grants.GrantRefused, match="scope must be one of"):
        grants.set_grant(project, scope="anything", level="project", by="admin")
    with pytest.raises(grants.GrantRefused, match="needs its issue_key"):
        grants.set_grant(project, scope="resolve-conflicts", level="issue", by="admin")
    with pytest.raises(grants.GrantRefused, match="in the past"):
        grants.set_grant(project, scope="resolve-conflicts", level="project", by="admin",
                         expires_at=(timezone.now() - timedelta(hours=1)).isoformat())
    anon = APIClient()
    assert anon.post("/api/v1/projects/demo/grants/", {"scope": "resolve-conflicts", "level": "project"},
                     format="json").status_code in (401, 403)
    later = (timezone.now() + timedelta(days=1)).isoformat()
    r = staff.post("/api/v1/projects/demo/grants/", {"scope": "resolve-conflicts", "level": "issue",
                                                      "issue_key": "DEM-1", "allow": True, "expires_at": later},
                   format="json")
    assert r.status_code == 201 and r.json()["grant"]["level"] == "issue" and r.json()["grant"]["expires_at"]
    assert r.json()["scopes"][0]["effective"]["id"] == r.json()["grant"]["id"]
    got = staff.get("/api/v1/projects/demo/grants/?issue=DEM-1").json()
    assert got["scopes"][0]["issue"]["set_by"] == "s" and got["scopes"][0]["project"] is None
    r = staff.post(f"/api/v1/projects/demo/grants/{r.json()['grant']['id']}/clear/", {}, format="json")
    assert r.status_code == 200 and r.json()["grant"]["state"] == "cleared" and r.json()["scopes"][0]["effective"] is None
    assert staff.post("/api/v1/projects/demo/grants/", {"scope": "nope", "level": "project"},
                      format="json").status_code == 400


# --- the pause's question, the agent, its review, the resume ---------------------------------------------


@pytest.mark.django_db
def test_without_a_grant_it_asks_then_the_agent_resolves_it_its_review_runs_and_the_landing_resumes(
        project, gh, staff):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _approve(one)
    queued = queue_landing(one, by="admin")
    _pause(gh)
    run_landing(queued.pk)  # the base moved while it was queued: the landing pauses, merging nothing
    queued.refresh_from_db()
    assert queued.status == "paused" and _merges(gh) == []
    card = _card(one)
    assert card["conflict"] and card["paused"] and card["resolution"] is None  # no grant: the card asks
    assert not one.own_runs().filter(kind="executor").exists()
    # "Let the agent resolve it": the executor in resolve mode, nothing else may start meanwhile.
    r = staff.post(f"/api/v1/projects/demo/instances/{one.pk}/resolution/", {"action": "agent"}, format="json")
    assert r.status_code == 201 and r.json()["merge"]["resolution"]["status"] == "resolving"
    res = resolutions.latest(one)
    resolver = res.resolver_run
    assert resolver.kind == "executor" and resolver.note.split("\n")[0] == "mode=resolve-conflicts"
    assert REASON in resolver.note and "sensitive=yes" not in resolver.note and res.started_by == "s"
    assert r.json()["merge"]["resolution"]["resolver_run"]["id"] == resolver.pk
    with pytest.raises(resolutions.ResolutionRefused, match="resolving already"):
        resolutions.start(one, by="s")
    # The resolver pushes its merge and ends with its marker: the gate no longer reads conflict, its review queues.
    _resolve(gh)
    _finish(resolver, outcome="resolved", marker="CONFLICT RESOLVED .@abc1234")
    res.refresh_from_db()
    assert res.status == "reviewing" and res.review_run is not None
    review = res.review_run
    assert review.kind == "reviewer" and review.note.split("\n")[0] == "mode=resolution-review"
    assert f"resolver run {resolver.pk}" in review.note and REASON in review.note
    one.refresh_from_db()
    assert one.gate_phase == "review" and _card(one)["paused"]  # truly blocking until the review approves
    assert "waits for its review" in landings.paused(one)  # no other review, landing or Merge starts meanwhile
    assert landings.paused(one, review_of=res) == ""  # only its own review may
    # The resolution review approves: the paused landing is carried on by a new one, and Merge comes back.
    _finish(review, outcome="approved", marker="APPROVED — the resolution keeps both sides")
    res.refresh_from_db()
    assert res.status == "approved"
    queued.refresh_from_db()
    resumed = Landing.objects.get(resumes=queued)
    assert queued.status == "resumed" and resumed.status == "queued" and resumed.requested_by == "admin"
    run_landing(resumed.pk)
    resumed.refresh_from_db()
    assert resumed.status == "done", resumed.error
    assert _merges(gh) == ["11 o/app"]
    types = [e for e in Event.objects.filter(subject_type="Resolution").values_list("type", flat=True)]
    assert types == ["resolution.started", "resolution.reviewing", "resolution.finished"]


@pytest.mark.django_db
def test_with_the_project_grant_it_resolves_with_no_question_and_says_which_grant(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    grant = grants.set_grant(project, scope="resolve-conflicts", level="project", allow=True, by="admin")
    _pause(gh)
    _read(one)  # the sync (or a landing, the merge check) reads the gate: the pause starts
    res = resolutions.latest(one)
    assert res is not None and res.status == "resolving" and res.grant == grant and res.started_by == ""
    assert res.resolver_run.requested_by == f"grant {grant.pk}" and "without asking" in res.resolver_run.note
    card = _card(one)
    assert card["grant"]["id"] == grant.pk and card["resolution"]["grant"]["set_by"] == "admin"
    # An issue grant that denies wins over the project's: the next pause asks.
    _resolve(gh)
    _finish(res.resolver_run, outcome="not_resolved", marker="CONFLICT NOT RESOLVED: stopped to ask")
    grants.set_grant(project, scope="resolve-conflicts", level="issue", issue_key="DEM-1", allow=False, by="admin")
    _pause(gh)
    _read(one)
    assert resolutions.latest(one).pk == res.pk  # no new resolver: it asks


@pytest.mark.django_db
def test_a_sensitive_path_asks_even_with_the_grant_and_a_human_may_still_choose_the_agent(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    grant = grants.set_grant(project, scope="resolve-conflicts", level="project", allow=True, by="admin")
    _pause(gh, reason="conflicts with origin/development in the root: stack", sensitive=".:stack")
    _read(one)
    assert one.gate_sensitive == [".:stack"]
    assert resolutions.latest(one) is None  # granted, but a sensitive path always asks
    card = _card(one)
    assert card["conflict"] and card["sensitive"] == [".:stack"] and card["grant"]["id"] == grant.pk
    with pytest.raises(resolutions.ResolutionRefused, match="sensitive paths always ask"):
        resolutions.start(one, grant=grant)
    res = resolutions.start(one, by="s", for_issue=True)  # the human's choice: it says so to the resolver
    assert "sensitive=yes" in res.resolver_run.note.split("\n")[1] and res.sensitive == [".:stack"]
    issue_grant = grants.current(project, "resolve-conflicts", "issue", "DEM-1")
    assert issue_grant is not None and issue_grant.allow and issue_grant.set_by == "s"  # "…and for the rest of it"


@pytest.mark.django_db
def test_a_hand_resolution_needs_the_resolution_review_before_merge_comes_back(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _approve(one)  # approved before the base moved
    _pause(gh)
    _read(one)
    with pytest.raises(LandingRefused, match="paused by a merge conflict"):
        queue_landing(one, by="s")
    _resolve(gh)  # merged, resolved and pushed by hand
    _read(one)
    res = resolutions.latest(one)
    assert res.by == "hand" and res.status == "reviewing" and res.review_run.note.startswith("mode=resolution-review")
    assert "by hand" in res.review_run.note
    # The earlier approval doesn't count: Merge stays refused until the resolution review approves.
    assert "waits for its review" in landings.paused(one)
    _finish(res.review_run, outcome="changes_requested", marker="CHANGES REQUESTED — drops DEM-2's marker")
    res.refresh_from_db()
    assert res.status == "failed" and "drops DEM-2's marker" in res.error
    assert "wasn't approved" in landings.paused(one) and _card(one)["paused"]  # stays paused, with that reason
    # After a fix, the resolution is reviewed again.
    again = resolutions.review_again(one, by="s")
    assert again.status == "reviewing" and again.review_run is not None and again.pk != res.pk
    _finish(again.review_run, outcome="approved", marker="APPROVED — fixed")
    assert landings.paused(one) == "" and refusal(one) == ""


@pytest.mark.django_db
def test_a_merged_issue_is_never_paused_by_a_failed_resolution(project, gh):  # noqa: F811
    """JSW-92, backlog item 150: merged ends a pause because the story machine reads it merged (``repos.sh next``),
    whatever its last resolution recorded; until it does, the failed resolution holds it."""
    from core.models import MachineAnswer

    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _approve(one)
    _pause(gh)
    _read(one)
    _resolve(gh)
    _read(one)
    res = resolutions.latest(one)
    _finish(res.review_run, outcome="changes_requested", marker="CHANGES REQUESTED — drops DEM-2's marker")
    assert "wasn't approved" in landings.paused(one)
    MachineAnswer.objects.create(project=project, issue_key="DEM-1", kind="single", state="in-review")
    assert "wasn't approved" in landings.paused(one)  # not merged: still held
    MachineAnswer.objects.filter(issue_key="DEM-1").update(state="merged")  # merged by hand, the machine read it
    assert landings.paused(one) == "" and not _card(one)["paused"]


@pytest.mark.django_db
def test_a_resolver_that_didnt_resolve_fails_and_the_card_asks_again(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _pause(gh)
    _read(one)
    res = resolutions.start(one, by="s")
    _finish(res.resolver_run, outcome="not_resolved", marker="CONFLICT NOT RESOLVED: a file the gate didn't name")
    res.refresh_from_db()
    assert res.status == "failed" and "a file the gate didn't name" in res.error
    card = _card(one)
    assert card["conflict"] and card["resolution"]["status"] == "failed"
    assert resolutions.start(one, by="s").status == "resolving"  # asked again, it can start again
    # A resolver that says resolved while the gate still reads conflict fails too.
    res = resolutions.latest(one)
    _finish(res.resolver_run, outcome="resolved", marker="CONFLICT RESOLVED .@abc1234")
    res.refresh_from_db()
    assert res.status == "failed" and "still reads conflict" in res.error


def test_the_resolvers_marker_is_its_last_line():
    full = "f" * 40
    assert resolutions.resolver_marker(f"report…\n\nCONFLICT RESOLVED .@abc1234 app@{full}\n") == (
        f"CONFLICT RESOLVED .@abc1234 app@{full}", "resolved")
    assert resolutions.resolver_marker("`CONFLICT NOT RESOLVED: sensitive path .:stack needs a human`") == (
        "CONFLICT NOT RESOLVED: sensitive path .:stack needs a human", "not_resolved")
    assert resolutions.resolver_marker("CONFLICT RESOLVED .@abc1234\nthen more text") == ("", "")


@pytest.mark.parametrize("line", [
    "CONFLICT RESOLVED",  # no repo@sha
    "CONFLICT RESOLVEDX .@abc1234",
    "CONFLICT RESOLVED: .@abc1234",
    "CONFLICT RESOLVED .@abc",  # a sha shorter than 7
    "CONFLICT RESOLVED .@ABC1234",  # not lowercase hex
    "CONFLICT RESOLVED .@abc1234 and more",
    "CONFLICT RESOLVED app",
    "CONFLICT RESOLVED  .@abc1234",  # two spaces
    "CONFLICT NOT RESOLVED",  # no reason
    "CONFLICT NOT RESOLVED:",
    "CONFLICT NOT RESOLVED because",  # no colon
    "CONFLICT NOT RESOLVEDX: why",
    "the CONFLICT RESOLVED .@abc1234",
])
def test_a_near_miss_is_no_marker(line):
    assert resolutions.resolver_marker(f"report…\n{line}\n") == ("", "")


# --- JSW-32's review findings ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_stop_that_couldnt_read_the_state_keeps_a_remembered_conflict(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _pause(gh)
    _read(one)
    assert one.gate_phase == "conflict"
    (gh / "unknown-DEM-1").write_text("")  # a failed fetch: the gate says stop, unknown=conflicts
    _read(one)
    assert one.gate_phase == "conflict" and one.gate_reason == REASON and _card(one)["paused"]
    # A stop that is the gate's decision (not unknown) still replaces it.
    landings.remember_gate(one.pk, {"phase": "stop", "reason": "a closed PR"})
    one.refresh_from_db()
    assert one.gate_phase == "stop"


@pytest.mark.django_db
def test_an_approval_covers_only_the_branch_tips_its_run_ended_on(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    wt = one.worktree_path
    _git(wt, *GIT, "commit", "-q", "--allow-empty", "-m", "the reviewed tip")
    _git(wt, "update-ref", f"refs/remotes/origin/{one.branch}", "HEAD")
    review = _approve(one)
    review.heads = reviewed_heads(review)
    review.save()
    tip = subprocess.run(["git", "-C", wt, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    assert review.heads == {".": tip}
    assert refusal(one) == ""
    # A merge resolved by hand and pushed, no run in the app: the fetched tip moves past what the review saw.
    _git(wt, *GIT, "commit", "-q", "--allow-empty", "-m", "a hand merge")
    _git(wt, "update-ref", f"refs/remotes/origin/{one.branch}", "HEAD")
    assert refusal(one).startswith(f"the branch moved since the approval (reviewer run {review.pk}): the root ")
    # A run from before tips were kept is judged as before.
    Run.objects.filter(pk=review.pk).update(heads={})
    assert refusal(one) == ""


def _reviewed_tip(one, gh):  # noqa: F811
    """An approval of the worktree's current commit, its tip kept, the PR's head on GitHub that same commit."""
    wt = one.worktree_path
    _git(wt, *GIT, "commit", "-q", "--allow-empty", "-m", "the reviewed tip")
    _git(wt, "update-ref", f"refs/remotes/origin/{one.branch}", "HEAD")
    tip = subprocess.run(["git", "-C", wt, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    review = _approve(one)
    review.heads = reviewed_heads(review)
    review.save()
    _view_head(gh, tip)
    return review, tip


def _view_head(gh, sha):  # noqa: F811
    (gh / "view-o_app-11.json").write_text(json.dumps({"files": [], "changedFiles": 0, "mergeable": "MERGEABLE",
                                                       "mergeStateStatus": "CLEAN", "headRefOid": sha}))


def _a_push(one):
    """A commit pushed to origin's branch from elsewhere: the worktree has it, but its ``origin/<branch>`` doesn't."""
    _git(one.worktree_path, *GIT, "commit", "-q", "--allow-empty", "-m", "pushed by hand, never reviewed")
    return subprocess.run(["git", "-C", one.worktree_path, "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


@pytest.mark.django_db
def test_a_push_not_fetched_yet_is_refused_at_merge_with_the_pr_s_head_on_github(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    review, tip = _reviewed_tip(one, gh)
    assert refusal(one) == ""
    pushed = _a_push(one)
    _view_head(gh, pushed)  # GitHub has the push; the worktree's origin/<branch> is still the reviewed tip
    assert refusal(one) == ""  # what the stale ref shows
    with pytest.raises(LandingRefused, match=rf"^the PR moved since the approval \(reviewer run {review.pk}\): "
                                             rf"o/app#11 {tip[:12]}→{pushed[:12]}\. Re-run the reviewer"):
        queue_landing(one, by="s")
    assert merge_check_refusal(one).startswith("the PR moved since the approval")
    assert not Landing.objects.exists()


@pytest.mark.django_db
def test_a_root_tip_land_check_cant_tell_about_yet_is_said_so_not_taken_as_moved(project, gh):  # noqa: F811
    """JSW-102: the two approval checks that use covered_head (the PR's head on GitHub, heads_refusal; the fetched tip,
    moved_since) read land --check's unknown as "can't tell yet": not covered, and not "moved, re-run the reviewer"."""
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    review, tip = _reviewed_tip(one, gh)
    lander = _a_push(one)  # stands for the lander's commit on the approved tip
    (gh / f"check-unknown-{lander}").write_text("99")
    _view_head(gh, lander)  # on GitHub, not fetched here yet
    with pytest.raises(LandingRefused, match=rf"^can't tell yet whether the root's new tip is the lander's commit on the "
                                             rf"approved one: o/app#11 {tip[:12]}→{lander[:12]} \(web {lander[:12]}: "):
        queue_landing(one, by="s")
    _git(one.worktree_path, "update-ref", f"refs/remotes/origin/{one.branch}", lander)  # fetched
    assert refusal(one).startswith(f"can't tell yet whether the root's new tip is the lander's commit on the approved "
                                   f"one: {tip[:7]}→{lander[:7]} (")
    # A caller that doesn't ask for the unknowns gets the safe reading: moved, never "not moved".
    assert landings.moved_since(review, one) == [f"the root {tip[:7]}→{lander[:7]}"]
    (gh / f"check-unknown-{lander}").unlink()  # it answers: not a lander commit
    assert refusal(one).startswith(f"the branch moved since the approval (reviewer run {review.pk}): the root ")
    (gh / f"covers-{lander}").write_text(tip)  # it answers: a lander commit on the approved tip
    assert refusal(one) == ""
    assert not Landing.objects.exists()


class _Steps:
    def __init__(self):
        self.steps = []

    def step(self, step, detail, ok=True):
        self.steps.append((step, ok, detail))


@pytest.mark.django_db
def test_a_landing_reads_an_unknown_check_of_the_root_tip_again_before_it_refuses(project, gh, settings):  # noqa: F811
    """JSW-102 revision 1: a landing that starts with the root already past the approval (queued again right after a
    lander whose check hadn't answered) reads land --check's unknown again for a while, as the landing PR's head is:
    covered once it answers; past the bound, the refusal says what to do."""
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    review, tip = _reviewed_tip(one, gh)
    lander = _a_push(one)
    _git(one.worktree_path, "update-ref", f"refs/remotes/origin/{one.branch}", lander)
    (gh / f"covers-{lander}").write_text(tip)
    (gh / f"check-unknown-{lander}").write_text("2")
    settings.JSW_LANDING_CHECK_WAIT_S, settings.JSW_LANDING_CHECK_POLL_S = 60, 0
    progress = _Steps()
    assert landings.refusal_waiting(one, progress, lambda: True) == ""
    assert [(step, ok) for step, ok, _ in progress.steps] == [("check", True), ("check", True)]
    assert progress.steps[-1][2].endswith("answered")
    (gh / f"check-unknown-{lander}").write_text("99")
    settings.JSW_LANDING_CHECK_WAIT_S = 0
    reason = landings.refusal_waiting(one, _Steps(), lambda: True)
    assert reason.startswith("can't tell yet whether the root's new tip") and "re-run the reviewer" in reason


@pytest.mark.django_db
@pytest.mark.parametrize("unknown, where", [("2", "start"), ("1 2", "review")])
def test_a_landing_waits_out_an_unknown_check_of_the_root_tip_and_merges(project, gh, settings, unknown, where):  # noqa: F811
    """JSW-102 revision 2: land() itself reads an unknown land --check on the root's tip again, at its start and before
    it merges in the review phase (refusal_waiting): it lands once the check answers. Without the bounded retry it
    would stop at once with "can't tell yet"."""
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    review, tip = _reviewed_tip(one, gh)
    lander = _a_push(one)  # the lander's commit on the approved tip, fetched here
    _git(one.worktree_path, "update-ref", f"refs/remotes/origin/{one.branch}", lander)
    (gh / f"covers-{lander}").write_text(tip)
    landing = queue_landing(one, by="s")
    (gh / f"check-unknown-{lander}").write_text(unknown)  # "1 2": the start's read answers, the review phase's don't
    settings.JSW_LANDING_CHECK_WAIT_S, settings.JSW_LANDING_CHECK_POLL_S = 60, 0
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "done", landing.error
    assert _merges(gh) == ["11 o/app"]
    steps = [s["step"] for s in landing.steps]
    checks = [i for i, step in enumerate(steps) if step == "check"]
    assert len(checks) == 2 and all(landing.steps[i]["ok"] for i in checks)
    if where == "start":
        assert checks == [0, 1] and steps[2] == "gate"
    else:
        assert steps[0] == "gate" and checks[0] > 0 and steps[checks[1] + 1] == "merge"


def merge_check_refusal(one):
    return landings.merge_check(Instance.objects.get(pk=one.pk))["refusal"]


@pytest.mark.django_db
def test_a_push_after_the_landing_was_queued_is_seen_after_the_gate_s_fetch_and_nothing_merges(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    review, tip = _reviewed_tip(one, gh)
    landing = queue_landing(one, by="s")
    pushed = _a_push(one)
    _view_head(gh, pushed)
    (gh / "fetch-DEM-1").write_text(pushed)  # the gate's fetch brings it
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "failed"
    assert landing.error.startswith(f"not merged: the branch moved since the approval (reviewer run {review.pk}): the root ")
    assert _merges(gh) == []


@pytest.mark.django_db
def test_each_merge_is_pinned_to_the_reviewed_head(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    review, tip = _reviewed_tip(one, gh)
    landing = queue_landing(one, by="s")
    _view_head(gh, _a_push(one))  # pushed after the gate read the branch: only GitHub knows
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "failed" and "Head branch was modified" in landing.error
    assert f"pr merge 11 -R o/app --merge --match-head-commit {tip} token" in (gh / "log").read_text()
    assert json.loads((gh / "state.json").read_text())["o/app#11"] == "OPEN"  # GitHub refused it
    # Unmoved, it merges, still pinned.
    _view_head(gh, tip)
    landing = queue_landing(one, by="s")
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "done", landing.error
    assert json.loads((gh / "state.json").read_text())["o/app#11"] == "MERGED"
    assert Instance.objects.get(pk=one.pk).gate_sensitive == []


@pytest.mark.django_db
def test_the_sweep_queues_a_waiting_resolution_review_each_minute_without_an_instance_sync(project, gh, monkeypatch):  # noqa: F811
    """JSW-68 (I-13): a review that couldn't start (the worktree was busy) is queued by the liveness sweep's minute, with
    no lost run found and no instance sync."""
    from core import liveness

    monkeypatch.setattr("core.instances.sync_project_instances", lambda _p: pytest.fail("no instance sync is needed"))
    one = _row(project, "DEM-1")
    res = Resolution.objects.create(project=project, instance=one, issue_key=one.issue_key,
                                    worktree_path=one.worktree_path, status="reviewing", by="hand")
    found = liveness.sweep(project)
    assert "runs" not in found
    res.refresh_from_db()
    assert res.review_run is not None and res.review_run.note.startswith(resolutions.REVIEW_LINE)


@pytest.mark.django_db
def test_a_review_ending_on_a_resolution_already_ended_resumes_nothing(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    res = Resolution.objects.create(project=project, instance=one, issue_key=one.issue_key,
                                    worktree_path=one.worktree_path, status="reviewing", by="hand")
    held = Landing.objects.create(project=project, instance=one, issue_key=one.issue_key,
                                  worktree_path=one.worktree_path, branch=one.branch, status="paused")
    review = _approve(one)
    Resolution.objects.filter(pk=res.pk).update(status="failed")  # ended meanwhile (cancelled, or another caller)
    resolutions._review_ended(res, review)
    held.refresh_from_db()
    assert held.status == "paused" and not Landing.objects.filter(resumes=held).exists()
    assert not Event.objects.filter(type="resolution.finished").exists()
    # The one call that makes the transition resumes it.
    Resolution.objects.filter(pk=res.pk).update(status="reviewing")
    resolutions._review_ended(res, review)
    held.refresh_from_db()
    assert held.status == "resumed" and Landing.objects.filter(resumes=held).count() == 1


# --- JSW-47: a resolution's run stopped on the usage limit -------------------------------------------------------------------


@pytest.mark.django_db
def test_a_resolver_stopped_on_the_limit_keeps_its_resolution_and_its_resume_carries_it_on(project, gh):  # noqa: F811
    from core.setup_runs import prompt, queue_resume

    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _pause(gh)
    _read(one)
    res = resolutions.start(one, by="s")
    resolver = res.resolver_run
    resolver.session_id, resolver.limit_window = "sess-1", "five_hour"
    resolver.limit_resets_at = timezone.now() - timedelta(minutes=1)
    resolver.save()
    _finish(resolver, outcome="limit_stopped", marker="", status="failed")
    res.refresh_from_db()
    assert res.status == "resolving" and res.error == ""  # an interruption, not a failed resolution
    resolutions.advance(project)  # the sweep doesn't fail it either
    res.refresh_from_db()
    assert res.status == "resolving"
    assert "stopped on the usage limit" in resolutions.blocking(one)
    resumed = queue_resume(resolver, by="s")
    res.refresh_from_db()
    assert res.resolver_run_id == resumed.pk  # the resume is the resolution's resolver now
    assert resolutions.is_resolver(resumed)  # its marker is read as the resolver's
    assert prompt(resumed).startswith(resumed.note)
    _resolve(gh)
    _finish(resumed, outcome="resolved", marker="CONFLICT RESOLVED .@abc1234")
    res.refresh_from_db()
    assert res.status == "reviewing" and res.review_run is not None
