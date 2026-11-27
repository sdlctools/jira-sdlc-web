# ruff: noqa: F403, F405
"""Local settings: base settings plus Postgres from ``backend/.env.local`` (python-dotenv)."""

import os

from dotenv import load_dotenv

from .settings import *

load_dotenv(BACKEND_DIR / ".env.local")

# Re-read after loading .env.local: the base settings consumed the environment before it.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "django-insecure-jsw-dev-only-change-me")
DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
JSW_STACK_CONFS_EXTRA = os.environ.get("JSW_STACK_CONFS_EXTRA", "")

# An instance (./stack --instance N) answers only to its own name, i<N>.localhost (JSW-30), so its
# session cookie is its own: JSW_ALLOWED_HOSTS, a comma list.
ALLOWED_HOSTS = [
    h.strip() for h in os.environ.get("JSW_ALLOWED_HOSTS", "").split(",") if h.strip()
] or ["127.0.0.1", "localhost"]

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
