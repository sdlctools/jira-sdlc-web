"""JSW-87: a reviewer run's verdict is its record, the jsw/review commit status on each head it ended on
(``core/records.py``), never its report's text. GitHub is faked at ``records.read_status``; its own reading of
GitHub's answer is ``test_contracts.test_gh_review_status``."""

import pytest

from core import records
from core.models import Run
from core.tests.test_setup_runs import project  # noqa: F401 - fixture

ROOT, WEB = "a" * 40, "b" * 40


def _run(project, key="APP-7", **kw):  # noqa: F811
    return Run.objects.create(project=project, kind="reviewer", issue_key=key, status="running",
                              checkout_path="/w/worktree-" + key, **kw)


def _github(monkeypatch, statuses: dict, *, viewer="acme-bot", answers=None):
    """``statuses``: {sha: (state, description[, creator])}. ``answers``: such dicts, one per read (one head each), the
    last one kept: what GitHub answers as it catches up. The reads made, ``(slug, sha)`` each, come back."""
    rounds, seen = list(answers or [statuses]), []

    def read_status(project, slug, sha):  # noqa: F811
        current = rounds[min(len(seen), len(rounds) - 1)]
        seen.append((slug, sha))
        if sha not in current:
            return viewer, None
        state, description, *creator = current[sha]
        return viewer, {"context": "jsw/review", "state": state, "description": description, "created": "",
                        "creator": creator[0] if creator else viewer}

    monkeypatch.setattr(records, "read_status", read_status)
    monkeypatch.setattr(records, "repo_slug", lambda worktree, repo: "o/ws" if repo == "." else f"o/{repo}")
    return seen


@pytest.mark.django_db
def test_approvals_only_approve_and_cover_only_the_heads_that_carry_them(project, monkeypatch):  # noqa: F811
    run = _run(project)
    _github(monkeypatch, {WEB: ("success", f"v1 approved · reviewer · run app:{run.pk}")})
    outcome, marker, heads = records.review_outcome(run, {".": ROOT, "web": WEB}, sleep=lambda s: None)
    # The root's tip carries no record (no PR there): the approval covers web alone, so a root PR would be refused.
    assert (outcome, marker, heads) == ("approved", f"v1 approved · reviewer · run app:{run.pk}", {"web": WEB})


@pytest.mark.django_db
def test_any_changes_requested_is_the_runs_verdict(project, monkeypatch):  # noqa: F811
    run = _run(project)
    _github(monkeypatch, {ROOT: ("success", f"v1 approved · reviewer · run app:{run.pk}"),
                          WEB: ("failure", f"v1 changes requested · reviewer · run app:{run.pk}")})
    outcome, marker, heads = records.review_outcome(run, {".": ROOT, "web": WEB}, sleep=lambda s: None)
    assert (outcome, marker, heads) == ("changes_requested", f"v1 changes requested · reviewer · run app:{run.pk}",
                                        {".": ROOT, "web": WEB})


@pytest.mark.django_db
@pytest.mark.parametrize("why, status", [
    ("another account posted it", ("success", "v1 approved · reviewer · run app:{pk}", "someone")),
    ("an unknown version", ("success", "v2 approved · reviewer · run app:{pk}")),
    ("its state disagrees with its text", ("success", "v1 changes requested · reviewer · run app:{pk}")),
    ("a headless session's, not a run this app started", ("success", "v1 approved · reviewer · run session:"
                                                                     "4f1c2a9e-0b7d-4c3e-9a51-6d2f8e0b1c47")),
    ("a run that doesn't exist", ("success", "v1 approved · reviewer · run app:99999")),
])
def test_a_look_alike_is_record_invalid(project, monkeypatch, why, status):  # noqa: F811
    run = _run(project)
    state, description, *creator = status
    _github(monkeypatch, {ROOT: (state, description.format(pk=run.pk), *creator)})
    outcome, marker, heads = records.review_outcome(run, {".": ROOT}, sleep=lambda s: None)
    assert outcome == "record_invalid", why
    assert marker.startswith(f"jsw/review on the root {ROOT[:12]} isn't a record of this app") and heads == {".": ROOT}


@pytest.mark.django_db
def test_a_record_names_a_reviewer_run_of_the_same_issue(project, monkeypatch):  # noqa: F811
    other_issue = _run(project, key="APP-8")
    executor = Run.objects.create(project=project, kind="executor", issue_key="APP-7", status="done")
    earlier = _run(project)  # an earlier review of the same issue: a re-run that found it approved posts nothing new
    run = _run(project)
    for named, want in ((other_issue.pk, "record_invalid"), (executor.pk, "record_invalid"), (earlier.pk, "approved")):
        _github(monkeypatch, {ROOT: ("success", f"v1 approved · reviewer · run app:{named}")})
        assert records.review_outcome(run, {".": ROOT}, sleep=lambda s: None)[0] == want, named


@pytest.mark.django_db
def test_a_stale_read_right_after_the_write_is_read_again(project, monkeypatch):  # noqa: F811
    run = _run(project)
    mine = ("success", f"v1 approved · reviewer · run app:{run.pk}")
    old = ("failure", "v1 changes requested · reviewer · run app:{}".format(_run(project).pk))
    seen = _github(monkeypatch, {}, answers=[{ROOT: old}, {ROOT: mine}])  # GitHub answers the older one first
    slept = []
    outcome, marker, _ = records.review_outcome(run, {".": ROOT}, sleep=slept.append)
    assert (outcome, len(seen), slept) == ("approved", 2, [records.STALE_WAIT_S])


@pytest.mark.django_db
def test_a_record_of_another_run_whose_id_starts_like_this_ones_is_not_this_runs(project, monkeypatch):  # noqa: F811
    run = _run(project)
    longer = Run.objects.create(pk=int(f"{run.pk}0"), project=project, kind="reviewer", issue_key="APP-7", status="done")
    seen = _github(monkeypatch, {ROOT: ("success", f"v1 approved · reviewer · run app:{longer.pk}")})
    slept = []
    assert records.review_outcome(run, {".": ROOT}, sleep=slept.append)[0] == "approved"  # an earlier review's, still valid
    assert len(seen) == records.STALE_READS and len(slept) == records.STALE_READS - 1  # but not this run's own: read again


@pytest.mark.django_db
def test_no_record_is_no_verdict_and_an_unreadable_one_is_no_verdict_either(project, monkeypatch):  # noqa: F811
    run = _run(project)
    seen = _github(monkeypatch, {})
    assert records.review_outcome(run, {".": ROOT}, sleep=lambda s: None) == ("", "", {".": ROOT})
    assert len(seen) == records.STALE_READS
    assert records.review_outcome(run, {}, sleep=lambda s: None) == ("", "", {})

    def unreadable(project, slug, sha):  # noqa: F811
        raise records.RecordUnreadable(f"{slug}@{sha[:12]}: HTTP 403: Resource not accessible by personal access token")

    monkeypatch.setattr(records, "read_status", unreadable)
    outcome, marker, _ = records.review_outcome(run, {".": ROOT}, sleep=lambda s: None)
    assert outcome == "" and marker.startswith("jsw/review unreadable: o/ws@aaaaaaaaaaaa: HTTP 403")


def test_a_remotes_slug():
    for url in ("git@github.com:sdlctools/jira-sdlc.git", "https://github.com/sdlctools/jira-sdlc",
                "ssh://git@github.com/sdlctools/jira-sdlc.git\n"):
        assert records.slug_of(url) == "sdlctools/jira-sdlc", url
    assert records.slug_of("git@gitlab.com:o/r.git") == "" and records.slug_of("") == ""
