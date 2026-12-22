"""A playground's chat (JSW-124, PG4; the story JSW-119, idea 30 Q1): its live session, beside its running instance.

Each message is one **turn**: a ``Run`` of kind ``playground`` in the playground's worktree (``instance``), whose prompt
is the message as it was written. The first turn starts a Claude session there; every later one resumes it (``revises``
the last turn whose session claude made, ``--resume`` its session id: ``core.setup_runs``), so the chat is one
conversation and its transcript is the turns' streams in order. A message sent **fresh** (backlog 688) starts a new
session instead: its turn resumes nothing (no ``revises``), and the turns after it resume it. A session id is chosen when a turn starts, before
claude does; a turn that never got as far as claude's first message (it failed to spawn, was refused after its claim,
was stopped first) made no session, and its id is never resumed (``resumable_turn``): the next message resumes the
turn before it, or starts a new session when none made one. A turn holds the worktree as any worktree run does (``setup_runs.HOLDS_WORKTREE``): one
at a time, never beside an executor, a Convert to issue, a wipe or a Discard (the chat takes no message meanwhile). Its asks and permissions are cards (``core.asks``), answered as
any run's (``projects/<slug>/runs/<id>/asks/<ask>/answer/``); its stop and its usage-limit resume are any run's too.

Its rules (``RULES``) go with every turn as ``--append-system-prompt``, so a resumed or compacted session keeps them:
work in the worktree, **commit every change on** ``playground/<name>`` (in the repo it is in), never push, open a PR or
make an issue (Convert to issue, JSW-123, does that). The playground's history is then its branch's: what Convert
renames, and what ``repos.sh diff`` shows on its page.

**Pictures** (backlog 917): a message can bring up to ``IMAGES_MAX`` images, sent in the same request, so none is
uploaded that isn't sent. All or nothing: a refused image, or a refused turn, queues no run and keeps no file. Each is
kept in the app's file store (``core.files``; the message is its caption) and the turn's run points at it
(``Run.files``); the turn's prompt names each one's path (``prompt``), which claude opens with Read, an allowed tool
wherever the file is, so no permission card. Pictures alone are a message too: its text is empty, and the prompt says so.
The files stay, and their paths are in the session's own conversation, so a resume after the usage limit, or any later
turn, can open them again.

| who | what |
| -- | -- |
| ``GET playgrounds/<id>/chat/`` | anyone: the chat (``read``): its turns, oldest first, each its run (``setup_runs.payload``) with its ``message``, its ``files`` (the pictures sent with it: ``{id, name, type, size, url, missing}``, ``missing`` when their bytes aren't on this machine, as in an instance's copy) and ``reply`` (the turn's final text, "" until it ends), the session the next message resumes (``session_id``, and ``resume``: its id, how many turns it has had, its last turn's context and the model's window, null = unknown; both null when the next message starts one), the other run holding its worktree (``held_by``, a Convert to issue's id, else null), and whether a message can be sent now (``refusal``) |
| ``POST playgrounds/<id>/chat/`` ``{message, fresh?}`` | the ``run`` scope (a session with a lane is refused: a playground is on no issue): the next turn queued (``say``), resuming the session (``resumable_turn``), or starting a new one with ``fresh: true``: 201 with its run, 409 with the reason. With pictures, the same as ``multipart/form-data``: ``message``, ``fresh`` (``true`` / ``false``) and an ``images`` part per picture |
| ``GET playgrounds/<id>/chat/files/<file>/`` | anyone, as the chat: one picture of this chat's, with the type its bytes were read as; 404 for any other file, or one whose bytes aren't here |

**After Convert to issue** the row is an issue's (its ``kind`` ``issue``, JSW-123), at the same path: its turns stay
its own (by ``instance``), so the chat is read on the issue view, and no new turn is taken (``refusal``): the issue's
work is the executor's from then on. A turn of it that stopped on the usage limit isn't resumed either
(``setup_runs.queue_run`` refuses a ``playground`` run on a row that isn't a playground): it would run the playground's
rules in the issue's worktree.
"""

from __future__ import annotations

import json
import os

from django.urls import reverse

from . import files, instance_guard
from .models import Instance, Run, StoredFile

MESSAGE_MAX = 16000  # setup_runs.NOTE_MAX: a turn's message is its run's note
TURNS_MAX = 200
IMAGES_MAX = 5  # a message's pictures, files.SIZE_MAX each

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


# Why no turn is taken once the playground is an issue's (JSW-123's Convert): say's refusal, and a resume's.
CONVERTED = "this playground was converted to an issue: its chat is kept, read only, and its work is the issue's now"


class ChatRefused(Exception):
    pass


def not_a_playground(instance: Instance) -> str:
    """Why no turn runs in ``instance`` because it isn't a playground ("" when it is): a converted one (JSW-123) is an
    issue's row now, where the turn's rules would name a branch that is gone. Its message's refusal, and a resume's."""
    if instance.kind == "playground":
        return ""
    return CONVERTED if turns(instance).exists() else "only a playground has a chat"


def turns(instance: Instance):
    """The chat's turns, oldest first: its own ``playground`` runs, by ``instance`` (they stay its own after a Convert
    moves its branch, JSW-123)."""
    return Run.objects.filter(kind="playground", instance=instance).order_by("created", "pk")


def refusal(instance: Instance) -> str:
    """Why no message can be sent to this chat now ("" = one can): the turn under way, or the row itself."""
    if reason := not_a_playground(instance):  # a converted one (JSW-123) is an issue's row now, with the turns it had
        return reason
    if instance.retired:
        return instance.retired_refusal
    from .playgrounds import made

    if not made(instance) or not os.path.isdir(instance.worktree_path):
        return "its worktree isn't made yet" if not made(instance) else "its worktree is gone"
    from .setup_runs import LIVE

    if (live := turns(instance).filter(status__in=LIVE).last()) is not None:
        return f"turn {live.pk} is {live.status}: wait for its reply, or stop it"
    if (busy := holder(instance)) is not None:
        return f"a {busy.get_kind_display()} run is {busy.status} in this worktree (run {busy.pk}): wait for it to end"
    return ""


def holder(instance: Instance) -> Run | None:
    """Another live run holding the playground's worktree, beside which no turn is queued (``setup_runs.queue_run``'s
    busy check): a Convert to issue (JSW-123). None when there is none."""
    from .setup_runs import HOLDS_WORKTREE, LIVE

    return (instance.project.runs.filter(status__in=LIVE, kind__in=HOLDS_WORKTREE, checkout_path=instance.worktree_path)
            .exclude(kind="playground").order_by("created", "pk").last())


def session_made(run: Run) -> bool:
    """Whether claude made ``run``'s session: its stream holds claude's own message (an ``assistant`` event), which
    claude writes to the session's transcript as it goes. A turn that failed to spawn, was refused after its claim or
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


def resumable_turn(instance: Instance) -> Run | None:
    """The turn the next message resumes: the latest whose session claude made (``session_made``); None when none did,
    and the next message starts a new session."""
    for run in turns(instance).exclude(session_id="").order_by("-created", "-pk"):
        if session_made(run):
            return run
    return None


def say(instance: Instance, message, *, by: str, agent=None, fresh: bool = False, images=()) -> Run:
    """The next turn: ``message``, with the uploaded ``images`` (it may be empty when there are any), sent to the
    playground's session, queued as a run in its worktree. The first starts
    the session; a later one resumes the last turn whose session claude made (``resumable_turn``), unless ``fresh``
    (backlog 688): then it resumes nothing and claude starts a new session, which the turns after it resume.
    :class:`ChatRefused` with the reason, nothing queued."""
    from .setup_runs import RunRefused, queue_run

    # Before the row's own refusals (JSW-126): an instance runs no claude in a worktree.
    instance_guard.refuse("send a playground's chat turn",
                          path=f"/projects/{instance.project.slug}/playgrounds/{instance.pk}")
    if not isinstance(message, str) or not (message.strip() or images):
        raise ChatRefused("say something: the message is empty")
    if len(message) > MESSAGE_MAX:
        raise ChatRefused(f"the message is longer than {MESSAGE_MAX} characters")
    if not isinstance(fresh, bool):
        raise ChatRefused("fresh is true (start a new session) or false (resume the last one)")
    if len(images) > IMAGES_MAX:
        raise ChatRefused(f"a message takes at most {IMAGES_MAX} images")
    if reason := refusal(instance):
        raise ChatRefused(reason)
    previous = None if fresh else resumable_turn(instance)
    try:
        return queue_run(instance.project, "playground", by=by, note=message, instance=instance, revises=previous,
                         agent=agent, images=[files.check(image) for image in images])
    except (RunRefused, files.FileRefused) as exc:
        raise ChatRefused(str(exc)) from None


def rules(run: Run) -> str:
    """A turn's standing rules (``RULES``), for its playground as it is now."""
    instance = run.instance
    found = (instance.urls or {}) if instance is not None else {}
    urls = ", ".join(f"{label} {url}" for label, url in found.items()) or "none read yet (it may be stopped)"
    branch = instance.branch if instance is not None else "its playground branch"
    return RULES.format(project=run.project.name, worktree=run.checkout_path, branch=branch, urls=urls)


def prompt(run: Run) -> str:
    """A turn's prompt: its message as it was written, then where each picture sent with it is."""
    message, pictures = run.note.rstrip(), list(run.files.all())
    if not pictures:
        return message + "\n"
    sent = "a picture" if len(pictures) == 1 else f"{len(pictures)} pictures"
    if message:
        intro = f"{message}\n\nThe person sent {sent} with this message. Open each with Read before you act on it:"
    else:
        intro = (f"The person sent {sent} and no words. Open each with Read, and ask (AskUserQuestion) if what they want "
                 "isn't clear from it:")
    return "\n".join([intro, *(f"- {files.path_of(f)} (sent as {f.name})" for f in pictures)]) + "\n"


def turn_payload(run: Run) -> dict:
    """A turn: its run as every run reads (``setup_runs.payload``), with the message it was sent, the pictures sent with
    it and its reply."""
    from .setup_runs import payload

    sent = [files.payload(f, reverse("playground-chat-file", args=[run.instance_id, f.pk])) for f in run.files.all()]
    return {**payload(run), "message": run.note, "files": sent, "reply": run.report}


def picture(instance_id: int, file_id: int) -> StoredFile | None:
    """A file sent in this chat, or None: the chat serves no other."""
    return StoredFile.objects.filter(pk=file_id, runs__kind="playground", runs__instance_id=instance_id).first()


def resume_of(turn: Run | None) -> dict | None:
    """What the next message would resume (``turn``, ``resumable_turn``'s), for the composer's choice: its session id,
    how many turns ran in it, and its last turn's context and the model's window as its stream last showed them
    (``Run.activity``, JSW-47/58; null = unmeasured). None when the next message starts a new session."""
    if turn is None:
        return None
    activity = turn.activity or {}
    return {
        "session_id": turn.session_id,
        "turn": turn.pk,
        "turns": turns(turn.instance).filter(session_id=turn.session_id).count(),
        "context": activity.get("context"),
        "window": activity.get("window"),
    }


def read(instance: Instance) -> dict:
    """The chat: the playground, its turns (the last ``TURNS_MAX``, oldest first), the session they share, and why no
    message can be sent now ("" = one can)."""
    from .playgrounds import made, name_of

    rows = list(turns(instance).select_related("profile", "project").prefetch_related("files")
                .order_by("-created", "-pk")[:TURNS_MAX])[::-1]
    resumed = resumable_turn(instance)
    from .setup_runs import LIVE

    live = next((r.pk for r in reversed(rows) if r.status in LIVE), None)
    return {
        "playground": {
            "id": instance.pk, "kind": instance.kind, "name": name_of(instance), "branch": instance.branch,
            "issue_key": instance.issue_key, "state": instance.state, "urls": instance.urls,
            "worktree_path": instance.worktree_path if made(instance) else "",
            "project": {"slug": instance.project.slug, "name": instance.project.name},
        },
        "session_id": resumed.session_id if resumed is not None else None,  # the session the next message resumes
        "resume": resume_of(resumed),  # and what it holds, for the choice to resume it or start anew (backlog 688)
        "turns": [turn_payload(r) for r in rows],
        "count": turns(instance).count(),
        "live": live,
        "held_by": held.pk if (held := holder(instance)) is not None else None,  # its events re-read the chat
        "refusal": refusal(instance),
    }
