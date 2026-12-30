"""No app keeps a secret key the repository shows (backlog 1105): ``./stack`` makes the env file with a random one, says in
one line when an app's is public, and ``new-secret-key`` changes that line only. The real functions, sourced; the keys
here are the tests' own, and no output may hold one."""

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from core import instances

ROOT = Path(__file__).resolve().parents[4]
STACK = ROOT / "stack"
EXAMPLE = (ROOT / "backend" / ".env.local.example").read_text()
PUBLIC = re.search(r"^DJANGO_SECRET_KEY=(.+)$", EXAMPLE, re.M)[1]
OWN = "an-own-key-of-the-tests-0123456789-abcdefghijklmnopqrstuvwxyz-ABCDEF"
FILE = "# mine\nPOSTGRES_PASSWORD=pw kept  # yes\n{key}JSW_LAN_BIND=10.0.0.3\r\n\n# DJANGO_SECRET_KEY=a comment\nLAST=1"


def _bash(tmp_path: Path, body: str) -> subprocess.CompletedProcess:
    """``body`` after ``./stack``'s functions, as the main checkout whose env file is ``tmp_path/.env.local``. Nothing of
    the checkout the tests run in is used: no service is started, and Dagster's home, which its start writes in and asks for
    runs left for dead, is a scratch one that isn't asked."""
    script = f"""
        . {STACK}
        use_main; ENV_FILE={tmp_path}/.env.local RUN={tmp_path}/run LOGS={tmp_path}/logs DAGSTER_HOME_DIR={tmp_path}/run/dagster
        alive() {{ false; }}; port_up() {{ false; }}; fail_dead_runs() {{ :; }}; launch() {{ log "launch $1: not in a test"; return 1; }}
        {body}
    """
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30)


def _env(tmp_path: Path, key_line: str) -> Path:
    env = tmp_path / ".env.local"
    with open(env, "w", newline="") as f:
        f.write(FILE.format(key=key_line))
    env.chmod(0o600)
    return env


def _key(env: Path) -> str:
    return re.findall(r"^(?:export )?DJANGO_SECRET_KEY=(.*?)\r?$", env.read_bytes().decode(), re.M)[-1]


# --- a new file ----------------------------------------------------------------------------------


def test_a_new_file_gets_a_random_key_and_an_existing_one_is_left(tmp_path):
    keys = []
    for name in ("a", "b"):
        home = tmp_path / name
        home.mkdir()
        done = _bash(home, "step 'Write backend/.env.local' write_main_env; key_line")
        env = home / ".env.local"
        assert done.returncode == 0, done.stderr
        assert "created backend/.env.local" in done.stderr and done.stdout == ""  # a key of its own: nothing to say
        keys.append(_key(env))
        assert env.read_text() == EXAMPLE.replace(PUBLIC, keys[-1])  # that line alone
        assert oct(env.stat().st_mode & 0o777) == "0o600"
        assert keys[-1] not in done.stderr
        before = env.read_bytes()
        again = _bash(home, "step 'Write backend/.env.local' write_main_env")
        assert again.returncode == 0 and env.read_bytes() == before
        assert [p.name for p in home.iterdir()] == [".env.local"]  # nothing left beside it
    assert len({*keys, PUBLIC}) == 3 and all(re.fullmatch(r"[A-Za-z0-9_-]{64}", k) for k in keys)


# --- a public one is said --------------------------------------------------------------------------


@pytest.mark.parametrize(("line", "public"), [
    (f"DJANGO_SECRET_KEY={PUBLIC}\n", True),
    (f'DJANGO_SECRET_KEY="{PUBLIC}"\n', True),
    (f"export DJANGO_SECRET_KEY='{PUBLIC}'\r\n", True),
    (f"DJANGO_SECRET_KEY={PUBLIC}   # change it\n", True),
    (f"DJANGO_SECRET_KEY={OWN}\nDJANGO_SECRET_KEY={PUBLIC}\n", True),  # the last one counts
    ("DJANGO_SECRET_KEY=django-insecure-jsw-dev-only-change-me\n", True),  # the settings' own
    ("DJANGO_SECRET_KEY=\n", True),
    ('DJANGO_SECRET_KEY=""\n', True),
    ("", True),
    (f"DJANGO_SECRET_KEY={OWN}\n", False),
    (f"DJANGO_SECRET_KEY='{OWN}'\n", False),
    (f"DJANGO_SECRET_KEY={PUBLIC}\nDJANGO_SECRET_KEY={OWN}\n", False),
    (f"DJANGO_SECRET_KEY={PUBLIC}-and-more\n", False),
    ("DJANGO_SECRET_KEY=#with(signs$in=it\n", False),
])
def test_only_a_public_key_is_said(tmp_path, line, public):
    env = _env(tmp_path, line)
    before = env.read_bytes()
    done = _bash(tmp_path, "key_line")
    assert done.returncode == 0 and done.stderr == "" and env.read_bytes() == before
    if not public:
        assert done.stdout == ""
        return
    assert done.stdout.count("\n") == 1
    assert "secret key: this app's is public" in done.stdout and "./stack new-secret-key writes" in done.stdout
    assert "everybody signs in once more" in done.stdout
    assert not any(key in done.stdout for key in (PUBLIC, OWN, "django-insecure"))
    assert instances.services("instance: main\n" + done.stdout, {}, True) == []  # the app takes it for no service


def test_the_settings_fall_back_to_a_key_the_check_knows(tmp_path):
    """A missing key is the settings' own default, so that one must read as public too."""
    for name in ("settings.py", "settings_local.py"):
        text = (ROOT / "backend" / "server" / "server" / name).read_text()
        [default] = re.findall(r'"DJANGO_SECRET_KEY", "([^"]+)"', text)
        _env(tmp_path, f"DJANGO_SECRET_KEY={default}\n")
        assert "public" in _bash(tmp_path, "key_line").stdout


def test_an_instance_names_its_own_command(tmp_path):
    _env(tmp_path, "")
    assert "./stack new-secret-key --instance 9 writes" in _bash(tmp_path, "MODE=instance N=9; key_line").stdout


def test_no_env_file_yet_says_nothing(tmp_path):
    done = _bash(tmp_path, "key_line")
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


# Each step of ``start`` for real, in ``step``, but for what it does; ``{stops}`` is where it ends.
STEPS = """
    for f in check_host write_main_env ready_xstate load_env start_postgres make_dagster_db migrate_main start_services wait_services \
             infra_lines autostart_lines svc_line compose; do eval "$f() { :; }"; done
"""


@pytest.mark.parametrize(("line", "lines"), [(f"DJANGO_SECRET_KEY={PUBLIC}\n", 1), ("", 1), ("DJANGO_SECRET_KEY=\n", 1), (f"DJANGO_SECRET_KEY={OWN}\n", 0)])
def test_start_and_status_each_say_it_once(tmp_path, line, lines):
    _env(tmp_path, line)
    start = _bash(tmp_path, f"{STEPS} start")
    assert start.returncode == 0, start.stderr
    assert start.stderr.count("secret key") == lines and "secret key" not in start.stdout
    status = _bash(tmp_path, f"{STEPS} status")
    assert status.stdout.count("secret key") == lines and status.stdout.startswith("instance: main\n")
    assert not any(key in done.stdout + done.stderr for done in (start, status) for key in (PUBLIC, OWN))


@pytest.mark.parametrize("stops", ["check_host", "write_main_env", "start_postgres", "migrate_main", "start_services", "wait_services"])
@pytest.mark.parametrize("line", ["DJANGO_SECRET_KEY=\n", f"DJANGO_SECRET_KEY={PUBLIC}\n"])
def test_start_says_it_wherever_it_stops(tmp_path, line, stops):
    """With an empty key Django answers nothing at all, so ``start`` ends at its wait for the services: said before that,
    and before anything else that can stop it (the review's finding 3)."""
    _env(tmp_path, line)
    done = _bash(tmp_path, f"{STEPS} {stops}() {{ return 1; }}; start")
    assert done.returncode == 1 and "::step-failed::" in done.stderr
    assert done.stderr.count("secret key: this app's is public") == 1
    assert done.stderr.index("secret key") < done.stderr.index("::step::")


def test_another_checkouts_instance_is_refused_before_a_word_of_its_key(tmp_path):
    _env(tmp_path, "")
    done = _bash(tmp_path, f"{STEPS} MODE=instance N=9; own_instance() {{ log refused; exit 3; }}; start")
    assert (done.returncode, done.stderr) == (3, "refused\n")


# --- the key the api was started with ----------------------------------------------------------------

API = """
    mkdir -p "$RUN"; echo 4242 >"$RUN/api.pid"; ready_xstate() { :; }; keep_postgres() { :; }; load_env() { :; }; wait_svc() { :; }
    alive() { [ "$1" = api ] && [ -s "$RUN/api.pid" ]; }; stop_service() { rm -f "$RUN/$1.pid"; }; launch() { echo 4343 >"$RUN/$1.pid"; }
"""
STILL = "secret key: the api still has the public one it was started with"


def test_stopped_before_the_restart_status_still_says_the_apis_key_is_public(tmp_path):
    env = _env(tmp_path, f"DJANGO_SECRET_KEY={PUBLIC}\n")
    stopped = _bash(tmp_path, f"{API} restart() {{ exit 9; }}; new_secret_key")  # written, and then stopped
    assert stopped.returncode == 9 and _key(env) != PUBLIC
    for _ in range(2):  # as often as it is asked
        said = _bash(tmp_path, f"{API} key_line")
        assert said.stdout.count("\n") == 1 and STILL in said.stdout and "./stack restart api gives it that" in said.stdout
        assert instances.services("instance: main\n" + said.stdout, {}, True) == []
        assert not any(key in said.stdout for key in (PUBLIC, _key(env)))
    restarted = _bash(tmp_path, f"{API} restart api; key_line")
    assert restarted.returncode == 0, restarted.stderr
    assert "secret key" not in restarted.stdout + restarted.stderr


def test_a_file_changed_by_hand_is_no_change_to_the_api_that_runs(tmp_path):
    env = _env(tmp_path, f"DJANGO_SECRET_KEY={PUBLIC}\n")
    started = _bash(tmp_path, f"{API} rm \"$RUN/api.pid\"; start_svc api; key_line")
    assert "this app's is public" in started.stdout
    env.write_text(env.read_text().replace(PUBLIC, OWN))
    later = API.replace("4242", "4343")
    assert STILL in _bash(tmp_path, f"{later} key_line").stdout
    assert _bash(tmp_path, f"{API} key_line").stdout == ""  # another api since, started by who knows whom
    assert _bash(tmp_path, f"{later} rm \"$RUN/api.pid\"; key_line").stdout == ""  # none runs
    assert _bash(tmp_path, f"{later} stop_service api; start_svc api; key_line").stdout == ""


def test_an_instance_names_its_own_restart(tmp_path):
    _env(tmp_path, f"DJANGO_SECRET_KEY={OWN}\n")
    done = _bash(tmp_path, f"{API} MODE=instance N=9; echo 4242 >$RUN/api.public-key; key_line")
    assert "./stack restart api --instance 9 gives it that" in done.stdout


# --- update, which brings this to an app that exists --------------------------------------------------


@pytest.mark.parametrize(("line", "lines"), [(f"DJANGO_SECRET_KEY={PUBLIC}\n", 1), ("DJANGO_SECRET_KEY=\n", 1), (f"DJANGO_SECRET_KEY={OWN}\n", 0)])
@pytest.mark.parametrize("updated", [0, 1, 3])
def test_update_says_it_once_whatever_it_restarts(tmp_path, line, lines, updated):
    """Dagster restarted by it, the api not: a restart says it too when it is asked for by itself (below)."""
    _env(tmp_path, line)
    done = _bash(tmp_path, f"""{API} main_checkout_only() {{ :; }}; main_only() {{ :; }}; use_main() {{ :; }}; guard_dagster() {{ :; }}
        recorded_update() {{ update_restart dagster; echo '{{"updated": {{}}}}'; return {updated}; }}
        eval "$(declare -f main | sed 's#\\. "$ROOT/stack.d/main.sh"#:#')"; main update""")
    assert done.returncode == updated, done.stderr
    assert done.stderr.count("secret key") == lines and done.stdout == '{"updated": {}}\n'


def test_a_restart_says_it_so_the_update_that_brings_this_does(tmp_path):
    """That update is still the older ``./stack``'s, but what it restarts Dagster with is this one."""
    _env(tmp_path, f"DJANGO_SECRET_KEY={PUBLIC}\n")
    done = _bash(tmp_path, f"{API} guard_dagster() {{ :; }}; wait_svc() {{ return 1; }}; restart dagster")
    assert done.returncode == 1 and done.stderr.count("secret key: this app's is public") == 1  # before its wait, too


# --- a new one ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("line", [f"DJANGO_SECRET_KEY={PUBLIC}\r\n", f"export DJANGO_SECRET_KEY={OWN}  # mine\n",
                                  f"DJANGO_SECRET_KEY=older\nDJANGO_SECRET_KEY={OWN}\n"])
def test_a_new_key_changes_its_line_only(tmp_path, line):
    env = _env(tmp_path, line)
    before = env.read_bytes().split(b"\n")
    done = _bash(tmp_path, "new_secret_key; key_line")
    assert done.returncode == 0, done.stderr
    after = env.read_bytes().rstrip(b"\n").split(b"\n")
    changed = [i for i, (old, new) in enumerate(zip(before, after, strict=True)) if old != new]
    assert len(changed) == 1
    old, new = before[changed[0]], after[changed[0]]
    assert old.partition(b"=")[0] == new.partition(b"=")[0] and old.endswith(b"\r") == new.endswith(b"\r")
    assert re.fullmatch(r"[A-Za-z0-9_-]{64}", _key(env)) and _key(env) != OWN
    assert oct(env.stat().st_mode & 0o777) == "0o600"
    assert not any(key in done.stdout + done.stderr for key in (_key(env), OWN, PUBLIC))
    assert done.stdout == ""  # its own now: nothing more to say
    assert "the api isn't running" in done.stderr


def test_a_file_with_no_key_gets_the_line(tmp_path):
    env = _env(tmp_path, "")
    before = env.read_bytes()
    assert _bash(tmp_path, "new_secret_key").returncode == 0
    assert env.read_bytes() == before + b"\nDJANGO_SECRET_KEY=" + _key(env).encode() + b"\n"


def test_the_key_is_no_programs_argument(tmp_path):
    """What any user of the PC can read (``ps``): every program the change starts is recorded, arguments and all."""
    _env(tmp_path, f"DJANGO_SECRET_KEY={OWN}\n")
    fakes = tmp_path / "bin"
    fakes.mkdir()
    for name in ("awk", "head", "base64", "tr", "mv", "mktemp", "readlink", "dirname", "rm", "cat", "grep", "cut", "tail"):
        (fakes / name).write_text(f'#!/bin/bash\nprintf "%s\\n" "$0 $*" >>{tmp_path}/argv\nexec {shutil.which(name)} "$@"\n')
        (fakes / name).chmod(0o755)
    done = _bash(tmp_path, f"PATH={fakes}:$PATH; new_secret_key; key_line")
    argv = (tmp_path / "argv").read_text()
    assert done.returncode == 0 and "awk" in argv and "base64" in argv
    assert OWN not in argv and _key(tmp_path / ".env.local") not in argv


def test_a_linked_env_file_stays_a_link(tmp_path):
    real = tmp_path / "elsewhere"
    real.mkdir()
    _env(real, f"DJANGO_SECRET_KEY={PUBLIC}\n").rename(real / "env")
    (tmp_path / ".env.local").symlink_to(real / "env")
    assert _bash(tmp_path, "new_secret_key").returncode == 0
    assert (tmp_path / ".env.local").is_symlink() and _key(real / "env") != PUBLIC


def test_with_no_random_bytes_the_file_stays(tmp_path):
    env = _env(tmp_path, f"DJANGO_SECRET_KEY={PUBLIC}\n")
    before = env.read_bytes()
    done = _bash(tmp_path, "head() { :; }; new_secret_key")
    assert done.returncode != 0 and "::step-failed::Write a random secret key" in done.stderr
    assert env.read_bytes() == before and [p.name for p in tmp_path.iterdir()] == [".env.local"]


# --- the copy it writes ---------------------------------------------------------------------------------


def _killed(tmp_path: Path) -> tuple[Path, list[Path]]:
    """An app whose new-secret-key was killed outright (``kill -9``) with its copy written and not yet in place."""
    env = _env(tmp_path, f"DJANGO_SECRET_KEY={OWN}\n")
    before = env.read_bytes()
    done = _bash(tmp_path, "mv() { kill -9 $BASHPID; }; new_secret_key")
    assert done.returncode != 0 and env.read_bytes() == before
    return env, [p for p in tmp_path.iterdir() if p.is_file() and p != env]


def test_the_copy_has_a_name_git_ignores_and_the_example_doesnt(tmp_path):
    _, left = _killed(tmp_path)
    assert len(left) == 1 and oct(left[0].stat().st_mode & 0o777) == "0o600"  # what no program can prevent
    ignored = lambda name: subprocess.run(["git", "-C", ROOT, "check-ignore", "-q", "--no-index", f"backend/{name}"]).returncode == 0  # noqa: E731
    assert ignored(left[0].name) and ignored(".env.local") and not ignored(".env.local.example")


@pytest.mark.parametrize("then", ["new_secret_key", "step 'Write backend/.env.local' write_main_env"])
def test_a_copy_a_killed_one_left_goes_with_the_next_write_or_start(tmp_path, then):
    env, [left] = _killed(tmp_path)
    assert _bash(tmp_path, then).returncode == 0
    assert left.exists()  # a moment old: it could be another one's, being written
    old = time.time() - 300
    os.utime(left, (old, old))
    assert _bash(tmp_path, then).returncode == 0
    assert not left.exists() and [p.name for p in tmp_path.iterdir() if p.is_file()] == [env.name]


@pytest.mark.parametrize("signal", ["INT", "TERM", "HUP"])
def test_any_other_end_leaves_none(tmp_path, signal):
    env = _env(tmp_path, f"DJANGO_SECRET_KEY={OWN}\n")
    before = env.read_bytes()
    _bash(tmp_path, f"mv() {{ kill -{signal} $BASHPID; sleep 5; }}; new_secret_key")
    assert env.read_bytes() == before and [p.name for p in tmp_path.iterdir() if p.is_file()] == [env.name]


# --- and then ---------------------------------------------------------------------------------------------


def test_the_api_that_runs_is_restarted_and_nothing_else(tmp_path):
    _env(tmp_path, f"DJANGO_SECRET_KEY={PUBLIC}\n")
    done = _bash(tmp_path, 'mkdir -p "$RUN"; alive() { [ "$1" = api ]; }; restart() { echo "restart $*"; }; new_secret_key')
    assert done.returncode == 0 and done.stdout == "restart api\n"
    assert "everybody signs in once more; agents' tokens go on" in done.stderr


def test_a_checkout_with_no_env_file_or_no_instance_is_refused(tmp_path):
    done = _bash(tmp_path, "new_secret_key")
    assert done.returncode == 2 and "./stack start makes it" in done.stderr
    done = _bash(tmp_path, "held_instance() { :; }; main new-secret-key --instance auto")
    assert done.returncode == 2 and "this checkout holds no instance" in done.stderr
