"""Bootstrap Django inside the Dagster process (copied from controlfreak@ada8bed).

Puts ``backend/server`` on ``sys.path``, sets ``DJANGO_SETTINGS_MODULE`` (a value already in the
environment wins; default ``server.settings_local``) and calls ``django.setup()``. Safe to call
many times. Import Django models only after calling ``setup()``.
"""

import os
import sys
from pathlib import Path

import django

DJANGO_ROOT = Path(__file__).resolve().parent.parent / "backend" / "server"
DEFAULT_SETTINGS = "server.settings_local"

_done = False


def setup() -> None:
    global _done
    if _done:
        return
    root = str(DJANGO_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", DEFAULT_SETTINGS)
    django.setup()
    _done = True
