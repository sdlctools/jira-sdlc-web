"""Playgrounds (JSW-122, PG3a; ``core.playgrounds``): New playground runs the plugin's real ``repos.sh playground`` and
``./stack start``; Start and Stop as any instance; Discard asks for its confirm, names what goes and removes it; the
issue machine, the landing, the merge check, the conflicts and the issue's skills never touch it."""

import os
import subprocess

import pytest
from django.utils import timezone

from core import conflicts, landing, machine, playgrounds
from core.git_sync import sync_project_git
from core.instance_ops import OpRefused, queue_op, refusal, run_op
from core.instances import sync_project_instances
from core.issue_work import active_issues
from core.models import Event, Instance, Project
from core.setup_runs import RunRefused, queue_executor
from core.tests.test_instance_ops import STACK, _branches
from core.tests.test_instances import GIT, _git, home, staff  # noqa: F401 - fixtures

# The instance-ops tests' contract-shaped stack, marked as following the stack contract (its second line, as the
# plugin's statuscheck and repos.sh playground read it), with the main checkout's clone and discard as the contract says
# them (stack contract 2, item 410; a single repo): repos.sh playground runs its clone, the Discard its discard.
MAIN_VERBS = r"""
state="$HOME/.local/state/demo"
owned() { grep -lx "$(readlink -f "$1")" "$state"/i*/owner 2>/dev/null | head -1 | sed 's#.*/i\([0-9]*\)/owner#\1#'; }
case ${1:-} in
  clone)
    name=$2 base=$4 b="playground/$2" wt="${CF_WORKTREES_DIR:?}/worktree-playground-$2"
    git show-ref -q --verify "refs/heads/$b" && { echo "refused: the branch $b already exists in ." >&2; exit 2; }
    echo "::step::Make the worktree" >&2
    git fetch -q origin "+refs/heads/$base:refs/remotes/origin/$base" \
      && git worktree add -q --no-track -b "$b" "$wt" "refs/remotes/origin/$base" >&2 || exit 1
    for ((n = 128; n <= 191; n++)); do
      mkdir -p "$state/i$n" && ( set -C; readlink -f "$wt" > "$state/i$n/owner" ) 2>/dev/null && break
    done
    echo "::step::Bootstrap instance $n" >&2
    printf '{"playground": {"name": "%s", "path": "%s", "branch": "%s", "instance": %s}}\n' "$name" "$wt" "$b" "$n"
    exit 0 ;;
  discard)
    name=$2 b="playground/$2"
    wt=$(git worktree list --porcelain | awk -v b="branch refs/heads/$b" '/^worktree /{w=substr($0,10)} $0==b{print w; exit}')
    n=""; [ -z "$wt" ] || n=$(owned "$wt")
    if [ -n "$n" ]; then
      echo "::step::Stop instance $n" >&2; "$0" stop --instance "$n"
      echo "::step::Tear down instance $n" >&2; "$0" teardown --instance "$n" || exit 1
      rm -f "$state/i$n/owner"
    fi
    [ -z "$wt" ] || { echo "::step::Remove the worktree" >&2; git worktree remove --force "$wt" || exit 1; }
    echo "::step::Delete the branches" >&2
    ! git show-ref -q --verify "refs/heads/$b" || git branch -q -D "$b" || exit 1
    printf '{"discarded": {"name": "%s", "path": "%s", "instance": %s}}\n' "$name" "${wt:-}" "${n:-null}"
    exit 0 ;;
esac
"""
MARKED = STACK.replace("#!/usr/bin/env bash\n", "#!/usr/bin/env bash\n# controlfreak-stack-contract: 2\n" + MAIN_VERBS, 1)


@pytest.fixture
def pg(tmp_path, home, settings):  # noqa: F811
    """A project whose main checkout has a contract stack, a pushed development and a WORKTREES_DIR: what
    ``repos.sh playground`` needs (a single repo: no members)."""
    settings.JSW_DATA_ROOT = tmp_path / "data"
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "development")
    (repo / ".jst").mkdir()
    (repo / ".jst" / "jira-sdlc-tools.env").write_text(
        "PROJECT_KEY=DEM\nDEFAULT_BASE_BRANCH=development\nPRODUCTION_BRANCH=main\n")
    (repo / ".jst" / "jira-sdlc-tools.local.env").write_text(f"WORKTREES_DIR={tmp_path / 'wts'}\n")
    (repo / ".gitignore").write_text(".jst/jira-sdlc-tools.local.env\n")
    (repo / "stack.d").mkdir()
    (repo / "stack.d" / "resources.conf").write_text("NAME_PREFIX=demo\nISSUE_RANGE=64-127\nPLAYGROUND_RANGE=128-191\nJOB_RANGE=192-223\nTRIAL_RANGE=224-239\n")
    (repo / "stack").write_text(MARKED)
    (repo / "stack").chmod(0o755)
    _git(repo, "add", "-A")
    _git(repo, *GIT, "commit", "-q", "-m", "the stack")
    _git(repo, "remote", "add", "origin", str(origin))
    _git(repo, "push", "-q", "origin", "development")
    (tmp_path / "wts").mkdir()
    project = Project.objects.create(slug="demo", name="Demo", repo_path=str(repo), jira_key="DEM",
                                     default_base_branch="development")
    sync_project_git(project)
    return project


def _made(project, name="tab-layout") -> Instance:
    """New playground, its make run as Dagster would."""
    row = playgrounds.new(project, name, by="s")
    run_op(row.ops.get(action="make").pk)
    row.refresh_from_db()
    return row


def _do(row, action):
    op = queue_op(row, action, by="s")
    run_op(op.pk)
    op.refresh_from_db()
    row.refresh_from_db()
    return op


@pytest.mark.django_db
def test_new_playground_makes_the_worktree_starts_it_and_shows_it(pg, staff, tmp_path):  # noqa: F811
    r = staff.post("/api/v1/projects/demo/playgrounds/", {"name": "tab-layout"}, format="json")
    assert r.status_code == 201, r.json()
    body = r.json()
    assert (body["kind"], body["branch"], body["issue_key"], body["state"]) == ("playground", "playground/tab-layout",
                                                                                "", "absent")
    assert body["playground"] == {"name": "tab-layout", "made": False}
    assert body["refusals"]["start"] == "its worktree isn't made yet"
    row = Instance.objects.get(pk=body["id"])
    make = row.ops.get(action="make")
    assert make.status == "queued" and make.requested_by == "s"
    run_op(make.pk)
    make.refresh_from_db()
    row.refresh_from_db()
    assert make.status == "done", make.error
    wt = str(tmp_path / "wts" / "worktree-playground-tab-layout")
    assert row.worktree_path == wt and os.path.isdir(wt)
    assert "playground/tab-layout" in _branches(pg.repo_path)
    assert row.n is not None and row.state == "running" and row.owner == wt
    assert row.urls == make.urls == {"web": f"http://127.0.0.1:2000{row.n}/"}  # ./stack start's last line
    log = open(make.log_path).read()
    assert "repos.sh playground tab-layout" in log and f"./stack start --instance {row.n}" in log
    # The Instances tab and /active show it, with its age (created) and state.
    listed = staff.get("/api/v1/projects/demo/instances/").json()["instances"]
    shown = next(i for i in listed if i["id"] == row.pk)
    assert shown["playground"] == {"name": "tab-layout", "made": True} and shown["state"] == "running"
    assert shown["created"] and shown["refusals"]["stop"] == ""
    active = staff.get("/api/v1/active/").json()
    assert [(p["name"], p["state"], p["project"]["slug"]) for p in active["playgrounds"]] == [
        ("tab-layout", "running", "demo")]
    assert active["playgrounds"][0]["created"] and active["playgrounds"][0]["urls"] == row.urls
    assert all(r["key"] for r in active["rows"])  # it is no issue's row
    assert [p["name"] for p in staff.get("/api/v1/projects/demo/playgrounds/").json()["playgrounds"]] == ["tab-layout"]
    # Its page: its changes per repo (nothing yet), and what a Discard loses.
    found = staff.get(f"/api/v1/projects/demo/instances/{row.pk}/changes/").json()
    assert found["error"] == "" and [(b["repo"], b["changed"], b["branch"]) for b in found["repos"]] == [
        (".", False, "playground/tab-layout")]
    assert "playground/tab-layout" in found["lost"] and "nothing of a playground is pushed" in found["lost"]


@pytest.mark.django_db
def test_new_playground_refuses_a_bad_name_and_a_name_in_use(pg, staff):  # noqa: F811
    r = staff.post("/api/v1/projects/demo/playgrounds/", {"name": "Tab_Layout"}, format="json")
    assert r.status_code == 409 and "invalid name" in r.json()["error"]
    assert not Instance.objects.filter(kind="playground").exists()
    _made(pg)
    r = staff.post("/api/v1/projects/demo/playgrounds/", {"name": "tab-layout"}, format="json")
    assert r.status_code == 409 and "already here" in r.json()["error"]
    assert Instance.objects.filter(kind="playground").count() == 1
    # Without staff: nothing.
    from rest_framework.test import APIClient

    assert APIClient().post("/api/v1/projects/demo/playgrounds/", {"name": "other"}, format="json").status_code == 403


@pytest.mark.django_db
def test_a_make_the_plugin_refuses_makes_nothing_and_discard_retires_the_row(pg, staff):  # noqa: F811
    _git(pg.repo_path, "branch", "playground/taken")  # the branch already there: repos.sh playground refuses
    row = playgrounds.new(pg, "taken", by="s")
    make = row.ops.get(action="make")
    run_op(make.pk)
    make.refresh_from_db()
    row.refresh_from_db()
    assert make.status == "failed" and make.exit_code == 1
    assert make.error.startswith("repos.sh playground refused, nothing was made: ./stack clone refused, nothing made: "
                                 "the branch playground/taken already exists")
    assert not playgrounds.made(row) and row.n is None
    assert refusal(row, "wipe") == ""  # never made: the Discard retires the row
    r = staff.post(f"/api/v1/projects/demo/instances/{row.pk}/ops/", {"action": "wipe", "confirm": True}, format="json")
    assert r.status_code == 201, r.json()
    run_op(r.json()["id"])
    row.refresh_from_db()
    assert row.state == "wiped"
    assert "playground/taken" in _branches(pg.repo_path)  # the branch was never the playground's: kept


@pytest.mark.django_db
def test_stop_and_start_work_on_a_playground(pg, home):  # noqa: F811
    row = _made(pg)
    assert _do(row, "stop").status == "done" and (row.state, row.urls) == ("stopped", {})
    start = _do(row, "start")
    assert start.status == "done", start.error
    assert row.state == "running" and row.urls == {"web": f"http://127.0.0.1:2000{row.n}/"}


@pytest.mark.django_db
def test_discard_asks_first_names_the_commits_and_removes_it(pg, staff, home):  # noqa: F811
    row = _made(pg)
    wt, n, instance_home = row.worktree_path, row.n, row.home
    (open(f"{wt}/tabs.txt", "w")).write("tabs\n")
    _git(wt, "add", "tabs.txt")
    _git(wt, *GIT, "commit", "-q", "-m", "tab layout")
    (open(f"{wt}/notes.txt", "w")).write("draft\n")
    found = staff.get(f"/api/v1/projects/demo/instances/{row.pk}/changes/").json()
    root = found["repos"][0]
    assert root["changed"] is True and root["ahead"] == 1
    assert [c["subject"] for c in root["commits"]] == ["tab layout"] and playgrounds.lost_commits(found) == 1
    assert root["files"] == [{"status": "A", "path": "tabs.txt"}]
    assert {"status": "??", "path": "notes.txt"} in root["uncommitted"]
    # Not confirmed: refused, and it says what goes; nothing queued.
    r = staff.post(f"/api/v1/projects/demo/instances/{row.pk}/ops/", {"action": "wipe"}, format="json")
    assert r.status_code == 409 and "confirm: true" in r.json()["error"] and "playground/tab-layout" in r.json()["error"]
    assert not row.ops.filter(action="wipe").exists()
    # Confirmed, while it runs: every service stopped, torn down, released, the worktree and its branch removed.
    assert row.state == "running" and refusal(row, "wipe") == ""
    r = staff.post(f"/api/v1/projects/demo/instances/{row.pk}/ops/", {"action": "wipe", "confirm": True}, format="json")
    assert r.status_code == 201, r.json()
    summary = run_op(r.json()["id"])
    assert summary["status"] == "done", summary
    row.refresh_from_db()
    assert row.state == "wiped" and row.retired_by == "s"
    assert not os.path.exists(wt) and "playground/tab-layout" not in _branches(pg.repo_path)
    assert not os.path.exists(instance_home)
    owner = subprocess.run(["bash", str(playgrounds.settings.JSW_INSTANCE_SH), "owner", str(n)], cwd=pg.repo_path,
                           capture_output=True, text=True).stdout
    assert "owner=none" in owner
    text = open(row.ops.get(action="wipe").log_path).read()
    assert "remove-check not run" in text and "./stack discard tab-layout --confirm" in text  # the stack's (item 410)
    assert "::step::Stop instance" in text and "::step::Tear down instance" in text
    assert Event.objects.filter(type="instance.gone", subject_id=row.pk).exists()
    # A name freed by its Discard can be used again.
    again = _made(pg)
    assert again.pk != row.pk and again.state == "running"


@pytest.mark.django_db
def test_an_issue_wipe_still_runs_remove_check(pg):
    """The playground's gate is its own: an issue worktree's wipe still refuses unpushed work (and needs no confirm)."""
    wt = os.path.join(os.path.dirname(pg.repo_path), "wts", "worktree-DEM-5")
    _git(pg.repo_path, "worktree", "add", "-q", wt, "-b", "feature/DEM-5-x")
    _git(wt, *GIT, "commit", "-q", "--allow-empty", "-m", "unpushed")
    sync_project_git(pg)
    sync_project_instances(pg)
    issue = Instance.objects.get(project=pg, issue_key="DEM-5")
    op = queue_op(issue, "wipe", by="s")
    run_op(op.pk)
    op.refresh_from_db()
    assert op.status == "failed" and op.error.startswith("repos.sh remove-check: not safe to remove the worktree")
    assert os.path.isdir(wt)


@pytest.mark.django_db
def test_no_issue_machinery_touches_a_playground(pg, staff):  # noqa: F811
    row = _made(pg)
    # The landing and the merge check: no issue to land.
    assert landing.refusal(row) == "this worktree isn't on an issue branch"
    check = landing.merge_check(row)
    assert check["refusal"] == check["error"] == "this worktree isn't on an issue branch" and check["prs"] == []
    r = staff.post(f"/api/v1/projects/demo/instances/{row.pk}/landings/", {}, format="json")
    assert r.status_code == 409 and not pg.landings.exists()
    # No issue's skill runs in it.
    with pytest.raises(RunRefused, match="this is a playground"):
        queue_executor(row, by="s")
    assert not pg.runs.exists()
    # The conflicts check and the machine read issue rows only; the machine's follow-ups go by issue key.
    assert conflicts.live_instances(pg) == [] and conflicts.check_project(pg)["checked"] == 0
    assert machine.tracked(pg) == []
    row.refresh_from_db()
    assert (row.merge_conflicts, row.merge_checked_at, row.merged_outside_at) == ([], None, None)
    assert machine.answer_of(pg, row.issue_key) is None
    assert active_issues()["rows"] == []


@pytest.mark.django_db
def test_the_sync_keeps_a_playgrounds_state_and_marks_it_gone(pg, home):  # noqa: F811
    row = _made(pg)
    (home / f"status-{row.n}").write_text("1")  # its services went down outside the app
    sync_project_git(pg)
    result = sync_project_instances(pg)
    row.refresh_from_db()
    assert result["playgrounds"] == 1 and row.state == "stopped" and row.urls == {}
    assert row.kind == "playground" and row.issue_key == "" and row.branch == "playground/tab-layout"
    assert not Instance.objects.filter(project=pg, kind="issue").exists()  # never read as an issue's worktree
    # A playground being made is its make's: the sync leaves it alone.
    pending = playgrounds.new(pg, "pending-one", by="s")
    sync_project_instances(pg)
    pending.refresh_from_db()
    assert pending.state == "absent" and not playgrounds.made(pending)
    # Removed outside the app: gone, kept read-only; its stale claim then has its own row.
    _git(pg.repo_path, "worktree", "remove", "--force", row.worktree_path)
    sync_project_git(pg)
    sync_project_instances(pg)
    row.refresh_from_db()
    assert row.state == "gone" and row.retired_at is not None
    with pytest.raises(OpRefused, match="kept read-only"):
        queue_op(row, "start", by="s")
    assert timezone.now() >= row.retired_at


@pytest.mark.django_db
def test_an_instance_makes_no_playground_even_in_its_own_checkout(pg, staff, settings):  # noqa: F811
    """A playground's make cuts a worktree of the project's checkout and claims an N of its own: an instance never
    writes to the real world (JSW-126), its own checkout's project included. Refused, plainly."""
    settings.JSW_INSTANCE, settings.JSW_STATION_NAME = "92", "pc1"
    r = staff.post("/api/v1/projects/demo/playgrounds/", {"name": "tab-layout"}, format="json")
    assert r.status_code == 403 and r.json()["reason"] == "instance"
    assert r.json()["error"].startswith("instance 92 on pc1") and "doesn't make a playground" in r.json()["error"]
    assert not Instance.objects.filter(kind="playground").exists()


def _bootstrap(project, script: str) -> None:
    """The project's ``.jst/bootstrap.sh``, on its pushed development: what ``repos.sh playground`` runs in a new
    playground's worktree."""
    repo = project.repo_path
    with open(os.path.join(repo, ".jst", "bootstrap.sh"), "w") as fh:
        fh.write(script)
    _git(repo, "add", ".jst/bootstrap.sh")
    _git(repo, *GIT, "commit", "-q", "-m", "a bootstrap")
    _git(repo, "push", "-q", "origin", "development")


def _discard(row):
    op = queue_op(row, "wipe", by="s")
    run_op(op.pk)
    op.refresh_from_db()
    row.refresh_from_db()
    return op


@pytest.mark.django_db
def test_a_playground_converted_from_the_cli_is_guarded_as_an_issue_worktree(pg, home):  # noqa: F811
    """Review finding 1: ``repos.sh to-issue`` in a playground (a CLI conversion, JSW-121) leaves its row a playground's
    until JSW-123's Convert moves it. The sync doesn't make a second row at its path, and its Discard runs
    ``remove-check``, which refuses its unpushed issue commit and its uncommitted work: nothing is removed."""
    row = _made(pg)
    wt = row.worktree_path
    (open(f"{wt}/tabs.txt", "w")).write("tabs\n")
    _git(wt, "add", "tabs.txt")
    _git(wt, *GIT, "commit", "-q", "-m", "tab layout")
    done = subprocess.run(["bash", str(playgrounds.settings.JSW_REPOS_SH), "to-issue", "DEM-7", "x"], cwd=wt,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    (open(f"{wt}/notes.txt", "w")).write("draft\n")
    sync_project_git(pg)
    sync_project_instances(pg)  # once raised IntegrityError: a second live row at the playground's path
    assert list(Instance.objects.filter(project=pg).exclude(state__in=Instance.RETIRED)
                .values_list("kind", "worktree_path")) == [("playground", wt)]
    assert playgrounds.left_repos(row) == ([".: feature/DEM-7-x"], "")
    op = _discard(row)
    assert op.status == "failed" and op.error.startswith("repos.sh remove-check: not safe to remove the worktree"), op.error
    assert os.path.isdir(wt) and os.path.isfile(f"{wt}/notes.txt") and row.state != "wiped"
    assert "feature/DEM-7-x" in _branches(pg.repo_path)
    text = open(op.log_path).read()
    assert "no longer only a playground (.: feature/DEM-7-x): remove-check runs" in text
    assert "remove-check not run" not in text


@pytest.mark.django_db
def test_a_make_cut_off_by_its_timeout_leaves_a_playground_discard_removes(pg, home, monkeypatch):  # noqa: F811
    """Review finding 2, a timeout: the make never said where its worktree is, so the row takes the one it left; the
    Discard then removes it in full (worktree, branch, claim), and the name can be used again."""
    _bootstrap(pg, "sleep 30\n")
    monkeypatch.setattr(playgrounds, "PLAYGROUND_TIMEOUT_S", 3)
    row = playgrounds.new(pg, "slow", by="s")
    make = row.ops.get(action="make")
    run_op(make.pk)
    make.refresh_from_db()
    row.refresh_from_db()
    assert make.status == "failed" and make.error == "repos.sh playground timed out after 3 s"
    wt = os.path.join(os.path.dirname(pg.repo_path), "wts", "worktree-playground-slow")
    assert row.worktree_path == wt and playgrounds.made(row) and row.n is not None  # the sync and Discard see it
    n = row.n
    op = _discard(row)
    assert op.status == "done", op.error
    assert row.state == "wiped" and op.left == []
    assert not os.path.exists(wt) and "playground/slow" not in _branches(pg.repo_path)
    owner = subprocess.run(["bash", str(playgrounds.settings.JSW_INSTANCE_SH), "owner", str(n)], cwd=pg.repo_path,
                           capture_output=True, text=True).stdout
    assert "owner=none" in owner
    _bootstrap(pg, "true\n")
    monkeypatch.setattr(playgrounds, "PLAYGROUND_TIMEOUT_S", 900)
    assert _made(pg, "slow").state == "running"  # the name is free again


@pytest.mark.django_db
def test_a_lost_make_leaves_a_playground_discard_still_removes(pg, home):  # noqa: F811
    """Review finding 2, a lost op (a killed worker): the row is still pending, and its Discard finds the worktree the
    make left on ``playground/<name>``, takes it with its claim and removes it in full, never "nothing to remove"."""
    row = playgrounds.new(pg, "lost", by="s")
    make = row.ops.get(action="make")
    done = subprocess.run(["bash", str(playgrounds.settings.JSW_REPOS_SH), "playground", "lost"], cwd=pg.repo_path,
                          capture_output=True, text=True)  # what the op ran before its worker died
    assert done.returncode == 0, done.stdout + done.stderr
    make.status, make.error, make.finished = "failed", "lost: no heartbeat", timezone.now()
    make.save()
    row.refresh_from_db()
    assert not playgrounds.made(row) and refusal(row, "wipe") == ""
    wt = os.path.join(os.path.dirname(pg.repo_path), "wts", "worktree-playground-lost")
    op = _discard(row)
    assert op.status == "done", op.error
    assert row.state == "wiped" and row.worktree_path == wt
    assert not os.path.exists(wt) and "playground/lost" not in _branches(pg.repo_path)
    assert "nothing to remove" not in open(op.log_path).read()


@pytest.mark.django_db
def test_a_make_the_plugin_refused_never_takes_a_worktree_on_its_branch(pg, home):  # noqa: F811
    """A refused make (exit 1) made nothing: a worktree on ``playground/<name>`` is someone else's (why it refused),
    and the Discard retires the row without touching it, naming the branch it leaves."""
    other = os.path.join(os.path.dirname(pg.repo_path), "wts", "someone-elses")
    _git(pg.repo_path, "worktree", "add", "-q", "-b", "playground/taken", other)
    row = playgrounds.new(pg, "taken", by="s")
    run_op(row.ops.get(action="make").pk)
    row.refresh_from_db()
    assert row.ops.get(action="make").exit_code == 1 and not playgrounds.made(row)
    op = _discard(row)
    assert op.status == "done" and row.state == "wiped"
    assert os.path.isdir(other) and "playground/taken" in _branches(pg.repo_path)
    assert op.left == ["the branch playground/taken: the make refused: not this playground's, kept (it keeps the name taken)"]


@pytest.mark.django_db
def test_a_failed_makes_log_is_scrubbed(pg, home):  # noqa: F811
    """Review finding 3: a make whose bootstrap fails (exit 3) never reaches the start, and its log, which the log
    endpoint serves, holds the bootstrap's output: it is scrubbed with the claimed instance's home all the same."""
    _bootstrap(pg, './stack start --instance "$JST_INSTANCE" >&2\nexit 1\n')  # writes the env, prints its password
    row = playgrounds.new(pg, "broken", by="s")
    make = row.ops.get(action="make")
    run_op(make.pk)
    make.refresh_from_db()
    row.refresh_from_db()
    assert make.status == "failed" and make.exit_code == 3 and make.error.startswith("made, but not ready")
    text = open(make.log_path).read()
    assert "DB_PASSWORD=***" in text and "hunter2-very-secret" not in text


@pytest.mark.django_db
def test_a_discard_under_an_older_stack_is_refused_and_removes_nothing(pg, staff, home):  # noqa: F811
    """Item 410: no version-1 path. A main checkout whose ./stack predates the contract's discard refuses the Discard
    (re-run jst-stack), touching nothing; the git path is only for a project with no ./stack at all."""
    row = _made(pg)
    wt = row.worktree_path
    old = MARKED.replace("# controlfreak-stack-contract: 2\n", "# controlfreak-stack-contract: 1\n", 1)
    (open(os.path.join(pg.repo_path, "stack"), "w")).write(old)  # the main checkout's stack, as an older project has it
    r = staff.post(f"/api/v1/projects/demo/instances/{row.pk}/ops/", {"action": "wipe", "confirm": True}, format="json")
    assert r.status_code == 201, r.json()
    summary = run_op(r.json()["id"])
    op = row.ops.get(action="wipe")
    assert summary["status"] == "failed" and op.error.startswith("this project's stack predates clone and discard")
    assert "re-run jst-stack" in op.error and os.path.isdir(wt) and "playground/tab-layout" in _branches(pg.repo_path)
    row.refresh_from_db()
    assert row.state == "running"


def _terminal(project, *args):
    """``repos.sh playground <name>`` (or ``./stack discard``) run from a terminal in the main checkout: no app."""
    argv = ["bash", str(playgrounds.settings.JSW_REPOS_SH), "playground", *args] if args[0] != "discard" else \
        [os.path.join(project.repo_path, "stack"), *args]
    env = {**os.environ, "CF_WORKTREES_DIR": os.path.join(os.path.dirname(project.repo_path), "wts")}
    return subprocess.run(argv, cwd=project.repo_path, capture_output=True, text=True, env=env)


@pytest.mark.django_db
def test_the_sync_adopts_a_playground_made_from_a_terminal(pg, staff, home):  # noqa: F811
    """Item 410 (item 376): a playground/<name> worktree with no row gets New playground's row from the sync, once;
    its page, its state and its Discard work on it."""
    made = _terminal(pg, "cli-made")
    assert made.returncode == 0, made.stdout + made.stderr
    wt = os.path.join(os.path.dirname(pg.repo_path), "wts", "worktree-playground-cli-made")
    sync_project_git(pg)
    sync_project_instances(pg)
    row = Instance.objects.get(project=pg, kind="playground")
    assert (row.branch, row.issue_key, row.worktree_path, playgrounds.made(row)) == ("playground/cli-made", "", wt, True)
    assert row.n == 128 and row.state == "absent"  # read as any playground's: its clone's N, nothing started yet
    assert Event.objects.filter(type="instance.adopted", subject_id=row.pk).count() == 1
    sync_project_instances(pg)
    assert Instance.objects.filter(project=pg, kind="playground").count() == 1  # never a second row
    assert not Instance.objects.filter(project=pg, kind="issue").exists()  # nor an issue's (no key)
    assert [p["name"] for p in staff.get("/api/v1/projects/demo/playgrounds/").json()["playgrounds"]] == ["cli-made"]
    found = staff.get(f"/api/v1/projects/demo/instances/{row.pk}/changes/").json()
    assert found["error"] == "" and found["repos"][0]["branch"] == "playground/cli-made"
    # Its Discard, as New playground's: the stack's ./stack discard.
    r = staff.post(f"/api/v1/projects/demo/instances/{row.pk}/ops/", {"action": "wipe", "confirm": True}, format="json")
    assert r.status_code == 201, r.json()
    assert run_op(r.json()["id"])["status"] == "done"
    row.refresh_from_db()
    assert row.state == "wiped" and not os.path.exists(wt) and "playground/cli-made" not in _branches(pg.repo_path)


@pytest.mark.django_db
def test_no_adoption_while_new_playgrounds_make_is_pending_and_a_terminal_discard_marks_it_gone(pg, home):  # noqa: F811
    pending = playgrounds.new(pg, "racing", by="s")  # its make not run yet: the row has no path
    assert _terminal(pg, "racing").returncode == 0  # the same name made meanwhile, from a terminal
    sync_project_git(pg)
    sync_project_instances(pg)
    assert list(Instance.objects.filter(project=pg, kind="playground")) == [pending]  # the branch is the pending row's
    assert not Event.objects.filter(type="instance.adopted").exists()
    pending.ops.all().delete()
    pending.delete()
    sync_project_instances(pg)
    row = Instance.objects.get(project=pg, kind="playground")  # adopted now that nothing holds the name
    # Discarded from a terminal: the sync marks its row gone.
    done = _terminal(pg, "discard", "racing", "--confirm")
    assert done.returncode == 0, done.stdout + done.stderr
    sync_project_git(pg)
    sync_project_instances(pg)
    row.refresh_from_db()
    assert row.state == "gone" and Event.objects.filter(type="instance.gone", subject_id=row.pk).exists()
