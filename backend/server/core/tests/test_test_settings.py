"""What the tests' settings change for speed is theirs alone (JSW-175)."""

from pathlib import Path

from django.conf import global_settings
from django.contrib.auth.hashers import get_hasher, identify_hasher, make_password

from server import settings as app_settings

SETTINGS = Path(app_settings.__file__).parent


def test_only_the_tests_settings_name_a_password_hasher():
    """The app keeps Django's own hashers, slow on purpose: neither ``settings.py`` nor ``settings_local.py``, which every
    real process runs with, names any. A fast one there would weaken every real password. ``settings_local`` is read, not
    loaded: loading it puts ``backend/.env.local`` into this process's environment."""
    named = {path.name for path in SETTINGS.glob("*.py") if "PASSWORD_HASHERS" in path.read_text()}
    assert {"settings.py", "settings_local.py", "settings_pytest.py"} <= {p.name for p in SETTINGS.glob("*.py")}
    assert named == {"settings_pytest.py"}
    assert not hasattr(app_settings, "PASSWORD_HASHERS")
    assert "MD5" not in global_settings.PASSWORD_HASHERS[0]


def test_the_tests_hash_with_the_fast_one():
    assert get_hasher().algorithm == identify_hasher(make_password("x")).algorithm == "md5"
