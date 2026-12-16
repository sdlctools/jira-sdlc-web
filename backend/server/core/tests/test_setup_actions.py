"""jst-install 2b, 3b and 3d from the Setup tab: the base branch, the board's statuses, the workflow trial."""

import subprocess

import pytest
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from core.models import Event, Project, SetupAction
from core.setup_actions import ActionRefused, queue_action, run_action
from core.tests.stack_doc import record_branches

TEAM = "PROJECT_KEY=APP\nSTATUS_TODO=To Do\nSTATUS_IN_PROGRESS=In Progress\nSTATUS_IN_REVIEW=In Review\nSTATUS_DONE=Done\n"


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path):
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    r = tmp_path / "app"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "-c", "user.name=T", "-c", "user.email=t@x", "commit", "-q", "--allow-empty", "-m", "first")
    _git(r, "remote", "add", "origin", str(origin))
    _git(r, "push", "-q", "origin", "main")
    (r / ".jst").mkdir()
    (r / ".jst" / "jira-sdlc-tools.env").write_text(TEAM)
    record_branches(r)  # the base and production branch: stack.d/stack.conf's (JSW-148, JSW-151)
    return r


@pytest.fixture
def project(repo):
    return Project.objects.create(slug="app", name="App", repo_path=str(repo), jira_key="APP")


@pytest.fixture
def staff():
    User.objects.create_user("s", password="pw-long-enough-1", is_staff=True)
    api = APIClient()
    api.login(username="s", password="pw-long-enough-1")
    return api


# --- 2b: the base branch -----------------------------------------------------------------------


@pytest.mark.django_db
def test_base_branch_is_made_from_production_without_switching_and_pushed(project, repo, tmp_path):
    action, created = queue_action(project, "base_branch", by="s")
    assert created and action.params == {"base": "development", "production": "main", "remote": "origin"}
    assert run_action(action.pk) == {"kind": "base_branch", "status": "done"}
    action.refresh_from_db()
    assert [(s["id"], s["outcome"]) for s in action.results["steps"]] == [("probe", "done"), ("create", "done"), ("push", "done")]
    assert _git(repo, "branch", "--show-current").strip() == "main"  # the checkout never moved
    assert _git(tmp_path / "origin.git", "branch", "--list", "development").strip()
    assert _git(repo, "rev-parse", "--abbrev-ref", "development@{upstream}").strip() == "origin/development"
    with pytest.raises(ActionRefused, match="exists already"):
        queue_action(project, "base_branch", by="s")
    types = list(Event.objects.values_list("type", flat=True))
    assert types == ["setup_action.queued", "setup_action.started", "setup_action.finished"]


@pytest.mark.django_db
def test_base_branch_on_origin_only_is_tracked_not_recreated(project, repo, tmp_path):
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(tmp_path / "origin.git"), str(other))
    _git(other, "-c", "user.name=T", "-c", "user.email=t@x", "commit", "-q", "--allow-empty", "-m", "dev work")
    _git(other, "push", "-q", "origin", "HEAD:refs/heads/development")
    action, _ = queue_action(project, "base_branch", by="s")
    assert run_action(action.pk)["status"] == "done"
    action.refresh_from_db()
    assert [s["id"] for s in action.results["steps"]] == ["probe", "track"]
    assert _git(repo, "rev-parse", "development") == _git(other, "rev-parse", "HEAD")


@pytest.mark.django_db
def test_the_base_branch_comes_from_the_stacks_record_with_no_default(project, repo, staff):
    """JSW-148: both names are stack.d/stack.conf's, the team file's old keys ignored; no document is a refusal naming
    /stack:survey, and so is one branch named twice."""
    (repo / ".jst" / "jira-sdlc-tools.env").write_text(TEAM + "DEFAULT_BASE_BRANCH=dev\nPRODUCTION_BRANCH=prod\n")
    record_branches(repo, "trunk", "main")
    action, _ = queue_action(project, "base_branch", by="s")
    assert action.params == {"base": "trunk", "production": "main", "remote": "origin"}
    SetupAction.objects.all().delete()
    (repo / "stack.d" / "stack.conf").unlink()
    r = staff.post("/api/v1/projects/app/setup/actions/", {"kind": "base_branch"}, format="json")
    assert r.status_code == 400 and r.json()["error"] == (
        "no stack.d/stack.conf: it records the repo's members, branches and release (stack contract 4); run /stack:survey")
    record_branches(repo, "main", "main")
    with pytest.raises(ActionRefused, match="they are two branches"):
        queue_action(project, "base_branch", by="s")


@pytest.mark.django_db
def test_actions_need_the_team_config_and_a_staff_session(project, repo, staff):
    assert APIClient().post("/api/v1/projects/app/setup/actions/", {"kind": "base_branch"}, format="json").status_code == 403
    (repo / ".jst" / "jira-sdlc-tools.env").unlink()
    r = staff.post("/api/v1/projects/app/setup/actions/", {"kind": "workflow_trial"}, format="json")
    assert r.status_code == 400 and "team config" in r.json()["error"]
    assert staff.post("/api/v1/projects/app/setup/actions/", {"kind": "rm -rf"}, format="json").status_code == 400
    assert APIClient().get("/api/v1/projects/app/setup/actions/").json() == {"base_branch": None, "workflow_trial": None}


# --- a jira.sh stand-in ------------------------------------------------------------------------

FAKE_JIRA = r'''#!/usr/bin/env python3
import json, os, sys
state_file, log = {state!r}, {log!r}
args = sys.argv[1:]
role, cmd = args[1], args[2:]
state = json.load(open(state_file)) if os.path.exists(state_file) else {{"issues": {{}}}}
open(log, "a").write(f"{{role}} {{' '.join(cmd)}}\n")
def save(): json.dump(state, open(state_file, "w"))
if cmd[:2] == ["raw", "GET"]:
    path = cmd[2]
    if path.startswith("/project/search"):
        start = int(path.split("startAt=")[1].split("&")[0])
        projects = [{{"key": k, "name": k.lower(), "projectTypeKey": "software", "style": "next-gen"}} for k in ("APP", "OPS", "WEB")]
        print(json.dumps({{"values": projects[start:start + 2], "isLast": start + 2 >= 3}}))
    elif path.endswith("/statuses"):
        flow = [{{"name": "Backlog", "statusCategory": {{"key": "new"}}}}, {{"name": "In Progress", "statusCategory": {{"key": "indeterminate"}}}},
                {{"name": "Done", "statusCategory": {{"key": "done"}}}}]
        print(json.dumps([{{"name": "Subtask", "subtask": True, "statuses": flow}}, {{"name": "Task", "subtask": False, "statuses": flow}},
                          {{"name": "Bug", "subtask": False, "statuses": flow[:2]}}]))
    else:
        sys.exit(7)
elif cmd[:2] == ["issue", "create"]:
    if os.environ.get("FAKE_CREATE_FAILS"): print("jira: HTTP 400 issuetype", file=sys.stderr); sys.exit(5)
    state["issues"]["APP-9"] = "Backlog"; save(); print("APP-9")
elif cmd[:2] == ["issue", "view"]:
    key = cmd[2]
    if key not in state["issues"]: sys.exit(4)
    print(json.dumps({{"fields": {{"status": {{"name": state["issues"][key]}}}}}}))
elif cmd[:2] == ["issue", "transition"]:
    key, target = cmd[2], cmd[4]
    if target not in ("In Progress", "Done"): print(f"jira: no transition to '{{target}}'", file=sys.stderr); sys.exit(8)
    state["issues"][key] = target; save()
elif cmd[:2] == ["issue", "delete"]:
    if os.environ.get("FAKE_DELETE_FAILS"): print("jira: HTTP 403", file=sys.stderr); sys.exit(6)
    state["issues"].pop(cmd[2], None); save()
else:
    sys.exit(2)
'''


@pytest.fixture
def jira(tmp_path, settings):
    log = tmp_path / "jira.log"
    script = tmp_path / "jira.sh"
    script.write_text(FAKE_JIRA.format(state=str(tmp_path / "jira.json"), log=str(log)))
    # run_jira calls `bash jira.sh`: hand bash a one-line wrapper around the Python stand-in.
    wrapper = tmp_path / "jira-wrapper.sh"
    wrapper.write_text(f'exec python3 {script} "$@"\n')
    settings.JSW_JIRA_SH = wrapper
    return log


# --- 3b: the board's statuses ------------------------------------------------------------------


@pytest.mark.django_db
def test_the_board_lists_its_projects_and_a_projects_statuses_for_staff(project, jira, staff):
    assert APIClient().get("/api/v1/projects/app/setup/jira-projects/").status_code == 403
    projects = staff.get("/api/v1/projects/app/setup/jira-projects/").json()["projects"]
    assert [p["key"] for p in projects] == ["APP", "OPS", "WEB"] and projects[0]["type"] == "software/next-gen"  # two pages
    board = staff.get("/api/v1/projects/app/setup/jira-statuses/?key=APP").json()
    assert board["statuses"] == [{"name": "Backlog", "category": "new"}, {"name": "In Progress", "category": "indeterminate"},
                                 {"name": "Done", "category": "done"}]
    assert board["issue_types"] == ["Task", "Bug"]
    assert staff.get("/api/v1/projects/app/setup/jira-statuses/?key=app;x").status_code == 400
    assert all(line.startswith("executor raw GET") for line in jira.read_text().splitlines())


@pytest.mark.django_db
def test_a_failing_jira_answers_502_with_its_reason(project, tmp_path, settings, staff):
    script = tmp_path / "broken.sh"
    script.write_text("echo 'jira: HTTP 401' >&2; exit 3\n")
    settings.JSW_JIRA_SH = script
    r = staff.get("/api/v1/projects/app/setup/jira-projects/")
    assert r.status_code == 502 and "HTTP 401" in r.json()["error"]


# --- 3d: the workflow trial --------------------------------------------------------------------


@pytest.mark.django_db
def test_the_trial_creates_walks_deletes_and_verifies_as_the_right_roles(project, jira):
    action, _ = queue_action(project, "workflow_trial", by="s")
    assert action.params["key"] == "APP" and [s["name"] for s in action.params["statuses"]][0] == "To Do"
    assert run_action(action.pk) == {"kind": "workflow_trial", "status": "done"}
    action.refresh_from_db()
    r = action.results
    assert (r["issue_type"], r["issue_key"], r["deleted"]) == ("Task", "APP-9", True)
    assert [(s["status"], s["outcome"]) for s in r["steps"]] == [
        ("To Do", "not_offered"), ("In Progress", "moved"), ("In Review", "not_offered"), ("Done", "moved")]
    calls = jira.read_text().splitlines()
    assert any(c.startswith("assigner issue create --project APP --type Task") for c in calls)
    assert all(c.startswith("executor") for c in calls if " transition " in c)
    assert any(c == "assigner issue delete APP-9 --with-subtasks" for c in calls)
    assert calls[-1] == "executor issue view APP-9 --fields summary"  # the deletion verified


@pytest.mark.django_db
def test_a_trial_that_cannot_delete_names_what_it_left(project, jira, monkeypatch):
    monkeypatch.setenv("FAKE_DELETE_FAILS", "1")
    action, _ = queue_action(project, "workflow_trial", by="s")
    assert run_action(action.pk)["status"] == "failed"
    action.refresh_from_db()
    assert "APP-9 is still on the board" in action.error and action.results["deleted"] is False
    assert "HTTP 403" in action.results["delete_detail"]


@pytest.mark.django_db
def test_a_trial_that_cannot_create_leaves_nothing(project, jira, monkeypatch, staff):
    monkeypatch.setenv("FAKE_CREATE_FAILS", "1")
    r = staff.post("/api/v1/projects/app/setup/actions/", {"kind": "workflow_trial"}, format="json")
    assert r.status_code == 201
    run_action(r.json()["id"])
    latest = APIClient().get("/api/v1/projects/app/setup/").json()["actions"]["workflow_trial"]
    assert latest["status"] == "failed" and "could not create" in latest["error"] and "issue_key" not in latest["results"]
    assert SetupAction.objects.count() == 1

