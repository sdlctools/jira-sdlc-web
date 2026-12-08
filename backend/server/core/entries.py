"""The app's confirmed entry to the user's commands (JSW-92, the user's decision "Same app-confirmed entry"; D16).

The user's commands (merge, land, relink, confirm-fixes, dismiss, override, release-hold) are the plugin's
(``repos.sh``), never the app's. The plugin runs them through ``user.sh`` (a permission the user grants) or through
this entry: a decision in the app (the user's click on the story page or on Merge, or an agent's merge by policy under
the user's away box) made a row (a :class:`Landing`, a :class:`StoryAction`); the job that runs it makes a
:class:`UserEntry` for each ``repos.sh`` call (``mint``) and hands its id and secret to that call alone
(``entry_env``). ``repos.sh`` asks the app (``jsw.sh entry check``, ``GET entries/<id>/confirm/``) before it reads
anything, and ``confirm`` answers: the plugin's contracts/user-entry.txt and jsw-api.txt ``entry-confirm``.

One rule for every command, so the landing's merge is one case of it, not a second mechanism.
"""

from __future__ import annotations

import secrets

from django.db import transaction
from django.utils import timezone

from .models import Landing, Project, StoryAction, UserEntry

# What a command's repos.sh call must never inherit from the app's own environment: it is neither a run nor user.sh, and
# it asks the app as no session and no conversation (``confirm`` refuses those).
NOT_HANDED = ("JSW_RUN", "JSW_USER_SH", "JSW_TOKEN", "JSW_JOB", "CLAUDE_CODE_SESSION_ID")


class NotConfirmed(Exception):
    """``confirm`` refuses: the message says why; ``status`` the HTTP answer (404 for no such entry)."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def mint(project: Project, key: str, command: str, *, by: str, started: str = "user", landing: Landing | None = None,
         story_action: StoryAction | None = None) -> UserEntry:
    """A new entry for one ``repos.sh`` call of ``command`` on ``key``, from the row the decision made."""
    if command not in UserEntry.COMMANDS:
        raise ValueError(f"{command} isn't one of the user's commands")
    return UserEntry.objects.create(project=project, issue_key=key, command=command, started=started,
                                    requested_by=by[:40], secret=secrets.token_urlsafe(32), landing=landing,
                                    story_action=story_action)


def entry_env(entry: UserEntry) -> dict:
    """The entry for that one subprocess: its id and secret, and where the app is. ``None`` drops a key."""
    from .jobs import app_url

    return {"JSW_ENTRY": str(entry.pk), "JSW_ENTRY_SECRET": entry.secret, "JSW_URL": app_url(),
            **{key: None for key in NOT_HANDED}}


def _owner_refusal(entry: UserEntry) -> str:
    """The row the decision made is still the one running this command: its job is the only caller."""
    if entry.landing_id is not None:
        if entry.landing.status != "running":
            return f"entry {entry.pk}'s landing {entry.landing_id} is {entry.landing.status}, not running"
        if entry.started == "policy":
            from .merge_policy import setting_refusal

            return setting_refusal(entry.landing_id) or ""  # the user's setting, read again now
        return ""
    if entry.story_action_id is not None:
        if entry.story_action.status != "running":
            return f"entry {entry.pk}'s step {entry.story_action_id} is {entry.story_action.status}, not running"
        return ""
    return f"entry {entry.pk} has no landing or step that runs it"


def confirm(entry_id: int, key: str, command: str, *, secret: str, caller: str = "", conversation: str = "") -> dict:
    """The plugin asks before any user command run through the entry: entry ``entry_id`` is ``command`` on ``key``,
    unused, made by the user or by policy under the user's setting, and asked by the job that runs it (only it holds the
    secret; a call carrying a session's or a run's token, ``caller`` the actor's kind, or a Claude Code conversation is
    refused, so an agent can't confirm one, by its id or otherwise). Confirming uses it. :class:`NotConfirmed` says why
    not."""
    with transaction.atomic():
        row = (UserEntry.objects.select_for_update(of=("self",)).select_related("landing", "story_action")
               .filter(pk=entry_id).first())
        if row is None:
            raise NotConfirmed(f"no entry {entry_id}", status=404)
        if caller in ("agent", "run") or conversation:
            raise NotConfirmed("a session's, a run's or a conversation's call can't confirm an entry: only its own job can")
        if not secrets.compare_digest(row.secret, secret or ""):
            raise NotConfirmed(f"entry {row.pk}'s secret doesn't match")
        if row.used is not None:
            raise NotConfirmed(f"entry {row.pk} was used")
        if row.issue_key != key:
            raise NotConfirmed(f"entry {row.pk} is {row.issue_key}'s, not {key}'s")
        if row.command != command:
            raise NotConfirmed(f"entry {row.pk} is {row.command}, not {command}")
        if why := _owner_refusal(row):
            raise NotConfirmed(why)
        row.used = timezone.now()
        row.save(update_fields=["used"])
    return {"confirmed": True, "entry": row.pk, "key": row.issue_key, "command": row.command, "started": row.started,
            "by": row.requested_by}


def parse_command(out: str) -> dict:
    """A user command's answer through the entry (contracts/user-entry.txt; its lines are user-commands.txt's):
    ``entry`` (``{id, started}`` or None), ``error`` (merge's reason, shown as is), and every other ``key=value`` line,
    a key seen twice kept as a list."""
    answer: dict = {"entry": None, "error": "", "lines": {}}
    for line in (out or "").splitlines():
        name, sep, value = line.partition("=")
        if not sep or not name or " " in name:
            continue
        if name == "entry":
            ident, _, started = value.partition(" ")
            answer["entry"] = {"id": int(ident), "started": started} if ident.isdigit() else None
        elif name == "error":
            answer["error"] = answer["error"] or value
        elif name in answer["lines"]:
            have = answer["lines"][name]
            answer["lines"][name] = [*have, value] if isinstance(have, list) else [have, value]
        else:
            answer["lines"][name] = value
    return answer
