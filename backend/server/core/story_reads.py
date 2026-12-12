"""What the read model knows about stories, for the modules ``core.stories`` itself imports (JSW-125).

``core.stories`` imports ``liveness``, which imports ``asks`` → ``jobs`` → ``epics``, and ``epics`` needs these few
reads: when they lived in ``core.stories``, a process whose first app import was ``core.stories`` (Dagster's
``story_action`` op) failed on the cycle. This module sits at its base: it imports only ``models`` and ``machine``
(whose own imports of the app are all inside functions), never a module that could lead back to ``core.stories``.
``core.stories`` re-exports each name, so its callers don't change; ``core/tests/test_imports.py`` fails if a cycle
comes back, here or anywhere in ``core``.
"""

from __future__ import annotations

from . import machine
from .models import Project, Story

EPIC_TYPE = "epic"


def stories_among(project: Project | int, keys=None) -> set[str]:
    """The stories among ``keys`` (every one the app knows when None), as the plugin's machine last read them
    (``repos.sh next``'s ``kind=story``, ``core.machine``, JSW-92). The app keeps no rule of its own for what a story is:
    an issue the machine hasn't read yet is no story here until it has."""
    return machine.stories(project, keys)


def kept(project: Project, key: str) -> Story | None:
    return Story.objects.filter(project=project, issue_key=key).first()
