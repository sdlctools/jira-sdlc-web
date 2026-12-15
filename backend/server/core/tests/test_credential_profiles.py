"""Credential profiles (JSW-37): the Profiles page's API, the Setup tab's credentials step, the credentials row."""

import json
import os
import stat
import subprocess
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from core import credential_profiles, jst_config
from core.models import Event, Project, StatusCheck
from core.statuscheck import credential_source

SECRET = "ATATT3x-very-secret-token-value"
PAT = "github_pat_very-secret-value"
KEYS = jst_config.CREDENTIAL_KEYS


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _group(tag: str) -> dict:
    return {k: (f"{tag}-{k.lower()}@example.com" if k.endswith("_EMAIL") else f"{tag}-{k}-{SECRET}") for k in KEYS}


@pytest.fixture(autouse=True)
def config_home(tmp_path, monkeypatch):
    """A scratch <config>: never the machine's real ~/.config/jira-sdlc."""
    home = tmp_path / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    return home / "jira-sdlc"


@pytest.fixture(autouse=True)
def no_fetch(monkeypatch):
    monkeypatch.setattr("core.statuscheck.fetch_base", lambda project: None)


@pytest.fixture
def template(tmp_path, settings):
    local = tmp_path / "local.env.example"
    local.write_text("# where worktrees go\nWORKTREES_DIR=/home/you/src/myapp-worktrees\n"
                     'GITHUB_PAT_TOKEN="XXXXXXXXXXXXXXXXXX"\n'
                     "JIRA_EXECUTOR_EMAIL=executor@example.com\nJIRA_EXECUTOR_TOKEN=your-executor-api-token-value\n")
    settings.JSW_LOCAL_ENV_TEMPLATE = local
    profile = tmp_path / "profile.env.example"
    profile.write_text("# a profile\nPROFILE_GITHUB_OWNERS=your-org\nGITHUB_PAT_TOKEN=XXXXXXXXXXXXXXXXXX\n"
                       "JIRA_EXECUTOR_TOKEN=your-executor-api-token-value\n")
    settings.JSW_PROFILE_TEMPLATE = profile
    return local


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "my-app"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    (r / "README.md").write_text("# My App\n")
    _git(r, "add", ".")
    _git(r, "-c", "user.name=T", "-c", "user.email=t@x", "commit", "-q", "-m", "first")
    _git(r, "remote", "add", "origin", "git@github.com:Acme/my-app.git")
    return r


@pytest.fixture
def staff():
    User.objects.create_user("s", password="pw-long-enough-1", is_staff=True)
    api = APIClient(enforce_csrf_checks=True)
    api.get("/api/v1/auth/session/")
    r = api.post("/api/v1/auth/login/", {"username": "s", "password": "pw-long-enough-1"}, format="json",
                 HTTP_X_CSRFTOKEN=api.cookies["jsw_csrftoken"].value)
    assert r.status_code == 200
    api.credentials(HTTP_X_CSRFTOKEN=api.cookies["jsw_csrftoken"].value)
    return api


def _no_secret(*texts):
    for text in texts:
        assert SECRET not in text and PAT not in text


# --- the Profiles page's API ------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_profile_is_created_private_and_listed_without_a_value(staff, config_home, template):
    body = {"name": "acme", **_group("a"), "PROFILE_GITHUB_OWNERS": "Acme, globex"}
    assert APIClient().post("/api/v1/credential-profiles/", body, format="json").status_code == 403
    assert APIClient().get("/api/v1/credential-profiles/").status_code == 403

    r = staff.post("/api/v1/credential-profiles/", body, format="json")
    assert r.status_code == 201, r.content
    path = config_home / "profiles" / "acme.env"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    text = path.read_text()
    assert text.startswith("# a profile\n")  # from the plugin's template, comments kept
    assert jst_config.get_value(text, "JIRA_EXECUTOR_TOKEN") == f"a-JIRA_EXECUTOR_TOKEN-{SECRET}"
    assert jst_config.get_value(text, "PROFILE_GITHUB_OWNERS") == "acme globex"

    listing = staff.get("/api/v1/credential-profiles/")
    _no_secret(r.content.decode(), listing.content.decode())
    profile = listing.json()["profiles"][0]
    assert profile["name"] == "acme" and profile["owners"] == ["acme", "globex"] and profile["private"]
    assert {k["state"] for k in profile["keys"]} == {"set"} and profile["complete"] is True

    again = staff.post("/api/v1/credential-profiles/", body, format="json")
    assert again.status_code == 400 and again.json()["fields"] == {"name": "exists"}


@pytest.mark.django_db
def test_a_profile_needs_all_seven_keys_and_owners_and_refusals_never_echo_a_value(staff, config_home, template):
    partial = {"name": "acme", "GITHUB_PAT_TOKEN": PAT, "JIRA_EXECUTOR_EMAIL": "e@x.example"}
    r = staff.post("/api/v1/credential-profiles/", partial, format="json")
    assert r.status_code == 400 and set(r.json()["fields"]) == set(KEYS) - set(partial) | {"PROFILE_GITHUB_OWNERS"}
    r = staff.post("/api/v1/credential-profiles/", {"name": "../x", **_group("a"), "PROFILE_GITHUB_OWNERS": "acme"}, format="json")
    assert r.status_code == 400 and "name" in r.json()["fields"]
    bad = {"name": "acme", **_group("a"), "GITHUB_PAT_TOKEN": f"two {PAT}", "PROFILE_GITHUB_OWNERS": "acme"}
    r = staff.post("/api/v1/credential-profiles/", bad, format="json")
    assert r.json()["fields"] == {"GITHUB_PAT_TOKEN": "a token has no spaces"}
    _no_secret(r.content.decode())
    assert not (config_home / "profiles" / "acme.env").exists()


@pytest.mark.django_db
def test_replacing_a_token_keeps_the_rest_and_reruns_the_users_checks(staff, config_home, template, repo, tmp_path):
    staff.post("/api/v1/credential-profiles/", {"name": "acme", **_group("a"), "PROFILE_GITHUB_OWNERS": "acme"}, format="json")
    user = Project.objects.create(slug="app", name="App", repo_path=str(repo))
    jst_config.set_team_value(str(repo), "JST_CREDENTIALS", "acme")
    other = tmp_path / "other"
    other.mkdir()
    Project.objects.create(slug="other", name="Other", repo_path=str(other))

    r = staff.patch("/api/v1/credential-profiles/acme/", {"GITHUB_PAT_TOKEN": PAT}, format="json")
    assert r.status_code == 200, r.content
    _no_secret(r.content.decode())
    assert r.json()["checks_queued"] == ["app"]
    assert r.json()["projects"] == [{"slug": "app", "name": "App", "seen": "team-file"}]
    text = (config_home / "profiles" / "acme.env").read_text()
    assert jst_config.get_value(text, "GITHUB_PAT_TOKEN") == PAT
    assert jst_config.get_value(text, "JIRA_EXECUTOR_TOKEN") == f"a-JIRA_EXECUTOR_TOKEN-{SECRET}"
    assert StatusCheck.objects.filter(project=user, status="queued").count() == 1
    event = Event.objects.get(type="project.credential_profile_changed")
    assert event.payload == {"profile": "acme", "keys": ["GITHUB_PAT_TOKEN"], "by": "s"}
    assert all(SECRET not in json.dumps(e.payload) and PAT not in json.dumps(e.payload) for e in Event.objects.all())

    assert staff.patch("/api/v1/credential-profiles/nosuch/", {"GITHUB_PAT_TOKEN": PAT}, format="json").status_code == 404
    assert staff.patch("/api/v1/credential-profiles/acme/", {"name": "b"}, format="json").status_code == 400


@pytest.mark.django_db
def test_a_project_checked_on_a_profile_is_its_user_whatever_its_team_file_says(staff, config_home, template, repo):
    staff.post("/api/v1/credential-profiles/", {"name": "acme", **_group("a"), "PROFILE_GITHUB_OWNERS": "acme"}, format="json")
    p = Project.objects.create(slug="app", name="App", repo_path=str(repo))
    row = "| credentials | OK | profile acme (~/.config/jira-sdlc/profiles/acme.env) · via the machine default (~/.config/jira-sdlc/default) · owners match (acme) |"
    StatusCheck.objects.create(project=p, status="done", results={"executor": {"rows": [
        {"name": "credentials", "status": "OK", "detail": row.split(" | ")[2], "remedy": ""}]}})
    assert credential_profiles.projects_using("acme") == [{"slug": "app", "name": "App", "seen": "check"}]


# --- the credentials row ------------------------------------------------------------------------------


def _results(status, detail, remedy=""):
    return {"executor": {"rows": [{"name": "credentials", "status": status, "detail": detail, "remedy": remedy}]}}


def test_the_credentials_row_says_the_source_and_never_more():
    assert credential_source(_results("OK", "project .jst/ (.jst/jira-sdlc-tools.local.env)"))["source"] == "project"
    profile = credential_source(_results(
        "OK", "profile acme (~/.config/jira-sdlc/profiles/acme.env) · via JST_CREDENTIALS in .jst/jira-sdlc-tools.env · owners match (acme globex)"))
    assert profile == {"source": "profile", "profile": "acme", "path": "~/.config/jira-sdlc/profiles/acme.env",
                       "via": "JST_CREDENTIALS in .jst/jira-sdlc-tools.env", "owners": ["acme", "globex"],
                       "detail": profile["detail"]}
    mismatch = credential_source(_results(
        "FAIL", "profile 'acme' (JST_CREDENTIALS in .jst/jira-sdlc-tools.env) is for GitHub owner(s) acme, but this project's remotes are owned by globex (not covered: globex)",
        "name a profile …"))
    assert mismatch["source"] == "error" and mismatch["profile"] == "acme" and mismatch["remedy"] == "name a profile …"
    loose = credential_source(_results("FAIL", "profile ~/.config/jira-sdlc/profiles/loose.env is open to group or others (mode 644) — refused"))
    assert loose["profile"] == "loose"
    assert credential_source({"executor": {"rows": [{"name": "jst_dir", "status": "OK", "detail": "x"}]}}) is None


# --- the Setup tab's credentials step ------------------------------------------------------------------


@pytest.mark.django_db
def test_using_a_profile_names_it_in_the_team_file_and_takes_the_group_out_of_the_local_file(staff, config_home, template, repo):
    staff.post("/api/v1/credential-profiles/", {"name": "acme", **_group("a"), "PROFILE_GITHUB_OWNERS": "acme"}, format="json")
    Project.objects.create(slug="app", name="App", repo_path=str(repo))
    staff.post("/api/v1/projects/app/setup/secrets/", {"WORKTREES_DIR": "/srv/wt", **_group("own")}, format="json")
    local = repo / ".jst" / "jira-sdlc-tools.local.env"
    assert jst_config.local_env_state(str(repo))["credential_group"] == "all"

    setup = staff.get("/api/v1/projects/app/setup/").json()
    assert setup["credential_offers"] == [{"name": "acme", "owners": ["acme"], "default": False, "private": True}]

    r = staff.post("/api/v1/projects/app/setup/credentials/", {"profile": "acme"}, format="json")
    assert r.status_code == 200, r.content
    _no_secret(r.content.decode())
    team = (repo / ".jst" / "jira-sdlc-tools.env").read_text()
    assert jst_config.get_value(team, "JST_CREDENTIALS") == "acme"
    text = local.read_text()
    assert all(jst_config.get_value(text, k) is None for k in KEYS) and jst_config.get_value(text, "WORKTREES_DIR") == "/srv/wt"
    assert stat.S_IMODE(os.stat(local).st_mode) == 0o600
    assert r.json()["secrets"]["credential_group"] == "none"
    event = Event.objects.get(type="project.credentials_source_set")
    assert event.payload["profile"] == "acme" and sorted(event.payload["removed_keys"]) == sorted(KEYS)
    assert StatusCheck.objects.filter(project__slug="app", status="queued").exists()

    assert staff.post("/api/v1/projects/app/setup/credentials/", {"profile": "nosuch"}, format="json").status_code == 400
    r = staff.post("/api/v1/projects/app/setup/credentials/", {"profile": None}, format="json")
    assert jst_config.get_value((repo / ".jst" / "jira-sdlc-tools.env").read_text(), "JST_CREDENTIALS") is None


@pytest.mark.django_db
def test_a_new_local_file_without_credentials_leaves_the_templates_placeholders_out(staff, template, repo):
    Project.objects.create(slug="app", name="App", repo_path=str(repo))
    staff.post("/api/v1/projects/app/setup/secrets/", {"WORKTREES_DIR": "/srv/wt"}, format="json")
    text = (repo / ".jst" / "jira-sdlc-tools.local.env").read_text()
    assert text.startswith("# where worktrees go\n")
    assert all(jst_config.get_value(text, k) is None for k in KEYS)  # a placeholder would make it the source


@pytest.mark.django_db
def test_the_team_form_keeps_the_optional_keys_it_was_not_sent_and_checks_them(staff, repo):
    p = Project.objects.create(slug="app", name="App", repo_path=str(repo))
    _git(repo, "branch", "development")
    body = {"PROJECT_KEY": "APP", "DEFAULT_BASE_BRANCH": "development", "PRODUCTION_BRANCH": "main",
            "STATUS_TODO": "To Do", "STATUS_IN_PROGRESS": "In Progress", "STATUS_IN_REVIEW": "In Review",
            "STATUS_DONE": "Done", "JST_MEMBERS": []}
    r = staff.put("/api/v1/projects/app/setup/team-config/", {**body, "JIRA_ACCOUNT_URL": "https://site.atlassian.net/",
                                                            "JST_CREDENTIALS": "acme"}, format="json")
    assert r.status_code == 200, r.content
    staff.put("/api/v1/projects/app/setup/team-config/", body, format="json")  # an older form: keeps them
    team = (repo / ".jst" / "jira-sdlc-tools.env").read_text()
    assert jst_config.get_value(team, "JIRA_ACCOUNT_URL") == "site.atlassian.net"
    assert jst_config.get_value(team, "JST_CREDENTIALS") == "acme"
    p.refresh_from_db()
    assert p.jira_url == "site.atlassian.net"
    r = staff.put("/api/v1/projects/app/setup/team-config/", {**body, "JST_CREDENTIALS": "a/b"}, format="json")
    assert r.status_code == 400 and "JST_CREDENTIALS" in r.json()["fields"]


@pytest.mark.django_db
def test_an_instance_writes_no_profile_outside_its_own_home(staff, settings, template, config_home):
    settings.JSW_INSTANCE = "7"
    settings.JSW_INSTANCE_HOME = str(Path(config_home).parent.parent / "instance-home")
    r = staff.post("/api/v1/credential-profiles/", {"name": "acme", **_group("a"), "PROFILE_GITHUB_OWNERS": "acme"}, format="json")
    assert r.status_code == 403 and r.json()["reason"] == "instance"
    assert not (config_home / "profiles").exists()


# --- the plugin reads what the app writes -----------------------------------------------------------------


@pytest.mark.django_db
def test_the_plugins_gh_sh_runs_on_a_profile_the_app_wrote(staff, config_home, template, repo, tmp_path, monkeypatch):
    """The contract (the plugin's contracts/credential-profile.txt): the profile file is the app's write path, the plugin's reader its reader."""
    gh_sh = Path(django_settings.JSW_PLUGIN_ROOT) / "skills/_shared/scripts/posix/gh.sh"
    if not (gh_sh.parent / "_jst_config.sh").is_file():
        pytest.skip("the plugin at JSW_PLUGIN_ROOT predates credential profiles (JSW-37)")
    staff.post("/api/v1/credential-profiles/", {"name": "acme", **_group("a"), "GITHUB_PAT_TOKEN": PAT,
                                                "PROFILE_GITHUB_OWNERS": "acme"}, format="json")
    Project.objects.create(slug="app", name="App", repo_path=str(repo))
    staff.post("/api/v1/projects/app/setup/credentials/", {"profile": "acme"}, format="json")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "gh"
    fake.write_text(f'#!/usr/bin/env bash\n[ "$GH_TOKEN" = "{PAT}" ] && echo profile-token || echo other\n')
    fake.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    out = subprocess.run(["bash", str(gh_sh), "api", "user"], cwd=repo, env=env, capture_output=True, text=True)
    assert out.stdout.strip() == "profile-token", out.stderr


@pytest.mark.django_db
@pytest.mark.parametrize("profiles", [1, 4])
def test_the_listings_queries_dont_grow_with_its_profiles_or_projects(staff, config_home, template, tmp_path, profiles):
    """JSW-68: measured (review 02 left it unmeasured). Each profile read every project's latest check (a query per
    profile and project); the listing reads them once."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    for i in range(profiles):
        staff.post("/api/v1/credential-profiles/", {"name": f"p{i}", **_group(f"t{i}"), "PROFILE_GITHUB_OWNERS": "acme"},
                   format="json")
    for i in range(3):
        project = Project.objects.create(slug=f"app{i}", name=f"App {i}", repo_path=str(tmp_path / f"none-{i}"))
        row = "profile p0 (~/.config/jira-sdlc/profiles/p0.env) · via the machine default · owners match (acme)"
        for _ in range(2):  # an older check and the latest: the latest is read
            StatusCheck.objects.create(project=project, status="done", results={"executor": {"rows": [
                {"name": "credentials", "status": "OK", "detail": row, "remedy": ""}]}})
    with CaptureQueriesContext(connection) as seen:
        listing = staff.get("/api/v1/credential-profiles/")
    assert listing.status_code == 200
    assert [p["slug"] for p in listing.json()["profiles"][0]["projects"]] == ["app0", "app1", "app2"]
    assert all(p["projects"] == [] for p in listing.json()["profiles"][1:])
    assert len(seen.captured_queries) == 4
