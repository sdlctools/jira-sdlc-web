"""Onboarding slice 1: registration, the team config, the write-only secrets, the statuscheck checklist."""

import json
import os
import stat
import subprocess
from datetime import timedelta

import pytest
from django.conf import settings as django_settings
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient

from core import jst_config
from core.models import Event, Project, StatusCheck
from core.registration import RepoPathError, inspect_repo
from core.statuscheck import base_branch, check_payload, checklist, parse_output, queue_check, run_check
from core.tests.stack_doc import record_branches

SECRET = "ATATT3x-very-secret-token-value"


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "my-app"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    (r / "README.md").write_text("# My App\n")
    _git(r, "add", ".")
    _git(r, "-c", "user.name=T", "-c", "user.email=t@x", "commit", "-q", "-m", "first")
    _git(r, "branch", "development")
    _git(r, "remote", "add", "origin", "git@github.com:me/my-app.git")
    return r


@pytest.fixture(autouse=True)
def no_fetch(monkeypatch):
    """A check fetches origin's base branch first: never over the network in a test."""
    calls = []
    monkeypatch.setattr("core.statuscheck.fetch_base", lambda project: calls.append(project.slug))
    return calls


@pytest.fixture
def template(tmp_path, settings):
    path = tmp_path / "local.env.example"
    path.write_text("# where worktrees go\nWORKTREES_DIR=/home/you/src/myapp-worktrees\n"
                    'GITHUB_PAT_TOKEN="XXXXXXXXXXXXXXXXXX"\nJIRA_ACCOUNT_URL=your-site.atlassian.net\n'
                    "JIRA_EXECUTOR_EMAIL=executor@example.com\nJIRA_EXECUTOR_TOKEN=your-executor-api-token-value\n")
    settings.JSW_LOCAL_ENV_TEMPLATE = path
    return path


@pytest.fixture
def staff():
    User.objects.create_user("s", password="pw-long-enough-1", is_staff=True)
    api = APIClient(enforce_csrf_checks=True)
    api.get("/api/v1/auth/session/")
    token = api.cookies[django_settings.CSRF_COOKIE_NAME].value
    r = api.post("/api/v1/auth/login/", {"username": "s", "password": "pw-long-enough-1"}, format="json",
                 HTTP_X_CSRFTOKEN=token)
    assert r.status_code == 200
    api.credentials(HTTP_X_CSRFTOKEN=api.cookies[django_settings.CSRF_COOKIE_NAME].value)
    return api


# --- the grammar -------------------------------------------------------------------------------


def test_the_plugins_grammar_last_line_wins_and_both_key_spellings():
    text = "PROJECT-KEY = OLD\n# PROJECT_KEY=COMMENTED\nSTATUS_TODO=To Do\nPROJECT_KEY=NEW  \n"
    assert jst_config.get_value(text, "PROJECT_KEY") == "NEW"
    assert jst_config.get_value(text, "STATUS_DONE") is None
    assert jst_config.get_value("STATUS_DONE=\n", "STATUS_DONE") == ""


def test_set_values_keeps_comments_and_spacing_drops_duplicates_appends_new():
    text = "# team\nPROJECT-KEY   = OLD\nA=1\nSTATUS_DONE=x\nSTATUS_DONE=Done"
    out = jst_config.set_values(text, {"PROJECT_KEY": "NEW", "STATUS_DONE": "Closed", "JST_MEMBERS": "a b", "A": None})
    assert out == "# team\nPROJECT-KEY   = NEW\nSTATUS_DONE=Closed\nJST_MEMBERS=a b\n"


# --- registration ------------------------------------------------------------------------------


@pytest.mark.django_db
def test_inspect_proposes_and_reads_the_team_config_never_the_local_file(repo):
    proposal = inspect_repo(str(repo / "."))
    assert proposal["repo_path"] == str(repo)
    assert proposal["suggested"] == {"slug": "my-app", "name": "My App", "jira_key": ""}
    assert proposal["branches"] == ["development", "main"] and proposal["origin"].endswith("my-app.git")
    assert proposal["jst"] == {"present": False, "team_config": None, "local_env_present": False}

    (repo / ".jst").mkdir()
    (repo / ".jst" / "jira-sdlc-tools.env").write_text("PROJECT_KEY=APP\nSTATUS_TODO=Backlog\nJST_MEMBERS=a b\n")  # retired: unread
    (repo / ".jst" / "jira-sdlc-tools.local.env").write_text(f"JIRA_EXECUTOR_TOKEN={SECRET}\n")
    proposal = inspect_repo(str(repo))
    assert proposal["suggested"]["jira_key"] == "APP"
    assert proposal["jst"]["team_config"]["STATUS_TODO"] == "Backlog"
    assert "JST_MEMBERS" not in proposal["jst"]["team_config"]  # JSW-151: the members are stack.d/stack.conf's
    assert proposal["jst"]["local_env_present"] is True
    assert SECRET not in json.dumps(proposal)


@pytest.mark.django_db
def test_inspect_refuses_a_worktree_and_a_non_repo(repo, tmp_path):
    _git(repo, "worktree", "add", "-q", str(tmp_path / "wt"), "-b", "feature/APP-1-x")
    with pytest.raises(RepoPathError, match="linked worktree"):
        inspect_repo(str(tmp_path / "wt"))
    with pytest.raises(RepoPathError, match="not a git repository"):
        inspect_repo(str(tmp_path))
    with pytest.raises(RepoPathError, match="absolute"):
        inspect_repo("relative/path")


@pytest.mark.django_db
def test_register_needs_staff_then_creates_the_project_and_queues_a_check(repo, staff):
    anonymous = APIClient()
    assert anonymous.post("/api/v1/projects/inspect/", {"path": str(repo)}, format="json").status_code == 403
    assert anonymous.post("/api/v1/projects/register/", {}, format="json").status_code == 403

    (repo / ".jst").mkdir()
    (repo / ".jst" / "jira-sdlc-tools.env").write_text(
        "PROJECT_KEY=APP\nSTATUS_TODO=To Do\nSTATUS_IN_PROGRESS=In Progress\nSTATUS_IN_REVIEW=In Review\nSTATUS_DONE=Done\n")
    inspected = staff.post("/api/v1/projects/inspect/", {"path": str(repo)}, format="json").json()
    assert inspected["suggested"]["slug"] == "my-app"
    assert inspected["stack_branches"] == {"base": "", "production": "", "error": NO_DOC}  # JSW-148: no default
    record_branches(repo)
    assert staff.post("/api/v1/projects/inspect/", {"path": str(repo)}, format="json").json()["stack_branches"] == {
        "base": "development", "production": "main", "error": ""}
    body = {"slug": "my-app", "name": "My App", "repo_path": str(repo), "jira_key": "IGNORED"}
    r = staff.post("/api/v1/projects/register/", body, format="json")
    assert r.status_code == 201, r.content
    p = Project.objects.get(slug="my-app")
    # the team file wins over a typed key; the branches are stack.d/stack.conf's (a display copy, JSW-148)
    assert (p.jira_key, p.default_base_branch, p.production_branch, p.kind) == ("APP", "development", "main", "single")
    assert p.statuses == ["To Do", "In Progress", "In Review", "Done"]
    assert p.status_checks.get().status == "queued"
    assert list(Event.objects.values_list("type", flat=True)) == ["project.registered", "statuscheck.queued"]

    again = staff.post("/api/v1/projects/register/", {**body, "slug": "other"}, format="json")
    assert again.status_code == 400 and "registered already as my-app" in again.json()["error"]
    taken = staff.post("/api/v1/projects/inspect/", {"path": str(repo)}, format="json").json()
    assert taken["registered"]["slug"] == "my-app"


@pytest.mark.django_db
def test_register_refuses_a_bad_slug_and_a_reserved_one(repo, staff):
    for slug in ("Bad Slug", "inspect"):
        r = staff.post("/api/v1/projects/register/", {"slug": slug, "name": "X", "repo_path": str(repo)}, format="json")
        assert r.status_code == 400 and "slug" in r.json()["error"]


# --- the team config ---------------------------------------------------------------------------


NO_DOC = "no stack.d/stack.conf: it records the repo's members, branches and release (stack contract 4); run /stack:survey"
TEAM = {"PROJECT_KEY": "APP",
        "STATUS_TODO": "Backlog", "STATUS_IN_PROGRESS": "In Progress", "STATUS_IN_REVIEW": "In Review",
        "STATUS_DONE": "Done"}


@pytest.mark.django_db
def test_team_config_form_scaffolds_writes_and_mirrors_into_the_project(repo, staff):
    p = Project.objects.create(slug="app", name="App", repo_path=str(repo))
    assert APIClient().put("/api/v1/projects/app/setup/team-config/", TEAM, format="json").status_code == 403
    r = staff.put("/api/v1/projects/app/setup/team-config/", TEAM, format="json")
    assert r.status_code == 200, r.content
    assert (repo / ".jst" / ".gitignore").read_text() == "jira-sdlc-tools.local.env\n"
    text = (repo / ".jst" / "jira-sdlc-tools.env").read_text()
    assert "PROJECT_KEY=APP\n" in text and "STATUS_TODO=Backlog\n" in text and "JST_MEMBERS" not in text
    assert r.json()["exists"] is True and any(".jst/" in line for line in r.json()["uncommitted"])
    p.refresh_from_db()
    assert (p.jira_key, p.statuses[0]) == ("APP", "Backlog")
    assert Event.objects.filter(type="project.team_config_written").count() == 1

    # an existing file keeps its comments and spelling
    (repo / ".jst" / "jira-sdlc-tools.env").write_text("# ours\nPROJECT-KEY = APP\n")
    staff.put("/api/v1/projects/app/setup/team-config/", {**TEAM, "PROJECT_KEY": "APQ"}, format="json")
    assert (repo / ".jst" / "jira-sdlc-tools.env").read_text().startswith("# ours\nPROJECT-KEY = APQ\n")


@pytest.mark.django_db
def test_team_config_refuses_bad_values_per_field(repo, staff):
    Project.objects.create(slug="app", name="App", repo_path=str(repo))
    bad = {**TEAM, "PROJECT_KEY": "app", "STATUS_DONE": "", "JST_MEMBERS": ["vendor/lib"]}  # JSW-151: members unread
    r = staff.put("/api/v1/projects/app/setup/team-config/", bad, format="json")
    assert r.status_code == 400
    assert set(r.json()["fields"]) == {"PROJECT_KEY", "STATUS_DONE"}
    assert not (repo / ".jst").exists()


@pytest.mark.django_db
def test_the_team_config_neither_asks_for_nor_writes_the_branches(repo, staff):
    """JSW-148: the branches are stack.d/stack.conf's. The form saves without them, a sent one is not written, and the
    setup shows the document's branches read-only, or its absence with the reader's reason (never a default)."""
    p = Project.objects.create(slug="app", name="App", repo_path=str(repo), default_base_branch="stale",
                               production_branch="stale2")
    r = staff.put("/api/v1/projects/app/setup/team-config/",
                  {**TEAM, "DEFAULT_BASE_BRANCH": "development", "PRODUCTION_BRANCH": "main"}, format="json")
    assert r.status_code == 200, r.content
    text = (repo / ".jst" / "jira-sdlc-tools.env").read_text()
    assert "BRANCH" not in text
    assert r.json()["stack_branches"] == {"base": "", "production": "", "error": NO_DOC}
    assert set(r.json()["values"]) == set(jst_config.TEAM_KEYS)
    p.refresh_from_db()
    assert (p.default_base_branch, p.production_branch) == ("", "")  # the display copy follows the document

    record_branches(repo, "trunk", "live")
    r = staff.put("/api/v1/projects/app/setup/team-config/", TEAM, format="json")
    assert r.json()["stack_branches"] == {"base": "trunk", "production": "live", "error": ""}
    assert staff.get("/api/v1/projects/app/setup/").json()["team_config"]["stack_branches"]["base"] == "trunk"
    p.refresh_from_db()
    assert (p.default_base_branch, p.production_branch) == ("trunk", "live")


# --- the secrets -------------------------------------------------------------------------------


@pytest.mark.django_db
def test_secrets_are_write_only_private_and_keep_the_other_keys(repo, staff, template):
    Project.objects.create(slug="app", name="App", repo_path=str(repo))
    assert APIClient().post("/api/v1/projects/app/setup/secrets/", {"GITHUB_PAT_TOKEN": SECRET}, format="json").status_code == 403

    r = staff.post("/api/v1/projects/app/setup/secrets/", {"JIRA_EXECUTOR_TOKEN": SECRET, "GITHUB_PAT_TOKEN": ""}, format="json")
    assert r.status_code == 200, r.content
    assert SECRET not in r.content.decode()
    states = {k["key"]: k["state"] for k in r.json()["keys"]}
    assert states["JIRA_EXECUTOR_TOKEN"] == "set"
    assert states["GITHUB_PAT_TOKEN"] == states["WORKTREES_DIR"] == "placeholder"  # still the template's
    assert states["JIRA_REVIEWER_TOKEN"] == "unset"
    assert r.json()["private"] is True and r.json()["ignored"] is True and r.json()["tracked"] is False
    local = repo / ".jst" / "jira-sdlc-tools.local.env"
    assert stat.S_IMODE(os.stat(local).st_mode) == 0o600
    assert local.read_text().startswith("# where worktrees go\n")  # from the template, comments kept
    assert (repo / ".jst" / ".gitignore").read_text() == "jira-sdlc-tools.local.env\n"

    staff.post("/api/v1/projects/app/setup/secrets/", {"WORKTREES_DIR": "/srv/wt"}, format="json")
    assert f"JIRA_EXECUTOR_TOKEN={SECRET}\n" in local.read_text()  # writing one key keeps the others
    event = Event.objects.filter(type="project.secrets_written").last()
    assert event.payload["keys"] == ["WORKTREES_DIR"]
    assert all(SECRET not in json.dumps(e.payload) for e in Event.objects.all())

    setup = staff.get("/api/v1/projects/app/setup/").content.decode()
    assert SECRET not in setup and "/srv/wt" not in setup


COMMENTED_TEMPLATE = ("# where worktrees go\nWORKTREES_DIR=/home/you/src/myapp-worktrees\n"
                      "# the PAT\n# GITHUB_PAT_TOKEN=\"XXXXXXXXXXXXXXXXXX\"\n# JIRA_ACCOUNT_URL=your-site.atlassian.net\n"
                      "# the executor\n# JIRA_EXECUTOR_EMAIL=executor@example.com\n"
                      "# JIRA_EXECUTOR_TOKEN=your-executor-api-token-value\n")


def test_a_commented_out_keys_placeholder_is_read_from_its_comment():
    """JSW-71: the template ships the credential group commented out; the app still knows each placeholder."""
    t = COMMENTED_TEMPLATE
    assert jst_config.get_value(t, "GITHUB_PAT_TOKEN") is None  # no line sets it: the profile is the source
    assert jst_config.template_placeholder(t, "GITHUB_PAT_TOKEN") == '"XXXXXXXXXXXXXXXXXX"'
    assert jst_config.template_placeholder(t, "WORKTREES_DIR") == "/home/you/src/myapp-worktrees"
    assert jst_config.template_placeholder(t, "JIRA_REVIEWER_TOKEN") is None
    # a set line wins over a comment
    assert jst_config.template_placeholder(t + "GITHUB_PAT_TOKEN=abc\n", "GITHUB_PAT_TOKEN") == "abc"


@pytest.mark.django_db
def test_an_old_placeholder_reads_placeholder_and_a_write_uncomments_the_templates_line(repo, staff, template):
    template.write_text(COMMENTED_TEMPLATE)
    Project.objects.create(slug="app", name="App", repo_path=str(repo))
    r = staff.post("/api/v1/projects/app/setup/secrets/", {"WORKTREES_DIR": "/srv/wt"}, format="json")
    local = repo / ".jst" / "jira-sdlc-tools.local.env"
    assert local.read_text() == COMMENTED_TEMPLATE.replace("/home/you/src/myapp-worktrees", "/srv/wt")
    assert r.json()["credential_group"] == "none"

    # A local env made from an older template still holds its placeholders, quoted or not: placeholder, not set.
    local.write_text('WORKTREES_DIR=/srv/wt\nGITHUB_PAT_TOKEN=XXXXXXXXXXXXXXXXXX\n'
                     "JIRA_EXECUTOR_EMAIL='executor@example.com'\nJIRA_ACCOUNT_URL=your-site.atlassian.net\n")
    states = {k["key"]: k["state"] for k in staff.get("/api/v1/projects/app/setup/").json()["secrets"]["keys"]}
    assert states["GITHUB_PAT_TOKEN"] == states["JIRA_EXECUTOR_EMAIL"] == states["JIRA_ACCOUNT_URL"] == "placeholder"
    assert states["WORKTREES_DIR"] == "set"

    # A first write of a credential takes the place of its commented line, under the comment explaining it.
    local.unlink()
    staff.post("/api/v1/projects/app/setup/secrets/", {"JIRA_EXECUTOR_TOKEN": SECRET}, format="json")
    text = local.read_text()
    assert f"# JIRA_EXECUTOR_EMAIL=executor@example.com\nJIRA_EXECUTOR_TOKEN={SECRET}\n" in text
    assert jst_config.get_value(text, "GITHUB_PAT_TOKEN") is None  # the others stay commented out


@pytest.mark.django_db
def test_secrets_refusals_never_echo_the_value(repo, staff, template):
    Project.objects.create(slug="app", name="App", repo_path=str(repo))
    r = staff.post("/api/v1/projects/app/setup/secrets/", {"WORKTREES_DIR": "rel/" + SECRET, "NOPE": "x"}, format="json")
    assert r.status_code == 400 and SECRET not in r.content.decode()
    r = staff.post("/api/v1/projects/app/setup/secrets/", {"WORKTREES_DIR": "rel/" + SECRET}, format="json")
    assert r.json()["fields"] == {"WORKTREES_DIR": "must be an absolute path"} and SECRET not in r.content.decode()
    assert staff.post("/api/v1/projects/app/setup/secrets/", {"GITHUB_PAT_TOKEN": "  "}, format="json").status_code == 400

    # a tracked local file is never written into
    (repo / ".jst").mkdir()
    (repo / ".jst" / "jira-sdlc-tools.local.env").write_text("X=1\n")
    _git(repo, "add", "-f", ".jst/jira-sdlc-tools.local.env")
    r = staff.post("/api/v1/projects/app/setup/secrets/", {"GITHUB_PAT_TOKEN": SECRET}, format="json")
    assert r.status_code == 400 and "tracked" in r.json()["error"]
    assert (repo / ".jst" / "jira-sdlc-tools.local.env").read_text() == "X=1\n"


# --- statuscheck -------------------------------------------------------------------------------

REPORT = """## jira-sdlc statuscheck — no issue key

| check | status | detail |
|---|---|---|
| jst_dir | OK | /x/.jst |
| git_repo | OK | root: /x |
| platform | INFO | os=linux |
| branch | INFO | development (base branch) |
| gh_auth | FAIL | GET /user with GITHUB_PAT_TOKEN failed: 401 |
| member_repo[lib] | WARN | skipped |
| env_config | OK | PROJECT-KEY=APP |
| jira_auth | {auth} | {role} authenticated |
| jira_project | OK | project APP reachable |
| jira_account_url | INFO | JIRA_ACCOUNT_URL=site.atlassian.net (browse links: https://<JIRA_ACCOUNT_URL>/browse/<KEY>) |
| shiny_new_row | INFO | — |

Remedies for FAIL rows (relay these to the user — don't self-repair):
- `gh_auth`: set GITHUB_PAT_TOKEN, then {rerun}.
"""


def _fake_plugin(tmp_path, settings, *, gh_sh=True):
    plugin = tmp_path / "plugin"
    plugin.mkdir()
    script = plugin / "statuscheck.sh"
    report = tmp_path / "report.md"
    report.write_text(REPORT)
    script.write_text(f"""#!/usr/bin/env bash
role="$2"; auth=OK; [ "$role" = reviewer ] && auth=FAIL
echo "$PWD $role" >> {tmp_path}/calls.log
sed -e "s/{{auth}}/$auth/" -e "s/{{role}}/$role/" -e "s/{{rerun}}/$STATUSCHECK_RERUN/" {report}
[ "$auth" = OK ] || exit 1; exit 1
""")
    if gh_sh:
        (plugin / "gh.sh").write_text("")
    settings.JSW_STATUSCHECK_SH = script
    return plugin


def test_parse_output_reads_rows_and_attaches_remedies_to_fail_rows():
    report = parse_output(REPORT.replace("{auth}", "OK").replace("{role}", "executor").replace("{rerun}", "again"))
    assert report["title"] == "jira-sdlc statuscheck — no issue key"
    rows = {r["name"]: r for r in report["rows"]}
    assert rows["gh_auth"]["remedy"] == "set GITHUB_PAT_TOKEN, then again."
    assert rows["jst_dir"]["remedy"] == "" and rows["shiny_new_row"]["detail"] == ""
    assert rows["member_repo[lib]"]["status"] == "WARN"


@pytest.mark.django_db
def test_a_check_runs_every_role_in_the_checkout_and_groups_the_rows(tmp_path, settings, repo):
    _fake_plugin(tmp_path, settings)
    p = Project.objects.create(slug="app", name="App", repo_path=str(repo))
    check, created = queue_check(p, by="s")
    assert created and queue_check(p, by="s") == (check, False)  # one at a time
    assert run_check(check.pk) == {"status": "done", "fail_rows": 4}  # gh_auth ×3, reviewer's jira_auth
    assert run_check(check.pk) == {"skipped": True}
    calls = (tmp_path / "calls.log").read_text().splitlines()
    assert calls == [f"{repo} executor", f"{repo} assigner", f"{repo} reviewer"]
    check.refresh_from_db()
    p.refresh_from_db()
    assert p.jira_url == "site.atlassian.net"  # learned from the row, not the file
    sections = {s["id"]: s for s in checklist(check.results)}
    assert [r["name"] for r in sections["tooling"]["rows"]] == ["jst_dir", "platform"]
    assert sections["github"]["state"] == "fail"
    assert [r["name"] for r in sections["github"]["rows"]] == ["git_repo", "gh_auth", "member_repo[lib]"]
    jira = [(r["name"], r["role"], r["status"]) for r in sections["jira"]["rows"]]
    assert ("jira_auth", "reviewer", "FAIL") in jira and ("jira_auth", "executor", "OK") in jira
    assert jira[0] == ("env_config", None, "OK") and len(jira) == 2 + 3 * 2
    assert sections["healthcheck"]["state"] == "fail" and len(sections["healthcheck"]["rows"]) == 3
    assert [r["name"] for r in sections["issue"]["rows"]] == ["branch"]
    assert [r["name"] for r in sections["other"]["rows"]] == ["shiny_new_row"]
    gh = next(r for r in sections["github"]["rows"] if r["name"] == "gh_auth")
    assert gh["remedy"].endswith("run the checks again from the Setup tab.")
    assert list(Event.objects.values_list("type", flat=True)) == ["statuscheck.queued", "statuscheck.started", "statuscheck.finished"]


@pytest.mark.django_db
def test_a_check_fetches_the_base_first_and_says_how_far_the_checkout_is_behind(tmp_path, settings, repo, no_fetch):
    _fake_plugin(tmp_path, settings)
    record_branches(repo)  # development (JSW-148)
    p = Project.objects.create(slug="app", name="App", repo_path=str(repo))
    check, _ = queue_check(p, by="s")
    assert check_payload(check)["base_sync"] is None  # origin/development never fetched
    run_check(check.pk)
    assert no_fetch == ["app"]

    # origin has two commits the checkout hasn't pulled (a merged PR), the checkout one of its own
    _git(repo, "update-ref", "refs/remotes/origin/development", "development")
    _git(repo, "checkout", "-q", "development")
    for n in ("a", "b"):
        _git(repo, "-c", "user.name=T", "-c", "user.email=t@x", "commit", "-q", "--allow-empty", "-m", n)
    _git(repo, "update-ref", "refs/remotes/origin/development", "development")
    _git(repo, "reset", "-q", "--hard", "HEAD~2")
    _git(repo, "-c", "user.name=T", "-c", "user.email=t@x", "commit", "-q", "--allow-empty", "-m", "local")
    check.refresh_from_db()
    assert check_payload(check)["base_sync"] == {"base": "development", "ahead": 1, "behind": 2}

    # the document's base, as it is now; none recorded is no base, not the row's or a default (JSW-148)
    record_branches(repo, "trunk", "main")
    assert base_branch(p) == "trunk"
    (repo / "stack.d" / "stack.conf").unlink()
    p.default_base_branch = "development"
    assert base_branch(p) == "" and check_payload(check)["base_sync"] is None


def test_fetch_base_fetches_only_origins_base_into_its_remote_ref(tmp_path, monkeypatch):
    from core import statuscheck
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    _git(upstream, "init", "-q", "-b", "development")
    _git(upstream, "-c", "user.name=T", "-c", "user.email=t@x", "commit", "-q", "--allow-empty", "-m", "merged")
    _git(upstream, "branch", "other")
    clone = tmp_path / "clone"
    _git(tmp_path, "init", "-q", "-b", "development", str(clone))
    _git(clone, "remote", "add", "origin", str(upstream))
    record_branches(clone)  # development (JSW-148)
    p = Project(slug="c", name="C", repo_path=str(clone))
    monkeypatch.undo()  # the real fetch_base, against a local "origin"
    statuscheck.fetch_base(p)
    refs = subprocess.run(["git", "-C", str(clone), "for-each-ref", "--format=%(refname)"], capture_output=True, text=True).stdout.split()
    assert refs == ["refs/remotes/origin/development"]


@pytest.mark.django_db
def test_a_plugin_before_jst_331_is_refused_and_a_stale_check_is_replaced(tmp_path, settings, repo):
    _fake_plugin(tmp_path, settings, gh_sh=False)
    p = Project.objects.create(slug="app", name="App", repo_path=str(repo))
    check, _ = queue_check(p, by="s")
    assert run_check(check.pk)["status"] == "failed"
    check.refresh_from_db()
    assert "JST-331" in check.error and not (tmp_path / "calls.log").exists()

    stuck, _ = queue_check(p, by="s")
    StatusCheck.objects.filter(pk=stuck.pk).update(created=timezone.now() - timedelta(hours=1))
    fresh, created = queue_check(p, by="s")
    stuck.refresh_from_db()
    assert created and fresh.pk != stuck.pk and stuck.status == "failed" and "Dagster" in stuck.error


@pytest.mark.django_db
def test_setup_api_shows_the_latest_check_and_staff_queues_one(tmp_path, settings, repo, staff, template):
    _fake_plugin(tmp_path, settings)
    Project.objects.create(slug="app", name="App", repo_path=str(repo), jira_key="APP")
    setup = APIClient().get("/api/v1/projects/app/setup/").json()
    assert setup["check"] is None and setup["plugin_problem"] is None and setup["jst_present"] is False
    assert setup["team_config"]["exists"] is False and setup["team_config"]["values"]["PROJECT_KEY"] == "APP"
    assert setup["secrets"]["exists"] is False

    assert APIClient().post("/api/v1/projects/app/setup/check/").status_code == 403
    r = staff.post("/api/v1/projects/app/setup/check/")
    assert r.status_code == 201 and r.json()["status"] == "queued"
    assert staff.post("/api/v1/projects/app/setup/check/").status_code == 200  # the same one
    run_check(r.json()["id"])
    check = APIClient().get("/api/v1/projects/app/setup/check/").json()
    assert check["status"] == "done" and [s["id"] for s in check["sections"]][:4] == ["tooling", "github", "jira", "healthcheck"]
