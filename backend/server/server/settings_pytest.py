# ruff: noqa: F403, F405
"""Test settings: base settings with in-memory SQLite, no .env needed."""

from .settings import *

SECRET_KEY = "jsw-test-secret-key"

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
