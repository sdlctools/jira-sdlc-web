# ruff: noqa: F403, F405
"""Test settings on Postgres: CI's backend job (JSW-28), chosen with ``DJANGO_SETTINGS_MODULE``.

Local runs stay on SQLite (``settings_pytest``, the default in ``pytest.ini``); CI runs the same suite
on Postgres 17, the app's own database, so a query only Postgres refuses (a lock, a type, an order)
fails there rather than on the stack. Everything but the database is ``settings_pytest``'s.

The server comes from the environment (``POSTGRES_HOST``, ``POSTGRES_PORT``, ``POSTGRES_USER``,
``POSTGRES_PASSWORD``, ``POSTGRES_DB``); the user must be allowed to create the test database
(``test_<POSTGRES_DB>``), which Django creates and drops around the run.
"""

import os

from .settings_pytest import *

DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql",
    "NAME": os.environ.get("POSTGRES_DB", "jsw"),
    "USER": os.environ.get("POSTGRES_USER", "jsw"),
    "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
    "HOST": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
    "PORT": os.environ.get("POSTGRES_PORT", "5432"),
}}
