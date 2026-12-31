# ruff: noqa: F403, F405
"""Test settings: base settings with a throwaway SQLite file, no .env needed.

The database is a file, not ``:memory:`` (JSW-13). Several tests run the app in threads: a run's
worker thread, and ``live_server``'s request threads (the permit server calls the API). An
in-memory SQLite test database is Django's shared-cache ``file:memorydb_default?mode=memory&cache=shared``,
and with it

- ``live_server`` hands its threads the test thread's own connection object, so a request ending
  its transaction ends the test thread's too: ``emit()`` then finds no open transaction;
- the other threads' connections share one cache with table-level locks, which fail at once with
  "database table is locked" (the busy timeout doesn't apply), and the thread that failed can be
  left running into the next test.

A file gives every thread its own connection to one database, WAL lets reads go on beside a write,
and ``IMMEDIATE`` transactions with a busy timeout make a writer wait its turn instead of failing.
The file is per process (concurrent suites in two worktrees don't share it); Django creates it and
deletes it at the end of the run.
"""

import atexit
import os
import shutil
import tempfile

from .settings import *

SECRET_KEY = "jsw-test-secret-key"

_DB = os.path.join(tempfile.gettempdir(), f"jsw-pytest-{os.getpid()}")
DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": f"{_DB}.sqlite3",  # never opened: the tests use TEST's
    "TEST": {"NAME": f"{_DB}-test.sqlite3"},
    # synchronous=OFF: a save doesn't wait for the disk; the file is thrown away at the end (JSW-175).
    "OPTIONS": {"timeout": 30, "transaction_mode": "IMMEDIATE",
                "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=OFF;"},
}}

# A fast hasher, for the tests alone (JSW-175): Django's own is slow on purpose, and the suite signs in hundreds of
# times. The app's settings name none, so it keeps Django's (core/tests/test_test_settings.py says so).
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# The app's own files: a scratch folder of this run's, never the checkout's data/ (JSW-175). Each test has one of its own
# over it (core/tests/conftest.py); this is what a thread finds that outlives its test or the whole run, and what a
# program it starts is told. Removed when this process ends, which waits for its threads; a run that is killed leaves it
# in the temporary folder, beside its database.
JSW_DATA_ROOT = Path(f"{_DB}-data")
os.environ["JSW_DATA_ROOT"] = str(JSW_DATA_ROOT)
atexit.register(shutil.rmtree, JSW_DATA_ROOT, ignore_errors=True)

# A merge call that ends unknown isn't asked again here (JSW-179): its pauses are minutes. The tests of the asking
# (core/tests/test_landing_late.py) set them, on a clock of their own.
JSW_LANDING_RETRY_S = ()

# The fake claude of the run tests takes its instructions from these (core/tests/test_setup_runs.py).
JSW_RUN_ENV_PASS = "FAKE_CLAUDE,FAKE_ARGS,FAKE_OUT,FAKE_QUESTION,FAKE_RESULT,FAKE_SLEEP,FAKE_NOTICE"

# The main app, whatever the shell running the tests says (JSW-29): a test makes the app an instance by overriding
# these (core/tests/test_instance_guard.py).
JSW_INSTANCE = None
JSW_INSTANCE_HOME = ""
# Made again: settings.py named them after the shell's instance, when it has one.
SESSION_COOKIE_NAME, CSRF_COOKIE_NAME = cookie_names(REPO_DIR)

# What station/ reads of this machine (core/this_station.py): never this machine's own Dagster or its update record.
DAGSTER_GRAPHQL_URL = "http://127.0.0.1:9/graphql"
JSW_UPDATE_RECORD = Path(f"{_DB}-no-such-update")
