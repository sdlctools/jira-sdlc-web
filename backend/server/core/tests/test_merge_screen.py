"""JSW-34: a paused merge conflict resolved by hand on the app's three-way merge screen.

Real git throughout: a bare origin, the project's main checkout and DEM-1's worktree, whose branch and base both changed
``a.txt``'s middle line and ``bin.dat`` (binary). ``sync`` and ``push`` are the plugin's own ``repos.sh`` (a member's
case fakes them: a nested repo, with the plugin's ``conflict=`` / ``synced=`` lines). ``next`` (the story machine) and
``conflicts`` are ``test_landing``'s fake, behind a wrapper that stops reading ``conflict`` once the pushed branch
contains its base, as the plugin's machine does. A review is queued, never started: the tests read the run it queued.
"""

import subprocess
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from rest_framework.test import APIClient

from core import landing as landings, merge_screen, resolutions
from core.machine import answer_of
from core.models import Event, Landing, MachineAnswer, Resolution, Run
from core.setup_runs import RunRefused, queue_executor
from core.tests.test_instances import GIT, _git, home, staff  # noqa: F401 - fixtures
from core.tests.test_landing import _executable, _pr, _prs, _row, gh, project  # noqa: F401 - fixtures

REAL = Path(django_settings.JSW_PLUGIN_ROOT) / "skills/_shared/scripts/posix/repos.sh"
BASE_TEXT = "line one\nshared\nline three\n"
WRAPPER = r"""#!/usr/bin/env bash
verb=$1; branch=""; prev=""
for a in "$@"; do [ "$prev" = --branch ] && branch=$a; prev=$a; done
fakes="$HOME/gh"  # a test's own sync or push, where it fakes a member (the app passes no FAKE_* variable)
case "$verb" in
  sync) [ -f "$fakes/sync.sh" ] && exec bash "$fakes/sync.sh" "$@"; exec bash "{real}" "$@" ;;
  push) [ -f "$fakes/push.sh" ] && exec bash "$fakes/push.sh" "$@"; exec bash "{real}" "$@" ;;
esac
key=$(printf '%s' "$branch" | grep -oE '[A-Z]+-[0-9]+')
if [ "$verb" = next ]; then  # the machine's read names the key; its branch is the one origin has for it
  key=$2
  git fetch -q origin 2>/dev/null
  branch=$(git for-each-ref --format='%(refname:lstrip=3)' "refs/remotes/origin/feature/$key-*" | head -n 1)
fi
if [ ! -f "$fakes/sync.sh" ] && git fetch -q origin 2>/dev/null \
   && git merge-base --is-ancestor refs/remotes/origin/development "refs/remotes/origin/$branch" 2>/dev/null; then
  rm -f "$HOME/gh/paused-$key"; printf '.\torigin/development\tclean\t-\n' > "$HOME/gh/conflicts-$key.tsv"
fi
exec "{fake}" "$@"
"""


def _out(cwd, *args) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def _commit_all(cwd, message):
    _git(cwd, "add", "-A", ".")
    _git(cwd, *GIT, "commit", "-q", "-m", message)


def _pause(gh, files="a.txt bin.dat", repo="."):  # noqa: F811
    (gh / "paused-DEM-1").write_text(f"conflicts with origin/development in the root: {files}")
    (gh / "conflicts-DEM-1.tsv").write_text(f"{repo}\torigin/development\tconflict\t{files}\n")


def _read(instance):
    from core import conflicts

    conflicts.check_instance(instance, [], read=True)
    instance.refresh_from_db()
    return instance


@pytest.fixture
def screen(project, gh, tmp_path, settings):  # noqa: F811
    """DEM-1 paused: its branch and its base both changed ``a.txt``'s middle line and ``bin.dat``."""
    settings.JSW_REPOS_SH = _executable(tmp_path / "wrapper.sh",
                                        WRAPPER.replace("{real}", str(REAL)).replace("{fake}", str(settings.JSW_REPOS_SH)))
    repo = Path(project.repo_path)
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "development", str(origin))
    _git(repo, "remote", "add", "origin", str(origin))
    _git(repo, "config", "user.name", "T")
    _git(repo, "config", "user.email", "t@x")
    (repo / ".jst" / "jira-sdlc-tools.env").write_text("PROJECT_KEY=DEM\n")  # the base: stack.d/STACK.md's (make_repo)
    (repo / "a.txt").write_text(BASE_TEXT)
    (repo / "bin.dat").write_bytes(b"\0\1base")
    _git(repo, "add", ".jst/jira-sdlc-tools.env", "a.txt", "bin.dat")
    _git(repo, *GIT, "commit", "-q", "-m", "the files")
    _git(repo, "push", "-q", "origin", "development")
    wt = Path(_row(project, "DEM-1").worktree_path)
    _git(wt, *GIT, "merge", "-q", "--ff-only", "development")
    (wt / "a.txt").write_text(BASE_TEXT.replace("shared", "ours: the branch's line"))
    (wt / "bin.dat").write_bytes(b"\0\1ours")
    _commit_all(wt, "DEM-1 the branch's side")
    _git(wt, "push", "-q", "-u", "origin", "feature/DEM-1-a")
    (repo / "a.txt").write_text(BASE_TEXT.replace("shared", "theirs: the base's line"))
    (repo / "bin.dat").write_bytes(b"\0\1theirs")
    _commit_all(repo, "DEM-2: land the base's side")
    _git(repo, "push", "-q", "origin", "development")
    _prs(gh, "DEM-1", _pr(".", 11))
    _pause(gh)
    instance = _read(_row(project, "DEM-1"))
    assert answer_of(project, "DEM-1").known == "conflict"
    return instance


# --- the whole way: open, read, write, save, push, review ------------------------------------------


@pytest.mark.django_db(transaction=True)  # as a request runs it: no test transaction around emit (the live check's 500)
def test_a_conflict_resolved_on_the_screen_is_committed_pushed_and_its_review_runs(screen):
    wt = Path(screen.worktree_path)
    before = _out(wt, "rev-parse", "HEAD")
    state = merge_screen.open_screen(screen, by="ada")
    assert state["session"]["status"] == "resolving" and state["session"]["by"] == "hand"
    assert state["session"]["screen"] is True and state["session"]["started_by"] == "ada"
    assert merge_screen.mid_merge(str(wt))  # the root's merge of origin/development, stopped at the conflict
    [root] = state["repos"]
    assert root["repo"] == "." and root["base"] == "development" and root["merging"]
    assert {f["path"]: (f["kind"], f["resolved"]) for f in root["files"]} == {
        "a.txt": ("text", False), "bin.dat": ("binary", False)}
    assert state["unresolved"] == 2 and not state["can_save"]
    res = Resolution.objects.get(pk=state["session"]["id"])
    assert res.screen["heads"] == {".": before}

    # The stages, as git has them: base, ours, theirs; the result is the worktree's file, with git's markers.
    f = merge_screen.read_file(screen, ".", "a.txt")
    assert f["kind"] == "text" and not f["resolved"]
    assert f["base"] == BASE_TEXT
    assert "ours: the branch's line" in f["ours"] and "theirs: the base's line" in f["theirs"]
    assert f["result"].count("<<<<<<<") == 1 and f["labels"] == {"ours": "feature/DEM-1-a", "theirs": "origin/development"}
    b = merge_screen.read_file(screen, ".", "bin.dat")
    assert b["kind"] == "binary" and "worktree" in b["reason"] and b["ours"] is None and b["result"] is None
    with pytest.raises(merge_screen.MergeRefused, match="isn't one of this merge's conflicted files"):
        merge_screen.read_file(screen, ".", "../../etc/passwd")

    # Nothing else starts in the worktree meanwhile: a run, the agent, a landing.
    with pytest.raises(RunRefused, match="ada is resolving the merge conflict on the merge screen"):
        queue_executor(screen, by="bob")
    with pytest.raises(resolutions.ResolutionRefused, match="on the merge screen"):
        resolutions.start(screen, by="bob")
    assert "on the merge screen" in landings.refusal(screen)

    # A result with a marker left is refused; a binary file can't be written here.
    with pytest.raises(merge_screen.MergeRefused, match="conflict marker on line 2"):
        merge_screen.write_file(screen, ".", "a.txt", "line one\n<<<<<<< HEAD\nx\n", by="ada")
    with pytest.raises(merge_screen.MergeRefused, match="binary"):
        merge_screen.write_file(screen, ".", "bin.dat", "x", by="ada")
    resolved = BASE_TEXT.replace("shared", "ours: the branch's line, theirs: the base's line")
    state = merge_screen.write_file(screen, ".", "a.txt", resolved, by="ada")
    assert (wt / "a.txt").read_text() == resolved
    assert "a.txt" not in _out(wt, "diff", "--name-only", "--diff-filter=U")  # staged
    assert {f["path"]: f["resolved"] for f in state["repos"][0]["files"]} == {"a.txt": True, "bin.dat": False}
    again = merge_screen.read_file(screen, ".", "a.txt")  # a staged file still shows its sides, from the commits
    assert again["resolved"] and "ours: the branch's line" in again["ours"] and again["result"] == resolved

    with pytest.raises(merge_screen.MergeRefused, match="still unresolved: the root: bin.dat"):
        merge_screen.save(screen, by="ada")
    # The binary one, resolved in the worktree by the command its panel shows; the screen's next read sees it.
    assert b["worktree"] == str(wt) and [c["choice"] for c in b["commands"]] == ["ours", "theirs"]
    theirs = b["commands"][1]["command"]
    assert theirs == f"cd {wt} && git checkout --theirs -- bin.dat && git add -- bin.dat"
    subprocess.run(["bash", "-c", theirs], check=True, capture_output=True)
    state = merge_screen.state(screen)
    assert {f["path"]: f["resolved"] for f in state["repos"][0]["files"]} == {"a.txt": True, "bin.dat": True}
    assert state["can_save"]
    b = merge_screen.read_file(screen, ".", "bin.dat")
    assert b["resolved"] and b["kind"] == "binary" and b["commands"] == []

    state = merge_screen.save(screen, by="ada")
    head = _out(wt, "rev-parse", "HEAD")
    assert _out(wt, "rev-parse", "refs/remotes/origin/feature/DEM-1-a") == head  # pushed
    assert len(_out(wt, "rev-list", "--parents", "-n", "1", head).split()) == 3  # a merge commit
    message = _out(wt, "log", "-1", "--format=%B")
    assert message.startswith("DEM-1 merge development: resolve 2 conflicted file(s) on the merge screen")
    assert "Resolved by ada on the web app's three-way merge screen" in message and "Conflict-Resolved:" not in message
    # Per file, what was kept: the reviewer reads a deliberate choice from it (the live check's review asked for it).
    assert "- a.txt: edited: both sides combined, or new text" in message
    assert "- bin.dat: kept theirs (origin/development)" in message
    assert not merge_screen.mid_merge(str(wt))

    # The machine lifted (the plugin's reading, not the app's): the session is now its resolution review.
    screen.refresh_from_db()
    assert answer_of(screen.project, "DEM-1").known == "approved"
    res.refresh_from_db()
    assert res.status == "reviewing" and res.review_run is not None and res.screen["pushed"]
    review = res.review_run
    assert review.kind == "reviewer" and review.note.startswith(resolutions.REVIEW_LINE)
    assert "by hand, by ada on the app's three-way merge screen" in review.note
    assert state["session"] is None and state["merge"]["resolution"]["status"] == "reviewing"
    types = list(Event.objects.filter(subject_type="Resolution", subject_id=str(res.pk)).values_list("type", flat=True))
    assert types[:3] == ["resolution.started", "resolution.pushed", "resolution.reviewing"]


@pytest.mark.django_db
def test_the_base_moving_again_before_the_push_keeps_the_session_and_merges_again(screen, project):  # noqa: F811
    wt, repo = Path(screen.worktree_path), Path(project.repo_path)
    merge_screen.open_screen(screen, by="ada")
    _git(wt, "checkout", "--ours", "a.txt", "bin.dat")
    _git(wt, "add", "a.txt", "bin.dat")
    assert merge_screen.kept(str(wt), "a.txt", "feature/DEM-1-a", "development") == "kept ours (feature/DEM-1-a)"
    (repo / "c.txt").write_text("the base moved again\n")
    _commit_all(repo, "DEM-3: land another change")
    _git(repo, "push", "-q", "origin", "development")
    state = merge_screen.save(screen, by="ada")
    assert state["session"]["status"] == "resolving" and state["pushed"] and not state["can_save"]
    assert "the machine still reads conflict" in state["error"]
    state = merge_screen.open_screen(screen, by="ada", again=True)  # the new base: this one merges clean
    assert merge_screen.mid_merge(str(wt)) and state["unresolved"] == 0 and state["can_save"]
    state = merge_screen.save(screen, by="ada")
    assert state["session"] is None and state["merge"]["resolution"]["status"] == "reviewing"


@pytest.mark.django_db
def test_abandon_after_merge_again_keeps_the_pushed_merge(screen, project):  # noqa: F811
    """F1: Merge again records the pushed heads, so abandon from there never resets the branch behind its own push."""
    wt, repo = Path(screen.worktree_path), Path(project.repo_path)
    merge_screen.open_screen(screen, by="ada")
    _git(wt, "checkout", "--ours", "a.txt", "bin.dat")
    _git(wt, "add", "a.txt", "bin.dat")
    (repo / "c.txt").write_text("the base moved again\n")
    _commit_all(repo, "DEM-3: land another change")
    _git(repo, "push", "-q", "origin", "development")
    assert merge_screen.save(screen, by="ada")["pushed"]  # pushed; the machine still reads conflict
    pushed = _out(wt, "rev-parse", "HEAD")
    merge_screen.open_screen(screen, by="ada", again=True)
    assert merge_screen.mid_merge(str(wt)) and Resolution.objects.get().screen["heads"] == {".": pushed}
    merge_screen.abandon(screen, by="ada")
    assert not merge_screen.mid_merge(str(wt))
    assert _out(wt, "rev-parse", "HEAD") == pushed == _out(wt, "rev-parse", "refs/remotes/origin/feature/DEM-1-a")


@pytest.mark.django_db
def test_a_file_of_a_committed_merge_is_read_only(screen, gh):  # noqa: F811
    """F2: once a repo's merge is committed (here a save whose push failed), its files read, never write."""
    wt = Path(screen.worktree_path)
    _executable(gh / "push.sh", "#!/usr/bin/env bash\necho 'error=the root: push refused'; exit 1\n")
    merge_screen.open_screen(screen, by="ada")
    resolved = BASE_TEXT.replace("shared", "both")
    merge_screen.write_file(screen, ".", "a.txt", resolved, by="ada")
    _git(wt, "checkout", "--theirs", "bin.dat")
    _git(wt, "add", "bin.dat")
    with pytest.raises(merge_screen.MergeFailed, match="push refused"):
        merge_screen.save(screen, by="ada")
    assert not merge_screen.mid_merge(str(wt))  # committed, not pushed
    with pytest.raises(merge_screen.MergeRefused, match="the merge in the root is committed already"):
        merge_screen.write_file(screen, ".", "a.txt", BASE_TEXT, by="ada")
    assert _out(wt, "status", "--porcelain", "--untracked-files=no") == ""  # nothing staged outside the commit
    f = merge_screen.read_file(screen, ".", "a.txt")  # its sides, from the merge commit's parents
    assert f["resolved"] and f["result"] == resolved and f["base"] == BASE_TEXT
    assert "ours: the branch's line" in f["ours"] and "theirs: the base's line" in f["theirs"]
    state = merge_screen.state(screen)
    assert not state["repos"][0]["merging"] and state["repos"][0]["committed"]


@pytest.mark.django_db
def test_a_machine_lifted_while_the_screen_is_mid_merge_starts_the_review_after_the_push(screen, gh):  # noqa: F811
    """F3: a sync reads the machine's lift while the merge is still open; the save's own read (approved → approved)
    then starts the review, as Read the machine again does when the save's read failed."""
    wt = Path(screen.worktree_path)
    merge_screen.open_screen(screen, by="ada")
    _git(wt, "checkout", "--ours", "a.txt", "bin.dat")
    _git(wt, "add", "a.txt", "bin.dat")
    (gh / "paused-DEM-1").unlink()  # the branch or its base changed on origin: the plugin's machine lifts meanwhile
    (gh / "conflicts-DEM-1.tsv").write_text(".\torigin/development\tclean\t-\n")
    _read(screen)
    assert answer_of(screen.project, "DEM-1").known == "approved"
    res = Resolution.objects.get()
    res.refresh_from_db()
    assert res.status == "resolving" and res.review_run is None  # mid-merge: left to the save
    state = merge_screen.save(screen, by="ada")
    res.refresh_from_db()
    assert res.status == "reviewing" and res.review_run is not None and res.screen["pushed"]
    assert state["session"] is None and state["merge"]["resolution"]["status"] == "reviewing"


@pytest.mark.django_db
def test_read_the_machine_again_starts_the_review_of_a_pushed_session(screen, gh, monkeypatch):  # noqa: F811
    from core import conflicts

    wt = Path(screen.worktree_path)
    merge_screen.open_screen(screen, by="ada")
    _git(wt, "checkout", "--ours", "a.txt", "bin.dat")
    _git(wt, "add", "a.txt", "bin.dat")
    (gh / "paused-DEM-1").unlink()
    (gh / "conflicts-DEM-1.tsv").write_text(".\torigin/development\tclean\t-\n")
    _read(screen)
    real = conflicts.check_instance
    monkeypatch.setattr(conflicts, "check_instance", lambda *a, **k: {"machine_error": "gh: timed out"})
    state = merge_screen.save(screen, by="ada")
    assert state["pushed"] and state["session"]["status"] == "resolving" and "couldn't be read" in state["error"]
    monkeypatch.setattr(conflicts, "check_instance", real)
    conflicts.refresh(screen)  # the screen's Read the machine again: approved → approved, the session is pushed
    res = Resolution.objects.get()
    assert res.status == "reviewing" and res.review_run is not None


@pytest.mark.django_db
def test_the_screen_refuses_commits_not_pushed_yet(screen):
    """m3: the save pushes the whole branch, so a commit nobody pushed would ride along: refused at open."""
    wt = Path(screen.worktree_path)
    (wt / "d.txt").write_text("a local commit\n")
    _commit_all(wt, "DEM-1 not pushed")
    with pytest.raises(merge_screen.MergeRefused, match=r"not pushed yet in the root \(1\)"):
        merge_screen.open_screen(screen, by="ada")
    assert not merge_screen.mid_merge(str(wt)) and not Resolution.objects.exists()
    _git(wt, "push", "-q", "origin", "feature/DEM-1-a")
    assert merge_screen.open_screen(screen, by="ada")["session"]["status"] == "resolving"


# --- abandon -----------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_abandon_aborts_the_merge_and_the_card_asks_again(screen):
    wt = Path(screen.worktree_path)
    before = _out(wt, "rev-parse", "HEAD")
    merge_screen.open_screen(screen, by="ada")
    merge_screen.write_file(screen, ".", "a.txt", BASE_TEXT, by="ada")
    state = merge_screen.abandon(screen, by="ada")
    assert not merge_screen.mid_merge(str(wt)) and _out(wt, "rev-parse", "HEAD") == before
    assert _out(wt, "status", "--porcelain", "--untracked-files=no") == ""
    assert state["session"] is None
    assert state["merge"]["conflict"] and state["merge"]["resolution"]["status"] == "abandoned"
    assert Resolution.objects.get().error == "abandoned on the merge screen by ada"
    queue_executor(screen, by="bob")  # the worktree is free again
    with pytest.raises(merge_screen.MergeRefused, match="no merge is open"):
        merge_screen.abandon(screen, by="ada")


# --- refusals ----------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_screen_refuses_what_holds_the_worktree_and_an_issue_not_paused(screen, project, gh):  # noqa: F811
    run = queue_executor(screen, by="bob")
    with pytest.raises(merge_screen.MergeRefused, match=f"run {run.pk}"):
        merge_screen.open_screen(screen, by="ada")
    run.status = "done"
    run.save()
    landing = Landing.objects.create(project=project, instance=screen, issue_key="DEM-1",
                                     worktree_path=screen.worktree_path, branch=screen.branch, requested_by="x")
    with pytest.raises(merge_screen.MergeRefused, match="a landing of this issue holds the worktree"):
        merge_screen.open_screen(screen, by="ada")
    landing.status = "failed"
    landing.save()
    agent = resolutions.start(screen, by="bob")
    with pytest.raises(merge_screen.MergeRefused, match=f"run {agent.resolver_run_id}"):  # its run holds the worktree
        merge_screen.open_screen(screen, by="ada")
    Run.objects.filter(pk=agent.resolver_run_id).update(status="done")
    with pytest.raises(merge_screen.MergeRefused, match="the agent is resolving"):  # its resolution, till it ends
        merge_screen.open_screen(screen, by="ada")
    Resolution.objects.filter(pk=agent.pk).update(status="failed")
    (Path(screen.worktree_path) / "a.txt").write_text("a change nobody committed\n")
    with pytest.raises(merge_screen.MergeRefused, match="uncommitted changes in the root"):
        merge_screen.open_screen(screen, by="ada")
    _git(screen.worktree_path, "checkout", "--", "a.txt")
    MachineAnswer.objects.filter(issue_key=screen.issue_key).update(state="in-review", known="in-review")  # the machine decides (JSW-92)
    screen.refresh_from_db()
    with pytest.raises(merge_screen.MergeRefused, match="isn't paused by a merge conflict"):
        merge_screen.open_screen(screen, by="ada")
    assert not merge_screen.mid_merge(screen.worktree_path)


# --- a member's conflict, in the member's own git directory -----------------------------------------------

FAKE_SYNC = r"""#!/usr/bin/env bash
# repos.sh sync's contract: each member merges origin/<base>; the first conflict stays, with conflict= and files=.
echo "sync" >> "$HOME/gh/sync-log"
git -C app fetch -q origin development
if ! git -C app merge -q --no-edit origin/development >/dev/null 2>&1; then
  printf 'conflict=app\nfiles=%s\nsynced=\n' "$(git -C app diff --name-only --diff-filter=U | paste -sd' ' -)"; exit 1
fi
printf 'synced=app\n'
"""
FAKE_PUSH = r"""#!/usr/bin/env bash
echo "push" >> "$HOME/gh/sync-log"
git -C app push -q origin HEAD:feature/DEM-1-a || { echo "error=app: push failed"; exit 1; }
printf 'pushed=app\n'
"""


@pytest.mark.django_db
def test_a_members_conflict_is_merged_by_sync_resolved_in_the_member_and_synced_again(screen, gh, tmp_path):  # noqa: F811
    _executable(gh / "sync.sh", FAKE_SYNC)
    _executable(gh / "push.sh", FAKE_PUSH)
    wt = Path(screen.worktree_path)
    member_origin, seed = tmp_path / "app.git", tmp_path / "app-seed"
    _git(tmp_path, "init", "-q", "--bare", "-b", "development", str(member_origin))
    _git(tmp_path, "clone", "-q", str(member_origin), str(seed))
    (seed / "m.py").write_text("x = 1\n")
    _commit_all(seed, "first")
    _git(seed, "push", "-q", "origin", "development")
    _git(tmp_path, "clone", "-q", "-b", "development", str(member_origin), str(wt / "app"))
    app = wt / "app"
    _git(app, "config", "user.name", "T")
    _git(app, "config", "user.email", "t@x")
    _git(app, "switch", "-q", "-c", "feature/DEM-1-a")
    (app / "m.py").write_text("x = 2  # ours\n")
    _commit_all(app, "DEM-1 ours")
    _git(app, "push", "-q", "-u", "origin", "feature/DEM-1-a")  # the member's issue branch, as its PR has it
    (seed / "m.py").write_text("x = 3  # theirs\n")
    _commit_all(seed, "theirs")
    _git(seed, "push", "-q", "origin", "development")
    (gh / "conflicts-DEM-1.tsv").write_text("app\torigin/development\tconflict\tm.py\n")
    (gh / "paused-DEM-1").write_text("conflicts with origin/development in app: m.py")
    _read(screen)

    state = merge_screen.open_screen(screen, by="ada")
    assert [r["repo"] for r in state["repos"]] == ["app"] and merge_screen.mid_merge(str(app))
    assert not merge_screen.mid_merge(str(wt))  # the root's merge isn't started: only app conflicts
    f = merge_screen.read_file(screen, "app", "m.py")
    assert (f["base"], f["ours"], f["theirs"]) == ("x = 1\n", "x = 2  # ours\n", "x = 3  # theirs\n")
    merge_screen.write_file(screen, "app", "m.py", "x = 5  # both\n", by="ada")
    (gh / "paused-DEM-1").unlink()  # the plugin's machine, once the member's merge is pushed
    (gh / "conflicts-DEM-1.tsv").write_text("app\torigin/development\tclean\t-\n")
    state = merge_screen.save(screen, by="ada")
    assert (gh / "sync-log").read_text().split() == ["sync", "sync", "push"]  # merged, synced again, pushed
    assert _out(app, "log", "-1", "--format=%s") == "DEM-1 merge development: resolve 1 conflicted file(s) on the merge screen"
    assert _out(member_origin, "rev-parse", "feature/DEM-1-a") == _out(app, "rev-parse", "HEAD")
    assert state["session"] is None and state["merge"]["resolution"]["status"] == "reviewing"


@pytest.mark.django_db
def test_abandon_resets_a_members_merge_committed_but_not_pushed(screen, gh, tmp_path):  # noqa: F811
    """Two members conflict: the first one saved is committed, the second is mid-merge; abandon undoes both."""
    sync = r"""#!/usr/bin/env bash
for m in app lib; do
  git -C "$m" fetch -q origin development
  if [ -z "$(git -C "$m" rev-list -1 HEAD..origin/development)" ]; then continue; fi
  if ! git -C "$m" merge -q --no-edit origin/development >/dev/null 2>&1; then
    printf 'conflict=%s\nfiles=%s\n' "$m" "$(git -C "$m" diff --name-only --diff-filter=U | paste -sd' ' -)"; exit 1
  fi
done
printf 'synced=\n'
"""
    _executable(gh / "sync.sh", sync)
    wt = Path(screen.worktree_path)
    heads = {}
    for m in ("app", "lib"):
        origin, seed = tmp_path / f"{m}.git", tmp_path / f"{m}-seed"
        _git(tmp_path, "init", "-q", "--bare", "-b", "development", str(origin))
        _git(tmp_path, "clone", "-q", str(origin), str(seed))
        (seed / "f").write_text("1\n")
        _commit_all(seed, "first")
        _git(seed, "push", "-q", "origin", "development")
        _git(tmp_path, "clone", "-q", "-b", "development", str(origin), str(wt / m))
        _git(wt / m, "config", "user.name", "T")
        _git(wt / m, "config", "user.email", "t@x")
        _git(wt / m, "switch", "-q", "-c", "feature/DEM-1-a")
        (wt / m / "f").write_text("ours\n")
        _commit_all(wt / m, "ours")
        _git(wt / m, "push", "-q", "-u", "origin", "feature/DEM-1-a")
        heads[m] = _out(wt / m, "rev-parse", "HEAD")
        (seed / "f").write_text("theirs\n")
        _commit_all(seed, "theirs")
        _git(seed, "push", "-q", "origin", "development")
    (gh / "conflicts-DEM-1.tsv").write_text("app\torigin/development\tconflict\tf\nlib\torigin/development\tconflict\tf\n")
    _read(screen)
    state = merge_screen.open_screen(screen, by="ada")
    assert [r["repo"] for r in state["repos"]] == ["app", "lib"]  # lib listed, its merge not started yet
    merge_screen.write_file(screen, "app", "f", "both\n", by="ada")
    state = merge_screen.save(screen, by="ada")  # app committed, the sync again stops at lib
    assert state["session"]["status"] == "resolving" and not state["pushed"]
    assert merge_screen.mid_merge(str(wt / "lib")) and _out(wt / "app", "rev-parse", "HEAD") != heads["app"]
    with pytest.raises(merge_screen.MergeRefused, match="the merge in app is committed already"):  # F2
        merge_screen.write_file(screen, "app", "f", "again\n", by="ada")
    assert not merge_screen.state(screen)["repos"][0]["merging"]  # the panel shows app's file read only
    merge_screen.abandon(screen, by="ada")
    assert {m: _out(wt / m, "rev-parse", "HEAD") for m in heads} == heads
    assert not any(merge_screen.mid_merge(str(wt / m)) for m in heads)


@pytest.mark.django_db
def test_abandon_resets_a_member_sync_merged_clean_without_a_conflict_row(screen, gh, tmp_path):  # noqa: F811
    """m1: ``repos.sh sync`` merges every member's base; one that merged clean is put back too."""
    sync = r"""#!/usr/bin/env bash
for m in lib app; do
  git -C "$m" fetch -q origin development
  if ! git -C "$m" merge -q --no-edit origin/development >/dev/null 2>&1; then
    printf 'conflict=%s\nfiles=%s\nsynced=lib\n' "$m" "$(git -C "$m" diff --name-only --diff-filter=U | paste -sd' ' -)"; exit 1
  fi
done
printf 'synced=lib app\n'
"""
    _executable(gh / "sync.sh", sync)
    wt = Path(screen.worktree_path)
    (wt / ".gitmodules").write_text("".join(f'[submodule "{m}"]\n\tpath = {m}\n\turl = ../{m}.git\n' for m in ("app", "lib")))
    heads = {}
    for m, theirs in (("app", "f"), ("lib", "g")):  # app's base changes f (a conflict), lib's another file (clean)
        origin, seed = tmp_path / f"{m}.git", tmp_path / f"{m}-seed"
        _git(tmp_path, "init", "-q", "--bare", "-b", "development", str(origin))
        _git(tmp_path, "clone", "-q", str(origin), str(seed))
        (seed / "f").write_text("1\n")
        _commit_all(seed, "first")
        _git(seed, "push", "-q", "origin", "development")
        _git(tmp_path, "clone", "-q", "-b", "development", str(origin), str(wt / m))
        _git(wt / m, "config", "user.name", "T")
        _git(wt / m, "config", "user.email", "t@x")
        _git(wt / m, "switch", "-q", "-c", "feature/DEM-1-a")
        (wt / m / "f").write_text("ours\n")
        _commit_all(wt / m, "ours")
        _git(wt / m, "push", "-q", "-u", "origin", "feature/DEM-1-a")
        heads[m] = _out(wt / m, "rev-parse", "HEAD")
        (seed / theirs).write_text("theirs\n")
        _commit_all(seed, "theirs")
        _git(seed, "push", "-q", "origin", "development")
    (gh / "conflicts-DEM-1.tsv").write_text("app\torigin/development\tconflict\tf\n")
    _read(screen)
    state = merge_screen.open_screen(screen, by="ada")
    assert [r["repo"] for r in state["repos"]] == ["app"]  # lib merged clean: nothing to show
    assert _out(wt / "lib", "rev-parse", "HEAD") != heads["lib"] and merge_screen.mid_merge(str(wt / "app"))
    assert Resolution.objects.get().screen["heads"] == heads
    merge_screen.abandon(screen, by="ada")
    assert {m: _out(wt / m, "rev-parse", "HEAD") for m in heads} == heads


def _member_pushed_root_refused(screen, gh, tmp_path):  # noqa: F811
    """A member ``app`` conflicts with its base; the save's push pushes app, then the root's push fails."""
    sync = r"""#!/usr/bin/env bash
git -C app fetch -q origin development
if ! git -C app merge -q --no-edit origin/development >/dev/null 2>&1; then
  printf 'conflict=app\nfiles=%s\n' "$(git -C app diff --name-only --diff-filter=U | paste -sd' ' -)"; exit 1
fi
printf 'synced=app\n'
"""
    push = r"""#!/usr/bin/env bash
git -C app push -q origin HEAD:feature/DEM-1-a || { echo "error=app: push failed"; exit 1; }
echo "error=the root: push refused"; exit 1
"""
    _executable(gh / "sync.sh", sync)
    _executable(gh / "push.sh", push)
    wt = Path(screen.worktree_path)
    origin, seed = tmp_path / "app.git", tmp_path / "app-seed"
    _git(tmp_path, "init", "-q", "--bare", "-b", "development", str(origin))
    _git(tmp_path, "clone", "-q", str(origin), str(seed))
    (seed / "f").write_text("1\n")
    _commit_all(seed, "first")
    _git(seed, "push", "-q", "origin", "development")
    app = wt / "app"
    _git(tmp_path, "clone", "-q", "-b", "development", str(origin), str(app))
    _git(app, "config", "user.name", "T")
    _git(app, "config", "user.email", "t@x")
    _git(app, "switch", "-q", "-c", "feature/DEM-1-a")
    (app / "f").write_text("ours\n")
    _commit_all(app, "ours")
    _git(app, "push", "-q", "-u", "origin", "feature/DEM-1-a")
    (seed / "f").write_text("theirs\n")
    _commit_all(seed, "theirs")
    _git(seed, "push", "-q", "origin", "development")
    (gh / "conflicts-DEM-1.tsv").write_text("app\torigin/development\tconflict\tf\n")
    _read(screen)
    before = _out(app, "rev-parse", "HEAD")
    merge_screen.open_screen(screen, by="ada")
    merge_screen.write_file(screen, "app", "f", "both\n", by="ada")
    with pytest.raises(merge_screen.MergeFailed, match="push refused"):
        merge_screen.save(screen, by="ada")
    assert not merge_screen.state(screen)["pushed"]
    return app, before


@pytest.mark.django_db
def test_abandon_after_a_partial_push_keeps_the_members_pushed_merge(screen, gh, tmp_path):  # noqa: F811
    """F4 (review run 119): the member pushed, the root's push failed, so the session reads unpushed; abandon must
    not reset the member behind its own merge on GitHub, and it says it kept it."""
    app, before = _member_pushed_root_refused(screen, gh, tmp_path)
    merged = _out(app, "rev-parse", "HEAD")
    assert merged != before and _out(app, "ls-remote", "origin", "refs/heads/feature/DEM-1-a").split()[0] == merged
    root = _out(Path(screen.worktree_path), "rev-parse", "HEAD")
    state = merge_screen.abandon(screen, by="ada")
    assert _out(app, "rev-parse", "HEAD") == merged  # not reset behind origin
    assert _out(Path(screen.worktree_path), "rev-parse", "HEAD") == root
    assert state["session"] is None and state["merge"]["resolution"]["status"] == "abandoned"
    error = Resolution.objects.get().error
    assert error.startswith("abandoned on the merge screen by ada; kept app at ") and merged[:12] in error
    assert "on origin/feature/DEM-1-a already" in error
    st = merge_screen.open_screen(screen, by="ada")  # the card asks again, and the kept merge isn't "not pushed"
    assert st["session"]["status"] == "resolving"


@pytest.mark.django_db
def test_abandon_refuses_to_reset_when_origin_cannot_be_read(screen, gh, tmp_path):  # noqa: F811
    """F4: a fetch that fails is a problem, never "not pushed": the member's merge stays, the session stays open."""
    app, _before = _member_pushed_root_refused(screen, gh, tmp_path)
    merged = _out(app, "rev-parse", "HEAD")
    _git(app, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    with pytest.raises(merge_screen.MergeFailed, match="app: git fetch origin failed"):
        merge_screen.abandon(screen, by="ada")
    assert _out(app, "rev-parse", "HEAD") == merged
    assert Resolution.objects.get().status == "resolving"


@pytest.mark.django_db
def test_a_failed_push_reopened_and_saved_again_pushes_the_screens_commit(screen, gh):  # noqa: F811
    """Review run 119's hand check: the push fails, the page reloads (open again), the save is retried."""
    wt = Path(screen.worktree_path)
    _executable(gh / "push.sh", "#!/usr/bin/env bash\necho 'error=the root: push refused'; exit 1\n")
    merge_screen.open_screen(screen, by="ada")
    merge_screen.write_file(screen, ".", "a.txt", BASE_TEXT.replace("shared", "both"), by="ada")
    _git(wt, "checkout", "--theirs", "bin.dat")
    _git(wt, "add", "bin.dat")
    with pytest.raises(merge_screen.MergeFailed, match="push refused"):
        merge_screen.save(screen, by="ada")
    committed = _out(wt, "rev-parse", "HEAD")
    st = merge_screen.state(screen)
    assert st["can_save"] and not st["pushed"] and "push refused" in st["error"]
    st = merge_screen.open_screen(screen, by="ada")  # the screen's own unpushed commit isn't refused (m3)
    assert st["session"]["status"] == "resolving" and st["can_save"]
    assert not merge_screen.mid_merge(str(wt)) and _out(wt, "rev-parse", "HEAD") == committed  # no second merge
    (gh / "push.sh").unlink()
    merge_screen.save(screen, by="ada")
    assert _out(wt, "rev-parse", "HEAD") == committed
    assert _out(wt, "rev-parse", "refs/remotes/origin/feature/DEM-1-a") == committed
    res = Resolution.objects.get()
    assert res.status == "reviewing" and res.review_run is not None


@pytest.mark.django_db
def test_two_failed_pushes_then_a_retry_pushes_the_screens_commit(screen, gh):  # noqa: F811
    wt = Path(screen.worktree_path)
    _executable(gh / "push.sh", "#!/usr/bin/env bash\necho 'error=the root: push refused'; exit 1\n")
    merge_screen.open_screen(screen, by="ada")
    _git(wt, "checkout", "--ours", "a.txt", "bin.dat")
    _git(wt, "add", "a.txt", "bin.dat")
    for _ in range(2):
        with pytest.raises(merge_screen.MergeFailed, match="push refused"):
            merge_screen.save(screen, by="ada")
    committed = _out(wt, "rev-parse", "HEAD")
    assert _out(wt, "rev-list", "--count", "--merges", "refs/remotes/origin/feature/DEM-1-a..HEAD") == "1"  # one merge
    (gh / "push.sh").unlink()
    merge_screen.save(screen, by="ada")
    assert _out(wt, "rev-parse", "refs/remotes/origin/feature/DEM-1-a") == committed
    res = Resolution.objects.get()
    assert res.status == "reviewing" and res.review_run is not None


# --- what the screen can't show ---------------------------------------------------------------------


def test_the_kinds_the_screen_cannot_show(tmp_path):
    """m2: modify/delete, too large, a member pointer, a symlink, each read as what it is; add/add is text, no base."""
    repo = tmp_path / "r"
    _git(tmp_path, "init", "-q", "-b", "main", str(repo))
    big = "x" * 100 + "\n"

    def side(name, files, links=(), gitlink=None):
        for path, text in files.items():
            if text is None:
                (repo / path).unlink()
            else:
                (repo / path).write_text(text)
        for path, target in links:
            (repo / path).unlink(missing_ok=True)
            (repo / path).symlink_to(target)
        _git(repo, "add", "-A", ".")
        if gitlink:
            _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{gitlink},sub")
        _git(repo, *GIT, "commit", "-q", "-m", name)

    side("base", {"md.txt": "base\n", "big.txt": "base\n"}, links=[("link", "a")], gitlink="1" * 40)
    _git(repo, "switch", "-q", "-c", "ours")
    side("ours", {"md.txt": "ours\n", "big.txt": "ours\n", "new.txt": "ours\n"}, links=[("link", "b")],
         gitlink="2" * 40)
    _git(repo, "switch", "-q", "main")
    side("theirs", {"md.txt": None, "big.txt": big * 8000, "new.txt": "theirs\n"}, links=[("link", "c")],
         gitlink="3" * 40)
    _git(repo, "switch", "-q", "ours")
    subprocess.run(["git", "-C", str(repo), *GIT, "merge", "main"], capture_output=True)  # conflicts: exits 1
    path = str(repo)
    assert merge_screen.unmerged(path) == ["big.txt", "link", "md.txt", "new.txt", "sub"]
    kinds = {f: merge_screen.kind_of(path, f) for f in merge_screen.unmerged(path)}
    assert kinds == {"md.txt": "deleted", "big.txt": "too-large", "new.txt": "text", "link": "symlink", "sub": "gitlink"}
    assert sorted(merge_screen._stages(path, "new.txt")) == [2, 3]  # added on both sides: no base
    assert all(merge_screen.NOT_TEXT[k] for k in set(kinds.values()) - {"text"})  # each says why, on the screen


def _kinds_merge(tmp_path):
    """A merge stopped on each kind the screen sends to the worktree, under paths a shell must have quoted: a binary
    file, one too large, modified here and deleted there (and the reverse), a symlink, a member pointer."""
    repo = tmp_path / "r w"
    _git(tmp_path, "init", "-q", "-b", "main", str(repo))
    big = ("x" * 100 + "\n") * 8000
    files = {"logo's.bin": (b"\0base", b"\0ours", b"\0theirs"), "big file.txt": (b"base\n", b"ours\n", big.encode()),
             "gone there.txt": (b"base\n", b"ours\n", None), "gone here.txt": (b"base\n", None, b"theirs\n")}
    links = ("a", "b", "c")
    pointers = ("1" * 40, "2" * 40, "3" * 40)
    for n, name in enumerate(("base", "ours", "theirs")):
        if name == "ours":
            _git(repo, "switch", "-q", "-c", "ours")
        elif name == "theirs":
            _git(repo, "switch", "-q", "main")
        for path, sides in files.items():
            if sides[n] is None:
                (repo / path).unlink()
            else:
                (repo / path).write_bytes(sides[n])
        (repo / "my link").unlink(missing_ok=True)
        (repo / "my link").symlink_to(links[n])
        _git(repo, "add", "-A", ".")
        _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{pointers[n]},mem ber")
        _git(repo, *GIT, "commit", "-q", "-m", name)
    _git(repo, "switch", "-q", "ours")
    return repo, pointers


@pytest.mark.parametrize("file, kind, choices", [
    ("logo's.bin", "binary", ["ours", "theirs"]),
    ("big file.txt", "too-large", ["ours", "theirs"]),
    ("gone there.txt", "deleted", ["keep", "delete"]),
    ("gone here.txt", "deleted", ["keep", "delete"]),
    ("my link", "symlink", ["ours", "theirs"]),
    ("mem ber", "gitlink", ["ours", "theirs"]),
])
def test_each_kind_gets_the_commands_that_resolve_it_in_the_worktree(tmp_path, file, kind, choices):
    """The admin's try-out: a file the screen can't edit shows, in its panel, the command per choice. Each command,
    pasted as is (``cd <repo> && …``, the paths quoted), resolves the file as it says."""
    repo, pointers = _kinds_merge(tmp_path)
    path = str(repo)
    for choice in choices:
        subprocess.run(["git", "-C", path, *GIT, "merge", "main"], capture_output=True)  # conflicts: exits 1
        assert file in merge_screen.unmerged(path) and merge_screen.kind_of(path, file) == kind
        cmds = {c["choice"]: c for c in merge_screen.commands(path, file, kind)}
        assert list(cmds) == choices
        cmd = cmds[choice]["command"]
        assert cmd.startswith(f"cd '{path}' && git ")
        done = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        assert file not in merge_screen.unmerged(path)  # resolved: the screen's next read shows it so
        assert merge_screen.commands(path, file, kind) == []
        staged = _out(repo, "ls-files", "-s", "--", file)
        if choice == "delete":
            assert staged == "" and not (repo / file).exists()
        elif kind == "gitlink":
            assert cmds[choice]["pointer"] == pointers[1 if choice == "ours" else 2]
            assert staged.split()[1] == cmds[choice]["pointer"]
        elif kind == "symlink":
            assert (repo / file).readlink() == Path("b" if choice == "ours" else "c")
        elif choice == "keep":
            assert (repo / file).read_text() == ("ours\n" if file == "gone there.txt" else "theirs\n")
        else:
            want = {"logo's.bin": {"ours": b"\0ours", "theirs": b"\0theirs"},
                    "big file.txt": {"ours": b"ours\n", "theirs": (("x" * 100 + "\n") * 8000).encode()}}[file][choice]
            assert (repo / file).read_bytes() == want
        _git(repo, "merge", "--abort")


def test_a_kept_file_missing_from_the_worktree_is_checked_out_first(tmp_path):
    """Keep, for a file deleted on one side that isn't in the worktree (removed by hand): its side is checked out."""
    repo, _ = _kinds_merge(tmp_path)
    subprocess.run(["git", "-C", str(repo), *GIT, "merge", "main"], capture_output=True)
    (repo / "gone here.txt").unlink()
    [keep, _rm] = merge_screen.commands(str(repo), "gone here.txt", "deleted")
    assert keep["command"] == f"cd '{repo}' && git checkout --theirs -- 'gone here.txt' && git add -- 'gone here.txt'"
    subprocess.run(["bash", "-c", keep["command"]], check=True, capture_output=True)
    assert (repo / "gone here.txt").read_text() == "theirs\n" and "gone here.txt" not in merge_screen.unmerged(str(repo))


# --- the API -----------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_api_reads_for_anyone_and_acts_for_staff(screen, staff):  # noqa: F811
    base = f"/api/v1/projects/demo/instances/{screen.pk}/merge-screen/"
    anon = APIClient()
    assert anon.get(base).status_code == 200 and anon.get(base).json()["session"] is None
    assert anon.post(base, {"action": "open"}, format="json").status_code in (401, 403)
    assert staff.post(base, {"action": "nope"}, format="json").status_code == 400
    r = staff.post(base, {"action": "open"}, format="json")
    assert r.status_code == 200 and r.json()["session"]["started_by"] == "s"
    f = staff.get(base + "file/", {"repo": ".", "path": "a.txt"}).json()
    assert f["base"] == BASE_TEXT and "<<<<<<<" in f["result"]
    assert anon.post(base + "file/", {"repo": ".", "path": "a.txt", "text": "x\n"}, format="json").status_code in (401, 403)
    r = staff.post(base + "file/", {"repo": ".", "path": "a.txt", "text": "<<<<<<< x\n"}, format="json")
    assert r.status_code == 409 and "conflict marker" in r.json()["error"]
    assert staff.post(base + "file/", {"repo": ".", "path": "a.txt", "text": BASE_TEXT}, format="json").status_code == 200
    r = staff.post(base, {"action": "save"}, format="json")
    assert r.status_code == 409 and "bin.dat" in r.json()["error"] and r.json()["state"]["unresolved"] == 1
    r = staff.post(base, {"action": "abandon"}, format="json")
    assert r.status_code == 200 and r.json()["merge"]["resolution"]["status"] == "abandoned"
