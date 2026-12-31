"""GitHub answers late, or not at all (JSW-179, items 1241 and 1249): the landing asks again, and never merges twice.

29 December: landings 153 to 156 ended on their first slow fetch, and landing 158 stopped between the member's merge and
the workspace's. The plugin says what it can't tell (exit 4, contracts/repos-merge.txt); here is what the landing does
with it. No test waits: the landing's clock is its own (``clock``).
"""

import json
import os
from datetime import timedelta

import pytest
from django.utils import timezone

from core import grants, liveness
from core import landing as landings
from core.landing import LandingRefused, parse_merge, queue_landing, run_landing
from core.models import Event, Landing
from core.tests.test_contracts import cases
from core.tests.test_instances import home, staff  # noqa: F401 - fixtures
from core.tests.test_landing import (  # noqa: F401 - fixtures
    _answers, _approve, _land, _merge_calls, _pr, _prs, _row, clock, gh, project,
)
from core.tests.test_landing_ends import LIES, ROOT, WEB, _lost, _now, one  # noqa: F401 - fixtures
from core.tests.test_merge_policy import URL, _agent, _fresh_agents, _ready  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db
NO = "no answer from GitHub in 30 s (o/app)"
SLOW = f"key=DEM-1\nerror=fetch failed: {NO}: nothing done, run it again\n"
ASKED = "key=DEM-1\nunanswered=merge o/web#9 aaaaaaaaaaaa\nerror=o/web#9: no answer from GitHub in 30 s (o/web), and " \
        "GitHub doesn't show it as merged: it may still go through, run it again\n"


@pytest.fixture(autouse=True)
def pauses(settings, clock):  # noqa: F811
    settings.JSW_LANDING_RETRY_S = (15, 30, 60, 120, 240)
    return clock


def _again(landing) -> list[str]:
    return [s["detail"].split(":")[0] for s in landing.steps if s["step"] == "again"]


def test_the_first_fetches_get_no_answer_and_a_later_one_does(one, gh, clock):  # noqa: F811
    """29 December, landings 153 to 156: one landing, one Merge, and the tab says what it waited for."""
    _answers(gh, "DEM-1", (4, SLOW), (4, SLOW), (4, SLOW))
    landing = _land(one)
    assert (landing.status, landing.error, landing.merged) == ("done", "", ["o/web#9", "o/app#11"]), landing.error
    assert _again(landing) == ["asking again in 15 s, try 2 of 6", "asking again in 30 s, try 3 of 6",
                               "asking again in 60 s, try 4 of 6"]
    assert all(s["ok"] and NO in s["detail"] for s in landing.steps if s["step"] == "again")
    assert "run it again" not in " ".join(s["detail"] for s in landing.steps)  # nobody has to: the landing does
    assert clock.at - 1000 == 105 and len(_merge_calls(gh)) == 4 and Landing.objects.count() == 1
    assert landing.entries.count() == 4  # a new one for each call


def test_every_call_has_its_own_entry_and_the_same_name(one, gh):  # noqa: F811
    _answers(gh, "DEM-1", (4, SLOW))
    landing = _land(one)
    env = [call["env"] for call in _merge_calls(gh)]
    assert len({e["JSW_ENTRY"] for e in env}) == 2
    assert {e["JSW_HOLDER"] for e in env} == {landings.holder(landing)}
    assert landings.holder(landing).startswith(f"landing {landing.pk} (")


def test_github_never_answers(one, gh, clock):  # noqa: F811
    _answers(gh, "DEM-1", *[(4, SLOW)] * 9)
    landing = _land(one)
    assert landing.status == "failed" and landing.merged == [] and len(_merge_calls(gh)) == 6
    assert landing.error == f"not merged: fetch failed: {NO}: nothing done, run it again (asked 6 times)"
    assert clock.at - 1000 == 15 + 30 + 60 + 120 + 240 and len(_again(landing)) == 5


def test_github_never_answers_once_a_member_has_merged(one, gh):  # noqa: F811
    _now(gh, web="MERGED")
    slow = f"key=DEM-1\nerror=fetch failed: {NO}: nothing done, run it again\n"
    _answers(gh, "DEM-1", (4, f"key=DEM-1\n{WEB}error={NO}: o/web#9 merged, the rest isn't known\n"), *[(4, slow)] * 9)
    landing = _land(one)
    assert landing.status == "failed" and landing.merged == ["o/web#9"] and len(_merge_calls(gh)) == 6
    assert landing.error.startswith("partly merged: o/web#9 merged; still open: o/app#11. It stopped on: ")
    assert landing.error.endswith("(asked 6 times)") and not landing.error.startswith(LIES[0])


def test_an_answered_call_starts_the_pauses_anew(one, gh, settings, clock):  # noqa: F811
    settings.JSW_LANDING_CI_WAIT_S, settings.JSW_LANDING_CI_POLL_S = 3600, 30
    pending = "key=DEM-1\nci=pending o/web#9 0123456789ab\nerror=never read\n"
    _answers(gh, "DEM-1", *[(4, SLOW)] * 4, (1, pending), *[(4, SLOW)] * 5)
    landing = _land(one)
    assert landing.status == "done", landing.error
    assert _again(landing)[4] == "asking again in 15 s, try 2 of 6" and len(_again(landing)) == 9


@pytest.mark.parametrize("code, out", [
    (1, "key=DEM-1\nerror=landing is locked by landing 5 (x) since 5s ago\n"), (None, "key=DEM-1\n"), (2, ""), (127, "")])
def test_a_refusal_a_killed_call_and_a_broken_one_are_never_asked_again(one, gh, monkeypatch, code, out):  # noqa: F811
    calls, real = [], landings._run

    def run(argv, *args, **kwargs):
        if "merge" not in argv:
            return real(argv, *args, **kwargs)
        calls.append(argv)
        return code, out, ""
    monkeypatch.setattr(landings, "_run", run)
    landing = _land(one)
    assert landing.status == "failed" and len(calls) == 1 and _again(landing) == []
    assert "asked" not in landing.error


def test_a_check_turns_red_between_two_tries(one, gh):  # noqa: F811
    _answers(gh, "DEM-1", (4, SLOW), (1, "key=DEM-1\nci=red o/web#9 0123456789ab\nerror=DEM-1: CI is red on web#9 (ci.yml)\n"))
    landing = _land(one)
    assert (landing.status, landing.merged) == ("failed", []) and len(_merge_calls(gh)) == 2
    assert landing.error == "not merged: DEM-1: CI is red on web#9 (ci.yml)"


def test_a_head_moves_between_two_tries_and_what_merged_is_named(one, gh):  # noqa: F811
    _now(gh, web="MERGED")
    _answers(gh, "DEM-1", (4, f"key=DEM-1\n{WEB}error={NO}: o/web#9 merged, the rest isn't known\n"),
             (1, "key=DEM-1\nerror=DEM-1: no jsw/review success covers o/app#11's head cccccccccccc: review it first\n"))
    landing = _land(one)
    assert landing.merged == ["o/web#9"] and landing.error == (
        "partly merged: o/web#9 merged; still open: o/app#11. It stopped on: DEM-1: no jsw/review success covers "
        "o/app#11's head cccccccccccc: review it first")


# --- a merge whose answer came too late ---------------------------------------------------------------------------


def test_a_merge_that_went_through_unanswered_is_told_once_and_not_made_again(one, gh):  # noqa: F811
    """The next call finds o/web#9 merged and goes on (it prints no merged= for it): the landing looked it up."""
    _now(gh, web="MERGED")
    _answers(gh, "DEM-1", (4, ASKED), (0, f"key=DEM-1\n{ROOT}landed=-\nstate=merged\n"))
    landing = _land(one)
    assert (landing.status, landing.error) == ("done", "")
    assert sorted(landing.merged) == ["o/app#11", "o/web#9"]
    assert [s["detail"] for s in landing.steps if s["step"] == "merge" and "o/web#9" in s["detail"]] == [
        "o/web#9 merged (GitHub's answer didn't come in time)"]
    assert {t["repo"] for t in landing.tips} == {"web", "."}  # its base moved too


def test_a_merge_that_did_not_go_through_is_made_by_the_next_call(one, gh):  # noqa: F811
    _answers(gh, "DEM-1", (4, ASKED), (0, f"key=DEM-1\n{WEB}{ROOT}landed=-\nstate=merged\n"))
    landing = _land(one)
    assert (landing.status, landing.merged) == ("done", ["o/web#9", "o/app#11"])
    assert len([s for s in landing.steps if s["step"] == "merge" and "o/web#9" in s["detail"]]) == 1


def test_a_late_merge_is_the_landings_even_when_a_later_call_is_refused(one, gh):  # noqa: F811
    _now(gh, web="MERGED")
    _answers(gh, "DEM-1", (4, ASKED), (1, "key=DEM-1\nerror=DEM-1: CI is red on app#11 (ci.yml)\n"))
    landing = _land(one)
    assert landing.merged == ["o/web#9"] and landing.error == (
        "partly merged: o/web#9 merged; still open: o/app#11. It stopped on: DEM-1: CI is red on app#11 (ci.yml)")


def test_a_late_merge_that_shows_only_at_the_end_is_named(one, gh):  # noqa: F811
    """GitHub can't be asked about it while the landing runs; the read at its end can, and it counts from the call that
    asked for it, not from the last one."""
    (gh / "merged-at-o_web-9").write_text("fail")
    _answers(gh, "DEM-1", *[(4, ASKED)] * 6)
    landing = queue_landing(one, by="s")
    real = landings.outcome

    def outcome(row, progress):
        _now(gh, web="MERGED")
        first = row.entries.order_by("created").first().created
        (gh / "merged-at-o_web-9").write_text((first + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        row.entries.exclude(pk=row.entries.order_by("created").first().pk).update(created=first + timedelta(minutes=5))
        return real(row, progress)
    landings.outcome = outcome
    try:
        run_landing(landing.pk)
    finally:
        landings.outcome = real
    landing.refresh_from_db()
    assert landing.merged == ["o/web#9"] and landing.error.startswith("partly merged: o/web#9 merged; still open: o/app#11")


def test_a_pr_merged_before_the_call_that_asked_is_not_the_landings(one, gh):  # noqa: F811
    _now(gh, web="MERGED")
    (gh / "merged-at-o_web-9").write_text((timezone.now() - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    _answers(gh, "DEM-1", (4, ASKED), (1, "key=DEM-1\nerror=refused\n"))
    landing = _land(one)
    assert landing.merged == [] and "o/web#9 had merged before it" in landing.error


# --- a merge by policy ----------------------------------------------------------------------------------------------


def _policy(project, value="approved"):  # noqa: F811
    grants.set_grant(project, scope="merge", level="project", issue_key="", allow=value != "you",
                     value=None if value == "you" else value, by="s")


@pytest.fixture
def by_policy(project, gh):  # noqa: F811
    """DEM-1's landing by policy, queued: the root's PR open, approved by a reviewer run of the app."""
    _ready(project, gh)
    _policy(project)
    return Landing.objects.get(pk=_agent().post(URL, {}, format="json").json()["id"])


UNREAD = ("key=DEM-1\nkind=single\nstory=-\nbranch=feature/DEM-1-x\nbase=development\nstate=unknown\naction=-\nwho=-\n"
          "code=-\nfrom=-\nrefresh=at-gates\nbehind=no\nblocked_by=-\nnotice=-\nreason=GitHub: no answer from GitHub in 30 s "
          "(o/app)\nrepo\tslug\tpr\tstate\tbase\thead\treview\tci\n.\to/app\t11\tOPEN\tdevelopment\taaaaaaaaaaaa\tsuccess\tgreen\n")


def test_the_policys_own_read_is_asked_again_too(by_policy, gh, clock):  # noqa: F811
    path = gh / "next-DEM-1.txt"
    path.write_text(UNREAD)
    sleep = clock.sleep

    def later(seconds):
        sleep(seconds)
        if clock.at >= 1000 + 45:  # the third read is answered
            path.unlink(missing_ok=True)
    clock.sleep = later
    run_landing(by_policy.pk)
    by_policy.refresh_from_db()
    assert by_policy.status == "done", by_policy.error
    assert _again(by_policy) == ["asking again in 15 s, try 2 of 6", "asking again in 30 s, try 3 of 6"]
    assert len(_merge_calls(gh)) == 1


def test_the_policys_own_read_never_answered(by_policy, gh):  # noqa: F811
    (gh / "next-DEM-1.txt").write_text(UNREAD)
    run_landing(by_policy.pk)
    by_policy.refresh_from_db()
    assert by_policy.status == "failed" and _merge_calls(gh) == []
    assert by_policy.error == ("not merged: repos.sh next reads unknown (GitHub: no answer from GitHub in 30 s (o/app)), so "
                               "not every open head is known (asked 6 times)")


def test_a_policys_read_that_answers_never_starts_the_merge_calls_pauses_anew(by_policy, gh):  # noqa: F811
    """Else a landing by policy whose merge calls never end would ask for ever."""
    _answers(gh, "DEM-1", *[(4, SLOW)] * 20)
    run_landing(by_policy.pk)
    by_policy.refresh_from_db()
    assert by_policy.status == "failed" and len(_merge_calls(gh)) == 6


def test_the_setting_changes_to_you_merge_during_a_pause(by_policy, gh, clock, project):  # noqa: F811
    _answers(gh, "DEM-1", (4, SLOW))
    sleep = clock.sleep

    def later(seconds):
        sleep(seconds)
        _policy(project, "you")
    clock.sleep = later
    run_landing(by_policy.pk)
    by_policy.refresh_from_db()
    assert by_policy.status == "failed" and len(_merge_calls(gh)) == 1 and by_policy.merged == []
    assert 'is now "You merge"' in by_policy.error


def test_a_policy_landing_knows_its_own_landers_commit_pushed_unanswered(by_policy, gh, monkeypatch, clock):  # noqa: F811
    """29 December, landing 158: the member merged, the lander's commit pushed, a slow fetch before the workspace's PR.
    The next check finds a head nobody reviewed: the lander's own, named by the call that pushed it."""
    case = cases("repos-merge")["merge-landed-unanswered"]
    [lander] = [row["commit"] for row in parse_merge(case.stdout)["unanswered"]]
    _answers(gh, "DEM-1", (case.code, case.stdout))
    monkeypatch.setattr(landings, "_parents", lambda cwd, sha: ["a" * 40] if sha == lander else None)
    sleep = clock.sleep

    def later(seconds):
        sleep(seconds)
        (gh / "head-o_app-11").write_text(lander)
    clock.sleep = later
    run_landing(by_policy.pk)
    by_policy.refresh_from_db()
    assert by_policy.status == "done", by_policy.error
    assert by_policy.merged == ["acme/app#11", "o/app#11"] and len(_merge_calls(gh)) == 2
    assert any(s["step"] == "land" and lander in s["detail"] for s in by_policy.steps)


# --- two landings, a restart ------------------------------------------------------------------------------------------


def test_a_second_merge_while_the_first_pauses_is_refused_naming_it(one, gh, clock):  # noqa: F811
    _answers(gh, "DEM-1", (4, SLOW))
    refused, sleep = [], clock.sleep

    def later(seconds):
        sleep(seconds)
        if not refused:
            with pytest.raises(LandingRefused) as said:
                queue_landing(one, by="s")
            refused.append(str(said.value))
    clock.sleep = later
    landing = _land(one)
    assert refused == [f"a landing of DEM-1 is already running (landing {landing.pk})"]
    assert landing.status == "done" and Landing.objects.count() == 1


def test_a_landing_of_another_issue_waits_in_the_queue(one, gh, clock, project):  # noqa: F811
    other = _row(project, "DEM-2")
    _prs(gh, "DEM-2", _pr(".", 12))
    _approve(other)
    _answers(gh, "DEM-1", (4, SLOW))
    queued, sleep = [], clock.sleep

    def later(seconds):
        sleep(seconds)
        if not queued:
            queued.append(queue_landing(other, by="s"))
    clock.sleep = later
    assert _land(one).status == "done"
    queued[0].refresh_from_db()
    assert queued[0].status == "queued"
    assert Event.objects.get(type="landing.queued", subject_id=queued[0].pk).payload["after"] == ["DEM-1"]


def test_it_beats_during_a_pause_and_stops_when_it_ended_elsewhere(one, gh, clock):  # noqa: F811
    _answers(gh, "DEM-1", *[(4, SLOW)] * 3)
    landing, sleeps, sleep = queue_landing(one, by="s"), [], clock.sleep

    def later(seconds):
        sleeps.append(seconds)
        sleep(seconds)
        if clock.at >= 1000 + 20:  # liveness, or a person, finished it meanwhile
            Landing.objects.filter(pk=landing.pk).update(status="failed", error="lost")
    clock.sleep = later
    assert run_landing(landing.pk)["skipped"] == "ended elsewhere"
    assert max(sleeps) <= landings.WAIT_POLL_S and len(_merge_calls(gh)) == 2


def test_the_app_restarts_during_a_pause(one, gh):  # noqa: F811
    """The landing ends as lost: it reads what merged, the merge an earlier call of it asked for included, and doesn't go
    on by itself."""
    _now(gh, web="MERGED")
    asked = [{"slug": "o/web", "number": 9, "since": (timezone.now() - timedelta(minutes=2)).isoformat()}]
    (gh / "merged-at-o_web-9").write_text((timezone.now() - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    real = landings.lost_end

    def lost_end(landing, reason):
        landings.merge_entry(landing, False)  # the call after the one that asked had begun
        return real(landing, reason)
    landings.lost_end = lost_end
    try:
        landing = _lost(one, steps=[{"step": "again", "ok": True, "detail": "asking again in 15 s", "at": "",
                                     "unanswered": asked}])
    finally:
        landings.lost_end = real
    assert landing.status == "failed" and liveness.was_lost(landing) and landing.merged == ["o/web#9"]
    assert landing.error.endswith("; partly merged: o/web#9 merged; still open: o/app#11")
    assert _merge_calls(gh) == [] and Landing.objects.count() == 1


def test_what_a_pause_waits_for_is_kept_for_a_restart(one, gh, clock):  # noqa: F811
    _answers(gh, "DEM-1", (4, ASKED))
    seen, sleep = [], clock.sleep
    landing = queue_landing(one, by="s")

    def later(seconds):
        sleep(seconds)
        seen.append(Landing.objects.get(pk=landing.pk).steps[-1])
    clock.sleep = later
    (gh / "merged-at-o_web-9").write_text("")
    run_landing(landing.pk)
    [asked] = seen[0]["unanswered"]
    assert (seen[0]["step"], asked["slug"], asked["number"]) == ("again", "o/web", 9)
    assert asked["since"] == landing.entries.order_by("created").first().created.isoformat()


@pytest.mark.parametrize("name", ["merge-unanswered", "merge-landed-unanswered"])
def test_the_contracts_unanswered_lines(name):
    case = cases("repos-merge")[name]
    [row] = parse_merge(case.stdout)["unanswered"]
    assert case.code == 4
    assert row == ({"what": "merge", "slug": "acme/app", "number": 11, "commit": "0123456789ab"} if name == "merge-unanswered"
                   else {"what": "land", "slug": "acme/parent", "number": None, "commit": "89abcdef0123"})


def test_the_pauses_are_a_setting():
    """Beside JSW_LANDING_CI_WAIT_S, 15 to 240 s by default (the tests' own settings have none)."""
    text = open(os.path.join(os.path.dirname(landings.__file__), "..", "server", "settings.py"), encoding="utf-8").read()
    assert '"JSW_LANDING_RETRY_S", "15,30,60,120,240"' in text and json.loads("[15,30,60,120,240]")
