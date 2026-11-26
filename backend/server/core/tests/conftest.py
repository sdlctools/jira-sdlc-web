import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def fresh_cache():
    """Each test starts with an empty cache: the login throttle (10/min) counts in it, and a suite
    that signs in more than ten times a minute would otherwise get 429 from the eleventh test on."""
    cache.clear()
    yield
