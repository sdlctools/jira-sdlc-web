"""A playground's chat (JSW-124, PG4; the story JSW-119, idea 30 Q1): its live session, beside its running instance.

Each message is one **turn**: a ``Run`` of kind ``playground`` in the playground's worktree (``instance``), whose prompt
is the message as it was written. The first turn starts a Claude session there; every later one resumes it (``revises``
the turn before, ``--resume`` its session id: ``core.setup_runs``), so the chat is one conversation and its transcript
is the turns' streams in order. A turn holds the worktree as any worktree run does (``setup_runs.HOLDS_WORKTREE``): one
at a time, never beside an executor, a wipe or a Discard. Its asks and permissions are cards (``core.asks``), answered as
any run's (``projects/<slug>/runs/<id>/asks/<ask>/answer/``); its stop and its usage-limit resume are any run's too.

Its rules (``RULES``) go with every turn as ``--append-system-prompt``, so a resumed or compacted session keeps them:
work in the worktree, **commit every change on** ``playground/<name>`` (in the repo it is in), never push, open a PR or
make an issue (Convert to issue, JSW-123, does that). The playground's history is then its branch's: what Convert
renames, and what ``repos.sh diff`` shows on its page.

| who | what |
| -- | -- |
| ``GET playgrounds/<id>/chat/`` | anyone: the chat (``read``): its turns, oldest first, each its run (``setup_runs.payload``) with its ``message`` and ``reply`` (the turn's final text, "" until it ends), and whether a message can be sent now (``refusal``) |
| ``POST playgrounds/<id>/chat/`` ``{message}`` | the ``run`` scope (a session with a lane is refused: a playground is on no issue): the next turn queued (``say``): 201 with its run, 409 with the reason |

**After Convert to issue** the row is an issue's (its ``kind`` ``issue``, JSW-123), at the same path: its turns stay
its own (by ``instance``), so the chat is read on the issue view, and no new turn is taken (``refusal``): the issue's
work is the executor's from then on.
"""

from __future__ import annotations

import os

from . import instance_guard
from .models import Instance, Run

MESSAGE_MAX = 16000  # setup_runs.NOTE_MAX: a turn's message is its run's note
TURNS_MAX = 200

RULES = """You are working in a playground of the project {project}: a git worktree at {worktree} on the branch {branch} \
(in the root and in every member repo), with no Jira issue yet. Someone is working with you live from the jira-sdlc \
web app's chat: each message they send is one turn of this session, and your final message of the turn is your reply.

- Make the change asked for, in this worktree only.
- Commit every change you make on {branch} before you end your turn, in the repo it is in (a member's change in that \
member; never stage a member's folder in the root), with a short message saying what it does: the playground's \
history is its branch's.
- Never push, never open a pull request, never create a Jira issue: Convert to issue does that later.
- The playground's running instance: {urls}. Use it to check your change, as the person can in their browser.
- Ask (AskUserQuestion) when something is unclear rather than guessing.
- End each turn with a short reply: what you did, and the commits it made."""


class ChatRefused(Exception):
    pass


def turns(instance: Instance):
    """The chat's turns, oldest first: its own ``playground`` runs, by ``instance`` (they stay its own after a Convert
    moves its branch, JSW-123)."""
    return Run.objects.filter(kind="playground", instance=instance).order_by("created", "pk")


def refusal(instance: Instance) -> str:
    """Why no message can be sent to this chat now ("" = one can): the turn under way, or the row itself."""
    if instance.kind != "playground":  # a converted one (JSW-123) is an issue's row now, with the turns it had
        return ("this playground was converted to an issue: its chat is kept, read only, and its work is the issue's "
                "now" if turns(instance).exists() else "only a playground has a chat")
    if instance.retired:
        return instance.retired_refusal
    from .playgrounds import made

    if not made(instance) or not os.path.isdir(instance.worktree_path):
        return "its worktree isn't made yet" if not made(instance) else "its worktree is gone"
    from .setup_runs import LIVE

    if (live := turns(instance).filter(status__in=LIVE).last()) is not None:
        return f"turn {live.pk} is {live.status}: wait for its reply, or stop it"
    return ""


def say(instance: Instance, message, *, by: str, agent=None) -> Run:
    """The next turn: ``message`` sent to the playground's session, queued as a run in its worktree. The first starts
    the session; a later one resumes the last turn that had one. :class:`ChatRefused` with the reason, nothing queued."""
    from .setup_runs import RunRefused, queue_run

    # Before the row's own refusals (JSW-29): an instance acts on its own worktree only.
    instance_guard.check(instance_guard.instance_refusal(instance))
    if not isinstance(message, str) or not message.strip():
        raise ChatRefused("say something: the message is empty")
    if len(message) > MESSAGE_MAX:
        raise ChatRefused(f"the message is longer than {MESSAGE_MAX} characters")
    if reason := refusal(instance):
        raise ChatRefused(reason)
    previous = turns(instance).exclude(session_id="").last()
    try:
        return queue_run(instance.project, "playground", by=by, note=message, instance=instance, revises=previous,
                         agent=agent)
    except RunRefused as exc:
        raise ChatRefused(str(exc)) from None


def rules(run: Run) -> str:
    """A turn's standing rules (``RULES``), for its playground as it is now."""
    instance = run.instance
    found = (instance.urls or {}) if instance is not None else {}
    urls = ", ".join(f"{label} {url}" for label, url in found.items()) or "none read yet (it may be stopped)"
    branch = instance.branch if instance is not None else "its playground branch"
    return RULES.format(project=run.project.name, worktree=run.checkout_path, branch=branch, urls=urls)


def turn_payload(run: Run) -> dict:
    """A turn: its run as every run reads (``setup_runs.payload``), with the message it was sent and its reply."""
    from .setup_runs import payload

    return {**payload(run), "message": run.note, "reply": run.report}


def read(instance: Instance) -> dict:
    """The chat: the playground, its turns (the last ``TURNS_MAX``, oldest first), the session they share, and why no
    message can be sent now ("" = one can)."""
    from .playgrounds import made, name_of

    rows = list(turns(instance).select_related("profile", "project").order_by("-created", "-pk")[:TURNS_MAX])[::-1]
    sessions = [r.session_id for r in rows if r.session_id]
    from .setup_runs import LIVE

    live = next((r.pk for r in reversed(rows) if r.status in LIVE), None)
    return {
        "playground": {
            "id": instance.pk, "kind": instance.kind, "name": name_of(instance), "branch": instance.branch,
            "issue_key": instance.issue_key, "state": instance.state, "urls": instance.urls,
            "worktree_path": instance.worktree_path if made(instance) else "",
            "project": {"slug": instance.project.slug, "name": instance.project.name},
        },
        "session_id": sessions[-1] if sessions else None,
        "turns": [turn_payload(r) for r in rows],
        "count": turns(instance).count(),
        "live": live,
        "refusal": refusal(instance),
    }
