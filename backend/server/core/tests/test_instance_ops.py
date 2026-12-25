"""Slice 5b (JSW-7): start, stop and teardown, with a contract-shaped ./stack (stack contract 4, JSW-133: its own
numbers, core.tests.stack_fake's prelude)."""

import os
import re
import stat
import subprocess
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from django.conf import settings
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from core import instance_ops, liveness, worker_proc
from core.git_sync import sync_project_git
from core.instance_ops import OpRefused, _new_log, parse_urls, queue_op, read_log, refusal, run_op
from core.instances import sync_project_instances
from core.models import Event, Instance, InstanceOp, JiraIssue, Project, Run
from core.setup_runs import RunRefused, queue_executor
from core.tests.stack_fake import own, owner
from core.tests.test_instances import GIT, _git, _number, home, make_repo, release, staff  # noqa: F401 - fixtures

STAMP = r"\d{8}-\d{6}Z"  # an op log's UTC time, Z-marked (JSW-15)

# The stack contract, in miniature (make_repo puts the contract-3 prelude in front): start writes the instance's env file (with a secret) and a
# service marker in the home, says its URLs on the last line; stop stops; teardown refuses (3)
# while running and removes the home except its logs. $HOME/fail-start makes start fail at a step, $HOME/hang-start
# makes it hang.
STACK = r"""#!/usr/bin/env bash
verb=$1; n=${3:-0}
home="$HOME/.local/state/demo/i$n"
running() { [ "$(cat "$HOME/status-$n" 2>/dev/null)" = 0 ]; }
case $verb in
  start)
    [ -f "$HOME/hang-start" ] && sleep 30
    echo "::step::Write the env file" >&2
    mkdir -p "$home"; printf 'DB_PASSWORD=hunter2-very-secret\nWEB_PORT=2000%s\n' "$n" > "$home/instance.env"
    echo "using DB_PASSWORD=hunter2-very-secret"
    if [ -f "$HOME/fail-start" ]; then echo "NOT DONE: a notice"; echo "::step::Start the web"; cat "$HOME/fail-start"; echo; echo "::step-failed::Start the web (exit 1)" >&2; exit 1; fi
    mkdir -p "$home/run"; echo 0 > "$HOME/status-$n"; env > "$HOME/start-env"
    echo '{"instance": '"$n"', "urls": {"web": "http://127.0.0.1:2000'"$n"'/", "bad": "javascript:alert(1)"}}' ;;
  stop) echo 1 > "$HOME/status-$n" ;;
  teardown)
    running && { echo "a service still runs" >&2; exit 3; }
    [ -d "$home" ] && find "$home" -mindepth 1 -maxdepth 1 ! -name logs -exec rm -rf {} + ; true ;;
  status) running && echo "web up" && exit 0; echo "web down"; exit 1 ;;
  *) exit 2 ;;
esac
"""


@pytest.fixture
def project(tmp_path, home):  # noqa: F811
    repo = make_repo(tmp_path, stack=STACK)
    p = Project.objects.create(slug="demo", name="Demo", repo_path=str(repo), jira_key="DEM")
    sync_project_git(p)
    sync_project_instances(p)
    return p


def _row(project, key):
    return Instance.objects.get(project=project, issue_key=key)


def _do(instance, action):
    op = queue_op(instance, action, by="s")
    run_op(op.pk)
    op.refresh_from_db()
    instance.refresh_from_db()
    return op


@pytest.mark.django_db
def test_start_stop_teardown(project, home):  # noqa: F811
    one = _row(project, "DEM-1")
    assert one.state == "absent"
    start = _do(one, "start")
    assert start.status == "done", start.error
    assert one.state == "running"
    # Only http(s) URLs are kept, from the last line.
    assert one.urls == start.urls == {"web": f"http://127.0.0.1:2000{one.n}/"}
    assert one.owner == os.path.realpath(one.worktree_path)  # ./stack's record of it
    log = start.log_path
    assert re.fullmatch(rf"{re.escape(one.home)}/logs/jsw-start-{STAMP}\.log", log), log
    assert stat.S_IMODE(os.stat(log).st_mode) == 0o600
    text = open(log).read()
    assert "DB_PASSWORD=***" in text and "hunter2" not in text  # scrubbed by the env file in the home
    started_env = (home / "start-env").read_text()
    assert "must-not-leak" not in started_env and "postgres://secret" not in started_env

    assert refusal(one, "teardown") == "stop it first: teardown refuses while a service runs"
    stop = _do(one, "stop")
    assert (stop.status, one.state, one.urls) == ("done", "stopped", {})

    n, instance_home = one.n, one.home
    down = _do(one, "teardown")
    assert down.status == "done", down.error
    assert (one.state, one.n, one.home) == ("absent", None, "")  # freed: no instance until the next start
    assert sorted(os.listdir(instance_home)) == ["logs"] and len(os.listdir(f"{instance_home}/logs")) == 3
    assert owner(home, n) == ""  # the teardown freed N (stack contract 4: no release verb)
    again = _do(one, "start")  # takes one again: the lowest free N, this one once more
    assert (again.status, one.n, one.state) == ("done", n, "running")
    kinds = list(Event.objects.filter(type__startswith="instance_op.").values_list("type", flat=True))
    assert kinds.count("instance_op.queued") == 4 and kinds.count("instance_op.finished") == 4
    assert Event.objects.filter(type="instance.state", payload__to="running").exists()


@pytest.mark.django_db
def test_a_failed_start_says_which_step(project, home):  # noqa: F811
    (home / "fail-start").write_text("")
    one = _row(project, "DEM-1")
    op = _do(one, "start")
    assert op.status == "failed" and op.exit_code == 1 and op.failed_step == "Start the web"
    assert op.error == "./stack start exited 1 at “Start the web”"
    assert one.state == "stopped" and one.urls == {}  # its env file is left in the home
    # What that step says is missing, and what to do; never an earlier step's notice.
    (home / "fail-start").write_text("NOT DONE: the main checkout's database isn't running: start it there, then start again")
    assert _do(one, "start").error == (
        "./stack start exited 1 at “Start the web”: NOT DONE: the main checkout's database isn't running: start it there, "
        "then start again")


@pytest.mark.django_db
def test_one_op_at_a_time_and_a_lost_one_is_given_up(project):
    one = _row(project, "DEM-1")
    op = queue_op(one, "start", by="s")
    with pytest.raises(OpRefused, match="a start is already queued"):
        queue_op(one, "stop", by="s")
    InstanceOp.objects.filter(pk=op.pk).update(created=timezone.now() - timedelta(minutes=11))
    again = queue_op(one, "start", by="s")
    op.refresh_from_db()
    assert op.status == "failed" and "never started" in op.error and again.status == "queued"


@pytest.mark.django_db
def test_a_queued_op_dagster_holds_is_not_given_up(project):
    one = _row(project, "DEM-1")
    op = queue_op(one, "start", by="s")
    InstanceOp.objects.filter(pk=op.pk).update(created=timezone.now() - timedelta(minutes=30))
    assert instance_ops.note_held([op.pk]) == 1
    with pytest.raises(OpRefused, match="a start is already queued"):
        queue_op(one, "stop", by="s")
    InstanceOp.objects.filter(pk=op.pk).update(dagster_seen_at=timezone.now() - timedelta(minutes=11))
    again = queue_op(one, "start", by="s")
    op.refresh_from_db()
    assert op.status == "failed" and "Dagster hasn't held it" in op.error and again.status == "queued"


@pytest.mark.django_db
def test_only_committed_stack_scripts_run(project, home):  # noqa: F811
    release(project.repo_path, _row(project, "DEM-1").n)
    sync_project_instances(project)
    one = _row(project, "DEM-1")
    conf = os.path.join(one.worktree_path, "stack.d", "resources.conf")
    with open(conf, "a") as fh:
        fh.write("PORT_BASE=1\n")
    op = _do(one, "start")
    assert op.status == "failed" and "stack.d/resources.conf" in op.error and "only committed scripts run" in op.error
    assert not any(home.glob("status-*"))  # the stack never ran
    assert (one.n, one.owner) == (None, "")  # nor was N assigned


@pytest.mark.django_db
def test_a_start_with_no_claim_assigns_a_free_n_past_another_checkouts(project, home, tmp_path):  # noqa: F811
    repo = project.repo_path
    release(repo, _row(project, "DEM-1").n)
    sync_project_instances(project)
    one, preferred = _row(project, "DEM-1"), _number(repo, "DEM-1")
    assert (one.n, one.state, refusal(one, "start"), refusal(one, "stop")) == (None, "absent", "", "no instance yet: start takes one")
    other = tmp_path / "another"
    other.mkdir()
    own(home, preferred, other)  # the lowest free N, taken meanwhile by another checkout
    op = _do(one, "start")
    assert op.status == "done", op.error
    assert one.n not in (None, preferred) and one.state == "running" and one.owner == os.path.realpath(one.worktree_path)
    # A first start's N is ./stack's to take, so its log is in the app's data dir, named after the issue.
    assert op.log_path.startswith(str(Path(settings.JSW_DATA_ROOT) / "instance-ops" / "demo-DEM-1-start"))
    assert (home / ".local/state/demo" / f"i{preferred}" / "owner").read_text() == f"{other}\n"  # untouched


@pytest.mark.django_db
def test_a_start_in_a_full_range_fails_with_the_stacks_reason(tmp_path, home):  # noqa: F811
    conf = "NAME_PREFIX=demo\nISSUE_RANGE=5-5\nPLAYGROUND_RANGE=8-15\nJOB_RANGE=16-31\nTRIAL_RANGE=6-7\n"
    repo = make_repo(tmp_path, conf=conf, stack=STACK, claim=("DEM-2",))  # an issue range of one, DEM-2's
    p = Project.objects.create(slug="tiny", name="Tiny", repo_path=str(repo), jira_key="DEM")
    sync_project_git(p)
    sync_project_instances(p)
    op = _do(_row(p, "DEM-1"), "start")
    assert op.status == "failed" and op.exit_code == 2
    assert op.error == ("./stack start exited 2 (refused: a full range, a bad --instance or environment): "
                        "full: no free instance in the issue range 5-5")
    assert _row(p, "DEM-1").n is None


@pytest.mark.django_db
def test_a_stop_or_teardown_on_an_n_another_checkout_now_owns_is_refused(project, home, tmp_path):  # noqa: F811
    one = _row(project, "DEM-1")
    assert _do(one, "start").status == "done"
    other = tmp_path / "another"
    other.mkdir()
    own(home, one.n, other)  # changed since the row was read
    n = one.n
    op = _do(one, "stop")
    assert op.status == "failed" and op.error == f"N={n} is held by {other}, not by this worktree: nothing was done"
    assert (home / f"status-{n}").read_text().strip() == "0"  # the stack never ran: still running
    # Read again after the op: N is not this worktree's, so the row has no instance, and nothing to stop or tear down.
    assert (one.n, one.state) == (None, "absent")
    assert refusal(one, "teardown") == "no instance yet: start takes one"


@pytest.mark.django_db
def test_what_each_state_allows(project):
    three = _row(project, "DEM-3")  # its branch predates the stack
    assert refusal(three, "start").startswith("this worktree has no ./stack")
    one = _row(project, "DEM-1")
    assert refusal(one, "start") == refusal(one, "stop") == refusal(one, "teardown") == ""
    assert refusal(one, "restart") == "unknown action 'restart'"
    one.state = "stale"
    assert refusal(one, "start") == "its worktree is gone: tear it down"


def test_urls_come_from_the_last_line_that_has_them():
    out = 'noise\n{"urls": {"web": "http://a/"}}\n{"other": 1}\n'
    assert parse_urls(out) == {"web": "http://a/"}
    assert parse_urls('{"urls": {"x": "file:///etc/passwd", "y": 3}}') == {}
    assert parse_urls("nothing") == {}


def test_log_names_are_stamped_in_utc_whatever_the_process_tz(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Kathmandu")  # +05:45: never a whole hour off UTC
    time.tzset()
    try:
        before = datetime.now(UTC).replace(microsecond=0)
        fds = [_new_log(tmp_path / "logs", "jsw-start") for _ in range(2)]
        after = datetime.now(UTC)
    finally:
        monkeypatch.undo()
        time.tzset()
    for fd, _ in fds:
        os.close(fd)
    first, second = (path.name for _, path in fds)
    stamp = re.fullmatch(rf"jsw-start-({STAMP})\.log", first).group(1)
    assert before <= datetime.strptime(stamp, "%Y%m%d-%H%M%SZ").replace(tzinfo=UTC) <= after
    # A clash within the second gets its suffix after the Z; a new second, a new stamp.
    assert second == f"jsw-start-{stamp}-2.log" or re.fullmatch(rf"jsw-start-{STAMP}\.log", second), second


@pytest.mark.django_db
def test_the_api_queues_ops_for_staff_and_shows_their_log(project, staff):  # noqa: F811
    one = _row(project, "DEM-1")
    url = f"/api/v1/projects/demo/instances/{one.pk}/ops/"
    assert APIClient().post(url, {"action": "start"}, format="json").status_code == 403
    assert staff.post(url, {"nope": 1}, format="json").status_code == 400
    r = staff.post(url, {"action": "start"}, format="json")
    assert r.status_code == 201 and r.json()["status"] == "queued"
    r2 = staff.post(url, {"action": "stop"}, format="json")
    assert r2.status_code == 409 and r2.json()["error"] == "a start is already queued"
    run_op(r.json()["id"])

    body = APIClient().get("/api/v1/projects/demo/instances/").json()
    row = next(i for i in body["instances"] if i["issue_key"] == "DEM-1")
    assert row["last_op"]["status"] == "done" and row["last_op"]["has_log"] is True
    assert row["refusals"] == {"start": "", "stop": "", "teardown": "stop it first: teardown refuses while a service runs",
                               "wipe": "stop it first: a wipe tears the instance down"}
    assert row["issue"] == {"status": "", "done": False}  # the Jira sync hasn't seen DEM-1
    log = APIClient().get(f"{url}{r.json()['id']}/log/").json()
    assert "DB_PASSWORD=***" in log["text"] and log["truncated"] is False
    other = _row(project, "DEM-2")
    assert APIClient().get(f"/api/v1/projects/demo/instances/{other.pk}/ops/{r.json()['id']}/log/").status_code == 404


# --- wipe (JSW-14) ------------------------------------------------------------------------------


def _with_origin(project, tmp_path, key="DEM-1"):
    """Give the repo a bare origin holding ``key``'s branch, as a pushed issue branch is."""
    origin = tmp_path / "origin.git"
    if not origin.exists():
        subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
        _git(project.repo_path, "remote", "add", "origin", str(origin))
    one = _row(project, key)
    _git(one.worktree_path, "push", "-q", "origin", one.branch)
    return one, origin


def _branches(repo):
    out = subprocess.run(["git", "-C", str(repo), "branch", "--format=%(refname:short)"], capture_output=True, text=True)
    return out.stdout.split()


@pytest.mark.django_db
def test_a_wipe_removes_the_worktree_its_branch_and_its_home(project, home, tmp_path, settings):  # noqa: F811
    settings.JSW_DATA_ROOT = tmp_path / "data"
    one, origin = _with_origin(project, tmp_path)
    assert _do(one, "start").status == "done" and _do(one, "stop").status == "done"
    wt, branch, n, instance_home = one.worktree_path, one.branch, one.n, one.home
    assert os.path.isdir(f"{instance_home}/run")
    op = queue_op(one, "wipe", by="s")
    summary = run_op(op.pk)
    assert summary == {"action": "wipe", "status": "done", "error": "", "left": []}
    assert not os.path.exists(wt) and branch not in _branches(project.repo_path)
    assert not os.path.exists(instance_home)
    assert branch in _branches(origin)  # never the remote branch
    assert owner(home, n) == ""  # freed by the teardown
    # Kept, wiped (JSW-26): who and when, its ops with it, the wipe's own among them with what it left.
    kept = Instance.objects.get(pk=one.pk)
    assert kept.state == "wiped" and kept.retired_by == "s" and kept.retired_at is not None
    assert kept.n == n and kept.branch == branch and kept.urls == {}
    op.refresh_from_db()
    assert op.status == "done" and op.left == [] and kept.ops.count() == 3  # start, stop, wipe
    gone = Event.objects.get(type="instance.gone")
    assert gone.payload == {"key": "DEM-1", "n": n, "path": wt, "wiped_by": "s"}
    finished = Event.objects.filter(type="instance_op.finished", subject_id=op.pk).get()
    assert finished.payload["left"] == [] and finished.payload["status"] == "done"
    project.refresh_from_db()
    assert project.instances_requested_at is not None  # the syncs drop what's left of it
    logs = list((tmp_path / "data" / "instance-ops").iterdir())
    assert len(logs) == 1 and re.fullmatch(rf"demo-DEM-1-wipe-{STAMP}\.log", logs[0].name), logs
    text = logs[0].read_text()
    assert "remove-check" in text and "safe=yes" in text and "wiped" in text
    assert "hunter2" not in text
    assert stat.S_IMODE(os.stat(logs[0]).st_mode) == 0o600
    # The next sync leaves it as it is: never read again, no second instance.gone.
    sync_project_git(project)
    sync_project_instances(project)
    assert list(Instance.objects.filter(project=project, issue_key="DEM-1").values_list("state", flat=True)) == ["wiped"]
    assert Event.objects.filter(type="instance.gone").count() == 1
    # The wipe's log outlives the home; the start's and the stop's went with it, and say so.
    assert "wiped" in read_log(op)["text"]
    start_log = read_log(kept.ops.get(action="start"))
    assert start_log["error"] == "its log was removed with the instance home" and start_log["removed"]


@pytest.mark.django_db
def test_a_wipe_refused_by_remove_check_changes_nothing(project, home, tmp_path, settings):  # noqa: F811
    settings.JSW_DATA_ROOT = tmp_path / "data"
    one, _ = _with_origin(project, tmp_path)
    assert _do(one, "start").status == "done" and _do(one, "stop").status == "done"
    _git(one.worktree_path, *GIT, "commit", "-q", "--allow-empty", "-m", "not pushed")
    op = _do(one, "wipe")
    assert op.status == "failed"
    assert op.error.startswith("repos.sh remove-check: not safe to remove the worktree, nothing was removed: . unknown ")
    assert os.path.isdir(one.worktree_path) and os.path.isdir(f"{one.home}/run")  # not even torn down
    assert one.branch in _branches(project.repo_path) and one.state == "stopped"
    assert op.log_path.startswith(str(tmp_path / "data" / "instance-ops"))
    # Uncommitted work is refused the same way.
    _git(one.worktree_path, "reset", "-q", "--hard", "HEAD~1")
    open(os.path.join(one.worktree_path, "stray.txt"), "w").close()
    op = _do(one, "wipe")
    assert op.status == "failed" and "dirty 1 uncommitted or untracked path(s)" in op.error


@pytest.mark.django_db
def test_a_wipe_never_tears_down_an_n_another_checkout_now_owns(project, home, tmp_path, settings):  # noqa: F811
    settings.JSW_DATA_ROOT = tmp_path / "data"
    one, _ = _with_origin(project, tmp_path)
    assert _do(one, "start").status == "done" and _do(one, "stop").status == "done"
    other = tmp_path / "another"
    other.mkdir()
    n, instance_home = one.n, one.home
    own(home, n, other)  # changed since the row was read
    op = _do(one, "wipe")
    assert op.status == "failed" and op.error == f"N={n} is held by {other}, not by this worktree: nothing was done (wipe)"
    assert os.path.isdir(one.worktree_path) and os.path.isdir(f"{instance_home}/run")  # not torn down, not removed
    assert one.branch in _branches(project.repo_path)


@pytest.mark.django_db
def test_a_wipe_of_a_worktree_with_no_claim_removes_it_without_a_teardown(project, home, tmp_path, settings):  # noqa: F811
    settings.JSW_DATA_ROOT = tmp_path / "data"
    release(project.repo_path, _row(project, "DEM-1").n)
    sync_project_instances(project)
    one, _ = _with_origin(project, tmp_path)
    assert one.n is None
    op = _do(one, "wipe")
    assert op.status == "done", op.error
    assert not os.path.exists(one.worktree_path) and "teardown" not in open(op.log_path).read()


@pytest.mark.django_db
def test_an_instance_under_an_older_stack_is_stopped_from_the_app_and_never_wiped_while_it_runs(
        project, home, tmp_path, settings):  # noqa: F811
    # JSW-133 review, finding 1: a worktree whose ./stack predates the contract 3 (JSW-131's, JSW-132's on the hub)
    # keeps the N it holds: the wipe is refused while it runs, Stop runs its ./stack, and the wipe then tears it down.
    settings.JSW_DATA_ROOT = tmp_path / "data"
    one, _ = _with_origin(project, tmp_path)
    assert _do(one, "start").status == "done"
    n, wt = one.n, one.worktree_path
    older = STACK.replace("#!/usr/bin/env bash\n", "#!/usr/bin/env bash\n# stack-contract: 2\n")
    Path(wt, "stack").write_text(older)
    _git(wt, *GIT, "commit", "-q", "-am", "an older stack")
    _git(wt, "push", "-q", "origin", one.branch)
    sync_project_instances(project)
    one.refresh_from_db()
    assert (one.n, one.state, one.owner) == (n, "running", os.path.realpath(wt))
    assert refusal(one, "wipe") == "stop it first: a wipe tears the instance down"
    assert refusal(one, "start").startswith("this worktree's ./stack isn't under the stack contract 4")
    stop = _do(one, "stop")
    assert (stop.status, one.n, one.state) == ("done", n, "stopped"), stop.error
    wipe = _do(one, "wipe")
    assert wipe.status == "done", wipe.error
    assert f"./stack teardown --instance {n}" in open(wipe.log_path).read() and not os.path.exists(wt)


@pytest.mark.django_db
def test_a_wipe_refuses_while_the_worktree_holds_an_n_its_row_doesnt_name(project, home, tmp_path, settings):  # noqa: F811
    # A row read before its worktree took N (or one holding several) is never wiped under the instance.
    settings.JSW_DATA_ROOT = tmp_path / "data"
    one, _ = _with_origin(project, tmp_path)
    assert _do(one, "start").status == "done" and _do(one, "stop").status == "done"
    n, instance_home = one.n, one.home
    Instance.objects.filter(pk=one.pk).update(n=None, home="")
    one.refresh_from_db()
    op = _do(one, "wipe")
    assert op.status == "failed" and op.error.startswith(f"the worktree holds N={n}, which this row doesn't name")
    assert os.path.isdir(one.worktree_path) and os.path.isdir(f"{instance_home}/run") and owner(home, n)


@pytest.mark.django_db(transaction=True)
def test_a_home_removal_that_outlasts_the_liveness_bound_still_ends_the_wipe_done(
        project, home, tmp_path, settings, monkeypatch):  # noqa: F811
    settings.JSW_DATA_ROOT = tmp_path / "data"
    one, _ = _with_origin(project, tmp_path)
    assert _do(one, "start").status == "done" and _do(one, "stop").status == "done"
    instance_home = one.home
    # The bound shrunk to 1 s, the beats to 0.05 s, the removal slowed to 2.5 s: the sweep, run
    # throughout, would fail a wipe whose removal didn't beat (JSW-22).
    monkeypatch.setattr(liveness, "RUNNING_LOST_AFTER", timedelta(seconds=1))
    monkeypatch.setattr(worker_proc, "BEAT_S", 0.05)
    monkeypatch.setattr(instance_ops, "HEARTBEAT_S", 0.05)
    monkeypatch.setattr(instance_ops, "REMOVE_HOME", ("bash", "-c", 'sleep 2.5; exec rm -r "$0"'))
    op = queue_op(one, "wipe", by="s")
    swept, stop = [], threading.Event()

    def sweeper():
        try:
            while not stop.is_set():
                swept.append(liveness.sweep(project))
                time.sleep(0.05)
        finally:
            connection.close()

    thread = threading.Thread(target=sweeper)
    thread.start()
    try:
        started = time.monotonic()
        summary = run_op(op.pk)
    finally:
        stop.set()
        thread.join(timeout=10)
    assert time.monotonic() - started > 2.5 and len(swept) > 20
    assert summary == {"action": "wipe", "status": "done", "error": "", "left": []}
    assert not os.path.exists(instance_home) and all(not s for s in swept)
    text = next((tmp_path / "data" / "instance-ops").iterdir()).read_text()
    assert f"{instance_home}\n" in text and "wiped" in text


@pytest.mark.django_db
def test_what_a_wipe_is_refused_for(project, tmp_path):
    one = _row(project, "DEM-1")
    assert refusal(one, "wipe") == ""
    one.state = "running"
    assert refusal(one, "wipe") == "stop it first: a wipe tears the instance down"
    one.state = "stale"
    assert refusal(one, "wipe") == "its worktree is gone: tear it down"
    one.refresh_from_db()
    run = Run.objects.create(project=project, kind="reviewer", status="running", checkout_path=one.worktree_path,
                             instance=one, issue_key="DEM-1")
    assert refusal(one, "wipe") == f"a jira-task-reviewer run is running in this worktree (run {run.pk})"
    run.status = "done"
    run.save()
    # A worktree without a stack (DEM-3) can still be wiped: there is nothing to tear down.
    assert refusal(_row(project, "DEM-3"), "wipe") == ""
    # While a wipe is live, no skill run starts in the worktree.
    queue_op(one, "wipe", by="s")
    with pytest.raises(RunRefused, match="a wipe of this worktree is under way"):
        queue_executor(one, by="s")


@pytest.mark.django_db
def test_the_issue_says_whether_it_is_done(project, staff):  # noqa: F811
    JiraIssue.objects.create(project=project, key="DEM-1", status="Done")
    JiraIssue.objects.create(project=project, key="DEM-2", status="In Review")
    body = APIClient().get("/api/v1/projects/demo/instances/").json()
    issues = {i["issue_key"]: i["issue"] for i in body["instances"]}
    assert issues["DEM-1"] == {"status": "Done", "done": True}
    assert issues["DEM-2"] == {"status": "In Review", "done": False}
