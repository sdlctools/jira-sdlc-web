"""JSW-126 (JSW-29 before it): an instance's app never writes to the real world.

The app is made an instance by the settings ``./stack`` writes into an instance's env file (``JSW_INSTANCE``,
``JSW_INSTANCE_HOME``, and the station's ``JSW_STATION_NAME`` and ``JSW_MAIN_URL``). Every outside write is refused,
by the API (403, ``{"error", "reason": "instance", "station", "link"}``) and when work its copied database holds would
run, with no "is it my own?" exception: the worktree the instance runs from, and its issue, are refused too. Without
the marker nothing changes.
"""

import os
import subprocess
import sys
from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient

from core import instance_guard, landing as landings
from core.git_sync import sync_project_git
from core.instance_guard import InstanceRefused
from core.instance_ops import queue_op, refusal, run_op
from core.instances import sync_project_instances
from core.models import Instance, InstanceOp, Landing, Project, Run, RunAsk, SetupAction, StatusCheck
from core.setup_actions import run_action
from core.setup_runs import queue_executor, run_setup
from core.statuscheck import run_check
from core.tests.test_instance_ops import STACK
from core.tests.test_instances import GIT, _git, home, make_repo  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude  # noqa: F401 - fixture

MAIN = "http://127.0.0.1:8790"


@pytest.fixture
def staff():
    User.objects.create_user("s", password="pw-long-enough-1", is_staff=True)
    api = APIClient()
    api.login(username="s", password="pw-long-enough-1")
    return api


@pytest.fixture
def demo(tmp_path, home):  # noqa: F811
    """A project with a contract stack and its issue worktrees (DEM-1, DEM-2), read as the sync does."""
    repo = make_repo(tmp_path, stack=STACK)
    p = Project.objects.create(slug="demo", name="Demo", repo_path=str(repo), jira_key="DEM")
    sync_project_git(p)
    sync_project_instances(p)
    return p


def _row(project, key):
    return Instance.objects.get(project=project, issue_key=key)


@pytest.fixture
def be_instance(settings, tmp_path):
    """``be_instance(n)``: this app is instance ``n`` on station pc1, its main app at ``MAIN``."""
    home_dir = tmp_path / "instance-home"
    home_dir.mkdir()

    def become(n="7"):
        settings.JSW_INSTANCE = str(n)
        settings.JSW_INSTANCE_HOME = str(home_dir)
        settings.JSW_STATION_NAME = "pc1"
        settings.JSW_MAIN_URL = MAIN
        return home_dir

    return become


def _refused(response, words="never writes to the real world"):
    body = response.json()
    assert response.status_code == 403, body
    assert body["reason"] == "instance" and words in body["error"], body
    assert body["station"] == "pc1" and body["link"].startswith(MAIN), body
    return body


# --- the rule -------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_without_the_marker_nothing_is_refused(demo):
    assert instance_guard.instance() is None and not instance_guard.is_instance()
    assert instance_guard.refusal("merge", key="DEM-2") == ""
    instance_guard.refuse("merge", key="DEM-2")  # no raise
    assert instance_guard.payload()["instance"] is None and instance_guard.payload()["main_url"] == ""
    assert APIClient().get("/api/v1/auth/session/").json()["instance"] is None
    assert _row(demo, "DEM-2").pk and APIClient().get("/api/v1/issues/DEM-2/work/").json()["read_only"] == ""


@pytest.mark.django_db
def test_the_refusal_names_the_station_and_links_the_issue_in_the_main_app(demo, be_instance):
    be_instance(n="71")
    why = instance_guard.refusal("start a reviewer run", key="DEM-1")
    assert why == ("instance 71 on pc1 is a copy to look at and QA, and never writes to the real world, so it doesn't "
                   f"start a reviewer run: do it in the main app ({MAIN}/issues/DEM-1)")
    assert instance_guard.link(path="/projects/demo/setup") == f"{MAIN}/projects/demo/setup"
    with pytest.raises(InstanceRefused) as raised:
        instance_guard.refuse("merge", key="DEM-1")
    assert raised.value.detail["link"] == f"{MAIN}/issues/DEM-1" and raised.value.detail["station"] == "pc1"


@pytest.mark.django_db
def test_an_issue_another_station_owns_links_that_stations_app(demo, be_instance):
    """The copied database is a hub's: an issue a station runs links that station's own UI, the machine that owns it."""
    from core.models import Station, StationRun, copy_writer

    pc2 = Station.objects.create(name="pc2", url="http://10.0.0.2:8590", web_url="http://pc2.lan:8790/",
                                 paired_at=timezone.now())
    with copy_writer():
        StationRun.objects.create(station=pc2, origin_id=5, kind="executor", issue_key="DEM-9", status="done",
                                  copied_at=timezone.now())
    be_instance()
    assert instance_guard.link("DEM-9") == "http://pc2.lan:8790/issues/DEM-9"
    assert "(http://pc2.lan:8790/issues/DEM-9)" in instance_guard.refusal("merge", key="DEM-9")


@pytest.mark.django_db
def test_the_session_carries_the_station_and_the_main_apps_link(demo, be_instance):
    be_instance(n="71")
    session = APIClient().get("/api/v1/auth/session/").json()
    assert (session["instance"], session["station"], session["main_url"]) == ("71", "pc1", MAIN)
    # Reads stay open.
    assert APIClient().get("/api/v1/active/").status_code == 200


def test_the_station_name_defaults_to_the_hosts(settings):
    import socket

    settings.JSW_STATION_NAME = ""
    assert instance_guard.station_name() == (socket.gethostname().split(".", 1)[0] or "this station")


def test_the_stack_writes_the_marker_into_an_instance_env_file_and_unsets_it_in_main_mode():
    stack = (settings.REPO_DIR / "stack").read_text()
    body = stack.split("write_instance_env() {", 1)[1].split("\n}\n", 1)[0]
    assert 'JSW_INSTANCE "$N"' in body and 'JSW_INSTANCE_HOME "$H"' in body  # a new file
    assert "grep -qE '^JSW_INSTANCE='" in body  # a file written before the marker existed
    main = stack.split("use_main() {", 1)[1].split("\n}\n", 1)[0]
    assert "unset JSW_INSTANCE" in main


def _stack_functions(*names):
    """The named shell functions of ./stack, as text a bash can source."""
    stack = (settings.REPO_DIR / "stack").read_text()
    out = []
    for name in names:
        body = stack.split(f"{name}() {{", 1)[1]
        out.append(f"{name}() {{" + (body.split("\n}\n", 1)[0] + "\n}" if body.startswith("\n") else
                                        body.split("\n", 1)[0]))
    return "\n".join(out)


@pytest.mark.parametrize("env_local, said", [
    ("JSW_STATION_NAME=pc1\nJSW_MAIN_URL=http://pc1.lan:8790/\n", "pc1 http://pc1.lan:8790"),
    ("POSTGRES_DB=jsw\n", "{host} http://127.0.0.1:8791"),
])
def test_the_stack_writes_the_station_and_the_main_app_from_the_main_checkout(tmp_path, env_local, said):
    """JSW-126: an instance's env file names the station and the main app, from the main checkout's settings (its
    backend/.env.local; else the host's name and its resources.conf port), rewritten at every bootstrap."""
    stack = (settings.REPO_DIR / "stack").read_text()
    keys = stack.split('ADDRESS_KEYS="', 1)[1].split('"', 1)[0].split()
    assert {"JSW_STATION_NAME", "JSW_MAIN_URL"} <= set(keys)
    body = stack.split("write_instance_env() {", 1)[1].split("\n}\n", 1)[0]
    assert 'JSW_STATION_NAME "$(station_name)"' in body and 'JSW_MAIN_URL "$(main_url)"' in body
    main = tmp_path / "main"
    (main / "backend").mkdir(parents=True)
    (main / "stack.d").mkdir()
    (main / "backend" / ".env.local").write_text(env_local)
    (main / "stack.d" / "resources.conf").write_text("API_PORT=8590\nFRONTEND_PORT=8791\n")
    script = (_stack_functions("main_setting", "station_name", "main_url")
              + '\nset -euo pipefail\necho "$(station_name) $(main_url)"')
    done = subprocess.run(["bash", "-c", script], env={**os.environ, "MAIN": str(main)}, capture_output=True, text=True)
    host = subprocess.run(["hostname", "-s"], capture_output=True, text=True).stdout.strip()
    assert done.returncode == 0 and done.stdout.strip() == said.format(host=host), done.stderr


def test_the_marker_comes_from_the_process_environment_only():
    """``./stack`` sources an instance's env file into its services' environment; ``settings.py`` reads the marker
    from there, and ``JSW_INSTANCE_HOME`` alone is no marker."""
    env = {k: v for k, v in os.environ.items() if k not in ("JSW_INSTANCE", "JSW_INSTANCE_HOME")}
    read = "import server.settings as s; print(s.JSW_INSTANCE, repr(s.JSW_INSTANCE_HOME))"
    for given, said in (({}, "None ''"), ({"JSW_INSTANCE": "121", "JSW_INSTANCE_HOME": "/h"}, "121 '/h'"),
                        ({"JSW_INSTANCE_HOME": "/h"}, "None ''")):
        done = subprocess.run([sys.executable, "-c", read], cwd=settings.BASE_DIR, env={**env, **given},
                              capture_output=True, text=True)
        assert done.returncode == 0 and done.stdout.strip() == said, done.stderr


REFUSAL = "sets JSW_INSTANCE: only an instance's own env file may (./stack --instance N writes it), so remove that line"


def _backend_copy(tmp_path, env_local):
    """The settings modules and the stack in a throwaway checkout, its ``backend/.env.local`` given."""
    server = tmp_path / "backend" / "server" / "server"
    server.mkdir(parents=True)
    for name in ("__init__.py", "cookies.py", "settings.py", "settings_local.py"):
        (server / name).write_text((settings.BASE_DIR / "server" / name).read_text())
    (tmp_path / "backend" / ".env.local").write_text(env_local)
    (tmp_path / "stack").write_text((settings.REPO_DIR / "stack").read_text())
    subprocess.run(["cp", "-r", str(settings.REPO_DIR / "stack.d"), str(tmp_path / "stack.d")], check=True)
    return tmp_path


@pytest.mark.parametrize("line", ["JSW_INSTANCE=121", "export JSW_INSTANCE=121", "JSW_INSTANCE="])
def test_a_marker_in_env_local_is_refused_by_the_settings_and_the_stack(tmp_path, line):
    """The main app's Dagster sources ``backend/.env.local`` (``./stack`` main mode), so a marker there would make it
    an instance while its API isn't one: ``settings_local`` (the API, Dagster, ``manage.py``) and ``./stack start``
    refuse it with one reason."""
    root = _backend_copy(tmp_path, f"POSTGRES_DB=jsw\n{line}\nDAGSTER_POSTGRES_DB=jsw_dagster\n")
    env = {k: v for k, v in os.environ.items() if k not in ("JSW_INSTANCE", "JSW_INSTANCE_HOME")}
    done = subprocess.run([sys.executable, "-c", "import server.settings_local"], cwd=root / "backend" / "server",
                          env=env, capture_output=True, text=True)
    assert done.returncode != 0
    assert "ImproperlyConfigured" in done.stderr and REFUSAL in done.stderr, done.stderr
    done = subprocess.run(["bash", str(root / "stack"), "start"], cwd=root, env=env, capture_output=True, text=True)
    assert done.returncode == 2, done.stdout + done.stderr
    assert f"refused: {root}/backend/.env.local {REFUSAL}" in done.stdout + done.stderr


def test_an_env_local_without_the_marker_loads_and_is_not_an_instance(tmp_path):
    root = _backend_copy(tmp_path, "POSTGRES_DB=jsw\nJSW_INSTANCE_HOME=/h\n# JSW_INSTANCE=121\n")
    env = {k: v for k, v in os.environ.items() if k not in ("JSW_INSTANCE", "JSW_INSTANCE_HOME")}
    done = subprocess.run([sys.executable, "-c", "import server.settings_local as s; print(s.JSW_INSTANCE)"],
                          cwd=root / "backend" / "server", env=env, capture_output=True, text=True)
    assert done.returncode == 0 and done.stdout.strip() == "None", done.stderr


# --- instance ops ---------------------------------------------------------------------------------


@pytest.mark.django_db
def test_every_op_is_refused_its_own_worktrees_included(demo, be_instance, staff):
    own, other = _row(demo, "DEM-1"), _row(demo, "DEM-2")
    be_instance(n=own.n)  # the instance DEM-1's worktree runs: still no ./stack from here
    for row in (own, other):
        for action in ("start", "stop", "teardown", "wipe"):
            _refused(staff.post(f"/api/v1/projects/demo/instances/{row.pk}/ops/", {"action": action}, format="json"))
            assert "never writes to the real world" in refusal(row, action)
    assert not InstanceOp.objects.exists()
    with pytest.raises(InstanceRefused):
        queue_op(own, "stop", by="s")

    listed = APIClient().get("/api/v1/projects/demo/instances/").json()["instances"]
    for shown in listed:
        assert "never writes to the real world" in shown["read_only"]
        assert all("never writes" in why for why in shown["refusals"].values())
        assert "never writes" in shown["landing_refusal"]


@pytest.mark.django_db
def test_an_op_the_copied_database_holds_is_failed_by_the_instance_not_run(demo, be_instance, home):  # noqa: F811
    own = _row(demo, "DEM-1")
    copied = InstanceOp.objects.create(instance=own, action="start", requested_by="main")
    be_instance(n=own.n)
    run_op(copied.pk)
    copied.refresh_from_db()
    assert copied.status == "failed" and "never writes to the real world" in copied.error
    assert not (home / f"status-{own.n}").exists()  # its ./stack never ran


# --- skill runs -----------------------------------------------------------------------------------


@pytest.mark.django_db
def test_every_run_is_refused_the_instances_own_issue_included(demo, be_instance, staff):
    own = _row(demo, "DEM-1")
    be_instance(n=own.n)
    for kind in ("executor", "reviewer", "qa"):
        body = _refused(staff.post(f"/api/v1/projects/demo/instances/{own.pk}/runs/", {"kind": kind}, format="json"))
        assert body["link"] == f"{MAIN}/issues/DEM-1"
        with pytest.raises(InstanceRefused):
            queue_executor(own, by="s", kind=kind)
    for request in ("plan it", ""):  # refused before the request is checked
        _refused(staff.post("/api/v1/projects/demo/assigner/", {"request": request}, format="json"),
                 words="start an assigner run")
    _refused(staff.post("/api/v1/projects/demo/setup/runs/", {"kind": "survey"}, format="json"))
    assert not Run.objects.exists()


@pytest.mark.django_db
def test_cancel_revise_and_answer_are_refused(demo, be_instance, staff):
    own = _row(demo, "DEM-1")
    done = Run.objects.create(project=demo, kind="executor", status="done", checkout_path=own.worktree_path,
                              instance=own, issue_key="DEM-1", session_id="s-1")
    running = Run.objects.create(project=demo, kind="reviewer", status="running", checkout_path=own.worktree_path,
                                 instance=own, issue_key="DEM-1", started=timezone.now(), heartbeat_at=timezone.now())
    ask = RunAsk.objects.create(setup_run=running, kind="permission", tool_name="Bash", input={"command": "ls"},
                                expires_at=timezone.now() + timedelta(hours=1))
    be_instance(n=own.n)
    _refused(staff.post(f"/api/v1/projects/demo/runs/{done.pk}/revise/", {"note": "again"}, format="json"))
    _refused(staff.post(f"/api/v1/projects/demo/runs/{done.pk}/revise/", {"note": ""}, format="json"))  # before its checks
    _refused(staff.post(f"/api/v1/projects/demo/runs/{running.pk}/cancel/", {}, format="json"))
    _refused(staff.post(f"/api/v1/projects/demo/runs/{running.pk}/asks/{ask.pk}/answer/", {"allow": True},
                        format="json"))
    running.refresh_from_db()
    ask.refresh_from_db()
    assert (running.status, ask.status, Run.objects.count()) == ("running", "pending", 2)


@pytest.mark.django_db
def test_a_run_the_copied_database_holds_is_failed_not_launched(demo, be_instance, fake_claude, monkeypatch):  # noqa: F811
    own = _row(demo, "DEM-1")
    monkeypatch.setenv("FAKE_CLAUDE", "executor")
    copied = queue_executor(own, by="main")  # queued by the main app, before the copy was taken
    qa = queue_executor(_row(demo, "DEM-2"), by="main", kind="reviewer")
    assigner = Run.objects.create(project=demo, kind="assigner", note="plan it", requested_by="main")
    be_instance(n=own.n)
    for run in (copied, qa, assigner):
        assert run_setup(run.pk)["status"] == "failed"
        run.refresh_from_db()
        assert run.status == "failed" and "never writes to the real world" in run.error
    assert not fake_claude.exists()  # claude never ran


# --- landings -------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_merging_is_refused_and_a_copied_landing_never_merges(demo, be_instance, staff):
    own = _row(demo, "DEM-1")
    copied = Landing.objects.create(project=demo, instance=own, issue_key="DEM-1", worktree_path=own.worktree_path,
                                    branch=own.branch, requested_by="main")
    be_instance(n=own.n)
    _refused(staff.post(f"/api/v1/projects/demo/instances/{own.pk}/landings/", {}, format="json"))
    _refused(staff.post(f"/api/v1/projects/demo/landings/{copied.pk}/cancel/", {}, format="json"))
    _refused(staff.post("/api/v1/issues/DEM-1/merge/", {}, format="json"))
    assert "never writes to the real world" in landings.merge_check(own)["refusal"]
    landings.run_landing(copied.pk)
    copied.refresh_from_db()
    assert copied.status == "failed" and copied.error.startswith("not merged: instance") and copied.merged == []


# --- the issue review -----------------------------------------------------------------------------


@pytest.mark.django_db
def test_no_review_write_reaches_jira_the_instances_own_issue_included(demo, be_instance, staff, settings, tmp_path):
    jira = tmp_path / "jira.sh"
    jira.write_text("#!/usr/bin/env bash\necho \"$@\" >> \"$0.calls\"\necho '{}'\n")
    jira.chmod(0o755)
    settings.JSW_JIRA_SH = jira
    Run.objects.create(project=demo, kind="assigner", status="done", issue_keys=["DEM-1", "DEM-2"])
    own = _row(demo, "DEM-1")
    be_instance(n=own.n)
    edit = {"summary": "New", "base": {"summary": "Old", "description": ""}}
    for key in ("DEM-1", "DEM-2"):
        _refused(staff.patch(f"/api/v1/projects/demo/issues/{key}/review/", edit, format="json"), words="write to Jira")
        _refused(staff.post(f"/api/v1/projects/demo/issues/{key}/review/approve/", {}, format="json"),
                 words="write to Jira")
        work = APIClient().get(f"/api/v1/issues/{key}/work/").json()
        assert "instance" in work["read_only"] and f"{MAIN}/issues/{key}" in work["read_only"]
    assert not (tmp_path / "jira.sh.calls").exists()  # nothing reached jira.sh


# --- setup writes ---------------------------------------------------------------------------------


@pytest.mark.django_db
def test_setup_writes_are_refused(demo, be_instance, staff, tmp_path):
    other = tmp_path / "other-repo"  # not registered yet
    other.mkdir()
    _git(other, "init", "-q", "-b", "main")
    _git(other, *GIT, "commit", "-q", "--allow-empty", "-m", "first")
    home_dir = be_instance()
    scratch = home_dir / "instances" / "scratch"  # under the instance's home: no exception either
    scratch.mkdir(parents=True)
    _git(scratch, "init", "-q", "-b", "main")
    _git(scratch, *GIT, "commit", "-q", "--allow-empty", "-m", "first")
    base = "/api/v1/projects/demo/setup"
    team = {"PROJECT_KEY": "DEM"}
    for response in (staff.put(f"{base}/team-config/", team, format="json"),
                     staff.post(f"{base}/secrets/", {"JIRA_ACCOUNT_URL": "x.atlassian.net"}, format="json"),
                     staff.post(f"{base}/check/", {}, format="json"),
                     staff.post(f"{base}/actions/", {"kind": "base_branch"}, format="json"),
                     staff.post(f"{base}/runs/", {"kind": "stack"}, format="json"),
                     staff.post("/api/v1/projects/register/", {"slug": "other", "name": "Other",
                                                               "repo_path": str(other)}, format="json"),
                     staff.post("/api/v1/projects/register/", {"slug": "scratch", "name": "Scratch",
                                                               "repo_path": str(scratch)}, format="json")):
        _refused(response)
    assert not (os.path.exists(os.path.join(demo.repo_path, ".jst")))
    assert not StatusCheck.objects.exists() and not SetupAction.objects.exists()
    assert Project.objects.count() == 1
    # Inspecting reads the path only: allowed.
    assert staff.post("/api/v1/projects/inspect/", {"path": demo.repo_path}, format="json").status_code == 200


@pytest.mark.django_db
def test_a_check_and_an_action_the_copied_database_holds_are_failed_not_run(demo, be_instance, monkeypatch):
    fetched = []
    monkeypatch.setattr("core.statuscheck.fetch_base", lambda project: fetched.append(project.slug))
    check = StatusCheck.objects.create(project=demo, requested_by="main")
    action = SetupAction.objects.create(project=demo, kind="base_branch", params={}, requested_by="main")
    be_instance()
    assert run_check(check.pk)["status"] == "failed"
    assert run_action(action.pk)["status"] == "failed"
    check.refresh_from_db()
    action.refresh_from_db()
    assert "never writes to the real world" in check.error and "never writes" in action.error
    assert fetched == []


# --- what the UI reads ----------------------------------------------------------------------------


def test_the_refusal_is_a_403_with_the_apis_error_shape(settings):
    settings.JSW_STATION_NAME, settings.JSW_MAIN_URL = "pc1", MAIN
    exc = InstanceRefused("why", f"{MAIN}/issues/DEM-1")
    assert exc.status_code == 403 and str(exc) == "why"
    assert exc.detail == {"error": "why", "reason": "instance", "station": "pc1", "link": f"{MAIN}/issues/DEM-1"}
    assert InstanceRefused("why").detail["link"] == MAIN  # no issue: the main app


# --- every write route ----------------------------------------------------------------------------

WRITES = ("post", "put", "patch", "delete")

# The writes an instance may make on any row: each reads only, or writes only the instance's own database.
ALLOWED = {
    ("post", "ProjectViewSet.inspect"): "reads a path to say what it holds; writes nothing",
    ("post", "ProjectViewSet.instances"): "queues the instance sync: ./stack status --instance auto, the owner files (read-only)",
    ("post", "ResourcesView.post"): "queues the resources sync: stack-resources.sh check (read-only)",
    # JSW-61: this station's teams, rows in the instance's own database, read by the runs it queues.
    ("post", "TeamsView.post"): "a new team: a row in the instance's own database",
    ("patch", "TeamView.patch"): "a team's edit, or the station's default: rows in the instance's own database",
    # JSW-63: the job kinds, rows in the instance's own database; a job of one is guarded where it starts.
    ("post", "JobKindsView.post"): "adds a job kind: a row in the instance's own database",
    ("post", "JobKindCheckView.post"): "reads one skill's SKILL.md to say what it holds; writes nothing",
    ("patch", "JobKindView.patch"): "edits a job kind: a row in the instance's own database",
    ("delete", "JobKindView.delete"): "removes a job kind: a row in the instance's own database (its jobs keep theirs)",
    ("post", "PlaygroundAgentsView.post"): "links a lead's subagent to a playground: a row in the instance's own database, "
                                           "and hard links in its own data folder",
    ("post", "ProjectViewSet.grants"): "a grant: a row in the instance's own database; what it starts is guarded itself",
    ("post", "ProjectViewSet.grant_clear"): "clears a grant: a row in the instance's own database",
    # JSW-38: a project's allowed tools and the prices: rows in the instance's own database, read by the runs it queues.
    ("post", "ProjectViewSet.tool_rules"): "a tool rule: a row in the instance's own database",
    ("post", "ProjectViewSet.tool_rule_clear"): "clears a tool rule: a row in the instance's own database",
    ("post", "ProjectViewSet.run_limits"): "a run time limit (JSW-114): a row in the instance's own database",
    ("post", "ProjectViewSet.run_limit_clear"): "clears a run time limit: a row in the instance's own database",
    ("put", "PricesView.put"): "the prices and K: rows in the instance's own database",
    ("put", "QaSettingView.put"): "this station's QA setting (JSW-51): a row in the instance's own database",
    ("post", "ProfilesView.post"): "a new profile: a row in the instance's own database",
    ("patch", "ProfileView.patch"): "a profile's edit: a row in the instance's own database",
    ("post", "LoginView.post"): "signs in to the instance's own sessions",
    ("post", "LogoutView.post"): "signs out of the instance's own sessions",
    ("post", "LoginRequestsView.post"): "a session asks to sign in: a row in the instance's own database",
    ("post", "LoginRequestStateView.post"): "reads a sign-in request's state (a POST so its secret is in no URL)",
    ("post", "LoginRequestCollectView.post"): "an allowed session's token: for the instance's own API, which guards what it then does",
    ("post", "LoginRequestAnswerView.post"): "the user's answer to a sign-in request: a row in the instance's own database",
    ("post", "RunAsksView.post"): "a running run's permit server files its ask (token-authenticated): a refused run never runs",
    ("any", "health"): "a function view answering ok to any method, with no database access",
    ("any", "version"): "the API and events versions (jsw's handshake, JSW-43), to any method, with no database access",
    # An epic's links (JSW-76): rows in the instance's own database; a new epic, written to Jira, is guarded.
    ("post", "EpicLinksView.post"): "links or unlinks a thing on an epic: a row in the instance's own database",
    # The backlog (JSW-35): rows in the instance's own database; its one way out, Plan it, is guarded.
    ("post", "ProjectViewSet.backlog_items"): "adds a backlog item: a row in the instance's own database",
    ("patch", "ProjectViewSet.backlog_item"): "edits a backlog item: a row in the instance's own database",
    ("post", "ProjectViewSet.backlog_item_triage"): "triages a backlog item: a row in the instance's own database",
    ("post", "ProjectViewSet.backlog_item_merge"): "merges a backlog item: rows in the instance's own database",
    ("post", "ProjectViewSet.backlog_item_reject"): "rejects a backlog item: a row in the instance's own database",
    ("post", "ProjectViewSet.backlog_item_reopen"): "reopens a backlog item: a row in the instance's own database",
    ("post", "ProjectViewSet.backlog_item_done"): "closes a backlog item as done by an issue (JSW-127): a row in the "
                                                  "instance's own database; Jira is only named, never written",
    ("post", "ProjectViewSet.run_relink"): "reads a finished run's record again (JSW-128): Jira and GitHub only read, "
                                           "rows in the instance's own database",
    ("post", "ProjectViewSet.backlog_tags"): "makes a backlog tag (backlog 1020): a row in the instance's own database",
    ("patch", "ProjectViewSet.backlog_tag"): "renames a backlog tag: a row in the instance's own database",
    ("delete", "ProjectViewSet.backlog_tag"): "removes a backlog tag: rows in the instance's own database",
    ("post", "ProjectViewSet.backlog_tag_merge"): "merges a backlog tag: rows in the instance's own database",
    ("post", "ProjectViewSet.backlog_requests"): "makes a backlog request: rows in the instance's own database",
    ("patch", "ProjectViewSet.backlog_request"): "edits a draft backlog request: rows in the instance's own database",
    ("post", "ProjectViewSet.backlog_request_discard"): "discards a draft request: rows in the instance's own database",
    ("post", "ProjectViewSet.backlog_request_stop"): "stops a planning request: rows in the instance's own database",
    ("post", "ProjectViewSet.backlog_request_team"): "switches a request's team (JSW-61): a row in the instance's own "
                                                     "database; it starts nothing",
    # The ideas (JSW-52): rows in the instance's own database; promote makes backlog items there too.
    ("post", "ProjectViewSet.ideas"): "adds an idea: a row in the instance's own database",
    ("patch", "ProjectViewSet.idea"): "edits an idea: rows in the instance's own database",
    ("post", "ProjectViewSet.idea_status"): "moves an idea's status: a row in the instance's own database",
    ("post", "ProjectViewSet.idea_promote"): "promotes an idea into backlog items: rows in the instance's own database",
    ("post", "ProjectViewSet.idea_questions"): "asks an idea's question: a row in the instance's own database",
    ("post", "ProjectViewSet.idea_question_answer"): "answers an idea's question: a row in the instance's own database",
    ("post", "ProjectViewSet.idea_question_withdraw"): "withdraws an idea's question: a row in the instance's own "
                                                       "database",
    # Agent sessions (JSW-41): rows in the instance's own database; what an agent then does is guarded where it acts.
    ("post", "AgentSessionsView.post"): "creates an agent session: a row in the instance's own database",
    ("post", "AgentSessionRevokeView.post"): "revokes an agent session: a row in the instance's own database",
    ("post", "AgentExchangeView.post"): "trades a start code for a token: a row in the instance's own database",
    ("post", "AgentRenewView.post"): "renews a station session's token: a row in the instance's own database (as a hub, an "
                                     "instance never asks a station for it: core.stations.check)",
    ("post", "LeadView.post"): "makes a lead conversation (JSW-55): a row in the instance's own database",
    ("put", "LeadAwayView.put"): "sets the lead's away grant (JSW-55): a row in the instance's own database",
    ("put", "LeadInstructionsView.put"): "a new version of the lead's instructions (JSW-56): a row in the instance's own "
                                         "database",
    ("put", "LeadHandoverView.put"): "the lead's handover brief (JSW-56): a row in the instance's own database",
    # The lead's open threads (JSW-169).
    ("post", "LeadThreadsView.post"): "opens a thread: a row in the instance's own database",
    ("patch", "LeadThreadView.patch"): "changes a thread: a row in the instance's own database",
    ("post", "LeadThreadCloseView.post"): "closes a thread: a row in the instance's own database",
    ("post", "LeadThreadReopenView.post"): "opens a thread again: a row in the instance's own database",
    ("post", "LeadThreadsReadView.post"): "the lead read the user's changes: rows in the instance's own database",
    # The hub's stations (JSW-45): on an instance its own registry, the token files in its home's stations/
    # (core.stations.stations_dir), never the main app's; the calls to a station are reads with its own token.
    ("post", "StationsView.post"): "adds a station: a row in the instance's own database, a token file in its home",
    ("post", "StationRepairView.post"): "re-pairs a station: a row and a token file of the instance's own",
    ("post", "StationCheckView.post"): "checks a station: reads it, records it on the instance's own row",
    ("patch", "StationView.patch"): "sets a station's web address: a field of the instance's own row (JSW-46)",
    ("delete", "StationView.delete"): "removes a station: a row, its copies and a token file of the instance's own",
}
ALLOWED_PREFIXES = {"admin/": "Django's admin: rows in the instance's own database"}


def _endpoint(callback, method):
    """``(method, "<View>.<handler>")`` for a write ``method`` the view answers, else None; a function view
    answers every method (``("any", name)``)."""
    view = getattr(callback, "cls", None) or getattr(callback, "view_class", None)
    if view is None:
        return ("any", callback.__name__)
    actions = getattr(callback, "actions", None)
    if actions is not None:
        return (method, f"{view.__name__}.{actions[method]}") if method in actions else None
    return (method, f"{view.__name__}.{method}") if hasattr(view, method) else None


def _write_endpoints():
    """Every write the URL conf answers: ``{endpoint: route}``, the admin's apart."""
    from django.urls import URLResolver, get_resolver

    def walk(patterns, prefix=""):
        for p in patterns:
            if isinstance(p, URLResolver):
                yield from walk(p.url_patterns, prefix + str(p.pattern))
            else:
                yield prefix + str(p.pattern), p.callback

    found = {}
    for route, callback in walk(get_resolver().url_patterns):
        if any(route.startswith(prefix) for prefix in ALLOWED_PREFIXES):
            continue
        for method in WRITES:
            if (endpoint := _endpoint(callback, method)) is not None:
                found.setdefault(endpoint, route)
    return found


# Each guarded write: ``endpoint: (path, body)``. ``{other}`` is DEM-2's instance row, ``{done}`` / ``{running}`` /
# ``{ask}`` runs and an ask on its worktree, ``{landing}`` a landing of it, ``{lead}`` a lead conversation,
# ``{machine_job}`` a job of version 2 that is stuck, ``{card}`` a card of it that waits.
GUARDED = {
    ("post", "ProjectViewSet.instance_ops"): ("projects/demo/instances/{other}/ops/", {"action": "stop"}),
    ("post", "ProjectViewSet.instance_runs"): ("projects/demo/instances/{other}/runs/", {"kind": "executor"}),
    # JSW-122: New playground makes a worktree of the project's main checkout (repos.sh playground runs there).
    ("post", "ProjectViewSet.playgrounds"): ("projects/demo/playgrounds/", {"name": "tab-layout"}),
    # JSW-123: Convert to issue runs the assigner's playground mode, which creates a Jira issue (refused as the assigner).
    ("post", "ProjectViewSet.instance_convert"): ("projects/demo/instances/{other}/convert/", {}),
    # JSW-124: a playground's chat turn runs claude in that playground's worktree (playground_chat.say).
    ("post", "PlaygroundChatView.post"): ("playgrounds/{other}/chat/", {"message": "hi"}),
    ("post", "ProjectViewSet.instance_landings"): ("projects/demo/instances/{other}/landings/", {}),
    ("post", "IssueMergeView.post"): ("issues/DEM-2/merge/", {}),  # merge by policy (JSW-44): queues a landing
    # A story's steps (JSW-73): a cut pushes from the project's checkout, an edge writes Jira.
    ("post", "StoryReadView.post"): ("stories/DEM-2/read/", {}),
    ("post", "StoryEdgesView.post"): ("stories/DEM-2/edges/", {"feature": "DEM-3", "depends_on": "DEM-1"}),
    ("post", "StoryCommandView.post"): ("stories/DEM-2/commands/", {"command": "override", "reason": "r"}),
    ("post", "StoryStartView.post"): ("stories/DEM-2/features/DEM-3/start/", {}),
    ("post", "StoryCutView.post"): ("stories/DEM-2/cut/", {}),
    ("post", "ProjectViewSet.instance_conflicts_refresh"): ("projects/demo/instances/{other}/conflicts/refresh/", {}),
    ("post", "ProjectViewSet.instance_resolution"): ("projects/demo/instances/{other}/resolution/", {"action": "agent"}),
    ("post", "ProjectViewSet.instance_merge_screen"): ("projects/demo/instances/{other}/merge-screen/", {"action": "open"}),
    ("post", "ProjectViewSet.instance_merge_screen_file"): ("projects/demo/instances/{other}/merge-screen/file/",
                                                            {"repo": ".", "path": "a.txt", "text": "x\n"}),
    ("post", "ProjectViewSet.landing_cancel"): ("projects/demo/landings/{landing}/cancel/", {}),
    ("post", "ProjectViewSet.assigner"): ("projects/demo/assigner/", {"request": "plan it"}),
    ("post", "ProjectViewSet.run_cancel"): ("projects/demo/runs/{running}/cancel/", {}),
    ("post", "ProjectViewSet.run_revise"): ("projects/demo/runs/{done}/revise/", {"note": "again"}),
    ("post", "ProjectViewSet.run_resume"): ("projects/demo/runs/{done}/resume/", {}),
    ("post", "ProjectViewSet.run_subagents_resume"): ("projects/demo/runs/{done}/subagents/resume/", {}),
    ("post", "ProjectViewSet.run_answer"): ("projects/demo/runs/{running}/asks/{ask}/answer/", {"allow": True}),
    ("post", "ProjectViewSet.setup_run_cancel"): ("projects/demo/setup/runs/{running}/cancel/", {}),
    ("post", "ProjectViewSet.setup_run_revise"): ("projects/demo/setup/runs/{done}/revise/", {"note": "again"}),
    ("post", "ProjectViewSet.setup_run_answer"): ("projects/demo/setup/runs/{running}/asks/{ask}/answer/",
                                                  {"allow": True}),
    ("post", "ProjectViewSet.setup_runs"): ("projects/demo/setup/runs/", {"kind": "survey"}),
    ("post", "ProjectViewSet.setup_check"): ("projects/demo/setup/check/", {}),
    ("post", "ProjectViewSet.setup_actions"): ("projects/demo/setup/actions/", {"kind": "base_branch"}),
    ("put", "ProjectViewSet.story_qa"): ("projects/demo/setup/story-qa/", {"JST_QA": "required"}),  # JSW-92
    ("put", "ProjectViewSet.team_config"): ("projects/demo/setup/team-config/", {"PROJECT_KEY": "DEM"}),
    ("post", "ProjectViewSet.secrets"): ("projects/demo/setup/secrets/", {"JIRA_ACCOUNT_URL": "x.atlassian.net"}),
    ("post", "ProjectViewSet.credentials"): ("projects/demo/setup/credentials/", {"profile": None}),
    # The machine's credential profiles (JSW-37): real files outside the instance's home.
    ("post", "CredentialProfilesView.post"): ("credential-profiles/", {"name": "acme", "PROFILE_GITHUB_OWNERS": "acme"}),
    ("patch", "CredentialProfileView.patch"): ("credential-profiles/acme/", {"PROFILE_GITHUB_OWNERS": "acme"}),
    ("post", "ProjectViewSet.register"): ("projects/register/", {"slug": "other", "name": "Other",
                                                                  "repo_path": "{other_repo}"}),
    ("patch", "ProjectViewSet.issue_review"): ("projects/demo/issues/DEM-2/review/", {
        "summary": "New", "base": {"summary": "Old", "description": ""}}),
    ("post", "ProjectViewSet.issue_approve"): ("projects/demo/issues/DEM-2/review/approve/", {}),
    ("post", "ProjectViewSet.backlog_request_plan"): ("projects/demo/backlog/requests/{backlog_request}/plan/", {}),
    # The New issue tab (JSW-145): a request of a prompt, planned at once by the assigner.
    ("post", "ProjectViewSet.backlog_request_prompt"): ("projects/demo/backlog/requests/prompt/", {"text": "Fix it"}),
    # A new epic (JSW-76) is made in the project's Jira.
    ("post", "ProjectEpicsView.post"): ("projects/demo/epics/", {"summary": "Teams"}),
    # A project's jobs (JSW-62): their runs work in the project's checkout.
    ("post", "ProjectJobsView.post"): ("projects/demo/jobs/", {"prompt": "Review it."}),
    ("post", "JobProposeView.post"): ("jobs/{job}/plan/", {"nodes": [{"title": "A", "brief": "b"}]}),
    ("post", "JobRunPlanView.post"): ("jobs/{job}/plan/run/", {}),
    ("post", "JobReviseView.post"): ("jobs/{job}/plan/revise/", {"note": "again"}),
    ("post", "JobAgentsView.post"): ("jobs/{job}/agents/", {"node": "a"}),
    ("post", "JobReportView.post"): ("jobs/{job}/report/", {"path": "/tmp/r.md", "text": "r"}),
    ("post", "JobCancelView.post"): ("jobs/{job}/cancel/", {}),
    ("post", "JobRetryView.post"): ("jobs/{job}/retry/", {}),
    ("post", "JobTakeOverView.post"): ("jobs/{job}/take-over/", {}),
    ("post", "JobResumeView.post"): ("jobs/{job}/resume/", {}),
    # JSW-101: a job's environment is a worktree of the project's main checkout.
    ("post", "JobWipeEnvironmentView.post"): ("jobs/{job}/environment/wipe/", {}),
    # Jobs of version 2 (JSW-162): their agents are real runs.
    ("post", "ProjectMachineJobsView.post"): ("projects/demo/machine-jobs/", {"machine": "web-research"}),
    ("post", "MachineJobCancelView.post"): ("machine-jobs/{machine_job}/cancel/", {}),
    ("post", "MachineJobRetryView.post"): ("machine-jobs/{machine_job}/retry/", {}),
    ("post", "MachineCardAnswerView.post"): ("machine-jobs/cards/{card}/answer/", {"answer": "approve"}),
    # JSW-126: a handover run is a skill run too (it forks the lead's conversation with claude).
    ("post", "LeadHandoverRunView.post"): ("agent/lead/{lead}/handover-run/", {}),
}


def test_every_write_route_is_guarded_or_allowed_with_a_reason():
    """A write route added later that is neither guarded (below) nor allowed fails here: decide which it is."""
    found = set(_write_endpoints())
    assert not set(ALLOWED) & set(GUARDED)
    assert found - set(ALLOWED) - set(GUARDED) == set(), "a write route that is neither guarded nor allowed"
    assert (set(ALLOWED) | set(GUARDED)) - found == set(), "an allowed or guarded route that no longer exists"
    assert all(reason.strip() for reason in (*ALLOWED.values(), *ALLOWED_PREFIXES.values()))


@pytest.mark.django_db
def test_every_guarded_write_route_answers_the_instances_403(demo, be_instance, staff, settings, tmp_path):
    from django.urls import resolve

    from core.models import Event

    jira = tmp_path / "jira.sh"
    jira.write_text("#!/usr/bin/env bash\necho \"$@\" >> \"$0.calls\"\necho '{}'\n")
    jira.chmod(0o755)
    settings.JSW_JIRA_SH = jira
    other_repo = tmp_path / "other-repo"
    other_repo.mkdir()
    _git(other_repo, "init", "-q", "-b", "main")
    _git(other_repo, *GIT, "commit", "-q", "--allow-empty", "-m", "first")
    own, other = _row(demo, "DEM-1"), _row(demo, "DEM-2")
    Run.objects.create(project=demo, kind="assigner", status="done", issue_keys=["DEM-1", "DEM-2"])
    done = Run.objects.create(project=demo, kind="executor", status="done", checkout_path=other.worktree_path,
                              instance=other, issue_key="DEM-2", session_id="s-1")
    running = Run.objects.create(project=demo, kind="reviewer", status="running", checkout_path=other.worktree_path,
                                 instance=other, issue_key="DEM-2", started=timezone.now(), heartbeat_at=timezone.now())
    ask = RunAsk.objects.create(setup_run=running, kind="permission", tool_name="Bash", input={"command": "ls"},
                                expires_at=timezone.now() + timedelta(hours=1))
    landing = Landing.objects.create(project=demo, instance=other, issue_key="DEM-2", worktree_path=other.worktree_path,
                                     branch=other.branch, requested_by="main")
    from core import backlog

    item = backlog.triage(backlog.add(demo, {"title": "A finding"}, by="main"), by="main")
    backlog_request = backlog.make_request(demo, [item.pk], title="Plan it", by="main")
    from core.models import Job

    job = Job.objects.create(project=demo, skill="architecture-review", drive="fresh", by="main", state="plan_ready")
    from core.models import JobBlock, JobMachine, JobStep, MachineJob

    machine = JobMachine.objects.create(name="web-research", sha256="0" * 64, files={}, about={"events": [], "cards": {}})
    machine_job = MachineJob.objects.create(project=demo, machine=machine, input={}, by="main", status="stuck", at="planReady")
    step = JobStep.objects.create(job=machine_job, type="xstate.init", by="main")
    card = JobBlock.objects.create(job=machine_job, step=step, at="planReady", kind="askUser", status="working",
                                   input={"title": "Go on?", "answers": ["approve", "change"]})
    from core.tests.test_agents import lead_for

    _, lead = lead_for()
    ids = {"other": other.pk, "done": done.pk, "running": running.pk, "ask": ask.pk, "landing": landing.pk,
           "other_repo": str(other_repo), "backlog_request": backlog_request.pk, "job": job.pk, "lead": lead.pk,
           "machine_job": machine_job.pk, "card": card.pk}
    be_instance(n=own.n)
    counts = {model: model.objects.count() for model in (Event, Run, RunAsk, Landing, InstanceOp, StatusCheck,
                                                          SetupAction, Project)}
    for (method, name), (path, body) in GUARDED.items():
        url = "/api/v1/" + path.format(**ids)
        body = {k: (v.format(**ids) if isinstance(v, str) else v) for k, v in body.items()}
        assert _endpoint(resolve(url).func, method) == (method, name), url  # the request reaches the route it's for
        response = getattr(staff, method)(url, body, format="json")
        assert response.status_code == 403 and response.json().get("reason") == "instance", (name, response.json())
        assert {model: model.objects.count() for model in counts} == counts, name  # no Event, no row
    running.refresh_from_db()
    ask.refresh_from_db()
    landing.refresh_from_db()
    assert (running.status, ask.status, landing.status) == ("running", "pending", "queued")
    machine_job.refresh_from_db()
    card.refresh_from_db()
    assert (machine_job.status, card.status) == ("stuck", "working")
    assert not (tmp_path / "jira.sh.calls").exists() and not os.path.exists(os.path.join(demo.repo_path, ".jst"))
