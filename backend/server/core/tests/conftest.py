import pytest
from django.core.cache import cache
from django.db import connection

from core.tests.pg_locking import check_locking


@pytest.fixture(autouse=True)
def fresh_cache():
    """Each test starts with an empty cache: the login throttle (10/min) counts in it, and a suite
    that signs in more than ten times a minute would otherwise get 429 from the eleventh test on."""
    cache.clear()
    yield


@pytest.fixture(autouse=True)
def postgres_locking(monkeypatch):
    """Every locking query a test runs is held to Postgres's rule, which SQLite doesn't apply (JSW-24). On
    Postgres (CI, ``settings_pytest_pg``: JSW-28) the guard is off: Postgres applies its own rule."""
    if connection.vendor == "sqlite":
        check_locking(monkeypatch)
    yield
