# ruff: noqa: F403, F405
"""Local settings: base settings plus Postgres from ``backend/.env.local`` (python-dotenv)."""

import os

from django.core.exceptions import ImproperlyConfigured
from dotenv import dotenv_values, load_dotenv

from .settings import *

_ENV_LOCAL = BACKEND_DIR / ".env.local"
# The instance marker (JSW-29) comes only from an instance's own env file. Refused here, at its source, and not just
# skipped: ./stack's main mode sources .env.local into Dagster's environment, so a JSW_INSTANCE line would make the
# main app's Dagster an instance while its API isn't one. ./stack start refuses with the same reason.
if "JSW_INSTANCE" in dotenv_values(_ENV_LOCAL):
    raise ImproperlyConfigured(
        f"{_ENV_LOCAL} sets JSW_INSTANCE: only an instance's own env file may (./stack --instance N writes it), "
        "so remove that line"
    )

load_dotenv(_ENV_LOCAL)

# Re-read after loading .env.local: the base settings consumed the environment before it.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "django-insecure-jsw-dev-only-change-me")
DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
JSW_STACK_CONFS_EXTRA = os.environ.get("JSW_STACK_CONFS_EXTRA", "")
DAGSTER_GRAPHQL_URL = os.environ.get("DAGSTER_GRAPHQL_URL", "").strip() or "http://127.0.0.1:8690/graphql"
JSW_STATION_NAME = os.environ.get("JSW_STATION_NAME", "").strip()
JSW_MAIN_URL = os.environ.get("JSW_MAIN_URL", "").strip() or "http://127.0.0.1:8790"

# An instance (./stack --instance N) answers only to its own name, i<N>.localhost (JSW-30), so its
# session cookie is its own: JSW_ALLOWED_HOSTS, a comma list.
ALLOWED_HOSTS = [
    h.strip() for h in os.environ.get("JSW_ALLOWED_HOSTS", "").split(",") if h.strip()
] or ["127.0.0.1", "localhost"]

# A station's LAN bind (JSW-45): ./stack also runs the main app's API on this address (one of the machine's own,
# opt-in, in this machine's backend/.env.local only), so its Host is accepted too. Off loopback every request needs a
# token or a staff session (core/front_door.py).
JSW_LAN_BIND = os.environ.get("JSW_LAN_BIND", "").strip()
_LAN_HOST = f"[{JSW_LAN_BIND}]" if ":" in JSW_LAN_BIND else JSW_LAN_BIND  # Django's form of an IPv6 host
if _LAN_HOST and _LAN_HOST not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(_LAN_HOST)

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "jsw"),
        "USER": os.environ.get("POSTGRES_USER", "jsw"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        "PORT": os.environ.get("POSTGRES_PORT", "53190"),
    }
}
