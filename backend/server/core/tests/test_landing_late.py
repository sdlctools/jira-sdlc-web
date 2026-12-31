"""GitHub answers late, or not at all (JSW-179, items 1241 and 1249): the landing asks again, and never merges twice.

29 December: landings 153 to 156 ended on their first slow fetch, and landing 158 stopped between the member's merge and
the workspace's. The plugin says what it can't tell (exit 4, contracts/repos-merge.txt); here is what the landing does
with it. No test waits: the landing's clock is its own (``clock``).
"""

import json
import os
from datetime import datetime, timedelta

import pytest
from django.utils import timezone

from core import grants, liveness, merge_policy
from core import landing as landings
from core.landing import LandingRefused, parse_merge, queue_landing, run_landing
from core.models import Event, Landing
from core.tests.stack_doc import record_branches
from core.tests.test_contracts import cases
from core.tests.test_instances import home, staff  # noqa: F401 - fixtures
from core.tests.test_landing import (  # noqa: F401 - fixtures
    _answers, _approve, _land, _merge_calls, _pr, _prs, _row, clock, gh, project,
)
from core.tests.test_landing_ends import ROOT, WEB, _lost, _lost_in_its_merge, _now, one  # noqa: F401 - fixtures
from core.tests.test_merge_policy import URL, _agent, _fresh_agents, _ready  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db
NO = "no answer from GitHub in 30 s (o/app)"


def _printed(name: str) -> str:
    """What the plugin really prints there (contracts/repos-merge.txt, checked against repos.sh by its check-machine.sh),
    about this file's issue: its member's PR o/web#9 on ``aaaaaaaaaaaa``, the workspace's o/app#11."""
    said = cases("repos-merge")[name].stdout
    for theirs, ours in (("XX-5", "DEM-1"), ("acme/parent#4", "o/app#11"), ("acme/parent", "o/app"), ("merged=app ", "merged=web "),
                         ("acme/app#11 0123456789ab", f"o/web#9 {HEAD}"), ("acme/app#11", "o/web#9"), ("acme/app", "o/web")):
        said = said.replace(theirs, ours)
    return said + "\n"


HEAD = "a" * 12  # every PR's here, 12 hex, as the plugin names one
SLOW, ASKED = _printed("merge-unread"), _printed("merge-unanswered")
PARTLY, LANDER = _printed("merge-partly-unknown"), _printed("merge-landed-unanswered")
WAITED = "the merge of o/web#9 asked for, not confirmed by GitHub yet: it may still go through"
BY_HAND = f"o/web#9 was merged by ada on {'f' * 12}, not by this landing, which had asked for {HEAD}"
WITHOUT = "this landing merged nothing: the set has merged without it"


def _merged_by_hand(gh, *, head="f" * 40, by="ada", at=None):  # noqa: F811
    """A person merged o/web#9 on GitHub, on ``head``."""
    _now(gh, web="MERGED")
    (gh / "merged-head-o_web-9").write_text(head)
    (gh / "merged-by-o_web-9").write_text(by)
    if at is not None:
        (gh / "merged-at-o_web-9").write_text(at.strftime("%Y-%m-%dT%H:%M:%SZ"))


def _comments(gh) -> list[str]:  # noqa: F811
    return [line for line in (gh / "log").read_text().splitlines() if line.startswith("pr comment")]


@pytest.fixture(autouse=True)
def pauses(settings, clock):  # noqa: F811
    settings.JSW_LANDING_RETRY_S = (15, 30, 60, 120, 240)
    return clock


def _again(landing) -> list[str]:
    return [s["detail"].split(":")[0] for s in landing.steps if s["step"] == "again"]


def _tries(*pauses) -> list[str]:
    """The ``again`` steps once their pauses are over."""
    return [f"waited {pause} s, try {n} of 6 has begun" for n, pause in enumerate(pauses, 2)]


def test_the_first_fetches_get_no_answer_and_a_later_one_does(one, gh, clock):  # noqa: F811
    """29 December, landings 153 to 156: one landing, one Merge, and the tab says what it waited for."""
    _answers(gh, "DEM-1", (4, SLOW), (4, SLOW), (4, SLOW))
    landing = _land(one)
    assert (landing.status, landing.error, landing.merged) == ("done", "", ["o/web#9", "o/app#11"]), landing.error
    assert _again(landing) == _tries(15, 30, 60)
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


# What was done before GitHub fell silent: what the first call printed, what every step says of it from then on, and how the
# landing ends when the issue can be read at last, and when it can't. "NO" is the reason of the last call.
SILENCE = f"fetch failed: {NO} (asked 6 times)"
LEFT = "whether anything is left isn't known: conflicts unknown for app: fetch failed"
THEN_SILENCE = {
    "nothing begun": (
        SLOW, {}, "So far this landing has merged nothing",
        f"not merged: {SILENCE}; this landing merged nothing; still open: o/web#9, o/app#11",
        f"not merged: {SILENCE}; this landing merged nothing"),
    "merged one": (
        PARTLY, {"web": "MERGED"}, "So far: o/web#9 merged",
        f"partly merged: o/web#9 merged; still open: o/app#11. It stopped on: {SILENCE}",
        f"partly merged: o/web#9 merged; {LEFT}. It stopped on: {SILENCE}"),
    "asked, no answer": (
        ASKED, {}, f"So far: {WAITED}",
        f"not known to have merged: {WAITED}; still open: o/app#11. It stopped on: {SILENCE}",
        f"not known to have merged: {WAITED}; {LEFT}. It stopped on: {SILENCE}"),
    "merged one, the lander's push not answered": (
        LANDER, {"web": "MERGED"}, "So far: o/web#9 merged; the lander's commit 89abcdef0123 pushed, no answer from GitHub",
        "partly merged: o/web#9 merged; the lander's commit 89abcdef0123 pushed, no answer from GitHub; still open: o/app#11. "
        f"It stopped on: {SILENCE}",
        f"partly merged: o/web#9 merged; the lander's commit 89abcdef0123 pushed, no answer from GitHub; {LEFT}. "
        f"It stopped on: {SILENCE}"),
}


@pytest.mark.parametrize("readable", [True, False])
@pytest.mark.parametrize("case", THEN_SILENCE)
def test_then_silence_every_step_and_the_ending_say_what_is_known(one, gh, clock, case, readable):  # noqa: F811
    """The second call and the ones after it know nothing of the first ("this call merged nothing"): the landing does."""
    first, states, known, ends, unread = THEN_SILENCE[case]
    _now(gh, **states)
    _answers(gh, "DEM-1", (4, first), *[(4, SLOW)] * 9)
    if not readable:
        (gh / "unknown-DEM-1").touch()
        (gh / "prs-DEM-1.json").write_text("[]")
    landing = _land(one)
    assert landing.status == "failed" and len(_merge_calls(gh)) == 6
    assert landing.merged == (["o/web#9"] if states else [])
    assert landing.error == (ends if readable else unread)
    again = [s["detail"] for s in landing.steps if s["step"] == "again"]
    assert len(again) == 5 and all(said.endswith(f". {known}") for said in again)
    assert again[1:] == [f"{turn}: fetch failed: {NO}. {known}" for turn in _tries(15, 30, 60, 120, 240)[1:]]
    said = " ".join([landing.error, *(s["detail"] for s in landing.steps)])
    assert "nothing done" not in said and "run it again" not in said
    assert "merged nothing" not in said or case == "nothing begun"
    assert clock.at - 1000 == 15 + 30 + 60 + 120 + 240


def test_a_member_merged_and_the_workspaces_merge_not_answered_names_both(one, gh):  # noqa: F811
    _now(gh, web="MERGED")
    asked = ASKED.replace("o/web#9", "o/app#11").replace("(o/web)", "(o/app)")
    _answers(gh, "DEM-1", (4, PARTLY), (4, asked), *[(4, SLOW)] * 9)
    landing = _land(one)
    assert landing.error == ("partly merged: o/web#9 merged; the merge of o/app#11 asked for, not confirmed by GitHub yet: "
                             f"it may still go through. It stopped on: {SILENCE}")


def test_a_long_reason_never_cuts_off_what_is_known(one, gh):  # noqa: F811
    _now(gh, web="MERGED")
    _answers(gh, "DEM-1", (4, PARTLY), *[(4, SLOW.replace("fetch failed: ", "fetch failed: " + "a long word of git's " * 40))] * 9)
    again = [s["detail"] for s in _land(one).steps if s["step"] == "again"]
    assert len(again) == 5 and all(said.endswith("So far: o/web#9 merged") and len(said) < 500 for said in again)
    assert "….\N{SPACE}So far" in again[-1]


def test_a_pause_says_when_it_goes_on_and_then_that_the_next_try_has_begun(one, gh, clock):  # noqa: F811
    _answers(gh, "DEM-1", (4, SLOW))
    seen, sleep, landing = [], clock.sleep, queue_landing(one, by="s")

    def later(seconds):
        sleep(seconds)
        seen.append(Landing.objects.get(pk=landing.pk).steps[-1])
    clock.sleep = later
    asked = timezone.now()
    run_landing(landing.pk)
    landing.refresh_from_db()
    rest = f"try 2 of 6: fetch failed: {NO}. So far this landing has merged nothing"
    assert {s["detail"] for s in seen} == {f"asking again in 15 s, {rest}"}
    assert timedelta(seconds=14) < datetime.fromisoformat(seen[0]["next_at"]) - asked < timedelta(seconds=60)
    [step] = [s for s in landing.steps if s["step"] == "again"]
    assert step["detail"] == f"waited 15 s, {rest.replace(':', ' has begun:', 1)}" and step["next_at"] == seen[0]["next_at"]
    assert step["begun"] is True and not any("begun" in s for s in seen)


def test_an_answered_call_starts_the_pauses_anew(one, gh, settings, clock):  # noqa: F811
    settings.JSW_LANDING_CI_WAIT_S, settings.JSW_LANDING_CI_POLL_S = 3600, 30
    pending = "key=DEM-1\nci=pending o/web#9 0123456789ab\nerror=never read\n"
    _answers(gh, "DEM-1", *[(4, SLOW)] * 4, (1, pending), *[(4, SLOW)] * 5)
    landing = _land(one)
    assert landing.status == "done", landing.error
    assert _again(landing) == _tries(15, 30, 60, 120) + _tries(15, 30, 60, 120, 240)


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
    _answers(gh, "DEM-1", (4, PARTLY),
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
        "o/web#9 merged (GitHub confirmed it late)"]
    assert {t["repo"] for t in landing.tips} == {"web", "."}  # its base moved too


@pytest.mark.parametrize("reason", [
    "the merge call ended well, and whether it went through can't be read (fatal: injected)",
    "GitHub is merging it already (GraphQL: Merge already in progress (mergePullRequest)), and GitHub doesn't show it as merged: "
    "it may still go through"])
def test_a_merge_github_did_answer_is_not_confirmed_yet_never_no_answer(one, gh, clock, reason):  # noqa: F811
    """merge.sh's own words (mg_merge_one): only the read after the call failed, or an earlier merge is still under way."""
    _answers(gh, "DEM-1", (4, f"key=DEM-1\nunanswered=merge o/web#9 {HEAD}\nerror=o/web#9: {reason}, run it again\n"),
             (0, f"key=DEM-1\n{ROOT}landed=-\nstate=merged\n"))
    sleep = clock.sleep

    def later(seconds):
        sleep(seconds)
        _now(gh, web="MERGED")
    clock.sleep = later
    landing = _land(one)
    assert (landing.status, sorted(landing.merged)) == ("done", ["o/app#11", "o/web#9"]), landing.error
    said = [s["detail"] for s in landing.steps]
    assert any(detail.endswith(f". So far: {WAITED}") for detail in said) and "o/web#9 merged (GitHub confirmed it late)" in said
    assert "no answer" not in " ".join(said) and "didn't come" not in " ".join(said)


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


def test_a_late_merge_that_shows_only_at_the_end_is_named(one, gh, monkeypatch):  # noqa: F811
    """GitHub can't be asked about it while the landing runs; the read at its end can, and it counts from the first call that
    asked for it, not from the last one."""
    (gh / "merged-at-o_web-9").write_text("fail")
    made, first = landings.merge_entry, timezone.now()

    def entry(*args):  # each call five minutes after the one before, as the row says it
        row = made(*args)
        row.created = first + timedelta(minutes=5 * (row.landing.entries.count() - 1))
        return row
    monkeypatch.setattr(landings, "merge_entry", entry)
    _answers(gh, "DEM-1", *[(4, ASKED)] * 6)
    landing = queue_landing(one, by="s")
    real = landings.outcome

    def outcome(row, progress):
        _now(gh, web="MERGED")
        (gh / "merged-at-o_web-9").write_text((first + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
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
    assert landing.merged == [] and landing.error == "not merged: refused (o/web#9 was merged by bot earlier, not by this landing)"


# --- somebody else's merge --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("by", ["ada", "bot"])
def test_a_merge_by_hand_on_another_commit_is_told_as_whose_it_is(one, gh, clock, by):  # noqa: F811
    """The landing asked for one commit and got no answer; meanwhile a person pushed another and merged it. It goes on with
    the rest, as after any member merged by hand, and never counts that merge as its own: by the app's own account neither (a
    person who merges with it), since the commit alone tells."""
    _answers(gh, "DEM-1", (4, ASKED), (4, SLOW))
    sleep, said = clock.sleep, BY_HAND.replace("ada", by)

    def later(seconds):
        sleep(seconds)
        _merged_by_hand(gh, by=by)
    clock.sleep = later
    landing = _land(one)
    assert (landing.status, landing.error, landing.merged) == ("done", "", ["o/app#11"])
    assert [s["detail"] for s in landing.steps if s["step"] == "merge" and "o/web#9" in s["detail"]] == [said]
    assert [s["detail"] for s in landing.steps if s["step"] == "again"][1].endswith(f". So far: {said}")
    assert {t["repo"] for t in landing.tips} == {"."}


def test_a_merge_by_hand_that_shows_only_at_the_end_is_not_the_landings(one, gh, monkeypatch):  # noqa: F811
    (gh / "merged-at-o_web-9").write_text("fail")
    _answers(gh, "DEM-1", *[(4, ASKED)] * 6)
    real = landings.outcome

    def outcome(row, progress):
        _merged_by_hand(gh, at=timezone.now())
        return real(row, progress)
    monkeypatch.setattr(landings, "outcome", outcome)
    landing = _land(one)
    assert landing.merged == [] and BY_HAND in landing.error and landing.error.endswith("; still open: o/app#11")
    assert landing.error.startswith("not merged: ") and "this landing merged nothing" in landing.error


def test_a_merge_by_hand_while_the_calls_got_no_answer_is_not_the_landings(one, gh):  # noqa: F811
    """No call asked for a merge: a pull request that has merged since isn't this landing's, whenever that was."""
    _merged_by_hand(gh, head="a" * 40)
    _answers(gh, "DEM-1", *[(4, SLOW)] * 6)
    landing = _land(one)
    assert landing.merged == [] and landing.error == (
        f"not merged: {SILENCE}; this landing merged nothing; o/web#9 was merged by ada on {HEAD}, not by this landing; still open: "
        "o/app#11")


def test_the_landings_own_merge_is_known_by_either_commit_it_asked_for(one, gh):  # noqa: F811
    """The head moved between two calls and was approved again: the second asked for the new commit, and that one merged."""
    (gh / "merged-at-o_web-9").write_text("fail")
    _answers(gh, "DEM-1", (4, ASKED), (4, ASKED.replace(HEAD, "c" * 12)), (1, "key=DEM-1\nerror=refused\n"))
    landing, real = queue_landing(one, by="s"), landings.outcome

    def outcome(row, progress):
        _merged_by_hand(gh, head="c" * 40, by="bot", at=timezone.now())
        return real(row, progress)
    landings.outcome = outcome
    try:
        run_landing(landing.pk)
    finally:
        landings.outcome = real
    landing.refresh_from_db()
    assert landing.merged == ["o/web#9"] and landing.error.startswith("partly merged: o/web#9 merged; still open: o/app#11.")


def test_a_merge_by_hand_on_the_very_commit_asked_for_is_told_by_githubs_name(one, gh, clock):  # noqa: F811
    _answers(gh, "DEM-1", (4, ASKED))
    sleep = clock.sleep

    def later(seconds):
        sleep(seconds)
        _merged_by_hand(gh, head="a" * 40)
    clock.sleep = later
    landing = _land(one)
    assert (landing.status, landing.merged) == ("done", ["o/app#11"]), landing.error
    assert [s["detail"] for s in landing.steps if s["step"] == "merge" and "o/web#9" in s["detail"]] == [
        f"o/web#9 was merged by ada on {HEAD}, not by this landing, which had asked for that commit too"]


def test_a_merge_by_hand_just_before_the_merge_call_is_told_as_whose_it_is(one, gh):  # noqa: F811
    """``gh pr merge`` ends well on it: the plugin asks GitHub's record, and says ``other=`` (contracts/repos-merge.txt)."""
    _now(gh, web="MERGED")
    _answers(gh, "DEM-1", (0, _printed("merge-other")))
    landing = _land(one)
    assert (landing.status, landing.error, landing.merged) == ("done", "", ["o/app#11"])
    assert [s["detail"] for s in landing.steps if "o/web#9" in s["detail"]] == [f"o/web#9 was merged by ada on {HEAD}, not by this landing"]
    assert {t["repo"] for t in landing.tips} == {"."}


def test_a_merge_of_an_earlier_call_that_a_later_one_calls_somebody_elses_is_the_landings(one, gh):  # noqa: F811
    """The first call's merge came late, on the commit it had asked for; the second had asked for the new one, and says so."""
    (gh / "merged-at-o_web-9").write_text("fail")
    said = _printed("merge-other").replace(" ada", " bot").replace("state=merged", "error=refused")
    _answers(gh, "DEM-1", (4, ASKED), (1, said))
    landing, real = queue_landing(one, by="s"), landings.outcome

    def outcome(row, progress):
        _merged_by_hand(gh, head="a" * 40, by="bot", at=timezone.now())
        return real(row, progress)
    landings.outcome = outcome
    try:
        run_landing(landing.pk)
    finally:
        landings.outcome = real
    landing.refresh_from_db()
    assert sorted(landing.merged) == ["o/app#11", "o/web#9"]


def test_a_set_a_person_merged_whole_in_a_pause_is_not_this_landings_done(one, gh, clock):  # noqa: F811
    _answers(gh, "DEM-1", (4, SLOW), (0, "key=DEM-1\nlanded=-\nstate=merged\n"))
    sleep = clock.sleep

    def later(seconds):
        sleep(seconds)
        _now(gh, root="MERGED")
        _merged_by_hand(gh)
        (gh / "merged-by-o_app-11").write_text("ada")
    clock.sleep = later
    landing = _land(one)
    assert (landing.status, landing.merged) == ("failed", [])
    assert landing.error == (f"{WITHOUT}; o/web#9 was merged by ada on {'f' * 12}, not by this landing; o/app#11 was merged by ada on "
                             f"{HEAD}, not by this landing; no new merge is needed")
    assert not [s for s in landing.steps if s["step"] == "merged"]
    with pytest.raises(LandingRefused, match="already merged: repos.sh next reads merged"):
        queue_landing(one, by="s")


def test_once_the_head_has_moved_the_merge_asked_for_may_not_go_through_any_more(one, gh, clock):  # noqa: F811
    """It is pinned to the commit it asked for: no step after it and no ending says that it may."""
    _answers(gh, "DEM-1", (4, ASKED), *[(4, SLOW)] * 9)
    sleep = clock.sleep

    def later(seconds):
        sleep(seconds)
        (gh / "merged-head-o_web-9").write_text("c" * 40)
        (gh / "head-o_web-9").write_text("c" * 12)
    clock.sleep = later
    landing = _land(one)
    assert landing.error == f"not merged: {SILENCE}; this landing merged nothing; still open: o/web#9, o/app#11"
    again = [s["detail"] for s in landing.steps if s["step"] == "again"]
    assert "may still go through" in again[0] and not any("may still go through" in said for said in again[1:])
    assert [s["detail"] for s in landing.steps if s["step"] == "merge" and s["ok"]] == [
        f"o/web#9: the merge asked for on {HEAD} didn't go through, and can't any more: its head is {'c' * 12} now"]


def test_the_head_moved_shows_only_at_the_end(one, gh):  # noqa: F811
    (gh / "merged-at-o_web-9").write_text("fail")
    (gh / "head-o_web-9").write_text("c" * 12)
    _answers(gh, "DEM-1", *[(4, ASKED)] * 6)
    assert _land(one).error == ("not merged: o/web#9: no answer from GitHub in 30 s (o/web), and GitHub doesn't show it as merged (asked 6 "
                                "times); this landing merged nothing; still open: o/web#9, o/app#11")


def test_a_landers_commit_named_again_is_the_last_one(one, gh):  # noqa: F811
    """The second one's push got no answer, and the next call finds the first on the branch."""
    _now(gh, web="MERGED")
    first, second = "1" * 12, "2" * 12
    named = SLOW.replace("error=", f"landed={first}\nerror=")
    _answers(gh, "DEM-1", (4, named), (4, SLOW.replace("error=", f"unanswered=land o/app {second}\nerror=")), (4, named), *[(4, SLOW)] * 9)
    again = [s["detail"].rsplit(". So far: ", 1)[1] for s in _land(one).steps if s["step"] == "again"]
    assert again[:3] == [f"the lander's commit {first} pushed", f"the lander's commit {second} pushed, no answer from GitHub",
                         f"the lander's commit {first} pushed"]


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
    assert _again(by_policy) == _tries(15, 30)
    assert len(_merge_calls(gh)) == 1


def test_the_policys_own_read_never_answered(by_policy, gh):  # noqa: F811
    (gh / "next-DEM-1.txt").write_text(UNREAD)
    run_landing(by_policy.pk)
    by_policy.refresh_from_db()
    assert by_policy.status == "failed" and _merge_calls(gh) == []
    assert by_policy.error == ("not merged: repos.sh next reads unknown (GitHub: no answer from GitHub in 30 s (o/app)), so "
                               "not every open head is known (asked 6 times); this landing merged nothing; still open: o/app#11")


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


def _asked_root(head=HEAD) -> str:
    return ASKED.replace(f"o/web#9 {HEAD}", f"o/app#11 {head}").replace("o/web#9", "o/app#11").replace("(o/web)", "(o/app)")


def test_a_merge_by_policy_that_came_late_gets_its_record_once(by_policy, gh, clock):  # noqa: F811
    _answers(gh, "DEM-1", (4, _asked_root()))
    sleep = clock.sleep

    def later(seconds):
        sleep(seconds)
        _now(gh, root="MERGED")
    clock.sleep = later
    run_landing(by_policy.pk)
    by_policy.refresh_from_db()
    assert (by_policy.status, by_policy.merged) == ("done", ["o/app#11"]), by_policy.error
    [record] = _comments(gh)
    assert record.startswith(f"pr comment 11 -R o/app --body {by_policy.policy['summary']} (landing {by_policy.pk}")


def test_a_merge_by_hand_on_another_commit_gets_no_record_of_an_approval(by_policy, gh, clock):  # noqa: F811
    """"APPROVED at aaaaaaa" would be a public word about a commit that isn't the one merged."""
    _answers(gh, "DEM-1", (4, _asked_root()))
    sleep = clock.sleep

    def later(seconds):
        sleep(seconds)
        _now(gh, root="MERGED")
        (gh / "merged-head-o_app-11").write_text("f" * 40)
        (gh / "merged-by-o_app-11").write_text("ada")
    clock.sleep = later
    run_landing(by_policy.pk)
    by_policy.refresh_from_db()
    assert (by_policy.status, by_policy.merged) == ("failed", []) and WITHOUT in by_policy.error  # the set has merged: by hand
    assert _comments(gh) == []
    assert any(s["detail"].startswith(f"o/app#11 was merged by ada on {'f' * 12}, not by this landing") for s in by_policy.steps)


def test_the_record_names_the_approved_commit_of_its_own_pull_request_alone(by_policy, gh):  # noqa: F811
    """The member was merged by hand, on a commit nobody approved: "APPROVED at" its approved one isn't said on the other's."""
    policy = {**by_policy.policy, "prs": [*by_policy.policy["prs"], {"slug": "o/web", "number": 9, "base": "development", "head": "e" * 12}],
              "heads": ["a" * 7, "e" * 7]}
    policy["summary"] = merge_policy.summary(policy)
    assert "e" * 7 in policy["summary"]
    Landing.objects.filter(pk=by_policy.pk).update(policy=policy)
    _answers(gh, "DEM-1", (0, _printed("merge-other")))
    run_landing(by_policy.pk)
    by_policy.refresh_from_db()
    assert (by_policy.status, by_policy.merged) == ("done", ["o/app#11"]), by_policy.error
    [record] = _comments(gh)
    assert record.startswith("pr comment 11 -R o/app ") and f"APPROVED at `{'a' * 7}`" in record and "e" * 7 not in record


def _approved_at(gh, slug: str, n: int, head: str):  # noqa: F811
    """That PR's head, with the approval _ready recorded."""
    (gh / f"head-{slug.replace('/', '_')}-{n}").write_text(head)
    (gh / f"review-{(head * 4)[:40]}.json").write_text((gh / f"review-{'a' * 40}.json").read_text())


@pytest.fixture
def members(project, gh, clock):  # noqa: F811
    """Queues DEM-1's landing by policy with only these member PRs open, no workspace PR yet, and runs it: while it waits, a
    person pushes ffffffffffff to o/web#9 and merges it; then the landing merges the rest, the landing PR its lander opened
    last. ``({PR: its record}, the landing)``."""
    def run(*rest, value="approved"):
        _ready(project, gh)
        _policy(project, value)
        prs = [{**_pr("web", 9, "o/web"), "ci": "green"}, *({**_pr(repo, n, slug), "ci": "green"} for repo, n, slug, _ in rest)]
        for pr in prs:
            record_branches(os.path.join(project.repo_path, pr["repo"]))
        (gh / "state.json").unlink()
        _prs(gh, "DEM-1", *prs)
        for _, n, slug, head in rest:
            _approved_at(gh, slug, n, head)
        landing = Landing.objects.get(pk=_agent().post(URL, {}, format="json").json()["id"])
        assert "o/app" not in {pr["slug"] for pr in landing.policy["prs"]}
        merged = "".join(f"merged={repo} {slug}#{n} {'d' * 12}\n" for repo, n, slug, _ in rest)
        _answers(gh, "DEM-1", (4, SLOW), (0, f"key=DEM-1\n{merged}{ROOT}landed={'c' * 12}\nstate=merged\n"))
        sleep = clock.sleep

        def later(seconds):
            sleep(seconds)
            _prs(gh, "DEM-1", *prs, _pr(".", 11), state="MERGED")
            _merged_by_hand(gh)
        clock.sleep = later
        run_landing(landing.pk)
        landing.refresh_from_db()
        assert landing.status == "done", landing.error
        return {line.split(" -R ")[1].split()[0]: line.split(" --body ")[1] for line in _comments(gh)}, landing
    return run


@pytest.mark.parametrize("value", ["approved", "approved-green"])
def test_the_landing_pr_opened_later_names_no_commit_when_a_person_merged_the_member(members, value):
    """The third look's own case: the member landed on ffffffffffff, so its approved aaaaaaa is said nowhere, nor its checks."""
    records, landing = members(value=value)
    assert landing.merged == ["o/app#11"] and "a" * 7 in landing.policy["summary"]
    under = "when approved" if value == "approved" else "when approved and green"
    assert records == {"o/app": f"merged by manager-2 for s under agents {under} (landing {landing.pk}, jira-sdlc-web) token"}


def test_the_landing_pr_opened_later_names_what_this_landing_merged_alone(members):
    """Two members, one merged by the landing and one by a person: one approved commit, one PR's checks."""
    records, landing = members(("api", 3, "o/api", "e" * 12), value="approved-green")
    assert landing.merged == ["o/api#3", "o/app#11"] and "a" * 7 in landing.policy["summary"]
    said = (f"merged by manager-2 for s under agents when approved and green: APPROVED at `{'e' * 7}`, CI green on 1 PR "
            f"(landing {landing.pk}, jira-sdlc-web) token")
    assert records == {"o/api": said, "o/app": said}


def test_a_record_counts_the_checks_of_the_pull_requests_it_names(by_policy, gh):  # noqa: F811
    """JSW-178: the workspace's PR, whose own check is judged after the land, says no "CI green on 0 PRs"."""
    policy = {**by_policy.policy, "policy": "approved-green", "checks_green": 1,
              "prs": [*by_policy.policy["prs"], {"slug": "o/web", "number": 9, "base": "development", "head": "e" * 12}],
              "after_land": [{"slug": "o/app", "number": 11, "workflows": ["contracts.yml"]}]}
    by_policy.policy = {**policy, "summary": merge_policy.summary(policy)}
    landings.comment_policy(by_policy, [{"slug": "o/web", "number": 9}, {"slug": "o/app", "number": 11}], landings._Progress(by_policy))
    after = "contracts.yml on o/app#11 judged later, once the members have merged and before o/app#11 does (landing "
    web, app = [line.split(": ", 1)[1] for line in _comments(gh)]
    assert web.startswith(f"APPROVED at `{'e' * 7}`, CI green on 1 PR; {after}")
    assert app.startswith(f"APPROVED at `{'a' * 7}`; {after}")


# --- two landings, a restart ------------------------------------------------------------------------------------------


class Killed(BaseException):
    """The app restarts: the worker is gone at once, and writes nothing more."""


def _killed_in_pause(one, gh, clock, calls: int = 1, meanwhile=lambda: None) -> Landing:  # noqa: F811
    """A landing run for real until the wait after its ``calls``-th merge call, where its worker is killed: the row as the app
    leaves it. ``meanwhile``: what happens in the waits before."""
    landing, sleep = queue_landing(one, by="s"), clock.sleep

    def killed(seconds):
        if len(_merge_calls(gh)) == calls:
            raise Killed
        sleep(seconds)
        meanwhile()
    clock.sleep = killed
    with pytest.raises(Killed):
        run_landing(landing.pk)
    clock.sleep = sleep
    return landing


def _found_lost(landing) -> Landing:
    Landing.objects.filter(pk=landing.pk).update(heartbeat_at=timezone.now() - liveness.RUNNING_LOST_AFTER * 2)
    assert list(liveness.expire(Landing.objects.filter(pk=landing.pk))) == [landing.pk]
    landing.refresh_from_db()
    return landing


LOST = "lost: no heartbeat for 45 s (its Dagster run died?)"


@pytest.mark.parametrize("head", ["f" * 40, "a" * 40])
def test_killed_in_a_pause_with_nothing_asked_for_a_merge_by_hand_is_theirs(one, gh, clock, head):  # noqa: F811
    """No call was running: the last one had ended and had said that it merged nothing. On the approved commit too."""
    _answers(gh, "DEM-1", (4, SLOW))
    landing = _killed_in_pause(one, gh, clock)
    _merged_by_hand(gh, head=head)
    _found_lost(landing)
    assert (landing.status, landing.merged) == ("failed", [])
    assert landing.error == (f"{LOST}; this landing merged nothing; o/web#9 was merged by ada on {head[:12]}, not by this landing; "
                             "still open: o/app#11")


def test_killed_in_a_pause_and_a_person_merged_the_set_whole(one, gh, clock):  # noqa: F811
    _answers(gh, "DEM-1", (4, SLOW))
    landing = _killed_in_pause(one, gh, clock)
    _now(gh, root="MERGED")
    _merged_by_hand(gh)
    (gh / "merged-by-o_app-11").write_text("ada")
    _found_lost(landing)
    assert (landing.status, landing.merged) == ("failed", []) and liveness.was_lost(landing)
    assert landing.error == (f"{LOST}; {WITHOUT}; o/web#9 was merged by ada on {'f' * 12}, not by this landing; o/app#11 was merged by "
                             f"ada on {HEAD}, not by this landing; no new merge is needed")


def test_killed_in_a_pause_after_its_own_merge_and_a_person_merged_the_rest(one, gh, clock):  # noqa: F811
    _now(gh, web="MERGED")
    _answers(gh, "DEM-1", (4, PARTLY))
    landing = _killed_in_pause(one, gh, clock)
    _now(gh, root="MERGED")
    (gh / "merged-by-o_app-11").write_text("ada")
    _found_lost(landing)
    assert (landing.status, landing.error, landing.merged) == ("done", "", ["o/web#9"])
    assert [s["detail"] for s in landing.steps if "o/app#11" in s["detail"]] == [f"o/app#11 was merged by ada on {HEAD}, not by this landing"]


def test_killed_while_it_waits_for_a_check_a_merge_by_hand_is_theirs(one, gh, clock, settings):  # noqa: F811
    """The second and the third call write no step of their own: the row knows all the same that they have ended."""
    settings.JSW_LANDING_CI_WAIT_S, settings.JSW_LANDING_CI_POLL_S = 3600, 10
    _answers(gh, "DEM-1", *[(1, "key=DEM-1\nci=pending o/web#9 0123456789ab\nerror=never read\n")] * 9)
    landing = _killed_in_pause(one, gh, clock, 3)
    _merged_by_hand(gh, by="bot")  # by this very account, by a merge of its own in a terminal
    _found_lost(landing)
    assert landing.merged == [] and f"o/web#9 was merged by bot on {'f' * 12}, not by this landing" in landing.error


def test_killed_in_a_pause_its_step_names_no_next_try(one, gh, clock):  # noqa: F811
    _answers(gh, "DEM-1", (4, SLOW))
    landing = _killed_in_pause(one, gh, clock)
    landing.refresh_from_db()
    assert "next_at" in landing.steps[-1]
    [step] = [s for s in _found_lost(landing).steps if s["step"] == "again"]
    assert "next_at" not in step and step["detail"].startswith("it ended before it asked again (after 15 s, try 2 of 6): fetch failed: ")


def test_killed_after_two_commits_were_asked_for_either_is_the_landings(one, gh, clock):  # noqa: F811
    """The step keeps each of them: the head moved between two calls, was approved again, and the second merge went through."""
    (gh / "merged-at-o_web-9").write_text("fail")
    _answers(gh, "DEM-1", (4, ASKED), (4, ASKED.replace(HEAD, "c" * 12)))
    landing = _killed_in_pause(one, gh, clock, 2)
    _merged_by_hand(gh, head="c" * 40, by="bot", at=timezone.now())
    _found_lost(landing)
    assert landing.merged == ["o/web#9"] and landing.error == f"{LOST}; partly merged: o/web#9 merged; still open: o/app#11"


def test_killed_in_its_closing_reads_a_merge_only_the_last_try_asked_for_is_the_landings(one, gh, monkeypatch):  # noqa: F811
    """No pause follows the last try, so no step says that it waits: the commit it asked for is kept all the same."""
    _answers(gh, "DEM-1", *[(4, SLOW)] * 5, (4, ASKED))
    landing, real = queue_landing(one, by="s"), landings.outcome

    def killed(*args):
        raise Killed
    monkeypatch.setattr(landings, "outcome", killed)
    with pytest.raises(Killed):
        run_landing(landing.pk)
    monkeypatch.setattr(landings, "outcome", real)
    _now(gh, web="MERGED")
    _found_lost(landing)
    assert landing.merged == ["o/web#9"] and landing.error == f"{LOST}; partly merged: o/web#9 merged; still open: o/app#11"


def test_killed_after_a_late_merge_was_told_it_is_not_asked_about_again(one, gh, clock):  # noqa: F811
    _answers(gh, "DEM-1", (4, ASKED), (4, SLOW))
    landing = _killed_in_pause(one, gh, clock, 2, lambda: _now(gh, web="MERGED"))
    landing.refresh_from_db()
    assert landing.merged == ["o/web#9"]
    (gh / "merged-at-o_web-9").write_text("fail")
    _found_lost(landing)
    assert landing.merged == ["o/web#9"] and landing.error == f"{LOST}; partly merged: o/web#9 merged; still open: o/app#11"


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
    asked = [{"slug": "o/web", "number": 9, "commit": HEAD, "since": (timezone.now() - timedelta(minutes=2)).isoformat()}]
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


def test_the_app_restarts_during_a_pause_and_a_person_merged_another_commit(one, gh, monkeypatch):  # noqa: F811
    asked = [{"slug": "o/web", "number": 9, "commit": HEAD, "since": (timezone.now() - timedelta(minutes=2)).isoformat()}]
    _merged_by_hand(gh, at=timezone.now() - timedelta(minutes=1))
    landing = _lost_in_its_merge(one, monkeypatch, steps=[{"step": "again", "ok": True, "detail": "asking again in 15 s",
                                                           "at": "", "unanswered": asked}])
    assert landing.merged == [] and landing.error == f"{LOST}; {BY_HAND}"


def test_the_landings_name_has_its_app_and_its_computer(one, monkeypatch):  # noqa: F811
    """A lock under this very name is taken over at once: the same number in another app, or on another computer, is
    another landing's."""
    landing, names = queue_landing(one, by="s"), set()
    for url, host in (("http://a:8590", "pc1"), ("http://b:8590", "pc1"), ("http://a:8590", "pc2")):
        monkeypatch.setattr("core.jobs.app_url", lambda url=url: url)
        monkeypatch.setattr(landings.socket, "gethostname", lambda host=host: host)
        assert landings.holder(landing) == f"landing {landing.pk} ({url}, {host})"
        names.add(landings.holder(landing))
    assert len(names) == 3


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
    assert (seen[0]["step"], asked["slug"], asked["number"], asked["commit"]) == ("again", "o/web", 9, HEAD)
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
