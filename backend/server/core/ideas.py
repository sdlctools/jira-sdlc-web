"""Ideas, a stage before the backlog (JSW-52): a "what if", explored, then promoted into backlog items, or parked, or
dropped. Its design is its Markdown ``body``, kept in the database so every station and the lead read the same one;
its open questions are rows (``IdeaQuestion``), answered in the app in the user's own words.

**An idea** (``Idea``): ``add`` → ``seed``; ``set_status`` moves it between ``seed``, ``exploring``, ``shaped``,
``parked`` and ``dropped`` (with a reason, kept as ``drop_reason``) in any order, never into or out of ``promoted``;
``promote`` makes backlog items from it (``core.backlog.add``, each with ``idea`` set and ``idea:<id>`` among its
refs, and on the idea's epic when it has one, JSW-76) → ``promoted``, and a promoted idea may promote more (a dropped
one may not). ``edit`` changes its title, words, body, refs and links (``depends_on``, ``alternative_to``,
``part_of``: ideas of the same project, never itself; each kind given replaces that kind).

**A question** (``IdeaQuestion``): ``add_question`` → ``open``, numbered 1, 2, … within its idea, never reused;
``answer`` (the user's words, who, when; ``relayed`` when a session recorded what the user said in chat) →
``answered``; ``withdraw`` → ``withdrawn``. Only an open question is answered or withdrawn. Who may do which is the
API's (``core.backlog_views``): the writes are ``plan`` without the seat, an answer a staff session's or an agent's
relayed one.

Every change emits its event through ``core.events.emit``, last in its transaction, its subject the idea (so its
project is the idea's), its payload ``by`` and ``idea`` and the change's own: ``idea.<added|edited|status|promoted|
question_added|question_answered|question_withdrawn>`` (``docs/events.md``). A refusal (``IdeaRefused``) emits none.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from . import backlog, epics
from .backlog import BacklogRefused
from .events import emit
from .models import BacklogItem, Conversation, Idea, IdeaQuestion, Project

TITLE_MAX = backlog.TITLE_MAX
WORDS_MAX = 20_000
BODY_MAX = 200_000  # a design doc
QUESTION_MAX = 5_000
ANSWER_MAX = 20_000  # an answer, a suggestion
MOMENT_MAX = 100
REASON_MAX = backlog.REASON_MAX
STATUS_ORDER = [s for s, _ in Idea.STATUSES]
SETTABLE = ("seed", "exploring", "shaped", "parked", "dropped")  # set_status's; promoted is promote's
QUESTION_STATUSES = [s for s, _ in IdeaQuestion.STATUSES]
LINKS = ("depends_on", "alternative_to", "part_of")
ITEM_KEYS = ("title", "what", "why", "urgency", "impact")  # what promote takes of each item


class IdeaRefused(BacklogRefused):
    """Why the ideas won't do it; ``status`` is the HTTP answer the API gives (409: not in this state, 400: a bad
    value, 403: not yours to do, 404: none). A ``BacklogRefused``, so the backlog's callers catch it too."""


# --- values ---------------------------------------------------------------------------------------


def _text(value, field: str, limit: int, *, required: bool = False) -> str:
    try:
        return backlog._text(value, field, limit, required=required)
    except BacklogRefused as exc:
        raise IdeaRefused(str(exc), exc.status) from None


def _by(by: str) -> str:
    try:
        return backlog._by(by)
    except BacklogRefused as exc:
        raise IdeaRefused(str(exc), exc.status) from None


def _refs(value) -> list[str]:
    try:
        return backlog._refs(value)
    except BacklogRefused as exc:
        raise IdeaRefused(str(exc), exc.status) from None


def _source(value) -> str:
    if value not in backlog.CHOICES["source"]:
        raise IdeaRefused(f"source must be one of {', '.join(backlog.CHOICES['source'])}", 400)
    return value


def _conversation(project: Project, value) -> Conversation | None:
    """A conversation of the project: its id, or its session id (the first row of that session)."""
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise IdeaRefused("conversation must be a conversation's id or a session id", 400)
    convs = Conversation.objects.filter(project=project)
    found = None
    if isinstance(value, int) or value.strip().isdigit():
        found = convs.filter(pk=int(value)).first()
    if found is None and isinstance(value, str) and value.strip():
        found = convs.filter(session_id=value.strip()).order_by("pk").first()
    if found is None:
        raise IdeaRefused(f"no conversation {value} for this project", 400)
    return found


def _values(project: Project, data: dict, fields) -> dict:
    out = {}
    for field in fields:
        if field not in data:
            continue
        value = data[field]
        if field == "title":
            out[field] = _text(value, "title", TITLE_MAX, required=True)
        elif field == "words":
            out[field] = _text(value, "words", WORDS_MAX)
        elif field == "body":
            out[field] = _text(value, "body", BODY_MAX)
        elif field == "source":
            out[field] = _source(value)
        elif field == "refs":
            out[field] = _refs(value)
        elif field == "conversation":
            out[field] = _conversation(project, value)
        elif field == "moment":
            out[field] = _text(value, "moment", MOMENT_MAX)
    return out


def _ids(value, kind: str) -> list[int]:
    if not isinstance(value, list):
        raise IdeaRefused(f"links.{kind} must be a list of idea ids", 400)
    try:
        ids = [int(v) for v in value if not isinstance(v, bool)]
    except (TypeError, ValueError):
        raise IdeaRefused(f"links.{kind} must be a list of idea ids", 400) from None
    if len(ids) != len(value):
        raise IdeaRefused(f"links.{kind} must be a list of idea ids", 400)
    return list(dict.fromkeys(ids))


def _links(idea: Idea, value) -> dict[str, list[int]]:
    """The link kinds ``value`` gives, each the ids of ideas of the idea's project, never the idea itself."""
    if not isinstance(value, dict):
        raise IdeaRefused("links must be an object: depends_on, alternative_to, part_of", 400)
    if extra := [k for k in value if k not in LINKS]:
        raise IdeaRefused(f"links are {', '.join(LINKS)}, not {', '.join(map(str, extra))}", 400)
    out = {}
    for kind, raw in value.items():
        ids = _ids(raw, kind)
        if idea.pk in ids:
            raise IdeaRefused(f"an idea isn't linked to itself ({kind})", 400)
        found = set(Idea.objects.filter(project_id=idea.project_id, pk__in=ids).values_list("pk", flat=True))
        if missing := [pk for pk in ids if pk not in found]:
            raise IdeaRefused(f"no idea {missing[0]} in this project", 400)
        out[kind] = ids
    return out


# --- ideas ----------------------------------------------------------------------------------------


def _lock(idea: Idea) -> Idea:
    return Idea.objects.select_for_update().get(pk=idea.pk)


def _emit(what: str, idea: Idea, by: str, **extra) -> None:
    emit(f"idea.{what}", idea, {"by": by, "idea": idea.pk, **extra})


def add(project: Project, data: dict, *, by: str, user=None) -> Idea:
    """A new idea: ``title`` (required), ``words``, ``body``, ``source``, ``refs``, ``conversation``, ``moment``."""
    if not isinstance(data, dict):
        raise IdeaRefused("body must be an object", 400)
    by = _by(by)
    if "title" not in data:
        raise IdeaRefused("say the title", 400)
    values = _values(project, data, ("title", "words", "body", "source", "refs", "conversation", "moment"))
    with transaction.atomic():
        idea = Idea.objects.create(project=project, by=by, user=user if user and user.is_authenticated else None,
                                   **values)
        _emit("added", idea, by, title=idea.title, status=idea.status, source=idea.source)
    return idea


def edit(idea: Idea, data: dict, *, by: str) -> Idea:
    """``title``, ``words``, ``body``, ``refs`` and ``links`` (``{kind: [id…]}``, each kind given replaces that kind).
    Nothing changed: no event."""
    if not isinstance(data, dict):
        raise IdeaRefused("body must be an object", 400)
    by = _by(by)
    values = _values(idea.project, data, ("title", "words", "body", "refs"))
    links = _links(idea, data["links"]) if "links" in data else {}
    with transaction.atomic():
        idea = _lock(idea)
        changed = [field for field, value in values.items() if getattr(idea, field) != value]
        for field in changed:
            setattr(idea, field, values[field])
        for kind, ids in links.items():
            manager = getattr(idea, kind)
            if set(manager.values_list("pk", flat=True)) != set(ids):
                manager.set(ids)
                changed.append(kind)
        if not changed:
            return idea
        idea.save()
        _emit("edited", idea, by, fields=changed)
    return idea


def set_status(idea: Idea, status, *, by: str, reason=None) -> Idea:
    """To ``seed``, ``exploring``, ``shaped``, ``parked`` or ``dropped`` (which needs ``reason``, kept as
    ``drop_reason``); ``promoted`` only through ``promote``, and a promoted idea stays it."""
    by = _by(by)
    if status == "promoted":
        raise IdeaRefused("an idea is promoted only by promoting it into backlog items", 400)
    if status not in SETTABLE:
        raise IdeaRefused(f"status must be one of {', '.join(SETTABLE)}", 400)
    reason = _text(reason, "reason", REASON_MAX, required=status == "dropped")
    with transaction.atomic():
        idea = _lock(idea)
        if idea.status == "promoted":
            raise IdeaRefused(f"idea {idea.pk} is promoted: its status stays")
        if idea.status == status:
            raise IdeaRefused(f"idea {idea.pk} is {status} already")
        idea.status = status
        idea.drop_reason = reason if status == "dropped" else ""
        idea.save()
        _emit("status", idea, by, status=status, reason=reason)
    return idea


def promote(idea: Idea, items, *, by: str, source: str = "human", user=None,
            added: dict | None = None) -> tuple[Idea, list[BacklogItem]]:
    """Backlog items made from the idea (``items``: one at least, each ``{title, what?, why?, urgency?, impact?}``),
    new, ``source`` the promoter's, refs ``idea:<id>`` and the idea's own, ``idea`` set; the idea ``promoted``. A
    dropped idea is refused; a promoted one may promote more. All of them or none. ``added``: who promotes it
    (``core.backlog.adder``; none: the command line)."""
    by = _by(by)
    source = _source(source)
    if not isinstance(items, list) or not items:
        raise IdeaRefused("say the items to make (items: a list, one at least)", 400)
    if not all(isinstance(item, dict) for item in items):
        raise IdeaRefused("each item is an object: {title, what?, why?, urgency?, impact?}", 400)
    with transaction.atomic():
        idea = _lock(idea)
        if idea.status == "dropped":
            raise IdeaRefused(f"idea {idea.pk} is dropped: set it to another status before promoting it")
        refs = list(dict.fromkeys([f"idea:{idea.pk}", *idea.refs]))[:backlog.REFS_MAX]
        made = []
        for n, data in enumerate(items, start=1):
            fields = {k: data[k] for k in ITEM_KEYS if k in data}
            try:
                made.append(backlog.add(idea.project, {**fields, "source": source, "refs": refs}, by=by, user=user,
                                        idea=idea, added=added))
            except BacklogRefused as exc:
                raise IdeaRefused(f"item {n}: {exc}", exc.status) from None
        if epic := epics.epic_key_of(idea.project_id, "idea", idea.pk):  # JSW-76: the items are on the idea's epic
            for item in made:
                epics.follow(idea.project, "item", item.pk, epic, by=by, via=f"idea:{idea.pk}")
        idea.status = "promoted"
        idea.drop_reason = ""
        idea.save()
        _emit("promoted", idea, by, items=[item.pk for item in made])
    return idea, made


# --- questions ------------------------------------------------------------------------------------


def question_of(idea: Idea, number) -> IdeaQuestion:
    found = IdeaQuestion.objects.filter(idea=idea, number=number).first() if str(number).isdigit() else None
    if found is None:
        raise IdeaRefused(f"idea {idea.pk} has no question {number}", 404)
    return found


def add_question(idea: Idea, *, text, by: str, suggestion=None) -> IdeaQuestion:
    """An open question, numbered after the idea's last (never reused)."""
    by = _by(by)
    text = _text(text, "text", QUESTION_MAX, required=True)
    suggestion = _text(suggestion, "suggestion", ANSWER_MAX)
    with transaction.atomic():
        idea = _lock(idea)  # the numbering's lock
        number = (idea.questions.aggregate(n=Max("number"))["n"] or 0) + 1
        question = IdeaQuestion.objects.create(idea=idea, number=number, text=text, suggestion=suggestion)
        Idea.objects.filter(pk=idea.pk).update(updated=timezone.now())
        _emit("question_added", idea, by, question=number)
    return question


def _lock_question(question: IdeaQuestion) -> IdeaQuestion:
    return IdeaQuestion.objects.select_for_update().get(pk=question.pk)


def _open(question: IdeaQuestion, what: str) -> None:
    if question.status != "open":
        raise IdeaRefused(f"question {question.number} of idea {question.idea_id} is {question.status}: only an open "
                          f"question is {what}")


def answer(question: IdeaQuestion, *, answer, by: str, relayed: bool = False) -> IdeaQuestion:
    """The user's answer, in their words: ``answered_by`` is ``by`` (the staff user, or the agent that relayed it)."""
    by = _by(by)
    text = _text(answer, "answer", ANSWER_MAX, required=True)
    with transaction.atomic():
        question = _lock_question(question)
        _open(question, "answered")
        question.status, question.answer, question.answered_by = "answered", text, by
        question.answered_at, question.relayed = timezone.now(), bool(relayed)
        question.save()
        idea = question.idea
        Idea.objects.filter(pk=idea.pk).update(updated=timezone.now())
        _emit("question_answered", idea, by, question=question.number, relayed=question.relayed)
    return question


def withdraw(question: IdeaQuestion, *, by: str, reason=None) -> IdeaQuestion:
    by = _by(by)
    reason = _text(reason, "reason", REASON_MAX)
    with transaction.atomic():
        question = _lock_question(question)
        _open(question, "withdrawn")
        question.status, question.withdraw_reason = "withdrawn", reason
        question.save()
        idea = question.idea
        Idea.objects.filter(pk=idea.pk).update(updated=timezone.now())
        _emit("question_withdrawn", idea, by, question=question.number, **({"reason": reason} if reason else {}))
    return question


# --- reading --------------------------------------------------------------------------------------


def brief(idea: Idea) -> dict:
    return {"id": idea.pk, "title": idea.title, "status": idea.status}


def _briefs(qs) -> list[dict]:
    return [brief(i) for i in qs.order_by("pk")]


def question_payload(question: IdeaQuestion, *, where: bool = False) -> dict:
    out = {
        "id": question.pk, "number": question.number, "text": question.text, "suggestion": question.suggestion,
        "status": question.status, "answer": question.answer, "answered_by": question.answered_by,
        "answered_at": question.answered_at, "relayed": question.relayed,
        "withdraw_reason": question.withdraw_reason, "created": question.created,
    }
    if where:
        idea = question.idea
        out["idea"] = brief(idea)
        out["project"] = {"slug": idea.project.slug, "name": idea.project.name}
    return out


def _counted(qs):
    return qs.annotate(
        n_open=Count("questions", filter=Q(questions__status="open"), distinct=True),
        n_questions=Count("questions", distinct=True),
        n_items=Count("items", distinct=True))


def row(idea: Idea) -> dict:
    if not hasattr(idea, "n_questions"):
        idea = _counted(Idea.objects.filter(pk=idea.pk)).select_related("project").get()
    return {
        "id": idea.pk, "project": idea.project.slug, "title": idea.title, "status": idea.status,
        "source": idea.source, "by": idea.by, "open_questions": idea.n_open, "questions": idea.n_questions,
        "items": idea.n_items, "created": idea.created, "updated": idea.updated,
        "epic": epics.brief_of(idea.project_id, "idea", idea.pk),  # JSW-76
    }


def idea_payload(idea: Idea) -> dict:
    """An idea in full: its row, its texts, where it came up, its links both ways, its questions and its items."""
    idea = _counted(Idea.objects.filter(pk=idea.pk)).select_related("project", "user", "conversation").get()
    conv = idea.conversation
    return {
        **row(idea),
        "words": idea.words, "body": idea.body, "drop_reason": idea.drop_reason,
        "added_by_user": idea.user.get_username() if idea.user_id else "", "refs": idea.refs,
        "conversation": {"id": conv.pk, "session_id": conv.session_id, "provider": conv.provider} if conv else None,
        "moment": idea.moment,
        "links": {
            "depends_on": _briefs(idea.depends_on.all()),
            "alternative_to": _briefs(idea.alternative_to.all()),
            "part_of": _briefs(idea.part_of.all()),
            "parts": _briefs(idea.parts.all()),
            "depended_on_by": _briefs(idea.depended_on_by.all()),
        },
        "questions": [question_payload(q) for q in idea.questions.order_by("number")],
        "items": [{"id": i.pk, "title": i.title, "status": i.status} for i in idea.items.order_by("pk")],
    }


def _statuses(value, allowed: list[str], *, default: list[str] | None = None) -> list[str]:
    values = backlog._multi(value)
    if bad := [v for v in values if v not in allowed]:
        raise IdeaRefused(f"status must be one of {', '.join(allowed)} (not {bad[0]})", 400)
    return values or (default or [])


def counts(project: Project) -> dict:
    found = dict(project.ideas.values_list("status").annotate(n=Count("pk")).values_list("status", "n"))
    return {status: found.get(status, 0) for status in STATUS_ORDER}


def list_ideas(project: Project, filters: dict | None = None) -> dict:
    """The project's ideas, newest first, filtered (``status``: one or several, comma-separated; ``q``: text in the
    title, words, body or by), and the counts per status."""
    filters = filters or {}
    qs = _counted(project.ideas.select_related("project")).order_by("-created", "-pk")
    if statuses := _statuses(filters.get("status"), STATUS_ORDER):
        qs = qs.filter(status__in=statuses)
    if q := str(filters.get("q") or "").strip():
        qs = qs.filter(Q(title__icontains=q) | Q(words__icontains=q) | Q(body__icontains=q) | Q(by__icontains=q))
    return {"ideas": [row(idea) for idea in qs], "counts": counts(project)}


def list_questions(filters: dict | None = None) -> dict:
    """Every project's questions waiting on the user (``status``, default ``open``; several comma-separated), the
    newest idea first, then by number."""
    filters = filters or {}
    statuses = _statuses(filters.get("status"), QUESTION_STATUSES, default=["open"])
    qs = (IdeaQuestion.objects.filter(status__in=statuses).select_related("idea", "idea__project")
          .order_by("-idea__created", "-idea_id", "number"))
    questions = [question_payload(q, where=True) for q in qs]
    return {"questions": questions, "count": len(questions)}
