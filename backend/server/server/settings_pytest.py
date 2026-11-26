# ruff: noqa: F403, F405
"""Test settings: base settings with in-memory SQLite, no .env needed."""

from .settings import *

SECRET_KEY = "jsw-test-secret-key"

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}

# The fake claude of the run tests takes its instructions from these (core/tests/test_setup_runs.py).
JSW_RUN_ENV_PASS = "FAKE_CLAUDE,FAKE_ARGS,FAKE_OUT,FAKE_QUESTION"
