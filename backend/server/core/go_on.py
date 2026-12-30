"""**From which run a line of runs goes on** (JSW-177): the one place that says it. A line is what goes on as one, as a
playground's chat: its turns, each of which resumes the one before (``chains``).

It goes on from its last run that has a conversation (``last_with_conversation``). One that never had any is passed over:
cancelled or failed while it was queued, or ended before Claude's first message (``session_made``).
"""

from __future__ import annotations

import json

from .models import Run


def session_made(run: Run) -> bool:
    """Whether claude made ``run``'s session: its stream holds claude's own message (an ``assistant`` event), which
    claude writes to the session's transcript as it goes. A run that failed to spawn, was refused after its claim or
    was stopped before claude answered has none, and its session id, chosen at the claim, names a conversation claude
    never wrote: ``--resume`` on it answers ``No conversation found``."""
    from .setup_runs import run_dir

    try:
        with open(run_dir(run) / "stream.jsonl", encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"assistant"' not in line:  # cheap skip
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict) and event.get("type") == "assistant":
                    return True
    except OSError:
        return False
    return False


def chains(rows) -> dict[int, int]:
    """Each run's chain, by its first run's id. ``rows``: ``(id, revises_id)``, oldest first (a run only ever revises an
    older one)."""
    found: dict[int, int] = {}
    for pk, revises in rows:
        found[pk] = found.get(revises, pk)
    return found


def last_with_conversation(rows: list[Run]) -> Run | None:
    """The latest of ``rows`` (a line, oldest first) whose session claude made: where the line goes on from."""
    return next((run for run in reversed(rows) if run.session_id and session_made(run)), None)
