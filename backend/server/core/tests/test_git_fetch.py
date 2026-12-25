"""A fetch that lost only a ref's lock to another fetch is tried again (``core.git_fetch``, item 1018)."""

import re
import subprocess
from pathlib import Path

import pytest

from core import git_fetch
from core.git_fetch import fetch_again, lost_lock
from core.models import Project
from core.statuscheck import fetch_base
from core.tests.stack_doc import record_branches
from core.tests.test_instances import home  # noqa: F401 - fixture

SHA = "2185bcd9c5d244f86e7b2fb99f8ad747b7bfa6fe"
REF = "error: cannot lock ref 'refs/remotes/origin/development': "


@pytest.mark.parametrize("said, lost", [
    (f"{REF}is at {SHA} but expected {SHA[::-1]}\n", True),
    (f"{REF}reference already exists\n", True),
    (f"{REF}Unable to create '/r/.git/refs/remotes/origin/development.lock': File exists.\n\nAnother git process seems "
     "to be running in this repository, or the lock file may be stale\n", True),
    (f"{REF}Unable to create '/r/.git/refs/remotes/origin/development.lock': Permission denied\n", False),
    (f"{REF}'refs/remotes/origin/development/x' exists; cannot create 'refs/remotes/origin/development'\n", False),
    (f"{REF}is at {SHA} but expected {SHA[::-1]}\nfatal: unable to access 'https://x/': timed out\n", False),
    ("fatal: Could not read from remote repository.\n", False), ("", False),
])
def test_only_a_lost_lock_is_one(said, lost):
    assert lost_lock(said) is lost


def test_it_is_tried_a_bounded_number_of_times_and_any_other_failure_once(monkeypatch):
    monkeypatch.setattr(git_fetch.time, "sleep", lambda s: None)
    calls = []

    def fetch(*answers):
        calls.append(1)
        return answers[min(len(calls), len(answers)) - 1]

    lost = f"{REF}is at {SHA} but expected {SHA[::-1]}"
    assert fetch_again(lambda: fetch(lost, ""), str) == "" and len(calls) == 2
    calls.clear()
    assert fetch_again(lambda: fetch(lost), str) == lost and len(calls) == git_fetch.TRIES
    calls.clear()
    assert fetch_again(lambda: fetch("fatal: no", ""), str) == "fatal: no" and len(calls) == 1


@pytest.mark.django_db
def test_the_statuschecks_fetch_survives_another_fetch_of_the_checkout(tmp_path, home, monkeypatch):  # noqa: F811
    """On real git: the checkout's reference-transaction hook runs another fetch right before this one locks its ref."""
    monkeypatch.setattr(git_fetch, "WAIT_S", 0)

    def git(cwd, *args) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-C", str(cwd), *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    origin, work, checkout = tmp_path / "o.git", tmp_path / "w", tmp_path / "c"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "development", str(origin)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "development", str(work)], check=True)
    git(work, "commit", "-q", "--allow-empty", "-m", "0")
    git(work, "remote", "add", "origin", str(origin))
    git(work, "push", "-q", "origin", "development")
    subprocess.run(["git", "clone", "-q", str(origin), str(checkout)], check=True)
    record_branches(str(checkout))
    git(work, "commit", "-q", "--allow-empty", "-m", "1")
    git(work, "push", "-q", "origin", "development")
    lost = tmp_path / "lost"
    hook = checkout / ".git" / "hooks" / "reference-transaction"
    hook.write_text(f"#!/bin/sh\n[ \"$1\" = preparing ] && [ ! -e {lost} ] || exit 0\necho x > {lost}\nunset GIT_DIR\n"
                    f"git -C {checkout} fetch -q origin +refs/heads/development:refs/remotes/origin/development\n")
    hook.chmod(0o755)
    before = git(checkout, "rev-parse", "origin/development")
    ran = []
    from core import setup_actions, statuscheck

    monkeypatch.setattr(statuscheck, "git_write", lambda *a: ran.append(setup_actions.git_write(*a)) or ran[-1])
    fetch_base(Project.objects.create(slug="c", name="C", repo_path=str(checkout)))
    if not lost.exists():
        pytest.skip("this git runs no hook before it locks a ref")
    assert [r.returncode == 0 for r in ran] == [False, True] and "cannot lock ref" in ran[0].stderr
    assert git(checkout, "rev-parse", "origin/development") == git(work, "rev-parse", "HEAD") != before


def test_every_fetch_of_the_app_goes_through_it():
    core = Path(git_fetch.__file__).parent
    found = [(path.name, line) for path in core.glob("*.py") for line in path.read_text().splitlines()
             if re.search(r"""\(.*["']fetch["'],""", line)]
    assert len(found) == 5 and all("fetch_again(" in line for _, line in found), found
