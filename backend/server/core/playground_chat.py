"""A playground's chat (JSW-124, PG4; the story JSW-119, idea 30 Q1): its live session, beside its running instance.

Each message is one **turn**: a ``Run`` of kind ``playground`` in the playground's worktree (``instance``), whose prompt
is the message as it was written. The first turn starts a Claude session there; every later one resumes it (``revises``
the last turn whose session claude made, ``--resume`` its session id: ``core.setup_runs``), so a chat is one
conversation and its transcript is the turns' streams in order. A session id is chosen when a turn starts, before
claude does; a turn that never got as far as claude's first message (it failed to spawn, was refused after its claim,
was stopped first) made no session, and its id is never resumed (``resumable_turn``): the next message resumes the
turn before it, or starts a new session when none made one.

**A chat's context limit** (``core.context_limit``): a message to a chat with little room left is refused with that, and
goes with ``anyway``; to one at its limit none goes: it goes on in a new chat, or once the limit is raised.

**A playground has chats** (backlog 930): a chat is a chain of turns through ``revises``, and its id is its first turn's
(never the session's: a queued first turn has none yet, and one that failed before claude answered never made one). A
message goes to the chat it names (``chat``), however old, and resumes that chat's session; sent **fresh** (backlog 688)
it starts a new one; naming neither, it goes to the chat claude last answered in (``jsw playground say``). A named chat
whose session claude never made has nothing to resume: the message starts a new chat, which the answer names. An older
chat doesn't know what the later ones changed, so a turn resumed after other chats' turns ran is told so before its
message (``others_note``: read the files and the commits since again), in its prompt alone, never in the note.

**The model is a chat's own** (backlog 934): a new chat runs on what the kind's team gives (``profiles.resolve``) or on
the worker profile sent with its message (``profile``); each later turn keeps its last turn's, until a message brings
another profile, from which turn on it is that one's, the session kept.

**So is its subagents' model** (``subagents``): the same as the chat's (the default, where Claude may still name another
for one of them), or a worker profile the person fixed, which a message brings as it does ``profile`` and every later
turn keeps. Fixed, every subagent of the turn runs on that profile's model and effort, their own subagents and an older
one woken again too, and the chat can choose neither, nor start a fork, which would run on its own model
(``setup_runs.subagents_env``, ``run_settings``). Its rules say which; but a resumed session keeps the system
prompt it started with until it is compacted (Claude Code's ``--system-prompt-snapshot``), so a turn on another setting
than the one before it, or than its session's first, is told in its prompt too (``subagents_note``). The same goes for
every other rule (``rules_note``: the instance's URLs after another start, a rule this app changed): each turn keeps what
its session was told (``keep_rules``), and the next one is told what is different since, once.

A turn holds the worktree as any worktree run does (``setup_runs.HOLDS_WORKTREE``): one
at a time whichever chat it is in, never beside an executor, a Convert to issue, a wipe or a Discard (the chat takes no message meanwhile). Its asks and permissions are cards (``core.asks``), answered as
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
| ``GET playgrounds/<id>/chat/`` ``?chat=<id>`` / ``?chat=latest`` | anyone: the turns (``read``), oldest first, the last ``TURNS_MAX`` of every chat's, or of that chat's alone (``latest``: the one of the newest turn; 404 for an unknown one). Each is its run (``setup_runs.payload``) with its ``chat``, its ``message``, its ``files`` (the pictures sent with it: ``{id, name, type, size, url, missing}``, ``missing`` when their bytes aren't on this machine, as in an instance's copy) ``reply`` (the turn's final text, "" until it ends) and ``unfinished_subagents`` (those that stopped or failed in it and never finished, ``[{id, description, state, parent}]``: ``core.run_subagents``). Of the turns it answers about: ``chat`` (that chat's id, null for every chat's), ``count``, the session the next message resumes (``session_id``, and ``resume``: its id, how many turns it has had, its last turn's context and the model's window, null = unknown; both null when the next message starts one). Of the playground, whichever is asked: ``chats`` (``chats_payload``), ``default_profile`` (what a new chat runs on: ``{profile, model, effort}``), the turn under way (``live``), the other run holding its worktree (``held_by``, a Convert to issue's id, else null), and whether a message can be sent now (``refusal``; ``can_go_on``: it is a linked subagent at work alone, and ``anyway`` goes on) |
| ``POST playgrounds/<id>/chat/`` ``{message, chat?, fresh?, profile?, subagents?, anyway?, little_room?}`` | the ``run`` scope (a session with a lane is refused: a playground is on no issue): the next turn queued (``say``), in ``chat``, or in a new one with ``fresh: true`` (never both), or in the last one; on the worker profile ``profile`` (its id) when given, its subagents on ``subagents`` (a profile's id, or ``"same"``: as the chat again) when given; beside a linked subagent at work with ``anyway: true`` (``core.playground_agents``), which also goes on in a chat with little room left; ``little_room: true`` does that alone: 201 with its run and its ``chat``, 409 with the reason. With pictures, the same as ``multipart/form-data``: ``message``, ``chat``, ``fresh``, ``anyway`` and ``little_room`` (``true`` / ``false``), ``profile``, ``subagents`` and an ``images`` part per picture |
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
from collections import Counter
from datetime import timezone as dt_timezone

from django.urls import reverse
from django.utils import timezone

from . import context_limit, files, instance_guard, profiles, run_limits, run_subagents
from .models import Instance, Run, RunAsk, StoredFile

MESSAGE_MAX = 16000  # setup_runs.NOTE_MAX: a turn's message is its run's note
TURNS_MAX = 200
IMAGES_MAX = 5  # a message's pictures, files.SIZE_MAX each
FIRST_WORDS_MAX = 120  # a chat's first words, as the list of chats names it
LATEST = "latest"  # the chat of the newest turn, for ``read``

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
- You decide whether to do the work yourself or with subagents (the Agent tool); don't ask.
  - Yourself: small changes, steps that depend on each other, or work on the same files.
  - Subagents: two or more parts that don't depend on each other and touch different files, a lot of reading where \
only the answer matters, or a check by someone who didn't write the code.
  - {subagents}
  - Give each one its full task, and never let two edit the same files at once.
  - Check their work yourself before you reply.
  - Start your reply by saying which way you chose, and why, in one line.
  - If the person says how to do it, do it that way.
- End each turn with a short reply: what you did, and the commits it made."""

# What the rules say of the model its subagents run on: the chat's own, or the one the person fixed.
SUBAGENTS_SAME = "They run on your own model: name another only when the person asked for it."
SUBAGENTS_FIXED = """They run on {on}: the person fixed it for this chat, so you can choose no other model or effort for \
them, and start no fork. If a message asks for another, say that the chat's Subagents select sets it."""


# Why no turn is taken once the playground is an issue's (JSW-123's Convert): say's refusal, and a resume's.
CONVERTED = "this playground was converted to an issue: its chat is kept, read only, and its work is the issue's now"


# What an older chat is told before a message, when others worked in its worktree since its last turn.
OTHERS_NOTE = """(From the app, not from the person: since your last turn here ended, {at}, other chats worked in this \
worktree. What you remember of its files may be out of date: before you act, read them again, and the commits made since \
then in the root and in every member repo.)

"""

# What a session is told before a message, when its rules, those it started with, no longer say what its subagents run on.
SUBAGENTS_NOTE = """(From the app, not from the person: what holds for your subagents from now on, whatever you were told \
before. {rule})

"""

# What a session is told before a message, when its other rules changed since it was last told them.
RULES_NOTE = """(From the app, not from the person: your rules changed since you were last told them. From now on:
{now}{gone})

"""
RULES_FILE = "rules.txt"  # in a turn's run folder: the rules its session knows, but for its subagents' (their own note)


class ChatRefused(Exception):
    pass


class NoSuchChat(LookupError):
    """``read`` was asked for a chat this playground doesn't have."""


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
    """Why no message can be sent to this chat now ("" = one can): the turn under way, or the row itself. A linked
    subagent at work is another matter (``playground_agents.refusal``): the asker may go on."""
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


def chat_ids(rows) -> dict[int, int]:
    """Each turn's chat, by the turns' ids: the first turn of its chain through ``revises``. ``rows``: ``(id, revises_id)``
    of a playground's turns, oldest first (a turn only ever revises an older one)."""
    found: dict[int, int] = {}
    for pk, revises in rows:
        found[pk] = found.get(revises, pk)
    return found


def _light(instance: Instance) -> list[Run]:
    """Every turn, oldest first, without what only a turn's own reading needs (its reply, its usage)."""
    return list(turns(instance).select_related("profile", "subagents_profile").defer("report", "usage", "allowed_tools"))


def chats_of(instance: Instance) -> dict[int, list[Run]]:
    """The playground's chats: each one's turns, oldest first, by its id."""
    rows = _light(instance)
    ids, chats = chat_ids((r.pk, r.revises_id) for r in rows), {}
    for run in rows:
        chats.setdefault(ids[run.pk], []).append(run)
    return chats


def chat_of(run: Run) -> int:
    """The chat ``run``, a turn, is in."""
    return chat_ids(turns(run.instance).values_list("pk", "revises_id"))[run.pk]


def _resumable(rows: list[Run]) -> Run | None:
    """The latest of ``rows`` (oldest first) whose session claude made."""
    return next((run for run in reversed(rows) if run.session_id and session_made(run)), None)


def resumable_turn(instance: Instance, chat: int | None = None) -> Run | None:
    """The turn the next message resumes: the latest whose session claude made (``session_made``), in ``chat``, else in
    the whole playground; None when none did, and the next message starts a new session."""
    return _resumable(_light(instance) if chat is None else chats_of(instance).get(chat, []))


def others_since(run: Run) -> bool:
    """Whether another chat's turn ran in the worktree between ``run`` and the turn it resumes: the one thing its session
    can't know. A turn that made no session did nothing."""
    if run.revises_id is None:
        return False
    rows = _light(run.instance)
    ids = chat_ids((r.pk, r.revises_id) for r in rows)
    order = [r.pk for r in rows]
    between = rows[order.index(run.revises_id) + 1:order.index(run.pk)]
    return any(ids[r.pk] != ids[run.pk] and session_made(r) for r in between)


def others_note(run: Run) -> str:
    """``OTHERS_NOTE`` for a turn that needs it, else "": what its prompt starts with."""
    if not others_since(run):
        return ""
    ended = run.revises.finished or run.revises.created
    return OTHERS_NOTE.format(at=ended.astimezone(dt_timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))


def subagents_rule(run: Run) -> str:
    """What a turn is told of the model its subagents run on."""
    if not run.subagents_model:
        return SUBAGENTS_SAME
    effort = f" at {run.subagents_effort} effort" if run.subagents_effort else ""
    return SUBAGENTS_FIXED.format(on=f"{run.subagents_model}{effort}")


def subagents_note(run: Run) -> str:
    """``SUBAGENTS_NOTE`` for a turn whose session was last told otherwise, or started with other rules; else ""."""
    if run.revises is None:
        return ""
    began = turns(run.instance).filter(session_id=run.revises.session_id).first() or run.revises
    now = (run.subagents_model, run.subagents_effort)
    if all((told.subagents_model, told.subagents_effort) == now for told in (run.revises, began)):
        return ""
    return SUBAGENTS_NOTE.format(rule=subagents_rule(run))


def _standing(run: Run, subagents: str = SUBAGENTS_SAME) -> list[str]:
    """A turn's rules a line each. What its subagents run on is ``subagents_note``'s to tell: that line is the same for
    every turn here, to compare two turns by, unless ``subagents`` says it."""
    return [line for line in rules(run, subagents=subagents).splitlines() if line.strip()]


def keep_rules(run: Run) -> None:
    """Record what ``run``'s session knows of its rules from this turn on."""
    from .setup_runs import run_dir

    (run_dir(run) / RULES_FILE).write_text("\n".join(_standing(run)) + "\n", encoding="utf-8")


def rules_note(run: Run) -> str:
    """``RULES_NOTE`` for a turn whose session was last told other rules, else "". A turn from before they were kept
    can't say what its session knows: it is told them all, with what its subagents do run on."""
    from .setup_runs import run_dir

    if run.revises is None:
        return ""
    try:
        told = (run_dir(run.revises) / RULES_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return RULES_NOTE.format(now="\n".join(_standing(run, subagents_rule(run))), gone="")
    now = _standing(run)
    new, gone = [line for line in now if line not in told], [line for line in told if line not in now]
    if not new and not gone:
        return ""
    return RULES_NOTE.format(now="\n".join(new) or "(nothing new)",
                             gone="\nNo longer:\n" + "\n".join(gone) if gone else "")


def notes(run: Run) -> str:
    """What the app tells a turn before its message, "" when there is nothing to tell."""
    return others_note(run) + rules_note(run) + subagents_note(run)


def say(instance: Instance, message, *, by: str, agent=None, chat: int | None = None, fresh: bool = False, profile=None,
        subagents=None, images=(), anyway: bool = False, little_room: bool = False) -> Run:
    """The next turn: ``message``, with the uploaded ``images`` (it may be empty when there are any), queued as a run in
    the playground's worktree. It goes on with ``chat``, resuming its last turn whose session claude made
    (``resumable_turn``), or starts a new chat with ``fresh``; with neither, it goes on with the last session of the
    playground's. Where there is none to resume, it starts a new one. ``profile``: the ``WorkerProfile`` it runs on from
    here (None: the chat's own, or the default); ``subagents``: what its subagents do, a ``WorkerProfile`` or
    ``profiles.SAME`` as the chat (None: the chat's own). ``anyway``: beside a linked subagent at work too
    (``playground_agents``), and in a chat with little room left; ``little_room``: in such a chat alone, as the page says it
    before the message goes. :class:`ChatRefused` with the reason, nothing queued."""
    from . import playground_agents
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
    if chat is not None and (not isinstance(chat, int) or isinstance(chat, bool)):
        raise ChatRefused("chat is the id of the chat to go on with")
    if chat is not None and fresh:
        raise ChatRefused("a message goes on with a chat or starts a new one (fresh), not both")
    if len(images) > IMAGES_MAX:
        raise ChatRefused(f"a message takes at most {IMAGES_MAX} images")
    if not isinstance(anyway, bool):
        raise ChatRefused("anyway is true (beside a subagent at work, or with little room left) or false")
    if not isinstance(little_room, bool):
        raise ChatRefused("little_room is true (go on in a chat with little room left) or false")
    if reason := refusal(instance) or ("" if anyway else playground_agents.refusal(instance)):
        raise ChatRefused(reason)
    latest = None  # of the chat it goes on with, whether claude answered in it or not: what it runs on is its own
    if fresh:
        previous = None
    elif chat is None:
        previous = resumable_turn(instance)
        latest = previous and chats_of(instance)[chat_of(previous)][-1]
    else:
        rows = chats_of(instance).get(chat)
        if rows is None:
            raise ChatRefused(f"this playground has no chat {chat}")
        previous, latest = _resumable(rows), rows[-1]
        if previous is None and profile is None and not rows[-1].team and rows[-1].profile and not rows[-1].profile.retired:
            profile = rows[-1].profile  # nothing to resume: a new chat, still on the profile picked for this one
    if previous is not None and (reason := context_limit.refusal(previous, anyway=anyway or little_room,
                                                                       fresh="start a new chat")):
        raise ChatRefused(reason)
    try:
        return queue_run(instance.project, "playground", by=by, note=message, instance=instance, revises=previous,
                         profile=profile, runs_on=latest if previous is not None else None,
                         subagents=profiles.subagents_of(subagents, latest), agent=agent,
                         images=[files.check(image) for image in images])
    except (RunRefused, files.FileRefused, profiles.ProfileRefused) as exc:
        raise ChatRefused(str(exc)) from None


def rules(run: Run, subagents: str = "") -> str:
    """A turn's standing rules (``RULES``), for its playground as it is now; ``subagents``: said of them instead."""
    instance = run.instance
    found = (instance.urls or {}) if instance is not None else {}
    urls = ", ".join(f"{label} {url}" for label, url in found.items()) or "none read yet (it may be stopped)"
    branch = instance.branch if instance is not None else "its playground branch"
    said = RULES.format(project=run.project.name, worktree=run.checkout_path, branch=branch, urls=urls,
                        subagents=subagents or subagents_rule(run))
    limits = context_limit.at_start(run)  # a line of its own: told again when they changed (rules_note)
    return f"{said}\n- {limits}" if limits else said


def prompt(run: Run) -> str:
    """A turn's prompt: what the app must tell it first (``notes``), its message as it was written, then
    where each picture sent with it is."""
    message, pictures, first = run.note.rstrip(), list(run.files.all()), notes(run)
    if not pictures:
        return f"{first}{message}\n"
    sent = "a picture" if len(pictures) == 1 else f"{len(pictures)} pictures"
    if message:
        intro = f"{message}\n\nThe person sent {sent} with this message. Open each with Read before you act on it:"
    else:
        intro = (f"The person sent {sent} and no words. Open each with Read, and ask (AskUserQuestion) if what they want "
                 "isn't clear from it:")
    return first + "\n".join([intro, *(f"- {files.path_of(f)} (sent as {f.name})" for f in pictures)]) + "\n"


def turn_payload(run: Run, chat: int | None = None, unfinished: list[dict] | None = None) -> dict:
    """A turn: its run as every run reads (``setup_runs.payload``), with the chat it is in (``chat``, when the caller
    knows it), the message it was sent, the pictures sent with it, its reply, and the subagents that stopped or failed in
    it and never finished (``unfinished``, when the caller read them for the whole chat)."""
    from .setup_runs import payload

    sent = [files.payload(f, reverse("playground-chat-file", args=[run.instance_id, f.pk])) for f in run.files.all()]
    return {**payload(run), "chat": chat or chat_of(run), "message": run.note, "files": sent, "reply": run.report,
            "unfinished_subagents": run_subagents.of_run(run) if unfinished is None else unfinished}


def picture(instance_id: int, file_id: int) -> StoredFile | None:
    """A file sent in this chat, or None: the chat serves no other."""
    return StoredFile.objects.filter(pk=file_id, runs__kind="playground", runs__instance_id=instance_id).first()


def resume_of(turn: Run | None) -> dict | None:
    """What the next message would resume (``turn``, ``resumable_turn``'s), for ``jsw playground chat``: its session id,
    how many turns ran in it, and its last turn's context and the model's window as its stream last showed them
    (``Run.activity``, JSW-47/58; null = unmeasured), and its ``limit`` and ``state`` (``core.context_limit.room``). None when the next message starts a new session."""
    if turn is None:
        return None
    activity = turn.activity or {}
    return {
        "session_id": turn.session_id,
        "turn": turn.pk,
        "turns": turns(turn.instance).filter(session_id=turn.session_id).count(),
        "context": activity.get("context"),
        "window": activity.get("window"),
        **{k: v for k, v in context_limit.room(turn).items() if k != "context"},
    }


def _first_words(text: str) -> str:
    """A chat's first message on one line, its Markdown marks left out, cut."""
    from .subagents import one_line, plain

    return one_line(plain(text), FIRST_WORDS_MAX)


def _states(chats: dict[int, list[Run]]) -> dict[int, str]:
    """How each chat stands, by its latest turn: ``waiting`` (it asks the person something), ``limit`` (stopped on the
    usage limit, or its resume waits for the reset), ``working``, else ""."""
    from .setup_runs import LIVE

    now, latest = timezone.now(), {chat: rows[-1] for chat, rows in chats.items()}
    asking = set(RunAsk.objects.filter(setup_run__in=[r.pk for r in latest.values() if r.status in LIVE], status="pending")
                 .values_list("setup_run_id", flat=True))

    def state(run: Run) -> str:
        if run.status not in LIVE:
            return "limit" if run.outcome == "limit_stopped" else ""
        if run.pk in asking:
            return "waiting"
        held = run.status == "queued" and run.limit_resume and run.not_before is not None and run.not_before > now
        return "limit" if held else "working"

    return {chat: state(run) for chat, run in latest.items()}


def context_of(rows: list[Run], tokens: int | None) -> dict:
    """How full a chat is (``rows``: its turns, oldest first), as its latest turn that measured it says: ``{context,
    window, limit}``, null when none did; ``tokens``: how many its conversation may hold now (``run_limits``)."""
    measured = next((r.activity for r in reversed(rows) if (r.activity or {}).get("context") is not None), {})
    window = measured.get("window")
    return {"context": measured.get("context"), "window": window, "limit": run_limits.effective(tokens, window)}


def chats_payload(chats: dict[int, list[Run]], resumed: dict[int, Run | None]) -> list[dict]:
    """The chats, the one with the newest turn first: ``id``, the session its next message resumes (``session_id``, null
    and ``resumable`` false when claude made none), how many ``turns``, when it ``started`` and when its ``last`` turn
    ended (or began), its ``first_message`` in plain words, cut to a line, and how many pictures came with it (``files``), what it cost so
    far (Claude Code's running total for the session), how full it is (``context`` of its ``limit``, in ``window``), each as its latest
    turn that measured it says (null = none did); then its latest turn's ``profile``, ``model``, ``effort`` and
    ``subagents``, ``live``, that turn's id while it is under way, and ``state`` (``_states``)."""
    from .setup_runs import LIVE

    states = _states(chats)
    tokens = run_limits.tokens_for(next(iter(chats.values()))[0].project, "playground") if chats else None
    sent = Counter(Run.files.through.objects.filter(run_id__in=list(chats)).values_list("run_id", flat=True))
    found = []
    for chat, rows in sorted(chats.items(), key=lambda one: (one[1][-1].created, one[1][-1].pk), reverse=True):
        first, latest = rows[0], rows[-1]
        found.append({
            "id": chat, "session_id": resumed[chat].session_id if resumed[chat] else None,
            "resumable": resumed[chat] is not None, "turns": len(rows), "started": first.created,
            "last": latest.finished or latest.started or latest.created,
            "first_message": _first_words(first.note), "files": sent[chat],
            "cost_usd": next((r.cost_usd for r in reversed(rows) if r.cost_usd is not None), None),
            **context_of(rows, tokens),
            "profile": profiles.payload(latest.profile), "model": latest.model, "effort": latest.effort,
            "subagents": profiles.subagents_payload(latest),
            "live": latest.pk if latest.status in LIVE else None, "state": states[chat],
        })
    return found


def read(instance: Instance, chat: int | str | None = None) -> dict:
    """The playground's chats: its turns (the last ``TURNS_MAX``, oldest first; ``chat``'s alone when given, by its id or
    as ``LATEST``), the session the next message of those resumes, every chat's line, and why no message can be sent now
    ("" = one can). :class:`NoSuchChat` for a chat it doesn't have; the latest of none is an empty one."""
    from . import playground_agents
    from .playgrounds import made, name_of
    from .setup_runs import LIVE

    chats, why = chats_of(instance), refusal(instance)
    waits = "" if why else playground_agents.refusal(instance)
    resumed = {one: _resumable(rows) for one, rows in chats.items()}
    listed = chats_payload(chats, resumed)
    if chat == LATEST:
        chat = listed[0]["id"] if listed else None
    elif chat is not None and chat not in chats:
        raise NoSuchChat(f"this playground has no chat {chat}")
    every = sorted((r for rows in chats.values() for r in rows), key=lambda r: (r.created, r.pk))
    about = every if chat is None else chats[chat]
    ids = {r.pk: one for one, rows in chats.items() for r in rows}
    shown = (turns(instance).filter(pk__in=[r.pk for r in about[-TURNS_MAX:]])
             .select_related("profile", "subagents_profile", "project", "revises").prefetch_related("files"))
    last = (resumed[chat] if chat is not None else
            max((r for r in resumed.values() if r), key=lambda r: (r.created, r.pk), default=None))
    named: dict[int, list[dict]] = {}  # each session read once, however many turns it had
    for session in dict.fromkeys(r.session_id for r in about if r.session_id):
        named.update(run_subagents.unfinished([r for r in about if r.session_id == session]))
    profile, model, effort, _ = profiles.resolve(instance.project, "playground")
    return {
        "playground": {
            "id": instance.pk, "kind": instance.kind, "name": name_of(instance), "branch": instance.branch,
            "issue_key": instance.issue_key, "state": instance.state, "urls": instance.urls,
            "worktree_path": instance.worktree_path if made(instance) else "",
            "project": {"slug": instance.project.slug, "name": instance.project.name},
        },
        "chat": chat,
        "session_id": last.session_id if last is not None else None,  # the session the next message resumes
        "resume": resume_of(last),  # and what it holds (backlog 688)
        "turns": [turn_payload(r, ids[r.pk], named.get(r.pk, [])) for r in shown],
        "count": len(about),
        "chats": listed,
        "default_profile": {"profile": profiles.payload(profile), "model": model, "effort": effort},
        "live": next((r.pk for r in reversed(every) if r.status in LIVE), None),
        "held_by": held.pk if (held := holder(instance)) is not None else None,  # its events re-read the chat
        "refusal": why or waits,
        "can_go_on": waits != "",  # the refusal is a linked subagent at work: ``anyway`` sends beside it
    }
