"""Slice 5a (JSW-6): instances read from the issue worktrees, with the plugin's real instance.sh."""

import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient

from core import instances
from core.git_sync import sync_project_git
from core.instances import issue_key_of, stack_env, sync_project_instances
from core.models import Event, Instance, Project

GIT = ["-c", "user.name=T", "-c", "user.email=t@x"]

# A stack whose `status --instance N` exits with the number in $HOME/status-N (1 when absent),
# and writes the environment it got to $HOME/env-N.
STACK = """#!/usr/bin/env bash
verb=$1; n=${3:-0}
env > "$HOME/env-$n"
[ "$verb" = status ] || exit 1
[ -f "$HOME/sleep-$n" ] && sleep 30
echo "instance $n report"
exit "$(cat "$HOME/status-$n" 2>/dev/null || echo 1)"
"""


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _number(repo, key):
    """The N the rules give the key now (``instance.sh number``: its own, else the next free one; stack contract 2):
    never what a row shows, unless it was assigned."""
    out = subprocess.run(["bash", str(instances.settings.JSW_INSTANCE_SH), "number", key], cwd=repo,
                         capture_output=True, text=True, check=True).stdout
    return int(out.strip().split("=")[1])


def assign(repo, key, worktree=None):
    """``instance.sh assign`` for the issue's worktree, as the executor's step 1a runs it: its N."""
    worktree = worktree or repo.parent / "wts" / f"worktree-{key}"
    out = subprocess.run(["bash", str(instances.settings.JSW_INSTANCE_SH), "assign", key, "--checkout", str(worktree),
                          "--conf", str(repo / "stack.d" / "resources.conf")], cwd=repo,
                         capture_output=True, text=True, check=True).stdout
    return int(dict(line.split("=", 1) for line in out.splitlines())["instance"])


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("DJANGO_SECRET_KEY", "must-not-leak")
    monkeypatch.setenv("DATABASE_URL", "postgres://secret@x/db")
    return h


def make_repo(tmp_path, conf="NAME_PREFIX=demo\nISSUE_RANGE=64-127\nPLAYGROUND_RANGE=128-191\nJOB_RANGE=192-223\nTRIAL_RANGE=224-239\n", stack=STACK,
              claim=("DEM-1", "DEM-2")):
    """A repo whose development has a stack; DEM-1 and DEM-2 have it, DEM-3 predates it. ``claim``'s worktrees got
    their N from ``instance.sh assign`` (the executor's step 1a); the others have none yet. Needs the ``home``
    fixture first: the claims are under ``$HOME``."""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "development")
    _git(r, *GIT, "commit", "-q", "--allow-empty", "-m", "first")
    _git(r, "branch", "feature/DEM-3-old")
    (r / "stack.d").mkdir()
    (r / "stack.d" / "resources.conf").write_text(conf)
    (r / "stack").write_text(stack)
    (r / "stack").chmod(0o755)
    _git(r, "add", ".")
    _git(r, *GIT, "commit", "-q", "-m", "the stack")
    wts = tmp_path / "wts"
    for name, branch, new in (("worktree-DEM-1", "feature/DEM-1-a", True), ("worktree-DEM-2", "feature/DEM-2-b", True),
                              ("worktree-DEM-3", "feature/DEM-3-old", False), ("scratch", "scratch", True)):
        _git(r, "worktree", "add", "-q", str(wts / name), *(["-b", branch] if new else [branch]))
    for key in claim:
        assign(r, key)
    return r


@pytest.fixture
def project(tmp_path, home):
    repo = make_repo(tmp_path)
    p = Project.objects.create(slug="demo", name="Demo", repo_path=str(repo), jira_key="DEM")
    sync_project_git(p)
    return p


def _row(project, key):
    return Instance.objects.get(project=project, issue_key=key)


def test_the_issue_key_comes_from_the_plugins_branch_names():
    p = Project(jira_key="CTA")
    assert issue_key_of(p, "feature/CTA-271-library-positions", "/x/wt") == "CTA-271"
    assert issue_key_of(p, "hotfix/CTA-9", "/x/wt") == "CTA-9"
    # ControlFreak's worktree of the same project, and look-alikes, are not issue worktrees.
    assert issue_key_of(p, "cf/CTA-2", "/x/CTA-2") == ""
    assert issue_key_of(p, "feature/XCTA-1-a", "/x/worktree-CTA-1") == ""
    assert issue_key_of(p, "feature/CTA-12x", "/x/wt") == ""
    # Only a worktree without a branch (a stale claim's owner) goes by its directory.
    assert issue_key_of(p, "", "/x/worktree-CTA-12") == "CTA-12"
    assert issue_key_of(p, "", "/x/CTA-12") == ""
    assert issue_key_of(Project(jira_key=""), "feature/CTA-1", "/x") == ""


def test_the_environment_a_stack_gets_is_the_allow_list_only():
    env = stack_env({"PATH": "/bin", "HOME": "/h", "DATABASE_URL": "postgres://x", "GH_TOKEN": "t", "JSW_X": "1"})
    assert env == {"PATH": "/bin", "HOME": "/h"}
    assert stack_env({})["PATH"]


def release(repo, n):
    subprocess.run(["bash", str(instances.settings.JSW_INSTANCE_SH), "release", str(n)], cwd=repo, check=True,
                   capture_output=True)


@pytest.mark.django_db
def test_each_issue_worktree_gets_its_n_and_state(project, home):
    repo = project.repo_path
    n1, n2 = assign(Path(repo), "DEM-1"), assign(Path(repo), "DEM-2")  # the fixture's claims, read back
    assert (n1, n2) == (65, 66)  # nothing collided: ISSUE_RANGE's first (64) + the key's number mod 64
    (home / f"status-{n1}").write_text("0")
    # DEM-2: not answering, but its home holds more than logs (stopped, not torn down).
    (home / ".local/state/demo" / f"i{n2}" / "logs").mkdir(parents=True)
    (home / ".local/state/demo" / f"i{n2}" / "pg").mkdir()

    result = sync_project_instances(project)

    merge = result.pop("merge")  # JSW-32: every live issue worktree is checked for conflicts (core.conflicts)
    assert merge["checked"] == 3 and merge["paused"] == 0
    assert result == {"instances": 3, "running": 1, "changed": 3, "playgrounds": 0,
                      "resource_fails": []}
    one, two, three = _row(project, "DEM-1"), _row(project, "DEM-2"), _row(project, "DEM-3")
    assert (one.n, one.state, one.status_exit) == (n1, "running", 0)
    assert one.status_text == f"instance {n1} report"
    assert one.home.endswith(f"/.local/state/demo/i{n1}") and one.owner == one.worktree_path
    assert (two.n, two.state) == (n2, "stopped")
    # DEM-3's branch predates the stack and it claimed nothing: no instance yet, no status run.
    assert (three.n, three.state, three.status_exit, three.home) == (None, "no_stack", None, "")
    assert not Instance.objects.filter(project=project, branch="scratch").exists()  # no issue key
    assert Event.objects.filter(type="instance.state").count() == 3
    project.refresh_from_db()
    assert project.instances_synced_at is not None

    # Unchanged: no new events. Stopped: one.
    sync_project_instances(project)
    assert Event.objects.filter(type="instance.state").count() == 3
    (home / f"status-{n1}").write_text("1")
    assert sync_project_instances(project)["changed"] == 1
    assert _row(project, "DEM-1").state == "absent"  # a claim alone (the owner file) is no instance left


@pytest.mark.django_db
def test_a_worktree_with_no_claim_has_no_instance_yet_and_runs_no_status(project, home):
    n2 = assign(Path(project.repo_path), "DEM-2")
    release(project.repo_path, n2)
    (home / f"status-{n2}").write_text("0")  # something answers as N=n2: not this worktree's any more
    sync_project_instances(project)
    two = _row(project, "DEM-2")
    assert (two.n, two.state, two.status_exit, two.home, two.conflicts) == (None, "absent", None, "", [])
    assert not (home / f"env-{n2}").exists()


@pytest.mark.django_db
def test_the_stack_gets_no_secret_from_the_app(project, home):
    sync_project_instances(project)
    n1 = _row(project, "DEM-1").n
    seen = (home / f"env-{n1}").read_text()
    assert "must-not-leak" not in seen and "postgres://secret" not in seen
    assert f"HOME={home}" in seen


@pytest.mark.django_db
def test_a_status_that_hangs_is_killed_and_shown_as_an_error(project, home, monkeypatch):
    monkeypatch.setattr(instances, "STATUS_TIMEOUT_S", 1)
    n1 = assign(Path(project.repo_path), "DEM-1")  # the fixture's, read back
    (home / f"sleep-{n1}").write_text("")
    sync_project_instances(project)
    row = _row(project, "DEM-1")
    assert row.state == "error" and row.status_exit is None
    assert row.status_text.startswith("./stack status timed out after 1 s")


@pytest.mark.django_db
def test_another_checkouts_claim_of_the_keys_n_is_not_this_rows_and_a_stale_claim_is_reported(project, home, tmp_path):
    repo = project.repo_path
    n1 = assign(Path(repo), "DEM-1")
    release(repo, n1)
    other = tmp_path / "another-checkout"
    other.mkdir()
    (home / ".local/state/demo" / f"i{n1}" / "owner").write_text(f"{other}\n")
    (home / f"status-{n1}").write_text("0")  # the other checkout's instance runs
    # A claim whose worktree was removed: N=99 owned by a path that no longer exists.
    (home / ".local/state/demo/i99").mkdir(parents=True)
    (home / ".local/state/demo/i99/owner").write_text(f"{tmp_path}/wts/worktree-DEM-77\n")

    sync_project_instances(project)

    # The bug JSW-31 fixes: DEM-1's hash N is another checkout's, so it is not DEM-1's instance (running, with a Stop).
    one = _row(project, "DEM-1")
    assert (one.n, one.state, one.conflicts) == (None, "absent", [])
    stale = _row(project, "DEM-77")
    assert (stale.n, stale.state, stale.conflicts) == (99, "stale", [])


@pytest.mark.django_db
def test_two_keys_with_one_n_each_show_their_own(tmp_path, home):
    # In ISSUE_RANGE 6-7, DEM-1 and DEM-3 both make 7 (6 + number mod 2): DEM-3 takes it first, DEM-1 the next free N,
    # wrapping round to 6 (the issue fallback, stack contract 2). Each row shows the N its own owner file names.
    conf = "NAME_PREFIX=demo\nISSUE_RANGE=6-7\nPLAYGROUND_RANGE=8-15\nJOB_RANGE=16-31\nTRIAL_RANGE=4-5\n"
    repo = make_repo(tmp_path, conf=conf, claim=("DEM-3", "DEM-1"))
    p = Project.objects.create(slug="tiny", name="Tiny", repo_path=str(repo), jira_key="DEM")
    sync_project_git(p)
    (home / "status-6").write_text("0")  # DEM-1's instance runs
    sync_project_instances(p)
    one, three, two = _row(p, "DEM-1"), _row(p, "DEM-3"), _row(p, "DEM-2")
    assert (one.n, one.state, one.conflicts) == (6, "running", [])
    assert (three.n, three.state, three.conflicts) == (7, "no_stack", [])
    assert (two.n, two.state) == (None, "absent")


@pytest.mark.django_db
def test_a_worktree_removed_outside_the_app_keeps_its_row_as_gone(project, tmp_path):
    sync_project_instances(project)
    row = Instance.objects.get(project=project, issue_key="DEM-2")
    release(project.repo_path, row.n)  # torn down first: a claim left behind would make it a stale instance
    _git(project.repo_path, "worktree", "remove", "--force", str(tmp_path / "wts" / "worktree-DEM-2"))
    sync_project_git(project)
    sync_project_instances(project)
    kept = Instance.objects.get(pk=row.pk)  # JSW-26: kept, not deleted
    assert kept.state == "gone" and kept.retired_at is not None and kept.retired_by == ""
    assert kept.n == row.n and kept.branch == row.branch
    gone = Event.objects.get(type="instance.gone")
    assert gone.subject_type == "Instance" and gone.subject_id == row.pk and gone.payload["key"] == "DEM-2"
    # Never read again: the next sync changes nothing of it, and emits nothing for it.
    sync_project_instances(project)
    assert Instance.objects.get(pk=row.pk).retired_at == kept.retired_at
    assert Event.objects.filter(type="instance.gone").count() == 1


# --- the API ----------------------------------------------------------------------------------


@pytest.fixture
def staff():
    User.objects.create_user("s", password="pw-long-enough-1", is_staff=True)
    api = APIClient(enforce_csrf_checks=True)
    api.get("/api/v1/auth/session/")
    token = api.cookies["jsw_csrftoken"].value
    r = api.post("/api/v1/auth/login/", {"username": "s", "password": "pw-long-enough-1"}, format="json",
                 HTTP_X_CSRFTOKEN=token)
    assert r.status_code == 200
    api.credentials(HTTP_X_CSRFTOKEN=api.cookies["jsw_csrftoken"].value)
    return api


@pytest.mark.django_db
def test_anyone_reads_the_instances_only_staff_asks_for_a_refresh(project, staff):
    sync_project_instances(project)
    body = APIClient().get("/api/v1/projects/demo/instances/").json()
    assert body["has_stack"] is True and body["refreshing"] is False
    assert {i["issue_key"] for i in body["instances"]} == {"DEM-1", "DEM-2", "DEM-3"}

    assert APIClient().post("/api/v1/projects/demo/instances/").status_code == 403
    first = staff.post("/api/v1/projects/demo/instances/", {}, format="json")
    assert first.status_code == 202 and first.json()["refreshing"] is True
    assert staff.post("/api/v1/projects/demo/instances/", {}, format="json").status_code == 200  # already waiting
    assert Event.objects.filter(type="instances.refresh_requested").count() == 1

    assert not Event.objects.filter(type="instances.refreshed").exists()  # the first sync answered no request
    sync_project_instances(project)  # what the sensor's run does
    assert APIClient().get("/api/v1/projects/demo/instances/").json()["refreshing"] is False
    # Said once it is all read (JSW-42): the tab and the Resources page update on it, without polling.
    refreshed = Event.objects.get(type="instances.refreshed")
    assert refreshed.payload == {"instances": 3, "changed": 0}
    assert refreshed.pk == Event.objects.order_by("-id").first().pk  # after the resources check, last
    sync_project_instances(project)
    assert Event.objects.filter(type="instances.refreshed").count() == 1  # a sync nobody asked for says nothing


@pytest.mark.django_db
def test_a_refresh_nobody_ran_is_given_up_by_the_liveness_sweep(project):
    """JSW-68: when a refresh request is lost is liveness's rule (the queued rows'), not a timeout of the read's own."""
    from core import liveness

    asked = timezone.now() - liveness.QUEUED_LOST_AFTER + timedelta(seconds=30)
    Project.objects.filter(pk=project.pk).update(instances_requested_at=asked)
    project.refresh_from_db()
    assert "refresh" not in liveness.sweep(project)  # not lost yet
    Project.objects.filter(pk=project.pk).update(instances_requested_at=asked - timedelta(minutes=1))
    project.refresh_from_db()
    assert instances.refreshing(project) is True  # reading never gives it up
    assert instances.request_refresh(project, by="s") is False
    assert liveness.sweep(project)["refresh"] == [project.pk]
    project.refresh_from_db()
    assert project.instances_requested_at is None and instances.refreshing(project) is False
    lost = Event.objects.get(type="instances.refresh_lost")
    assert lost.payload["error"].startswith("never started within 10 min")
    assert "refresh" not in liveness.sweep(project)  # once
    assert instances.request_refresh(project, by="s") is True


@pytest.mark.django_db
def test_the_instance_sync_moves_no_resolution_on(project, monkeypatch):
    """JSW-68 (I-13): ``resolutions.advance`` is the liveness sweep's, each minute; the sync only reads and records."""
    def boom(_project):
        raise AssertionError("the instance sync advanced the resolutions")

    monkeypatch.setattr("core.resolutions.advance", boom)
    sync_project_instances(project)
