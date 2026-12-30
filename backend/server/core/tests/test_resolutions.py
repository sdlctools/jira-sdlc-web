"""JSW-33: a paused merge conflict is resolved by the agent or by hand, reviewed, and the flow resumes; grants answer
the pause's question ahead of time.

The fake ``repos.sh next`` (the story machine) and ``conflicts`` are ``test_landing``'s (``FAKE_REPOS``):
``$HOME/gh/paused-<KEY>`` makes the machine read ``conflict``, the conflict rows' ``sensitive`` column names the files a
human resolves, ``unknown-<KEY>`` makes the machine's read ``unknown``.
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
from core.landing import queue_landing, refusal, run_landing
from core.machine import answer_of
from core.models import Event, Grant, Instance, Landing, Resolution, Run
from core.serializers import InstanceSerializer
from core.setup_runs import reviewed_heads
from core.tests.test_instances import GIT, _git, home, staff  # noqa: F401 - fixtures
from core.tests.test_landing import _approve, _merges, _pr, _prs, _row, gh, project  # noqa: F401 - fixtures

REASON = "conflicts with origin/development in the root: core/landing.py"


def _pause(gh, key="DEM-1", reason=REASON, sensitive=""):  # noqa: F811
    (gh / f"paused-{key}").write_text(reason)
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
    """The worktree's conflicts and the machine read again, as the sync or Refresh does."""
    conflicts.check_instance(instance, [], read=True)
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
    # the base moved while it was queued: repos.sh merge refuses the conflict, merging nothing; the landing fails with
    # its reason and never pauses (JSW-92)
    (gh / "merge-DEM-1.json").write_text(json.dumps([{"exit": 1, "out": f"key=DEM-1\nerror=DEM-1 is conflict: {REASON}\n"}]))
    run_landing(queued.pk)
    queued.refresh_from_db()
    assert queued.status == "failed" and _merges(gh) == [] and REASON in queued.error
    _read(one)  # the instances' read of the machine shows the pause (the card), as before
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
    # The resolver pushes its merge and ends with its marker: the machine no longer reads conflict, its review queues.
    _resolve(gh)
    _finish(resolver, outcome="resolved", marker="CONFLICT RESOLVED .@abc1234")
    res.refresh_from_db()
    assert res.status == "reviewing" and res.review_run is not None
    review = res.review_run
    assert review.kind == "reviewer" and review.note.split("\n")[0] == "mode=resolution-review"
    assert f"resolver run {resolver.pk}" in review.note and REASON in review.note
    one.refresh_from_db()
    assert answer_of(project, "DEM-1").known == "approved" and _card(one)["paused"]  # blocking until it approves
    assert "waits for its review" in landings.paused(one)  # no other review, landing or Merge starts meanwhile
    assert landings.paused(one, review_of=res) == ""  # only its own review may
    # The resolution review approves: recorded, and Merge (asked again) lands it; no landing was waiting on it.
    _finish(review, outcome="approved", marker="APPROVED — the resolution keeps both sides")
    res.refresh_from_db()
    assert res.status == "approved" and not Landing.objects.filter(resumes=queued).exists()
    again = queue_landing(one, by="admin")
    run_landing(again.pk)
    again.refresh_from_db()
    assert again.status == "done", again.error
    assert json.loads((gh / "state.json").read_text())["o/app#11"] == "MERGED"
    types = [e for e in Event.objects.filter(subject_type="Resolution").values_list("type", flat=True)]
    assert types == ["resolution.started", "resolution.reviewing", "resolution.finished"]


@pytest.mark.django_db
def test_with_the_project_grant_it_resolves_with_no_question_and_says_which_grant(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    grant = grants.set_grant(project, scope="resolve-conflicts", level="project", allow=True, by="admin")
    _pause(gh)
    _read(one)  # the sync (or a landing, the merge check) reads the machine: the pause starts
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
    assert landings.conflict_sensitive(one) == [".:stack"]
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
def test_a_grant_reads_the_conflicts_again_before_it_starts_the_resolver_never_the_stored_rows(project, gh):  # noqa: F811
    """JSW-93 review, finding 2: the pause can start from any read of the machine (the merge check's, a landing's), with
    the rows the last conflict check kept still clean: their empty ``sensitive`` must never let a grant resolve a
    sensitive file. The grant reads the base rows again first; a sensitive file asks, and the card shows it."""
    from core import machine

    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _read(one)  # clean: the stored rows say nothing conflicts
    grants.set_grant(project, scope="resolve-conflicts", level="project", allow=True, by="admin")
    _pause(gh, reason="conflicts with origin/development in the root: stack", sensitive=".:stack")
    machine.read_next(project, "DEM-1", by="merge check")  # the pause starts here, no conflict check before it
    one.refresh_from_db()
    assert resolutions.latest(one) is None  # asked: the file read now is sensitive
    assert landings.conflict_sensitive(one) == [".:stack"] and _card(one)["sensitive"] == [".:stack"]
    log = (gh / "conflicts-log").read_text().splitlines()
    assert log[-1] == f"conflicts --branch {one.branch}"  # against the base alone, read at the grant's decision


@pytest.mark.django_db
@pytest.mark.parametrize("why", ["the read fails", "no base conflict in it"])
def test_a_grant_asks_when_the_conflicts_read_again_cant_say(project, gh, why):  # noqa: F811
    """Unknown is never "none": a fresh read that fails, or finds no base conflict while the machine reads one (one of
    the two isn't current), asks; once it reads the conflict (no sensitive file), the grant starts the resolver."""
    from core import machine

    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _read(one)
    grant = grants.set_grant(project, scope="resolve-conflicts", level="project", allow=True, by="admin")
    _pause(gh)
    if why == "the read fails":
        (gh / "conflicts-fail-DEM-1").write_text("")
    else:
        (gh / "conflicts-DEM-1.tsv").write_text(".\torigin/development\tclean\t-\t-\t-\n")
    machine.read_next(project, "DEM-1", by="merge check")
    one.refresh_from_db()
    assert resolutions.latest(one) is None
    with pytest.raises(resolutions.ResolutionRefused, match="couldn't be read again now"):
        resolutions.start(one, grant=grant)
    _pause(gh)
    (gh / "conflicts-fail-DEM-1").unlink(missing_ok=True)
    res = resolutions.start(one, grant=grant)
    assert res.status == "resolving" and res.grant == grant and res.sensitive == []


@pytest.mark.django_db
def test_a_hand_resolution_needs_the_resolution_review_before_merge_comes_back(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _approve(one)  # approved before the base moved
    _pause(gh)
    _read(one)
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
    # The machine no longer reads conflict: the failed attempt is a record, its review's verdict the machine's to read
    # (changes requested: merge refuses), never a pause of the app's own (review run 571, finding 7).
    assert landings.paused(one) == "" and not _card(one)["paused"]
    # After a fix, the resolution is reviewed again.
    again = resolutions.review_again(one, by="s")
    assert again.status == "reviewing" and again.review_run is not None and again.pk != res.pk
    _finish(again.review_run, outcome="approved", marker="APPROVED — fixed")
    assert landings.paused(one) == "" and refusal(one) == ""


@pytest.mark.django_db
def test_a_failed_resolution_never_pauses_the_machines_state_decides(project, gh):  # noqa: F811
    """Review run 571, finding 7 (scope 1: Resolution rows record attempts only): a failed resolution blocks no
    ordinary reviewer run once the machine no longer reads ``conflict``; while it does, the issue is paused by that.
    JSW-92, backlog item 150: merged ends a pause, whatever its last resolution recorded."""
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
    res.refresh_from_db()
    assert res.status == "failed"
    MachineAnswer.objects.update_or_create(project=project, issue_key="DEM-1", defaults={
        "kind": "single", "state": "in-progress", "known": "in-progress"})
    assert landings.paused(one) == "" and not _card(one)["paused"]  # an ordinary reviewer run may start
    MachineAnswer.objects.filter(issue_key="DEM-1").update(state="conflict", known="conflict", known_reason="stack")
    assert landings.paused(one).startswith("paused by a merge conflict: stack")
    MachineAnswer.objects.filter(issue_key="DEM-1").update(state="merged", known="merged")  # merged by hand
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
    # A resolver that says resolved while the machine still reads conflict fails too.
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
def test_an_unknown_read_keeps_a_remembered_conflict(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _pause(gh)
    _read(one)
    assert answer_of(project, "DEM-1").known == "conflict"
    (gh / "unknown-DEM-1").write_text("")  # a failed fetch: the machine reads unknown (exit 4)
    _resolve(gh)  # whatever the fake would say once it can read: it can't
    _read(one)
    answer = answer_of(project, "DEM-1")
    assert (answer.state, answer.known, answer.known_reason) == ("unknown", "conflict", REASON)
    card = _card(one)
    assert card["paused"] and card["conflict"] and REASON in card["reason"]
    assert resolutions.latest(one) is None  # an unknown read lifts nothing: no hand resolution started
    # A stop that is the machine's decision (a complete read) replaces it: no conflict, no lift either.
    (gh / "unknown-DEM-1").unlink()
    (gh / "next-DEM-1.txt").write_text(
        "key=DEM-1\nkind=single\nstory=-\nbranch=feature/DEM-1-a\nbase=development\nstate=stopped\naction=decide\n"
        "who=user\ncode=closed-pr\nfrom=-\nrefresh=at-gates\nbehind=no\nblocked_by=-\nnotice=-\nreason=a closed PR\n")
    _read(one)
    assert answer_of(project, "DEM-1").known == "stopped" and not _card(one)["conflict"]
    assert resolutions.latest(one) is None  # stopped isn't a resolution: nothing to review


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


def merge_check_refusal(one):
    return landings.merge_check(Instance.objects.get(pk=one.pk))["refusal"]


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


@pytest.mark.django_db
@pytest.mark.parametrize("role", ["resolver", "review"])
def test_a_resume_cancelled_before_it_started_leaves_the_resolution_waiting(project, gh, role):  # noqa: F811
    """JSW-177: it is passed over. The resolution waits for the run that stopped on the limit, and that one's next resume
    carries it on."""
    from core.setup_runs import cancel_run, queue_resume

    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _pause(gh)
    _read(one)
    res = resolutions.start(one, by="s")
    if role == "review":
        _resolve(gh)
        _finish(res.resolver_run, outcome="resolved", marker="CONFLICT RESOLVED .@abc1234")
        res.refresh_from_db()
    run = getattr(res, f"{role}_run")
    Run.objects.filter(pk=run.pk).update(session_id="sess-1", limit_window="five_hour",
                                         limit_resets_at=timezone.now() + timedelta(hours=1))
    run.refresh_from_db()
    _finish(run, outcome="limit_stopped", marker="", status="failed")
    waits = "resolving" if role == "resolver" else "reviewing"
    first = queue_resume(run, by="s")
    first = cancel_run(first, by="s")
    resolutions.advance(project)
    res.refresh_from_db()
    assert (res.status, getattr(res, f"{role}_run_id")) == (waits, first.pk)
    assert f"stopped on the usage limit (run {run.pk})" in resolutions.blocking(one)
    second = queue_resume(first, by="s")  # from the run the page shows
    res.refresh_from_db()
    assert second.revises_id == run.pk and getattr(res, f"{role}_run_id") == second.pk and res.status == waits


@pytest.mark.django_db
def test_a_cancelled_resolver_ends_its_resolution_as_a_failed_one_does(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _pause(gh)
    _read(one)
    res = resolutions.start(one, by="s")
    Run.objects.filter(pk=res.resolver_run_id).update(session_id="sess-1", pid=4_194_304, error="cancelled by ada")
    _finish(Run.objects.get(pk=res.resolver_run_id), outcome="", marker="", status="cancelled")
    res.refresh_from_db()
    assert (res.status, res.error) == ("failed", f"the resolver run {res.resolver_run_id} cancelled: cancelled by ada")
