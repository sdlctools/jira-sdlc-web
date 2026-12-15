"""A project's releases, read-only (JSW-143, ``core.releases``): each repo's latest plain vX.Y.Z tag, a workspace's
pinned member versions at its latest release, the GitHub pages; on scratch repos, read from local tags only."""

import os
import subprocess

import pytest
from rest_framework.test import APIClient

from core.models import Project
from core.releases import releases

ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
       "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@localhost", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@localhost", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True, env=ENV).stdout.strip()


def commit(path, message):
    git(path, "commit", "-q", "--allow-empty", "-m", message)
    return git(path, "rev-parse", "HEAD")


@pytest.fixture
def workspace(tmp_path):
    """A workspace (its origin on GitHub) with two members checked out: web, released at v0.1.0 then moved on, and
    plugin, released at v0.11.0 and a later v0.12.0 (and a lab prerelease, which never counts)."""
    root = tmp_path / "ws"
    for name in ("web", "plugin"):
        member = root / name
        member.mkdir(parents=True)
        git(member, "init", "-q", "-b", "development")
        git(member, "remote", "add", "origin", f"git@github.com:o/{name}.git")
    web1 = commit(root / "web", "web one")
    git(root / "web", "tag", "-a", "v0.1.0", "-m", "web 0.1.0")
    commit(root / "web", "web two")
    plug1 = commit(root / "plugin", "plugin one")
    git(root / "plugin", "tag", "v0.11.0")
    commit(root / "plugin", "plugin two")
    git(root / "plugin", "tag", "v0.12.0")
    git(root / "plugin", "tag", "v0.13.0-lab.1")
    git(root, "init", "-q", "-b", "development")
    git(root, "remote", "add", "origin", "https://github.com/o/ws.git")
    (root / ".gitmodules").write_text('[submodule "web"]\n\tpath = web\n\turl = ../web.git\n'
                                      '[submodule "jira-sdlc-plugin"]\n\tpath = plugin\n\turl = ../plugin.git\n')
    git(root, "update-index", "--add", "--cacheinfo", f"160000,{web1},web")
    git(root, "update-index", "--add", "--cacheinfo", f"160000,{plug1},plugin")
    git(root, "add", ".gitmodules")
    commit(root, "workspace")
    git(root, "tag", "-a", "v0.1.0", "-m", "release 0.1.0")
    commit(root, "after the release")
    return root


@pytest.mark.django_db
def test_each_repos_latest_release_and_what_the_workspace_pinned(workspace):
    project = Project.objects.create(slug="ws", name="Workspace", repo_path=str(workspace))
    found = releases(project)
    latest = {r["name"]: (r["slug"], r["readable"], (r["latest"] or {}).get("tag"), (r["latest"] or {}).get("url"))
              for r in found["repos"]}
    assert latest == {
        "Workspace": ("o/ws", True, "v0.1.0", "https://github.com/o/ws/releases/tag/v0.1.0"),
        "web": ("o/web", True, "v0.1.0", "https://github.com/o/web/releases/tag/v0.1.0"),
        "plugin": ("o/plugin", True, "v0.12.0", "https://github.com/o/plugin/releases/tag/v0.12.0"),  # not the lab one
    }
    assert [r["name"] for r in found["repos"]] == ["Workspace", "web", "plugin"]  # the root first
    assert found["repos"][0]["latest"]["date"]
    pinned = found["pinned"]
    assert (pinned["tag"], pinned["url"]) == ("v0.1.0", "https://github.com/o/ws/releases/tag/v0.1.0")
    assert [(m["path"], m["version"], m["url"]) for m in pinned["members"]] == [
        ("web", "v0.1.0", "https://github.com/o/web/releases/tag/v0.1.0"),
        ("plugin", "v0.11.0", "https://github.com/o/plugin/releases/tag/v0.11.0"),  # what it pinned, not the latest
    ]


@pytest.mark.django_db
def test_a_pin_no_release_tag_is_on_reads_untagged(workspace):
    other = commit(workspace / "web", "web three")
    git(workspace, "update-index", "--cacheinfo", f"160000,{other},web")
    commit(workspace, "web moves on")
    git(workspace, "tag", "v0.2.0")
    pinned = releases(Project.objects.create(slug="ws", name="Workspace", repo_path=str(workspace)))["pinned"]
    assert (pinned["tag"], pinned["members"][0]["version"], pinned["members"][0]["url"]) == ("v0.2.0", "untagged", "")


@pytest.mark.django_db
def test_a_single_repo_with_no_release_and_one_that_cant_be_read(tmp_path):
    repo = tmp_path / "app"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "development")
    commit(repo, "one")
    found = releases(Project.objects.create(slug="app", name="App", repo_path=str(repo)))
    assert found["pinned"] is None
    assert [(r["readable"], r["latest"], r["slug"], r["releases_url"]) for r in found["repos"]] == [(True, None, "", "")]
    gone = releases(Project.objects.create(slug="gone", name="Gone", repo_path=str(tmp_path / "nowhere")))
    assert [(r["readable"], r["latest"]) for r in gone["repos"]] == [(False, None)]  # unreadable, never "no release"


@pytest.mark.django_db
def test_the_api_serves_them_to_anyone(workspace):
    Project.objects.create(slug="ws", name="Workspace", repo_path=str(workspace))
    answer = APIClient().get("/api/v1/projects/ws/setup/releases/")
    assert answer.status_code == 200
    assert answer.json()["pinned"]["tag"] == "v0.1.0"
