"""A station simply ready, ./stack's side (stack.d/station.sh): the backup before a migrate, each update's kept record,
and ``./stack autostart``: on, off, twice, without systemd, and what the unit runs when the update works, fails or has no
network. The real functions, sourced; Docker, Postgres, systemd and the workspace's ./stack are fakes on a scratch PATH.
"""

import os
import subprocess
import time
from pathlib import Path

import pytest

from core.management.commands.db_state import db_state

STACK = Path(__file__).resolve().parents[4] / "stack"

SYSTEMCTL = """#!/bin/bash
echo "$*" >>"$HOME/systemctl.log"
# The real one finds the user's manager through it alone.
[ -n "$XDG_RUNTIME_DIR" ] || { echo "Failed to connect to bus: No medium found" >&2; exit 1; }
link="$HOME/.config/systemd/user/default.target.wants/jira-sdlc.service"
case "$*" in
  *"show --property=Version"*) [ -z "$NO_MANAGER" ] || { echo "Failed to connect to bus: No medium found" >&2; exit 1; }; echo 249 ;;
  *is-enabled*) [ -L "$link" ] ;;
  *disable*jira-sdlc.service) rm -f "$link" ;;
  *enable*jira-sdlc.service) mkdir -p "$(dirname "$link")"; ln -sf ../jira-sdlc.service "$link" ;;
esac
"""
LOGINCTL = '#!/bin/bash\necho "${LINGER:-yes}"\n'


def _git(where: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@localhost", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@localhost"}
    return subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


@pytest.fixture
def pc(tmp_path):
    """A scratch PC: a HOME, fakes on PATH, and a main checkout of one repo with an origin and a fake ``./stack``."""
    home, fakes, top = tmp_path / "home", tmp_path / "bin", tmp_path / "app"
    for folder in (home / "run", fakes, top / "stack.d"):
        folder.mkdir(parents=True)
    for name, text in {"systemctl": SYSTEMCTL, "loginctl": LOGINCTL, "docker": "#!/bin/bash\n"}.items():
        (fakes / name).write_text(text)
        (fakes / name).chmod(0o755)
    (top / "stack.d" / "stack.conf").write_text("MEMBERS=none\n")
    (top / "stack").write_text("#!/bin/bash\nexit 0\n")
    (top / "stack").chmod(0o755)
    _git(tmp_path, "init", "-q", "--bare", "-b", "development", "origin.git")
    _git(top, "init", "-q", "-b", "development")
    (top / ".gitignore").write_text("logs/\ndata/\n")
    _git(top, "add", "-A")
    _git(top, "commit", "-qm", "one")
    _git(top, "remote", "add", "origin", str(tmp_path / "origin.git"))
    _git(top, "push", "-q", "-u", "origin", "development")

    class PC:
        root = top
        record = top / "logs" / "stack" / "last-update"
        started = top / "logs" / "stack" / "last-autostart"
        backups = top / "data" / "backups"
        unit = home / ".config" / "systemd" / "user" / "jira-sdlc.service"
        link = unit.parent / "default.target.wants" / "jira-sdlc.service"

        def bash(self, body: str, **env) -> subprocess.CompletedProcess:
            script = f"""
                . {STACK}
                ROOT={top} HERE={top} MODE=main MAIN={top} RUN={top}/logs/stack LOGS={top}/logs/stack ENV_FILE={home}/env LAN=""
                psql_cf() {{ cat "$HOME/applied" 2>/dev/null || echo same; }}
                db_state() {{ cat "$HOME/db_state" 2>/dev/null || printf 'fits=yes\\npending=\\nunknown=\\n'; }}
                start_postgres() {{ :; }}
                user_runtime_dir() {{ echo "$HOME/run"; }}
                {body}
            """
            return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60, cwd=top, env={
                "PATH": f"{fakes}:/usr/bin:/bin", "HOME": str(home), "XDG_RUNTIME_DIR": str(home / "run"), "JSW_AUTOSTART_NET_S": "0",
                "JSW_AUTOSTART_DOCKER_S": "5", "JSW_AUTOSTART_RETRY_S": "1", "GIT_CONFIG_GLOBAL": "/dev/null", **env})

        def stack(self, update: str, start: str = "echo started >>$HOME/calls") -> None:
            """The checkout's ./stack: what its update and its start do (untracked: the real one is the app's)."""
            (top / "stack").write_text(f"""#!/bin/bash
echo "$1 lan_later=${{JSW_LAN_LATER:-}}${{STACK_MAIN_CHECKOUT:+ told a main checkout}}" >>"$HOME/calls"
. {STACK}; RUN={top}/logs/stack
work() {{ :; {update}
}}
case $1 in
  update) set +e; recorded_update "$RUN/last-update" work; exit $? ;;
  start) {start} ;;
esac
""")

        def calls(self) -> list[str]:
            path = home / "calls"
            return path.read_text().split("\n")[:-1] if path.exists() else []

        def read(self, path: Path) -> dict[str, str]:
            return dict(line.split("=", 1) for line in path.read_text().splitlines())

        def write(self, name: str, text: str) -> None:
            (home / name).write_text(text)

        def systemctl(self) -> str:
            path = home / "systemctl.log"
            return path.read_text() if path.exists() else ""

    return PC()


# --- the backup before a migrate ----------------------------------------------------------------------------------

COMPOSE = 'compose() { case "$*" in *pg_dump*) printf DUMP; [ -z "${DUMP_FAILS:-}" ] ;; *"pg_restore --list"*) grep -q DUMP ;; esac; }; '
BEHIND = "fits=behind\npending=core.0070_x\nunknown=\n"


def test_a_migrate_that_changes_the_database_is_backed_up_first(pc):
    pc.write("db_state", BEHIND)
    out = pc.bash(COMPOSE + 'migrate() { ls data/backups; echo migrated; }; migrate_main')
    assert out.returncode == 0, out.stderr
    name, said = out.stdout.split()
    assert name.startswith("jsw-") and name.endswith("-before-core.0070_x.dump") and said == "migrated"
    assert f"backed up: {pc.backups}/{name}" in out.stderr
    assert (pc.backups.stat().st_mode & 0o777, (pc.backups / name).stat().st_mode & 0o777) == (0o700, 0o600)


def test_nothing_to_migrate_makes_no_backup(pc):
    out = pc.bash(COMPOSE + "migrate() { echo migrated; }; migrate_main")
    assert out.stdout == "migrated\n" and not pc.backups.exists()


def test_no_backup_no_migrate_and_no_part_left(pc):
    pc.write("db_state", BEHIND)
    out = pc.bash(COMPOSE + "migrate() { echo migrated; }; migrate_main", DUMP_FAILS="1")
    assert out.returncode == 1 and "migrated\n" not in out.stdout
    assert "couldn't be backed up" in out.stderr and list(pc.backups.iterdir()) == []


def test_an_unreadable_database_isnt_migrated(pc):
    out = pc.bash("db_state() { return 1; }; migrate() { echo migrated; }; migrate_main")
    assert out.returncode == 1 and out.stdout == ""


def test_the_last_few_backups_are_kept_and_the_first_before_each_migration(pc):
    pc.backups.mkdir(parents=True)
    names = [f"jsw-2026120{day}T000000Z-before-core.006{day}_x.dump" for day in range(1, 8)]
    # A migrate that failed at five starts: its first backup, the one from before it ever ran, stays.
    names += [f"jsw-2026121{n}T000000Z-before-core.0070_x.dump" for n in range(5)]
    for name in [*names, "mine.dump"]:
        (pc.backups / name).write_text("x")
    pc.bash('prune_backups data/backups')
    kept = sorted(p.name for p in pc.backups.iterdir())
    assert kept == sorted([*names[3:7], names[7], names[11], "mine.dump"])


def test_db_state_tells_behind_ahead_and_a_renumbered_leftover():
    disk = {("core", "0001_a"), ("core", "0002_b"), ("auth", "0012_z")}
    assert db_state(disk, disk, []) == {"fits": "yes", "pending": "", "unknown": ""}
    assert db_state({("core", "0001_a")}, disk, [("core", "0002_b")])["fits"] == "behind"
    assert db_state({("core", "0001_a")}, disk, [("core", "0002_b")])["pending"] == "core.0002_b"
    assert db_state(disk | {("core", "0003_c")}, disk, []) == {"fits": "ahead", "pending": "", "unknown": "0003_c"}
    assert db_state(disk | {("core", "0002_old_name")}, disk, [])["fits"] == "yes"
    assert db_state(set(), disk, [("core", "0001_a")])["fits"] == "new"


# --- each update's record ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("work", "ok", "kind", "reason"), [
    ("""echo '{"updated": {"repos": {}, "skipped": {}, "restarted": []}}'""", "1", "", ""),
    ("""echo '{"updated": {"repos": {}, "skipped": {".": "fetch failed", "web": "uncommitted changes"}, "restarted": []}}'; exit 1""",
     "0", "network", "not updated: the workspace: fetch failed, web: uncommitted changes"),
    ("""echo '{"updated": {"repos": {}, "skipped": {"web": "uncommitted changes"}, "restarted": []}}'""",
     "0", "local", "not updated: web: uncommitted changes"),
    ("""echo "::step::Migrate" >&2; printf 'Traceback\\n  \\033[31mDataError: no\\033[0m\\n' >&2; echo "::step-failed::Migrate (exit 1)" >&2
        echo '{"updated": {"repos": {}, "skipped": {}, "restarted": []}}'; exit 1""", "0", "failed", "Migrate failed: DataError: no"),
    ("""echo "refused: no stack.conf" >&2; exit 2""", "0", "local", "refused: no stack.conf"),
])
def test_an_update_leaves_how_it_ended(pc, work, ok, kind, reason):
    out = pc.bash(f"set +e; mkdir -p $RUN; work() {{ {work}\n}}; recorded_update $RUN/last-update work; echo rc=$?")
    record = pc.read(pc.record)
    assert (record["ok"], record["kind"], record["reason"], record["by"]) == (ok, kind, reason, "hand")
    # Its own output is passed on: the JSON line and the exit code callers read.
    assert out.stdout.splitlines()[-1] == f"rc={'1' if 'exit 1' in work else '2' if 'exit 2' in work else '0'}"
    assert ("updated" in out.stdout) == ("updated" in work)


def test_a_remotes_password_never_gets_into_the_record(pc):
    pc.bash("mkdir -p $RUN; rec_write $RUN/last-update at then reason 'unable to access https://me:ghp_secret@github.com/x.git/: 403'")
    assert "unable to access https://github.com/x.git/: 403" in pc.record.read_text() and "ghp_" not in pc.record.read_text()


@pytest.mark.parametrize("locale", ["C", "C.UTF-8"])
@pytest.mark.parametrize("char", ["é", "€", "🚀"])
def test_a_long_reason_is_cut_between_characters(pc, char, locale):
    """Whatever the locale, and wherever in the character the limit (600 bytes) falls."""
    for before in range(len(char.encode())):
        reason = "a" * before + char * 600
        pc.bash("mkdir -p $RUN; rec_write $RUN/last-update at then reason \"$REASON\" by hand", REASON=reason, LC_ALL=locale)
        kept = pc.read(pc.record)   # UTF-8, strictly
        assert reason.startswith(kept["reason"]) and 600 - len(char.encode()) < len(kept["reason"].encode()) <= 600
        assert kept["by"] == "hand"


def test_a_short_reason_is_kept_whole_and_a_broken_byte_hides_no_password(pc):
    pc.bash("mkdir -p $RUN; rec_write $RUN/last-update reason 'no café €🚀'", LC_ALL="C")
    assert pc.read(pc.record) == {"reason": "no café €🚀"}
    pc.bash("mkdir -p $RUN; rec_write $RUN/last-update reason $'at https://me:gh\\xe2p_secret@github.com/x.git'", LC_ALL="C.UTF-8")
    assert pc.record.read_bytes() == b"reason=at https://github.com/x.git\n"


def test_an_update_refused_for_running_work_keeps_the_record_before(pc):
    pc.bash("mkdir -p $RUN; rec_write $RUN/last-update at then ok 1; set +e; work() { return 3; }; recorded_update $RUN/last-update work")
    assert pc.read(pc.record) == {"at": "then", "ok": "1"}


def test_a_migrate_that_fails_again_keeps_naming_the_backup_from_before_it_first_ran(pc):
    pc.bash("""set +e; mkdir -p $RUN; touch one.dump two.dump
        work() { echo "  backed up: $PWD/$1" >&2; echo "::step-failed::Migrate (exit 1)" >&2; return 1; }
        recorded_update $RUN/last-update work one.dump; recorded_update $RUN/last-update work two.dump""")
    assert pc.read(pc.record)["backup"] == str(pc.root / "one.dump")
    pc.bash("set +e; work() { :; }; recorded_update $RUN/last-update work")
    assert pc.read(pc.record)["backup"] == ""


# --- autostart on, off, status -------------------------------------------------------------------------------------


def test_off_by_default_and_status_says_so(pc):
    out = pc.bash("autostart status")
    assert out.returncode == 1 and out.stdout.startswith("autostart: off\n") and "last update: none recorded" in out.stdout


def test_on_twice_then_off_twice(pc):
    for _ in range(2):
        out = pc.bash("autostart on")
        assert out.returncode == 0, out.stderr
    text = pc.unit.read_text()
    assert f'ExecStart=/bin/bash "{pc.root}/stack" autostart run' in text and "WantedBy=default.target" in text
    assert "KillMode=process" in text and "RemainAfterExit=yes" in text and "/.local/bin:" in text
    out = pc.bash("autostart status")
    assert out.returncode == 0 and out.stdout.startswith("autostart: on\n")
    assert "--now" not in pc.systemctl()   # turning it on starts nothing, off stops nothing
    for _ in range(2):
        out = pc.bash("autostart off")
        assert out.returncode == 0, out.stderr
    assert not pc.unit.exists() and "off already" in out.stderr
    assert " stop " not in f" {pc.systemctl()} "
    assert pc.bash("autostart status").stdout.startswith("autostart: off\n")


NO_LOGIN = "unset XDG_RUNTIME_DIR; "   # a shell over ssh, or cron's


def test_on_from_a_shell_with_no_login_session_enables_the_unit(pc):
    out = pc.bash(NO_LOGIN + "autostart on")
    assert out.returncode == 0, out.stderr
    assert pc.unit.exists() and pc.link.is_symlink()


def test_status_from_a_shell_with_no_login_session_says_on(pc):
    pc.bash("autostart on")
    out = pc.bash(NO_LOGIN + "autostart status")
    assert out.returncode == 0 and out.stdout.startswith("autostart: on\n")
    # ./stack status's own lines
    assert "the app updates and starts with this PC" in pc.bash(NO_LOGIN + "autostart_lines").stdout


def test_off_from_a_shell_with_no_login_session_leaves_nothing(pc):
    pc.bash("autostart on")
    assert pc.link.is_symlink()
    out = pc.bash(NO_LOGIN + "autostart off")
    assert out.returncode == 0, out.stderr
    assert not pc.unit.exists() and not pc.link.is_symlink()


def test_on_without_lingering_says_what_to_run_and_isnt_called_done(pc):
    out = pc.bash("lingers() { false; }; autostart on")
    assert out.returncode == 1 and "NOT DONE" in out.stderr and "sudo loginctl enable-linger" in out.stderr
    said = pc.bash("lingers() { false; }; autostart status")
    assert said.returncode == 0 and "only once" in said.stdout


@pytest.mark.parametrize("verb", ["on", "off"])
def test_without_systemds_user_units_it_is_refused(pc, verb):
    out = pc.bash(f"autostart {verb}", NO_MANAGER="1")
    assert out.returncode == 2 and "needs systemd's user units" in out.stderr and "No medium found" in out.stderr
    assert not pc.unit.exists()
    out = pc.bash(f"command() {{ [ \"$2\" != systemctl ]; }}; autostart {verb}")
    assert out.returncode == 2 and "there is no systemctl" in out.stderr


def test_a_unit_that_isnt_this_checkouts_is_left_alone(pc):
    pc.unit.parent.mkdir(parents=True)
    for text, said in (("[Unit]\n", "isn't ./stack's"), ("# checkout: /elsewhere\n", "another checkout, /elsewhere")):
        pc.unit.write_text(text)
        for verb in ("on", "off"):
            out = pc.bash(f"autostart {verb}")
            assert out.returncode == 2 and said in out.stderr and pc.unit.read_text() == text


def test_never_for_a_worktree_or_an_instance(pc):
    _git(pc.root, "worktree", "add", "-q", "-b", "x", str(pc.root.parent / "wt"))
    out = pc.bash(f"ROOT={pc.root.parent}/wt; autostart on")
    assert out.returncode == 2 and "is a worktree" in out.stderr
    assert pc.bash("MODE=instance; autostart on").returncode == 2 and not pc.unit.exists()


def test_a_tool_found_only_on_this_shells_path_is_on_the_units(pc, tmp_path):
    odd = tmp_path / "odd"
    odd.mkdir()
    (odd / "claude").write_text("#!/bin/sh\n")
    (odd / "claude").chmod(0o755)
    out = pc.bash(f'PATH="{odd}:$PATH"; unit_path')
    # pytest's own folder is in /tmp, whose folders are never kept: a session's shims are gone after a restart.
    assert str(odd) not in out.stdout or not str(odd).startswith("/tmp/")
    assert out.stdout.startswith(str(pc.unit.parents[3] / ".local/bin"))


# --- what the unit runs --------------------------------------------------------------------------------------------


def _commit_upstream(pc, name="new") -> tuple[str, str]:
    """A commit only origin has: ``(the checkout's, origin's)``."""
    was = _git(pc.root, "rev-parse", "HEAD")
    (pc.root / name).write_text("x")
    _git(pc.root, "add", name)
    _git(pc.root, "commit", "-qm", name)
    _git(pc.root, "push", "-q", "origin", "development")
    now = _git(pc.root, "rev-parse", "HEAD")
    _git(pc.root, "reset", "-q", "--keep", was)
    return was, now


PULL = "git -C . merge -q --ff-only origin/development >&2"
UPDATED = """echo '{"updated": {"repos": {}, "skipped": {}, "restarted": []}}'"""


def test_an_update_that_works_then_the_start(pc):
    _, now = _commit_upstream(pc)
    pc.stack(f"{PULL}; {UPDATED}")
    # The root ./stack hands autostart on with the member's main checkout: never passed back to the root's own verbs.
    out = pc.bash("autostart run", STACK_MAIN_CHECKOUT=str(pc.root))
    assert out.returncode == 0, (pc.root / "logs/stack/autostart.log").read_text()
    assert pc.calls() == ["update lan_later=", "start lan_later=", "started"]
    assert _git(pc.root, "rev-parse", "HEAD") == now
    assert pc.read(pc.record)["ok"] == "1" and pc.read(pc.record)["by"] == "autostart"
    assert pc.read(pc.started)["ok"] == "1"


MIGRATE_FAILS = 'echo "::step::Migrate" >&2; echo "  DataError: no" >&2; echo "::step-failed::Migrate (exit 1)" >&2'


def test_a_migration_that_fails_and_changes_nothing_puts_the_code_back_and_starts(pc):
    was, _ = _commit_upstream(pc)
    pc.stack(f"{PULL}; {MIGRATE_FAILS}; {UPDATED}; return 1")
    out = pc.bash("autostart run")
    assert out.returncode == 0
    assert _git(pc.root, "rev-parse", "HEAD") == was and pc.calls()[-1] == "started"
    record = pc.read(pc.record)
    assert record["ok"] == "0" and record["reason"] == "Migrate failed: DataError: no; this PC is back on the version it had"


# XState (backend/xstate), with a yarn that installs the lockfile it is given, or fails once it has begun.
YARN = """#!/bin/bash
echo "yarn $*" >>"$HOME/calls"
mkdir -p node_modules; cp yarn.lock node_modules/installed
[ ! -e "$HOME/yarn_fails" ]
"""
XSTATE = "BACKEND=$ROOT/backend NODE_BIN=$HOME/node; "


def _xstate(pc, lock: str) -> None:
    folder = pc.root / "backend" / "xstate"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "yarn.lock").write_text(lock)
    node = pc.unit.parents[3] / "node"
    node.mkdir(exist_ok=True)
    (node / "yarn").write_text(YARN)
    (node / "yarn").chmod(0o755)


def _yarns(pc) -> int:
    return sum(c.startswith("yarn ") for c in pc.calls())


def test_a_version_put_back_gets_its_own_xstate_back(pc):
    """The update installed the new lockfile's XState, then its migrate failed: the code goes back, and XState with it."""
    (pc.root / ".gitignore").write_text("logs/\ndata/\nnode_modules/\n")
    _xstate(pc, "one")
    _git(pc.root, "add", "-A")
    _git(pc.root, "commit", "-qm", "xstate")
    _git(pc.root, "push", "-q", "origin", "development")
    assert pc.bash(XSTATE + "install_xstate").returncode == 0
    was = _git(pc.root, "rev-parse", "HEAD")
    _xstate(pc, "two")
    _git(pc.root, "commit", "-qam", "newer")
    _git(pc.root, "push", "-q", "origin", "development")
    _git(pc.root, "reset", "-q", "--keep", was)
    installed = pc.root / "backend/xstate/node_modules/installed"
    pc.stack(f"{PULL}; ROOT={pc.root}; {XSTATE} update_install . backend/xstate/yarn.lock; cp {installed} $HOME/updated; "
             f"{MIGRATE_FAILS}; {UPDATED}; return 1")
    out = pc.bash(XSTATE + "autostart run")
    assert out.returncode == 0, (pc.root / "logs/stack/autostart.log").read_text()
    assert (pc.unit.parents[3] / "updated").read_text() == "two" and installed.read_text() == "one"
    assert _git(pc.root, "rev-parse", "HEAD") == was and pc.calls()[-1] == "started"


def test_a_start_installs_xstate_once_per_lockfile(pc):
    assert pc.bash(XSTATE + "ready_xstate").returncode == 0 and _yarns(pc) == 0   # code from before it: nothing to do
    _xstate(pc, "one")
    for _ in range(2):
        assert pc.bash(XSTATE + "ready_xstate").returncode == 0
    assert _yarns(pc) == 1
    _xstate(pc, "two")
    pc.bash(XSTATE + "ready_xstate")
    assert _yarns(pc) == 2


def test_a_failed_xstate_keeps_an_instance_from_starting_but_not_the_main_checkout(pc):
    _xstate(pc, "one")
    pc.bash(XSTATE + "ready_xstate")
    _xstate(pc, "two")
    pc.write("yarn_fails", "")
    out = pc.bash(XSTATE + "ready_xstate")
    assert out.returncode == 0 and "XState couldn't be installed" in out.stderr
    assert pc.bash(XSTATE + "MODE=instance; ready_xstate").returncode == 1
    # What the failed install left isn't taken for the version before, once that one is back.
    (pc.unit.parents[3] / "yarn_fails").unlink()
    _xstate(pc, "one")
    pc.bash(XSTATE + "ready_xstate")
    assert (pc.root / "backend/xstate/node_modules/installed").read_text() == "one"


@pytest.mark.parametrize(("which", "installs"), [("api", 1), ("dagster", 1), ("all", 1), ("frontend", 0)])
def test_a_restart_of_what_takes_a_jobs_steps_installs_xstate_before_it_stops_anything(pc, which, installs):
    """The update that first brings XState runs the ./stack from before it: the restart it asks for is the new one's."""
    _xstate(pc, "one")
    fakes = """load_env() { :; }; guard_dagster() { :; }; wait_svc() { :; }; alive() { [ "$1" != api-lan ]; }
        stop_service() { echo "stop $1" >>$HOME/calls; }; start_svc() { :; }; """
    out = pc.bash(XSTATE + fakes + f"restart {which}")
    assert out.returncode == 0, out.stderr
    assert _yarns(pc) == installs and (not installs or pc.calls()[0].startswith("yarn "))


def test_a_migration_that_fails_part_way_doesnt_start_the_app(pc):
    _, now = _commit_upstream(pc)
    pc.write("db_state", BEHIND)
    pc.stack(f'{PULL}; echo "  backed up: /b/one.dump" >&2; echo changed >$HOME/applied; {MIGRATE_FAILS}; {UPDATED}; return 1')
    out = pc.bash("autostart run")
    assert out.returncode == 1 and "started" not in pc.calls()
    assert _git(pc.root, "rev-parse", "HEAD") == now   # neither version fits: left for a person
    said = pc.read(pc.started)["reason"]
    assert said.startswith("not started: the database no longer fits the code: Migrate failed") and "/b/one.dump" in said


def test_a_database_newer_than_the_code_doesnt_start_the_app(pc):
    pc.write("db_state", "fits=ahead\npending=\nunknown=0071_later\n")
    pc.stack(UPDATED)
    assert pc.bash("autostart run").returncode == 1
    assert "started" not in pc.calls() and "0071_later" in pc.read(pc.started)["reason"]


def test_an_update_left_undone_by_a_local_change_still_starts(pc):
    pc.stack("""echo '{"updated": {"repos": {}, "skipped": {".": "uncommitted changes"}, "restarted": []}}'""")
    assert pc.bash("autostart run").returncode == 0
    assert pc.calls()[-1] == "started" and pc.read(pc.record)["reason"] == "not updated: the workspace: uncommitted changes"


NO_NETWORK = """probe_origin() { [ -e "$HOME/net" ] && { NET_KIND="" NET_WHY=""; return 0; }
    NET_KIND=network NET_WHY="Could not resolve hostname github.com"; return 1; }; """


def test_no_network_starts_the_app_and_updates_once_it_comes(pc):
    pc.stack(UPDATED, start='echo started >>$HOME/calls; (sleep 2; touch $HOME/net) >/dev/null 2>&1 &')
    began = time.monotonic()
    out = pc.bash(NO_NETWORK + "autostart run")
    assert out.returncode == 0 and time.monotonic() - began > 1.5
    assert pc.calls() == ["start lan_later=", "started", "update lan_later="]
    log = (pc.root / "logs/stack/autostart.log").read_text()
    assert "not updated: Could not resolve hostname github.com" in log and pc.read(pc.record)["ok"] == "1"


def test_no_network_is_said_while_it_lasts(pc):
    pc.bash(NO_NETWORK + "TOP=$ROOT; mkdir -p $RUN; try_update")
    record = pc.read(pc.record)
    assert record["kind"] == "network" and record["reason"] == "no network: Could not resolve hostname github.com"


@pytest.mark.parametrize(("said", "kind"), [
    ("ssh: Could not resolve hostname github.com: Temporary failure in name resolution", "network"),
    ("ssh: connect to host github.com port 22: Network is unreachable", "network"),
    ("git@github.com: Permission denied (publickey).", "access"),
    ("ERROR: Repository not found.", "access"),
])
def test_a_remote_that_refuses_isnt_a_missing_network(pc, said, kind):
    tail = "fatal: Could not read from remote repository.\\n\\nPlease make sure you have the correct access rights\\nand the repository exists.\\n"
    out = pc.bash(f"""set +e; TOP=$ROOT; timeout() {{ printf '{said}\\n{tail}' >&2; return 128; }}; probe_origin; echo "$NET_KIND|$NET_WHY" """)
    assert out.stdout.strip() == f"{kind}|{said}"


def test_a_lan_address_that_comes_later_is_started_then(pc):
    """The hub's listener needs this PC's own LAN address, which a start before the network hasn't got: refused, the
    whole start would fail."""
    pc.stack(UPDATED, start='echo started >>$HOME/calls; (sleep 1; touch $HOME/lan) >/dev/null 2>&1 &')
    out = pc.bash('LAN=10.0.0.3; machine_addresses() { echo 127.0.0.1; [ ! -e "$HOME/lan" ] || echo 10.0.0.3; }; autostart run')
    assert out.returncode == 0
    assert [c for c in pc.calls() if c.startswith("start ")] == ["start lan_later=1", "start lan_later="]
    assert pc.read(pc.started)["ok"] == "1"


def test_the_start_leaves_the_lan_listener_out_when_told_and_passes_that_on_to_nobody(pc):
    pc.write("env", "JSW_LAN_BIND=10.0.0.3\n")
    out = pc.bash('cp $HOME/env $HOME/e; BACKEND=$HOME; mv $HOME/e $HOME/.env.local; use_main; echo "lan=$LAN"; '
                  'JSW_LAN_LATER=1; export JSW_LAN_LATER; use_main; echo "lan=$LAN"; env | grep -c JSW_LAN_LATER')
    assert out.stdout.split() == ["lan=10.0.0.3", "lan=", "0"]


def test_two_at_once_is_refused(pc):
    pc.stack(UPDATED, start="sleep 3")
    out = pc.bash("set +e; autostart run & sleep 1; (autostart run); echo rc=$?; wait")
    assert "rc=2" in out.stdout and "running already" in out.stderr


def test_a_service_doesnt_hold_the_lock(pc):
    pc.stack(UPDATED, start="setsid sleep 20 >/dev/null 2>&1 </dev/null &")
    for _ in range(2):
        assert pc.bash("autostart run").returncode == 0


def test_a_pid_file_from_before_the_restart_is_nobodys(pc):
    body = "mkdir -p $RUN; setsid sleep 5 & sleep 0.5; echo $! >$RUN/api.pid; alive api && echo now; touch -d '2001-01-01' $RUN/api.pid; alive api || echo gone; stop_svc api; kill -0 $! && echo kept"
    out = pc.bash(body)
    assert out.stdout.split() == ["now", "gone", "kept"] and "api: not running" in out.stderr
