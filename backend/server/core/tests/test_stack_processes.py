"""./stack stops only its own (backlog item 978): never a process that has a service's old number, never another
checkout's instance; a service whose first process is gone still runs while its children do; an owner file left empty by a
crash holds nothing; and a verb without ``--instance`` is the main checkout's. The real ./stack, in a scratch repository
with worktrees; Docker is a fake that only records its calls. Every process is the test's own and ends by itself when its
folder goes: nothing here signals one. ``stack.d/lib.sh``'s own cases: the plugin's ``check-stack-processes.sh``.
"""

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
GIT = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@localhost", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@localhost",
       "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "protocol.file.allow",
       "GIT_CONFIG_VALUE_0": "always"}


def running(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except OSError:
        return False


def ended(pid: int) -> bool:
    deadline = time.monotonic() + 5
    while running(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    return not running(pid)


class Lab:
    def __init__(self, tmp: Path):
        self.tmp, self.home, self.main, self.calls = tmp, tmp / "home", tmp / "main", tmp / "docker.calls"
        self.env = {**GIT, "PATH": f"{tmp}/bin:/usr/bin:/bin", "HOME": str(self.home)}
        for folder in (self.home, tmp / "bin", tmp / "alive"):
            folder.mkdir()
        for name, text in {"docker": f'echo "$*" >>{self.calls}', "idle": f"while [ -d {tmp}/alive ]; do sleep 0.1; done",
                           "parent": 'idle & echo $! >"$1.new"; mv "$1.new" "$1"; wait'}.items():
            (tmp / "bin" / name).write_text(f"#!/bin/bash\n{text}\n")
            (tmp / "bin" / name).chmod(0o755)
        self.copy_to(self.main)
        self.commit(self.main)
        for name in ("a", "b"):
            self.git(self.main, "worktree", "add", "-q", "-b", name, str(tmp / name))

    def copy_to(self, repo: Path) -> None:
        repo.mkdir()
        shutil.copy2(ROOT / "stack", repo / "stack")
        shutil.copytree(ROOT / "stack.d", repo / "stack.d")

    def git(self, where: Path, *args: str) -> None:
        subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True, env=self.env)

    def commit(self, repo: Path) -> None:
        self.git(repo, "init", "-q", "-b", "development")
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", "one")

    def stack(self, checkout: str | Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([str(self.tmp / checkout / "stack"), *args], capture_output=True, text=True, timeout=60, env=self.env)

    def instance_home(self, n: int, owner: Path) -> Path:
        home = self.home / ".local/state/jsw" / f"i{n}"
        home.mkdir(parents=True)
        (home / "owner").write_text(f"{owner}\n")
        return home

    def launch(self, home: Path, name: str, command: str = "idle") -> int:
        done = subprocess.run(["bash", "-c", f". {self.main}/stack; RUN={home}/run LOGS={home}/logs; launch {name} / {command}"],
                              capture_output=True, text=True, timeout=30, env=self.env)
        assert done.returncode == 0, done.stderr
        return int((home / "run" / f"{name}.pid").read_text())

    def orphan(self, home: Path, name: str) -> int:
        """A service whose first process was killed, its child running on."""
        said = self.tmp / f"{name}.child"
        first = self.launch(home, name, f"parent {said}")
        deadline = time.monotonic() + 5
        while not said.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        child = int(said.read_text())
        os.kill(first, 9)
        assert ended(first) and running(child)
        return child


@pytest.fixture
def lab(tmp_path):
    lab = Lab(tmp_path)
    yield lab
    (tmp_path / "alive").rmdir()   # what still runs ends


@pytest.mark.parametrize("verb", [("stop",), ("restart", "api"), ("teardown",)])
@pytest.mark.parametrize("where", ["b", "main"])
def test_another_checkouts_instance_is_refused(lab, verb, where):
    home = lab.instance_home(16, lab.tmp / "a")
    pid = lab.launch(home, "api")
    out = lab.stack(where, *verb, "--instance", "16")
    assert out.returncode == 2 and running(pid) and not lab.calls.exists()
    if (where, verb[0]) != ("main", "restart"):   # the main checkout restarts no instance at all
        assert f"instance 16 is {lab.tmp}/a's (its owner file): run ./stack {verb[0]} there" in out.stderr


def test_its_own_and_an_orphans_are_stopped(lab):
    own = lab.launch(lab.instance_home(16, lab.tmp / "a"), "api")
    assert lab.stack("a", "stop", "--instance", "16").returncode == 0
    assert ended(own) and "-p jsw-i16" in lab.calls.read_text()
    left = lab.launch(lab.instance_home(17, lab.tmp / "gone"), "api")
    assert lab.stack("b", "stop", "--instance", "17").returncode == 0
    assert ended(left)


def test_a_number_that_is_another_process_now_is_left_alone(lab):
    home = lab.instance_home(16, lab.tmp / "a")
    stranger = subprocess.Popen([str(lab.tmp / "bin/idle")], env=lab.env, start_new_session=True)
    was = lab.launch(home, "api")
    files = {f: f.read_text() for f in (home / "run").iterdir()}
    lab.stack("a", "stop", "--instance", "16")
    assert ended(was)
    for file, text in files.items():   # as after a crash, the number given out again
        file.write_text(text.replace(str(was), str(stranger.pid)))
    out = lab.stack("a", "stop", "--instance", "16")
    assert out.returncode == 0 and "api: not running" in out.stderr and running(stranger.pid)
    (lab.tmp / "alive").rmdir()
    stranger.wait(5)
    (lab.tmp / "alive").mkdir()


def test_a_service_whose_first_process_is_gone_still_runs(lab):
    home = lab.instance_home(16, lab.tmp / "a")
    child = lab.orphan(home, "dagster")
    refused = lab.stack("a", "teardown", "--instance", "16")
    assert refused.returncode == 3 and "dagster still runs" in refused.stderr and running(child)
    out = lab.stack("a", "stop", "--instance", "16")
    assert out.returncode == 0 and "dagster: stopped" in out.stderr and ended(child)
    assert lab.stack("a", "teardown", "--instance", "16").returncode == 0
    assert not (home / "owner").exists()


def test_an_empty_owner_file_holds_nothing(lab):
    home = lab.instance_home(16, lab.tmp / "a")
    (home / "owner").write_text("")
    lab.stack("b", "bootstrap", "--instance", "16")   # recorded first; then it fails on this scratch machine
    assert (home / "owner").read_text() == f"{lab.tmp}/b\n"


BARE = [("status",), ("start",), ("stop",), ("stop", "--infra"), ("bootstrap",), ("restart", "api"), ("logs", "api")]


@pytest.mark.parametrize("verb", BARE)
def test_a_verb_without_instance_in_a_worktree_is_refused(lab, verb):
    out = lab.stack("a", *verb)
    assert out.returncode == 2 and not lab.calls.exists() and not (lab.tmp / "a" / "logs").exists()
    assert f"./stack {verb[0]} --instance auto is this one's" in out.stderr


def test_in_a_workspaces_worktree_too_and_never_in_its_main_checkout(lab):
    """A member inside a workspace's worktree is, to git, a main checkout of its own: the outermost checkout decides."""
    web, top = lab.tmp / "web", lab.tmp / "top"
    lab.copy_to(web)
    lab.commit(web)
    top.mkdir()
    lab.git(top, "init", "-q", "-b", "development")
    lab.git(top, "submodule", "add", "-q", str(web), "member")
    lab.git(top, "commit", "-qm", "one")
    lab.git(top, "worktree", "add", "-q", "-b", "issue", str(lab.tmp / "wt"))
    lab.git(lab.tmp / "wt", "submodule", "update", "-q", "--init")
    assert lab.stack("wt/member", "stop").returncode == 2 and not lab.calls.exists()
    main = lab.stack("top/member", "status")
    assert main.stdout.startswith("instance: main\n") and main.returncode in (0, 1)
