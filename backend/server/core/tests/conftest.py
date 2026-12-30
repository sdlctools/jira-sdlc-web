import pytest
from django.core.cache import cache
from django.db import connection

from core.tests.pg_locking import check_locking


@pytest.fixture(autouse=True)
def fresh_cache():
    """Each test starts with an empty cache: the login throttle (10/min) counts in it, and a suite
    that signs in more than ten times a minute would otherwise get 429 from the eleventh test on."""
    cache.clear()
    from core import landing

    landing._BEHIND.clear()  # behind's kept answers (JSW-27), keyed by instance id: the ids repeat across tests
    yield


@pytest.fixture(autouse=True)
def scratch_config_home(tmp_path, monkeypatch):
    """Credential profiles (JSW-37) live under $XDG_CONFIG_HOME: no test reads or writes the machine's real ones."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    # Job kinds (JSW-63) look for skills under ~/.claude: a scratch one, never the machine's.
    monkeypatch.setenv("JSW_CLAUDE_DIR", str(tmp_path / "claude-home"))
    # A playground's page reads its sessions' subagents under ~/.claude/projects (core.subagents): the same.
    monkeypatch.setenv("JSW_CLAUDE_PROJECTS_DIR", str(tmp_path / "claude-home" / "projects"))
    yield


@pytest.fixture(autouse=True)
def scratch_data_root(tmp_path, monkeypatch, settings):
    """The app's own files (``JSW_DATA_ROOT``: reports, op logs, run streams, transcript copies): a scratch folder for
    each test, in the settings and for the programs it starts, never the checkout's ``data/`` (JSW-175). What is written
    outside the temporary folder all the same is refused: ``write_guard.py``."""
    settings.JSW_DATA_ROOT = tmp_path / "app-data"
    monkeypatch.setenv("JSW_DATA_ROOT", str(tmp_path / "app-data"))


@pytest.fixture(autouse=True)
def postgres_locking(monkeypatch):
    """Every locking query a test runs is held to Postgres's rule, which SQLite doesn't apply (JSW-24). On
    Postgres (CI, ``settings_pytest_pg``: JSW-28) the guard is off: Postgres applies its own rule."""
    if connection.vendor == "sqlite":
        check_locking(monkeypatch)
    yield


@pytest.fixture(autouse=True)
def an_old_database(monkeypatch):
    """Lost work is silent for longer than the database is up (``core.liveness``); CI's Postgres starts with the suite."""
    monkeypatch.setattr("core.liveness.database_since", lambda: None)


@pytest.fixture(autouse=True)
def documented_events():
    """Every event a test makes the app emit is a type ``docs/events.md`` lists (JSW-42): the outbox is a contract, and
    a type the doc doesn't name is a change to it nobody wrote down. The check covers the types made at run time (an
    f-string's, liveness's), which ``test_events_doc``'s scan of the code can't read."""
    from django.db.models.signals import post_save

    from core.models import Event
    from core.tests.test_events_doc import documented

    seen: list[str] = []

    def record(sender, instance, created, **kwargs):
        if created:
            seen.append(instance.type)

    post_save.connect(record, sender=Event, dispatch_uid="documented_events")
    yield
    post_save.disconnect(sender=Event, dispatch_uid="documented_events")
    missing = sorted(set(seen) - documented())
    assert not missing, f"emitted, but docs/events.md doesn't list them: {missing}"


@pytest.fixture(autouse=True)
def world(monkeypatch):
    """What a run's record is read from (JSW-128), a test's to set: ``keys``, the issues an assigner run's account
    created in Jira in its window (a list, or a function of the run), and ``prs``, an executor's or a reviewer's PRs on
    GitHub (``[{url, slug, number}]``, or a function of the run). None by default: no test reaches Jira or GitHub. The
    real reads are ``core.setup_runs.world_keys`` and ``world_prs``, tested on their own with this undone. A Stack tab
    step's delivery (JSW-132, ``core.setup_runs.deliver``: git pushes and ``gh``) delivers nothing: ``delivery``,
    ``(prs, pr_url, error)``; test_setup_runs.py puts the real one back, over a faked ``repos.sh``."""
    from types import SimpleNamespace

    state = SimpleNamespace(keys=[], prs=[], delivery=([], "", ""))

    def read(value, run):
        return list(value(run) if callable(value) else value)

    monkeypatch.setattr("core.setup_runs.world_keys", lambda run: read(state.keys, run))
    monkeypatch.setattr("core.setup_runs.world_prs", lambda run: [dict(p) for p in read(state.prs, run)])
    monkeypatch.setattr("core.setup_runs.deliver", lambda run, branch, outcome, report: state.delivery)
    return state
