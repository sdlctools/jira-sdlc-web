import subprocess

import pytest

from core.git_sync import GitError, sync_project_git
from core.models import Event, Project


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "-c", "user.name=T", "-c", "user.email=t@x", "commit", "-q", "--allow-empty", "-m", "first")
    _git(r, "tag", "v0.1.0")
    _git(r, "-c", "user.name=T", "-c", "user.email=t@x", "commit", "-q", "--allow-empty", "-m", "DEM-1 second")
    _git(r, "branch", "development")
    _git(r, "worktree", "add", "-q", str(tmp_path / "wt"), "-b", "feature/DEM-1-x")
    return r


@pytest.mark.django_db
def test_sync_replaces_git_facts(repo):
    p = Project.objects.create(slug="demo", name="Demo", repo_path=str(repo))
    first = sync_project_git(p)
    again = sync_project_git(p)  # converges, no duplicates
    assert first == again == {"commits": 2, "branches": 3, "worktrees": 2}
    p.refresh_from_db()
    assert p.current_branch == "main" and len(p.tip_sha) == 40 and p.commit_count == 2
    newest = p.commits.order_by("-date", "-id").filter(subject="DEM-1 second").get()
    assert len(newest.parents) == 1 and len(newest.parents[0]) == 40
    assert any(r == "tag: v0.1.0" for c in p.commits.all() for r in c.refs)
    assert p.worktrees.filter(branch="feature/DEM-1-x").exists()
    assert Event.objects.filter(type="project.git_synced").count() == 2


@pytest.mark.django_db
def test_sync_refuses_a_non_repo(tmp_path):
    p = Project.objects.create(slug="x", name="X", repo_path=str(tmp_path))
    with pytest.raises(GitError):
        sync_project_git(p)
