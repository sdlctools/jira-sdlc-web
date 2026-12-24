"""How a landing ends (backlog item 1018): never "not merged" or "nothing done" once something merged.

Landing 130 merged both its PRs, then the read after them lost a ref's lock, and it ended ``failed``, "not merged: fetch
failed: … nothing done". Each ending here is told by ``landing.stopped``, and what reads a landing must agree with it.
"""

import json
import os
from datetime import timedelta

import pytest
from django.utils import timezone

from core import landing as landings
from core import liveness, recap
from core.conflicts import live_instances
from core.issue_work import issue_work
from core.landing import LandingRefused, latest_tips, queue_landing, run_landing
from core.machine import answer_of, read_next
from core.models import Event, Landing
from core.tests.stack_doc import record_branches
from core.tests.test_instances import home, staff  # noqa: F401 - fixtures
from core.tests.test_landing import (  # noqa: F401 - fixtures
    _answers, _approve, _land, _merge_calls, _pr, _prs, _row, gh, project,
)

pytestmark = pytest.mark.django_db
LOCK = ("fetch failed: error: cannot lock ref 'refs/remotes/origin/development': is at 2185bcd9c5d2 but expected "
        "7df7346f8762")
WEB, ROOT = f"merged=web o/web#9 {'d' * 12}\n", f"merged=. o/app#11 {'b' * 12}\n"
LIES = ("not merged", "nothing done")


def _now(gh, **states):  # noqa: F811
    """What GitHub says of each PR from now on (the fake merge's canned answers change nothing themselves)."""
    path = gh / "state.json"
    known = json.loads(path.read_text())
    known.update({"o/web#9": states["web"]} if "web" in states else {})
    known.update({"o/app#11": states["root"]} if "root" in states else {})
    path.write_text(json.dumps(known))


@pytest.fixture
def one(project, gh):  # noqa: F811
    """DEM-1, approved, a member's PR and the root's open, the machine read."""
    record_branches(os.path.join(project.repo_path, "web"))
    row = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr("web", 9, "o/web"), _pr(".", 11))
    _now(gh, web="OPEN")
    (gh / "tip").write_text("a" * 40)
    _approve(row)
    read_next(project, "DEM-1")
    return row


def _finished(landing) -> dict:
    return Event.objects.filter(type="landing.finished", subject_id=landing.pk).get().payload


def _merged_all_the_same(landing, *, told: str):
    """It ended as merged, with what failed told as something that needs no new merge."""
    assert (landing.status, landing.error) == ("done", ""), landing.error
    assert _finished(landing)["status"] == "done" and _finished(landing)["error"] == ""
    [after] = [s for s in landing.steps if not s["ok"] and s["step"] == "notice"]
    assert told in after["detail"] and "no new merge is needed" in after["detail"]


def test_every_pr_merged_and_the_read_after_them_failed_ends_merged(one, gh):  # noqa: F811
    """Landing 130 as it was: merge answers exit 4 after its last merge (a plugin from before after=)."""
    _now(gh, web="MERGED", root="MERGED")
    _answers(gh, "DEM-1", (4, f"key=DEM-1\n{WEB}{ROOT}landed=eeeeeeeeeeee\nerror={LOCK}: nothing done, run it again\n"))
    landing = _land(one)
    _merged_all_the_same(landing, told=LOCK)
    assert landing.merged == ["o/web#9", "o/app#11"] and {t["repo"] for t in landing.tips} == {"web", "."}
    with pytest.raises(LandingRefused, match="already merged"):  # a second run: nothing to do, said before it starts
        queue_landing(one, by="s")


def test_the_plugins_after_is_told_and_the_landing_is_merged(one, gh):  # noqa: F811
    _now(gh, web="MERGED", root="MERGED")
    _answers(gh, "DEM-1", (0, f"key=DEM-1\n{WEB}{ROOT}landed=-\nafter=advance DEM-1 answered exit 4 ({LOCK})\nstate=merged\n"))
    _merged_all_the_same(_land(one), told="advance DEM-1 answered exit 4")


def test_a_step_of_the_apps_own_that_fails_after_the_merge_fails_no_landing(one, gh, monkeypatch):  # noqa: F811
    def broken(*args, **kwargs):
        raise RuntimeError("the disk is full")

    monkeypatch.setattr(landings, "recheck", broken)
    _merged_all_the_same(_land(one), told="RuntimeError: the disk is full")


def test_some_merged_and_some_not_says_which_and_a_second_run_lands_the_rest(one, gh, project):  # noqa: F811
    _now(gh, web="MERGED")
    _answers(gh, "DEM-1", (4, f"key=DEM-1\n{WEB}error={LOCK}: o/web#9 merged, the rest of the set isn't known\n"))
    landing = _land(one)
    assert landing.status == "failed" and landing.merged == ["o/web#9"]
    assert landing.error.startswith("partly merged: o/web#9 merged; still open: o/app#11. It stopped on: fetch failed")
    assert not any(lie in landing.error for lie in LIES)
    # its merge counts wherever a merge does: the member's base moved, and the recap's merged PRs
    assert latest_tips(project)["web development"]["key"] == "DEM-1"
    window = {"project": "demo", "issue": "", "since": None, "until": None}
    assert [p["url"] for p in recap._prs([], window)["merged"]] == ["o/web#9"]
    # and nothing says the issue has landed
    assert issue_work("DEM-1")["waiting_on"] == "approved" and one in live_instances(project)
    again = _land(one)
    assert (again.status, again.merged) == ("done", ["o/app#11"]), again.error


def test_some_merged_then_a_refusal_never_says_not_merged(one, gh):  # noqa: F811
    _now(gh, web="MERGED")
    _answers(gh, "DEM-1", (1, f"key=DEM-1\n{WEB}ci=red o/app#11 0123456789ab\nerror=DEM-1: o/app#11's CI failed\n"))
    landing = _land(one)
    assert landing.status == "failed"
    assert landing.error == ("partly merged: o/web#9 merged; still open: o/app#11. It stopped on: DEM-1: o/app#11's CI failed")


def test_some_merged_and_the_rest_unreadable_says_so(one, gh):  # noqa: F811
    _now(gh, web="MERGED")
    (gh / "unknown-DEM-1").touch()
    (gh / "prs-DEM-1.json").write_text(json.dumps([_pr("web", 9, "o/web")]))  # the read names only what it could read
    _answers(gh, "DEM-1", (4, f"key=DEM-1\n{WEB}error={LOCK}\n"))
    landing = _land(one)
    assert landing.status == "failed" and landing.error.startswith(
        "partly merged: o/web#9 merged; whether anything is left isn't known: conflicts unknown for app: fetch failed")
    assert not any(lie in landing.error for lie in LIES)


def _killed(monkeypatch, out: str):
    """The merge call is killed on its timeout, having printed ``out``."""
    real = landings._run
    monkeypatch.setattr(landings, "_run", lambda argv, *a, **k: (None, out, "") if "merge" in argv else real(argv, *a, **k))


def test_a_merge_killed_on_its_timeout_asks_what_merged(one, gh, monkeypatch):  # noqa: F811
    """It said nothing of its merges: the machine does, and what it merged is the landing's."""
    _killed(monkeypatch, "key=DEM-1\n")
    landing = queue_landing(one, by="s")
    real = landings.land

    def land(*args):
        try:
            return real(*args)
        finally:
            _now(gh, web="MERGED", root="MERGED")

    monkeypatch.setattr(landings, "land", land)
    run_landing(landing.pk)
    landing.refresh_from_db()
    _merged_all_the_same(landing, told="repos.sh merge timed out after 15 min")
    assert landing.merged == ["o/web#9", "o/app#11"] and len(landing.tips) == 2


def test_a_merge_killed_before_any_merge_is_not_merged(one, gh, monkeypatch):  # noqa: F811
    _killed(monkeypatch, "")
    landing = _land(one)
    assert (landing.status, landing.error, landing.merged) == ("failed", "not merged: repos.sh merge timed out after 15 min", [])


def test_nothing_merged_and_nothing_readable_claims_neither(one, gh):  # noqa: F811
    (gh / "unknown-DEM-1").touch()
    _answers(gh, "DEM-1", (4, "key=DEM-1\nerror=o/app#11: GitHub refused the merge, and whether it went through can't be read\n"))
    landing = _land(one)
    assert landing.status == "failed" and landing.error.startswith("nothing is known to have merged (o/app#11: ")


def test_merged_by_hand_while_it_was_queued_ends_merged(one, gh, project):  # noqa: F811
    landing = queue_landing(one, by="s")
    _now(gh, web="MERGED", root="MERGED")
    read_next(project, "DEM-1")
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert (landing.status, landing.error, landing.merged) == ("done", "", []) and _merge_calls(gh) == []


@pytest.mark.parametrize("fails", ["refused", "unknown"])
def test_what_reads_a_landing_agrees_when_the_read_after_it_failed(one, gh, project, fails):  # noqa: F811
    """The kept answer is then from before the merge, "approved: the user merges": the issue's page, the queue and the
    conflict check go by the landing, until a run or a complete read says otherwise."""
    assert issue_work("DEM-1")["waiting_on"] == "approved"
    if fails == "refused":
        (gh / "next-DEM-1.txt").write_text("error=stack.d/stack.conf can't be read\n")
    else:
        (gh / "unknown-DEM-1").touch()
    landing = _land(one)
    assert landing.status == "done" and answer_of(project, "DEM-1").state != "merged"
    work = issue_work("DEM-1")
    assert (work["live"], work["waiting_on"]) == ("", "")
    [pr] = [s for s in work["stages"] if s["id"] in ("pr_merged", "landing_pr")]
    assert pr["state"] == "done" and pr["landing"] == landing.pk
    with pytest.raises(LandingRefused, match=f"already merged by landing {landing.pk}"):
        queue_landing(one, by="s")
    assert one not in live_instances(project)
    # a run since: the landing is no longer the last word
    _approve(one)
    assert landings.landed(project, "DEM-1") is None
    assert queue_landing(one, by="s").status == "queued"


def _lost(one, **fields) -> Landing:
    landing = queue_landing(one, by="s")
    Landing.objects.filter(pk=landing.pk).update(status="running", started=timezone.now(),
                                                 heartbeat_at=timezone.now() - liveness.RUNNING_LOST_AFTER * 2, **fields)
    assert list(liveness.expire(Landing.objects.filter(pk=landing.pk))) == [landing.pk]
    landing.refresh_from_db()
    return landing


def test_a_landing_lost_after_its_set_merged_is_merged(one):
    landing = _lost(one, merged=["o/web#9", "o/app#11"],
                    steps=[{"step": "merged", "ok": True, "detail": "repos.sh merge reads merged", "at": ""}])
    _merged_all_the_same(landing, told="lost: no heartbeat")
    assert not liveness.was_lost(landing)


def test_a_landing_lost_between_two_merges_names_what_merged(one):
    landing = _lost(one, merged=["o/web#9"], steps=[{"step": "merge", "ok": True, "detail": "o/web#9 merged", "at": ""}])
    assert landing.status == "failed" and liveness.was_lost(landing)
    assert landing.error.endswith("; merged before that: o/web#9")


def test_a_later_complete_read_decides_again(one, gh, project):  # noqa: F811
    (gh / "next-DEM-1.txt").write_text("error=can't be read\n")
    landing = _land(one)
    assert landings.landed(project, "DEM-1") == landing
    (gh / "next-DEM-1.txt").unlink()
    _prs(gh, "DEM-1", _pr(".", 12))  # another PR opened by hand since
    Landing.objects.filter(pk=landing.pk).update(finished=timezone.now() - timedelta(seconds=1))
    read_next(project, "DEM-1")
    assert landings.landed(project, "DEM-1") is None
