"""Read a project's git facts into the read model: commits, branches, worktrees, tip, the
config fields its checkout's ``.jst/jira-sdlc-tools.env`` decides (``jst_config.config_fields``), and
the display copy of its base and production branch and members, from its ``stack.d/stack.conf`` (``stack_branches.cache_fields``,
JSW-148).

Git is the system of record: each sync replaces the project's commits, branches and worktrees
in one transaction. Same collection as the GitHub Web Viewer's import (``git log --all`` with
``%H %P %D %an %aI %s``; ``for-each-ref refs/heads``; ``worktree list --porcelain``), in
Python. Read-only on the repository: no fetch, nothing written.
"""

import subprocess
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from . import jst_config, stack_branches
from .events import emit
from .models import Branch, Commit, Project, Worktree

FS, RS = "\x1f", "\x1e"
LOG_FORMAT = f"%H{FS}%P{FS}%D{FS}%an{FS}%aI{FS}%s{RS}"
TIMEOUT_S = 120


class GitError(Exception):
    pass


def git(repo: str, *args: str) -> str:
    try:
        out = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=TIMEOUT_S,
                             check=True)
    except subprocess.CalledProcessError as exc:
        raise GitError(f"git {' '.join(args[:2])}: {exc.stderr.strip()[:300]}") from exc
    return out.stdout


def read_commits(repo: str) -> list[dict]:
    out = git(repo, "log", "--all", "--topo-order", f"--pretty=format:{LOG_FORMAT}")
    commits = []
    for rec in out.split(RS):
        rec = rec.lstrip("\n")
        if not rec.strip():
            continue
        sha, parents, refs, author, date, subject = (rec.split(FS) + [""] * 6)[:6]
        commits.append({
            "sha": sha,
            "parents": [p for p in parents.split(" ") if p],
            "refs": [r for r in refs.split(", ") if r],
            "author": author,
            "date": date,
            "subject": subject,
        })
    return commits


def read_worktrees(repo: str) -> list[dict]:
    trees, cur = [], None
    for line in git(repo, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            cur = {"path": line[9:], "head": "", "branch": "", "locked": False, "prunable": False}
            trees.append(cur)
        elif cur is None:
            continue
        elif line.startswith("HEAD "):
            cur["head"] = line[5:]
        elif line.startswith("branch "):
            cur["branch"] = line[7:].removeprefix("refs/heads/")
        elif line.startswith("locked"):
            cur["locked"] = True
        elif line.startswith("prunable"):
            cur["prunable"] = True
    return trees


def read_repo(repo: str) -> dict:
    if not Path(repo, ".git").exists():
        raise GitError(f"not a git checkout: {repo}")
    branches = sorted(b for b in git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines() if b)
    remote = ""
    try:
        remote = git(repo, "remote", "get-url", "origin").strip()
    except GitError:
        pass
    tip = ""
    try:
        tip = git(repo, "rev-parse", "HEAD").strip()
    except GitError:
        pass
    return {
        "commits": read_commits(repo),
        "branches": branches,
        "worktrees": read_worktrees(repo),
        "remote": remote,
        "current_branch": git(repo, "branch", "--show-current").strip(),
        "tip_sha": tip,
    }


def sync_project_git(project: Project) -> dict:
    """Read the repository (outside any transaction), then replace the rows in one."""
    facts = read_repo(project.repo_path)
    config = {**jst_config.config_fields(jst_config.read_team_config(project.repo_path)),
              **stack_branches.cache_fields(project.repo_path)}
    with transaction.atomic():
        Commit.objects.filter(project=project).delete()
        Branch.objects.filter(project=project).delete()
        Worktree.objects.filter(project=project).delete()
        Commit.objects.bulk_create((Commit(project=project, **c) for c in facts["commits"]), batch_size=1000)
        Branch.objects.bulk_create(Branch(project=project, name=b) for b in facts["branches"])
        Worktree.objects.bulk_create(Worktree(project=project, **w) for w in facts["worktrees"])
        project.remote = facts["remote"]
        project.current_branch = facts["current_branch"]
        project.tip_sha = facts["tip_sha"]
        project.commit_count = len(facts["commits"])
        project.synced_at = timezone.now()
        for field, value in config.items():
            setattr(project, field, value)
        project.save()
        result = {"commits": len(facts["commits"]), "branches": len(facts["branches"]),
                  "worktrees": len(facts["worktrees"])}
        emit("project.git_synced", project, result)
    return result
