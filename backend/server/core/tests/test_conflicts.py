"""JSW-32: merge conflicts are detected and pause the issue.

Most tests drive ``test_landing``'s fake ``repos.sh`` (``FAKE_GATE``): its ``conflicts`` verb prints
``$HOME/gh/conflicts-<KEY>.tsv``, and a ``$HOME/gh/paused-<KEY>`` file makes its gate read ``conflict``, as the plugin's
does when the branch conflicts with its base. The pause is the gate's, never the app's reading of the rows: the tests
pause the fake gate, not the rows. One test runs the plugin's real ``repos.sh conflicts`` on real git.

Every path that could start a review, a landing or a Merge is refused while the gate says ``conflict``:

1. Merge (``queue_landing`` through ``landing.refusal``), and the merge check that explains it;
2. a landing already queued: ``land`` re-checks ``refusal``, and a round whose gate reads ``conflict`` stops it;
3. a reviewer run from the issue, and a revision of one (``setup_runs.queue_run``), and one queued before the pause
   that Dagster starts after it (``run_setup``'s claim);
4. not an executor run: it is the way out.
"""

import json
import subprocess
from pathlib import Path

import pytest
from django.conf import settings as django_settings

from core import conflicts, landing as landings
from core.instances import sync_project_instances
from core.landing import LandingRefused, merge_check, queue_landing, refusal
from core.models import Instance, Landing
from core.serializers import InstanceSerializer
from core.setup_runs import RunRefused, queue_executor, queue_revision, run_setup
from core.tests.test_instances import GIT, _git, home, staff  # noqa: F401 - fixtures
from core.tests.test_landing import _approve, _land, _merges, _pr, _prs, _row, gh, project  # noqa: F401 - fixtures

DEM1, DEM2 = "feature/DEM-1-a", "feature/DEM-2-b"
H = "repo\tagainst\tresult\tfiles"  # the plugin before JSW-33, still read
H6 = "repo\tagainst\tresult\tfiles\tsensitive\trecipe"


def _rows(gh, key, *rows):  # noqa: F811
    (gh / f"conflicts-{key}.tsv").write_text("\n".join(rows) + "\n")


def _pause(gh, key, reason="conflicts with origin/development in app: core/landing.py"):  # noqa: F811
    (gh / f"paused-{key}").write_text(reason)


def _calls(gh):  # noqa: F811
    log = gh / "conflicts-log"
    return log.read_text().splitlines() if log.exists() else []


def test_the_table_is_parsed_with_errors_as_reasons_and_nothing_without_its_header():
    rows = conflicts.parse_conflicts(
        f"{H}\n.\torigin/development\tbehind\t-\napp\torigin/development\tconflict\tcore/a.py core/b.py\n"
        f"app\t{DEM2}\tclean\t-\n.\t{DEM2}\terror\torigin has no {DEM2}\nnoise\n")
    none = {"sensitive": [], "recipes": []}
    assert rows == [
        {"repo": ".", "against": "origin/development", "result": "behind", "files": [], "reason": "", "base": True,
         "key": "", **none},
        {"repo": "app", "against": "origin/development", "result": "conflict", "files": ["core/a.py", "core/b.py"],
         "reason": "", "base": True, "key": "", **none},
        {"repo": "app", "against": DEM2, "result": "clean", "files": [], "reason": "", "base": False, "key": "", **none},
        {"repo": ".", "against": DEM2, "result": "error", "files": [], "reason": f"origin has no {DEM2}", "base": False,
         "key": "", **none},
    ]
    assert conflicts.parse_conflicts("phase=review\n") is None
    # JSW-33's two columns: the files a human resolves, and the ones a recipe does (the plugin's reading).
    rows = conflicts.parse_conflicts(
        f"{H6}\napp\torigin/development\tconflict\tstack core/migrations/0002_x.py app2\tstack\t"
        "migration-number:core/migrations/0002_x.py gitlink:app2\n.\torigin/development\terror\tfetch failed\t-\t-\n")
    assert rows[0]["files"] == ["stack", "core/migrations/0002_x.py", "app2"] and rows[0]["sensitive"] == ["stack"]
    assert rows[0]["recipes"] == ["migration-number:core/migrations/0002_x.py", "gitlink:app2"]
    assert rows[1]["result"] == "error" and rows[1]["reason"] == "fetch failed" and rows[1]["sensitive"] == []


@pytest.mark.django_db
def test_two_branches_that_conflict_show_a_badge_on_both_and_neither_is_paused(project, gh):  # noqa: F811
    _rows(gh, "DEM-1", ".\torigin/development\tclean\t-", f".\t{DEM2}\tconflict\tstack")
    _rows(gh, "DEM-2", ".\torigin/development\tclean\t-", f".\t{DEM1}\tconflict\tstack")
    done = conflicts.check_project(project)
    assert done["paused"] == 0 and done["failed"] == 0
    one, two = _row(project, "DEM-1"), _row(project, "DEM-2")
    assert InstanceSerializer(one).data["merge"]["pairs"] == [{"repo": ".", "key": "DEM-2", "branch": DEM2, "files": ["stack"]}]
    assert InstanceSerializer(two).data["merge"]["pairs"] == [{"repo": ".", "key": "DEM-1", "branch": DEM1, "files": ["stack"]}]
    # Each worktree is read against the others' branches; a pairwise conflict is a warning, so no gate is read.
    assert any(f"--branch {DEM1}" in c and f"--against {DEM2}" in c for c in _calls(gh))
    assert one.gate_read_at is None and two.gate_read_at is None
    assert not InstanceSerializer(one).data["merge"]["paused"] and refusal(one) == "the reviewer hasn't run in this worktree"


@pytest.mark.django_db
def test_a_storys_features_are_compared_with_nobody_single_issues_still_are(project, gh):  # noqa: F811
    """JSW-92 (D10): no early warning between a story's features: the pairwise check compares only the issues the
    machine reads as single (or hasn't read yet); a feature's own base is still read."""
    from core.models import MachineAnswer

    _rows(gh, "DEM-1", ".\torigin/development\tclean\t-", f".\t{DEM2}\tconflict\tstack")
    _rows(gh, "DEM-2", ".\torigin/development\tclean\t-", f".\t{DEM1}\tconflict\tstack")
    MachineAnswer.objects.create(project=project, issue_key="DEM-1", kind="feature", story="DEM-10")
    (gh / "conflicts-log").unlink(missing_ok=True)  # the fixture's own sync read them before the machine did
    conflicts.check_project(project)
    # Each is read against its base only (the fake prints its rows whatever it is asked: what it was asked is the rule).
    assert not any(f"--against {DEM1}" in c for c in _calls(gh))  # nobody is compared with the feature
    assert [c for c in _calls(gh) if f"--branch {DEM1}" in c] and all(  # nor it with anybody; its base still is read
        "--against" not in c for c in _calls(gh) if f"--branch {DEM1}" in c)
    assert any(f"--branch {DEM2}" in c and "--against" in c for c in _calls(gh))  # single issues still are
    (gh / "conflicts-log").unlink()
    MachineAnswer.objects.filter(issue_key="DEM-1").update(kind="single", story="")
    conflicts.check_project(project)
    assert any(f"--branch {DEM1}" in c and f"--against {DEM2}" in c for c in _calls(gh))


@pytest.mark.django_db
def test_landing_one_pauses_the_other_and_its_merge_is_refused_with_the_reason(project, gh, staff):  # noqa: F811
    one, two = _row(project, "DEM-1"), _row(project, "DEM-2")
    _prs(gh, "DEM-1", _pr(".", 11))
    _prs(gh, "DEM-2", _pr(".", 12))
    _approve(one), _approve(two)
    _rows(gh, "DEM-1", ".\torigin/development\tclean\t-", f".\t{DEM2}\tconflict\tcore/landing.py")
    conflicts.check_project(project)  # before: the two branches conflict, a warning only
    assert InstanceSerializer(_row(project, "DEM-1")).data["merge"]["pairs"][0]["key"] == "DEM-2"
    # DEM-1's landing moves the base: DEM-2's branch now conflicts with it, so the plugin's gate pauses it.
    _rows(gh, "DEM-2", ".\torigin/development\tconflict\tcore/landing.py")
    _pause(gh, "DEM-2", "conflicts with origin/development in the root: core/landing.py")
    landing = _land(one)
    assert landing.status == "done", landing.error
    assert landing.steps[-1]["step"] == "conflicts" and "1 paused" in landing.steps[-1]["detail"]
    two.refresh_from_db()
    assert two.gate_phase == "conflict"
    merge = InstanceSerializer(two).data["merge"]
    assert merge["paused"] and merge["reason"] == "conflicts with origin/development in the root: core/landing.py"
    assert merge["base"] == [{"repo": ".", "against": "origin/development", "files": ["core/landing.py"],
                              "sensitive": [], "recipes": []}]
    assert merge["conflict"] and merge["resolution"] is None and merge["grant"] is None  # no grant: the card asks
    # 1. Merge is refused, the reason named; the merge check (the row's explanation) says the same.
    with pytest.raises(LandingRefused, match="paused by a merge conflict: conflicts with origin/development in the root"):
        queue_landing(two, by="s")
    r = staff.post(f"/api/v1/projects/demo/instances/{two.pk}/landings/", {}, format="json")
    assert r.status_code == 409 and "paused by a merge conflict" in r.json()["error"]
    check = merge_check(two)
    assert check["phase"] == "conflict" and check["refusal"].startswith("paused by a merge conflict")
    assert _merges(gh) == ["11 o/app"]
    # The landed issue keeps no stale warning: it has nothing left to conflict with.
    one.refresh_from_db()
    assert one.merge_conflicts == [] and InstanceSerializer(one).data["merge"]["pairs"] == []
    # /active lists it as waiting on you, with the pause.
    active = staff.get("/api/v1/active/").json()["rows"]
    row = next(r for r in active if r["key"] == "DEM-2")
    assert row["group"] == "waiting" and row["waiting_on"] == "conflict" and row["merge"]["paused"]


@pytest.mark.django_db
def test_a_queued_landing_whose_gate_turns_conflict_stops_and_merges_nothing(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _approve(one)
    queued = queue_landing(one, by="s")
    _pause(gh, "DEM-1")  # 2. the base moved while it was queued (a hand merge on GitHub)
    landings.run_landing(queued.pk)
    queued.refresh_from_db()
    # JSW-33: it waits for the resolution, paused rather than failed, and nothing expires it meanwhile.
    assert queued.status == "paused" and "paused: repos.sh gate reads conflict" in queued.error
    assert queued.finished is None and queued.steps[-1]["step"] == "paused"
    assert _merges(gh) == []
    one.refresh_from_db()
    assert one.gate_phase == "conflict"
    # A second Merge is refused: one landing of the issue waits already.
    with pytest.raises(LandingRefused, match="is paused on its merge conflict"):
        queue_landing(one, by="s")
    from core import liveness

    assert liveness.expire(project.landings.all()) == {}
    Landing.objects.create(project=project, instance=one, issue_key="DEM-1", worktree_path=one.worktree_path,
                           branch=one.branch, status="running")
    with pytest.raises(landings.LandingPaused, match="paused by a merge conflict"):
        landings.land(Landing.objects.filter(status="running").first(), landings._Progress(queued), lambda: True)


@pytest.mark.django_db
def test_no_reviewer_starts_while_paused_but_an_executor_does(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    review = _approve(one)
    review.session_id = "s-1"
    review.save()
    Instance.objects.filter(pk=one.pk).update(gate_phase="conflict", gate_reason="conflicts with origin/development in app: a.py")
    one.refresh_from_db()
    # 3. From the issue, and as a revision of its reviewer run.
    with pytest.raises(RunRefused, match="paused by a merge conflict: conflicts with origin/development in app: a.py"):
        queue_executor(one, by="s", kind="reviewer")
    with pytest.raises(RunRefused, match="paused by a merge conflict"):
        queue_revision(review, by="s", note="look again")
    # 3b. A reviewer run queued before the pause doesn't start after it: it fails at its claim, with the reason.
    Instance.objects.filter(pk=one.pk).update(gate_phase="review", gate_reason="PR open")
    queued = queue_executor(one, by="s", kind="reviewer")
    Instance.objects.filter(pk=one.pk).update(gate_phase="conflict", gate_reason="conflicts with origin/development in app: a.py")
    assert run_setup(queued.pk)["status"] == "failed"
    queued.refresh_from_db()
    assert queued.status == "failed" and queued.error.startswith("paused by a merge conflict")
    one.refresh_from_db()
    # 4. The executor is the way out.
    run = queue_executor(one, by="s", note="merge the base and stop at the conflict")
    assert run.kind == "executor" and run.status == "queued"


@pytest.mark.django_db
def test_refresh_lifts_the_pause_once_the_gate_no_longer_reads_conflict(project, gh, staff):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _approve(one)
    _rows(gh, "DEM-1", ".\torigin/development\tconflict\tstack")
    _pause(gh, "DEM-1", "conflicts with origin/development in the root: stack")
    r = staff.post(f"/api/v1/projects/demo/instances/{one.pk}/conflicts/refresh/", {}, format="json")
    assert r.status_code == 200 and r.json()["merge"]["paused"] and r.json()["gate"]["phase"] == "conflict"
    # The human merges the base in the worktree, resolves and pushes: the plugin's gate reads review again.
    (gh / "paused-DEM-1").unlink()
    _rows(gh, "DEM-1", ".\torigin/development\tclean\t-")
    r = staff.post(f"/api/v1/projects/demo/instances/{one.pk}/conflicts/refresh/", {}, format="json")
    assert r.status_code == 200
    # JSW-33: the gate no longer reads conflict, but the hand resolution is code no review saw: its review runs first,
    # and the issue stays paused (no Merge) until it approves.
    merge = r.json()["merge"]
    assert r.json()["gate"]["phase"] == "review" and not merge["conflict"] and merge["base"] == []
    assert merge["paused"] and merge["resolution"]["by"] == "hand" and merge["resolution"]["status"] == "reviewing"
    one.refresh_from_db()
    assert landings.paused(one).startswith("the merge conflict's resolution waits for its review")
    review = one.own_runs().filter(kind="reviewer").order_by("-pk").first()
    assert review.status == "queued" and review.note.startswith("mode=resolution-review\n")
    from core import resolutions

    review.status, review.outcome, review.finished = "done", "approved", review.created
    review.save()
    resolutions.run_ended(review)
    assert resolutions.latest(one).status == "approved"
    assert refusal(one) == ""  # the resolution review approved, nothing since: Merge is offered again
    # Refresh is staff's, and refused for a worktree a landing is reading.
    Landing.objects.create(project=project, instance=one, issue_key="DEM-1", worktree_path=one.worktree_path,
                           branch=one.branch, status="running")
    r = staff.post(f"/api/v1/projects/demo/instances/{one.pk}/conflicts/refresh/", {}, format="json")
    assert r.status_code == 409 and "a landing of this issue is reading it now" in r.json()["error"]


@pytest.mark.django_db
def test_the_sync_reads_the_gate_only_where_the_base_conflicts_or_the_issue_is_paused(project, gh):  # noqa: F811
    _rows(gh, "DEM-1", ".\torigin/development\tconflict\tstack")
    _pause(gh, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _prs(gh, "DEM-2", _pr(".", 12))
    sync_project_instances(project)
    one, two = _row(project, "DEM-1"), _row(project, "DEM-2")
    assert one.gate_phase == "conflict" and one.merge_checked_at is not None
    assert two.gate_read_at is None and two.merge_checked_at is not None  # clean: the gate (GitHub) isn't read
    # Resolved outside the app: the next sync reads the paused one's gate again, and the pause lifts.
    (gh / "paused-DEM-1").unlink()
    _rows(gh, "DEM-1", ".\torigin/development\tclean\t-")
    sync_project_instances(project)
    one.refresh_from_db()
    assert one.gate_phase == "review"


@pytest.mark.django_db
def test_an_unreadable_check_is_kept_as_an_error_never_as_clean(project, gh, settings, tmp_path):  # noqa: F811
    broken = tmp_path / "broken-repos.sh"
    broken.write_text("#!/usr/bin/env bash\necho 'repos: not inside a git repository' >&2\nexit 2\n")
    settings.JSW_REPOS_SH = broken
    one = _row(project, "DEM-1")
    found = conflicts.check_instance(one, [])
    assert found["rows"] is None and "repos: not inside a git repository" in found["error"]
    merge = InstanceSerializer(_row(project, "DEM-1")).data["merge"]
    assert merge["error"].startswith("repos.sh conflicts failed") and merge["base"] == [] and not merge["paused"]


def _sh(cwd, *args):
    subprocess.run(list(args), cwd=cwd, check=True, capture_output=True)


@pytest.mark.django_db
def test_the_plugins_conflicts_finds_two_branches_editing_the_same_line(tmp_path, home, settings):  # noqa: F811
    """The real ``repos.sh conflicts`` on real git: two scratch issue branches edit the same line."""
    settings.JSW_REPOS_SH = Path(django_settings.JSW_PLUGIN_ROOT) / "skills/_shared/scripts/posix/repos.sh"
    origin, main = tmp_path / "origin.git", tmp_path / "main"
    _sh(tmp_path, "git", "init", "-q", "--bare", "-b", "development", str(origin))
    _sh(tmp_path, "git", "clone", "-q", str(origin), str(main))
    (main / ".jst").mkdir()
    (main / ".jst" / "jira-sdlc-tools.env").write_text("DEFAULT_BASE_BRANCH=development\n")
    (main / "stack").write_text("line\n")
    _git(main, "add", ".")
    _git(main, *GIT, "commit", "-q", "-m", "first")
    _git(main, "push", "-q", "origin", "development")
    trees = {}
    for key, text in (("DEM-1", "one"), ("DEM-2", "two")):
        branch = f"feature/{key}-x"
        trees[key] = tmp_path / f"worktree-{key}"
        _git(main, "worktree", "add", "-q", "-b", branch, str(trees[key]))
        (trees[key] / "stack").write_text(f"{text}\n")
        _git(trees[key], *GIT, "commit", "-q", "-am", text)
        _git(trees[key], "push", "-q", "origin", branch)
    rows, error = conflicts.read_conflicts(str(trees["DEM-1"]), "feature/DEM-1-x", ["feature/DEM-2-x"])
    assert error == ""
    assert [(r["repo"], r["against"], r["result"], r["files"]) for r in rows] == [
        (".", "origin/development", "clean", []), (".", "feature/DEM-2-x", "conflict", ["stack"])]
    assert json.loads(json.dumps(rows))  # kept as JSON on the instance
