"""The backlog's tags (backlog 1020): which part of the app, or which kind of work, an item is about.

**One short list per project** (``BacklogTag``), and an item takes several from it (``BacklogItem.tags``). A tag is its
name, written one way (``name_of``: lower case, hyphens for spaces). A name the list hasn't is refused wherever an item
or a filter names it, with the closest one there is (``resolve``), and a new one is made on purpose (``make``): so
"playground", "playgrounds" and "pg" don't live side by side. ``rename`` and ``merge`` change every item that has the
tag; ``remove`` takes it off them.

Who may: whoever may add an item tags it (the ``backlog`` scope); the list is staff's and the lead's (``plan``):
``core.backlog_views``. A tag's ``open`` count is its items not planned yet (``OPEN``): once an item is planned, its work
is its Jira issues'.

**The items that were there before** (``suggest``, ``apply``; ``manage.py backlog tags suggest|apply``): a text file with
a line per open item that has no tag, its suggested tags in it, for the user to look through and change; only then
``apply`` puts them on. A suggestion is only a word found: the tag's name, or a word given for it, in the item's title,
or three times in its text.

**Locks, in one order** (JSW-173): the tags, by name, then the items, then the event's (``emit``). Whoever tags an item
holds the tags its edit names before the item (``asked``), so a merge or a removal beside it waits, or is waited for,
and never both. Only the rows meant are locked (``of=("self",)``, no order through the project): every event of the
project needs its row at commit.

Every change emits its event last in its transaction: ``backlog_tag.<made|renamed|merged|removed>``; an item's own tags
are its ``backlog_item.edited``.
"""

from __future__ import annotations

import difflib
import re

from django.db import IntegrityError, transaction
from django.db.models import Count, Q

from .backlog import BacklogRefused, _by, edit
from .events import emit
from .models import BacklogItem, BacklogTag, Project

NAME_MAX = 40
OPEN = ("new", "triaged", "in_request")
NAME_RE = re.compile(r"[^\W_]+(?:-[^\W_]+)*")
MENTIONS = 3  # how often an item's text says a word before it suggests the tag


def name_of(value) -> str:
    """A tag's name as it is kept: lower case, hyphens for spaces and underscores; letters of any language and digits."""
    name = re.sub(r"[\s_]+", "-", value.strip().lower()) if isinstance(value, str) else ""
    if not NAME_RE.fullmatch(name) or len(name) > NAME_MAX:
        raise BacklogRefused(f"a tag is letters, digits and hyphens, at most {NAME_MAX} (not {value!r})", 400)
    return name


def _names(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [part for part in value.split(",") if part.strip()]
    if not isinstance(value, list):
        raise BacklogRefused("tags must be a list of names", 400)
    return list(dict.fromkeys(name_of(name) for name in value))


def _unknown(name: str, known: list[str]) -> BacklogRefused:
    near = difflib.get_close_matches(name, known, n=1, cutoff=0.7)
    return BacklogRefused(
        f"no tag {name} in this project" + (f" (did you mean {near[0]}?)" if near else "")
        + (f"; its tags: {', '.join(known)}" if known else "; it has no tags yet")
        + ". A new tag is made on purpose, by staff or the lead", 400)


def resolve(project: Project, value, *, lock: bool = True) -> list[BacklogTag]:
    """The project's tags ``value`` names (a list, or text with commas), by name; one it hasn't is refused, with the
    list. ``lock``: hold them to the transaction's end, so none is merged or removed under the item taking it."""
    names = _names(value)
    if not names:
        return []
    qs = BacklogTag.objects.filter(project=project, name__in=names).order_by("name")
    found = list(qs.select_for_update(of=("self",)) if lock else qs)
    if missing := [name for name in names if name not in {tag.name for tag in found}]:
        raise _unknown(missing[0], list(project.backlog_tags.values_list("name", flat=True)))
    return found


def asked(project: Project, data: dict) -> dict[str, list[BacklogTag]]:
    """The tags an item's edit names, by its field (``tags``, ``add_tags``, ``remove_tags``), held to the transaction's
    end: all of them at once and by name, before the item is. ``tags`` replaces the item's, so it holds the whole list:
    those it takes off too."""
    fields = {field: _names(data[field]) for field in ("tags", "add_tags", "remove_tags") if field in data}
    if not fields:
        return {}
    tags = BacklogTag.objects.filter(project=project)
    if "tags" not in fields:
        tags = tags.filter(name__in={name for names in fields.values() for name in names})
    held = {tag.name: tag for tag in tags.order_by("name").select_for_update(of=("self",))}
    for names in fields.values():
        if missing := [name for name in names if name not in held]:
            raise _unknown(missing[0], list(project.backlog_tags.values_list("name", flat=True)))
    return {field: [held[name] for name in names] for field, names in fields.items()}


def edited(was: list[BacklogTag], asked: dict[str, list[BacklogTag]]) -> list[BacklogTag]:
    """An item's tags after an edit: ``tags`` replaces them, ``add_tags`` adds, ``remove_tags`` takes off."""
    tags = {tag.pk: tag for tag in [*asked.get("tags", was), *asked.get("add_tags", [])]}
    for tag in asked.get("remove_tags", []):
        tags.pop(tag.pk, None)
    return sorted(tags.values(), key=lambda tag: tag.name)


# --- the list -------------------------------------------------------------------------------------


def list_tags(project: Project) -> dict:
    """``{tags: [{name, open, total}]}``, by name: how many open items each has, and how many in all."""
    tags = project.backlog_tags.annotate(
        open=Count("items", filter=Q(items__status__in=OPEN)), total=Count("items")).order_by("name")
    return {"tags": [{"name": tag.name, "open": tag.open, "total": tag.total} for tag in tags]}


def _locked(project: Project, name) -> BacklogTag:
    """One tag of the list to change, held; a name it hasn't is a 404."""
    name = name_of(name)
    tag = BacklogTag.objects.select_for_update(of=("self",)).filter(project=project, name=name).order_by("name").first()
    if tag is None:
        raise BacklogRefused(str(_unknown(name, list(project.backlog_tags.values_list("name", flat=True)))), 404)
    return tag


def _save(tag: BacklogTag) -> None:
    """Saved, or refused when the project has a tag of that name."""
    try:
        with transaction.atomic():
            tag.save()
    except IntegrityError:
        raise BacklogRefused(f"there is a tag {tag.name} already") from None


def make(project: Project, name, *, by: str) -> BacklogTag:
    by = _by(by)
    with transaction.atomic():
        tag = BacklogTag(project=project, name=name_of(name), by=by)
        _save(tag)
        emit("backlog_tag.made", tag, {"by": by, "name": tag.name})
    return tag


def rename(project: Project, name, to, *, by: str) -> BacklogTag:
    """Another name, on every item that has it. A name another tag has is refused: that is a merge."""
    by, to = _by(by), name_of(to)
    with transaction.atomic():
        tag = _locked(project, name)
        was = tag.name
        if to == was:
            return tag
        tag.name = to
        try:
            _save(tag)
        except BacklogRefused as exc:
            raise BacklogRefused(f"{exc}: merge {was} into it instead") from None
        emit("backlog_tag.renamed", tag, {"by": by, "name": to, "was": was})
    return tag


def merge(project: Project, name, into, *, by: str) -> BacklogTag:
    """Two tags for one thing: every item with ``name`` gets ``into``, and ``name`` is gone."""
    by, name, into = _by(by), name_of(name), name_of(into)
    if name == into:
        raise BacklogRefused("a tag isn't merged into itself", 400)
    with transaction.atomic():
        held = {n: _locked(project, n) for n in sorted((name, into))}  # by name, so two merges never wait on each other
        tag, target = held[name], held[into]
        items = list(tag.items.order_by("pk").values_list("pk", flat=True))
        target.items.add(*items)
        tag.delete()
        emit("backlog_tag.merged", target, {"by": by, "name": target.name, "was": tag.name, "items": items})
    return target


def remove(project: Project, name, *, by: str) -> str:
    """Out of the list, and off every item that has it."""
    by = _by(by)
    with transaction.atomic():
        tag = _locked(project, name)
        items = list(tag.items.order_by("pk").values_list("pk", flat=True))
        pk = tag.pk
        tag.delete()
        tag.pk = pk  # the event's subject: Django clears it
        emit("backlog_tag.removed", tag, {"by": by, "name": tag.name, "items": items})
    return tag.name


# --- the items that were there before -------------------------------------------------------------


def _pattern(tag: str, words: list[str]) -> re.Pattern:
    """The tag's name (its hyphens also a space, its last word singular or plural) and the words given for it."""
    forms = {re.sub(r"\\-|\\ ", r"[-\\s]", re.escape(word)) for word in (tag.removesuffix("s"), *words)}
    return re.compile(rf"(?<!\w)(?:{'|'.join(sorted(forms))})(?:s|es)?(?!\w)", re.IGNORECASE)


def suggest(project: Project, words: dict[str, list[str]] | None = None) -> str:
    """The file to look through: a line per open item with no tag, newest first, those with a suggestion before those
    with none. ``words``: more words that mean a tag (``{"runs": ["executor", "reviewer"]}``)."""
    words = {name_of(tag): list(more) for tag, more in (words or {}).items()}
    tags = list(project.backlog_tags.values_list("name", flat=True))
    if not tags:
        raise BacklogRefused("this project has no tags yet: make its list first")
    for tag in words:
        if tag not in tags:
            raise _unknown(tag, tags)
    patterns = {tag: _pattern(tag, words.get(tag, [])) for tag in tags}
    found, none = [], []
    for item in project.backlog_items.filter(status__in=OPEN, tags=None).order_by("-pk"):
        text = f"{item.what}\n{item.why}"
        fits = [tag for tag, pattern in patterns.items()
                if pattern.search(item.title) or len(pattern.findall(text)) >= MENTIONS]
        line = f"{item.pk} | {', '.join(fits)} | {' '.join(item.title.split())}"
        (found if fits else none).append(line)
    return "\n".join([
        f"# Suggested tags for {project.name}'s open backlog items that have none: {len(found)} with a suggestion, "
        f"{len(none)} without.",
        "# A line is: the item's number | its tags, with commas | its title. Change the tags as you like; a line with no",
        "# tags, or one you delete, is left as it is. Nothing is tagged until you apply this file.",
        f"# The tags: {', '.join(tags)}.",
        "", *found, "", "# No suggestion", "", *none, ""])


def _lines(text: str) -> list[tuple[int, int, str]]:
    """``(line number, item, its tags as written)`` of each line that names tags."""
    out = []
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split("|", 2)
        if len(parts) < 2 or not parts[0].strip().isdigit():
            raise BacklogRefused(f"line {n} isn't \"number | tags | title\": {line.strip()[:80]}", 400)
        if parts[1].strip():
            out.append((n, int(parts[0]), parts[1]))
    return out


def apply(project: Project, text: str, *, by: str) -> dict:
    """The looked-through file's tags put on its items, added to what each has: all of them, or none (a line that can't
    be read, an item the project hasn't, a tag its list hasn't). ``{tagged, unchanged}``: the items' ids."""
    by = _by(by)
    out: dict[str, list[int]] = {"tagged": [], "unchanged": []}
    lines = _lines(text)
    with transaction.atomic():
        # Each edit emits, so every lock they need is taken before the first: the list's, then the items'.
        list(BacklogTag.objects.filter(project=project).order_by("name").select_for_update(of=("self",)))
        items = {item.pk: item for item in BacklogItem.objects.filter(project=project, pk__in={pk for _, pk, _ in lines})
                 .order_by("pk").select_for_update(of=("self",), no_key=True)}
        for n, pk, tags in lines:
            item = items.get(pk)
            if item is None:
                raise BacklogRefused(f"line {n}: no item {pk} in this project", 400)
            before = item.tags.count()
            try:
                item = edit(item, {"add_tags": tags}, by=by)
            except BacklogRefused as exc:
                raise BacklogRefused(f"line {n}: {exc}", exc.status) from None
            out["tagged" if item.tags.count() != before else "unchanged"].append(pk)
    return out
