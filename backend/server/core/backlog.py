"""The backlog (JSW-35; ``backlog/agent-team.md`` §6, slice B1): findings and requests collected, triaged, combined into
a request and sent to the assigner, so the work after it is planned from one place.

It is the app's own intake data, not a second Jira: an item's status ends at ``planned`` (the issue keys its request's
assigner run created), and whether those issues are done is read from ``JiraIssue`` when an item is shown, never
stored on it (``AGENTS.md``: never model the issue lifecycle again).

**Items** (``BacklogItem``): ``add`` → ``new``; ``triage`` → ``triaged``; ``merge`` (new or triaged, into another item
of the project that isn't itself, merged or rejected) → ``merged``; ``reject`` (new or triaged, with a reason) →
``rejected``; ``reopen`` takes merged and rejected back to ``new``. ``edit`` changes a new or triaged item's fields;
who may is the caller's check (``core.backlog_views``: staff and the lead, JSW-100). Its refs (JSW-127): ``refs``
replaces them, ``add_refs`` adds to them, after ``refs`` when both are given (so ``refs: []`` with ``add_refs: [X]``
leaves exactly ``[X]``); its ``edited`` event records them as they were and as they became.

**Its tags** (backlog 1020; the project's list and its rules: ``core.backlog_tags``): names from that list, never a new
one. ``add`` takes ``tags``; ``edit`` takes ``tags`` (replaces), ``add_tags`` and ``remove_tags``, recorded on the
``edited`` event as the refs are. A tag says what an item is about, not what it asks, so an edit of nothing else
(``only_tags``) goes on an item in any state.

**Done by an issue** (``done_by_issue``, JSW-127): an item the work of an issue settles, with no request (the lead
filing it after the fact; later Convert to issue and a request's plan, items 431 and 104) → ``planned`` with that key in
its ``issue_keys``, as a request's run leaves its items. No status of its own: whether the issue is Done is read from
``JiraIssue`` like any planned item's. Any well-formed key is taken, synced or not (a fresh issue reaches the read
model at the next sync: until then its ``issues`` row says ``known: false``).

**Requests** (``BacklogRequest``): ``make_request`` takes triaged items (in the order given) into a ``draft`` whose
text is prefilled from them (``prefill``) → the items are ``in_request``; the request is on the epic its items share,
if they share one (JSW-76). ``triage=True`` takes new items too, triaged on the way (a batch from a filtered list is one
step, backlog 1020). A draft's title, text and items are edited (``edit_request``; an item it drops is
``triaged`` again) or it is discarded (``discard_request``: its items back to ``triaged``). ``plan`` queues the
assigner with its text (``setup_runs.queue_assigner``; ``Epic: <KEY>`` first when the request is on an epic, JSW-76)
→ ``planning``; its refusals (an instance's guard, another main-checkout run live for the project, the text's length)
are the request's, which stays a draft.

**A request from a prompt** (``plan_prompt``, JSW-145: the project page's New issue tab): a request holding only the
user's text, no items, made and planned in one transaction (a refusal leaves none); then a request like any other.

**A request's run ends** (``run_ended``, from ``setup_runs.after_run`` once its keys are kept, from a cancel or a
run that broke; ``advance``, from the liveness sweep each minute, for a run that ended where nothing told the
backlog). Reads only read (JSW-68): a list or a request's detail shows a request planning until one of those moves
it. The request follows its plan, the first run and each that went on from it (``go_on.plan``), and stands where the last of
them that counts left it (``go_on.counts``: one that was cancelled, or failed, before it had a conversation changes nothing):
an assigner that asked a question
ends ``done`` with no Assignment report and no issue created, and the human's reply is a revision. **Its keys are
Jira's** (JSW-128): the issues the assigner's account created in each run's own window (``setup_runs.keep_made``), with or
without the report's line, which only says on the run whether it was there (its ``outcome``); **the request's are all its
runs'** (JSW-177, ``made``: a run that made two and stopped, then went on and made a third, planned three). So:

| that run | the request |
| -- | -- |
| live | stays ``planning`` |
| stopped on the usage limit | stays ``planning``: its resume plans on |
| ended, the issues of one of its runs not read from Jira yet | stays ``planning`` |
| ``done`` with issues created (``planned``, or ``unmarked``: no report line) | ``planned`` with the keys; each item ``planned`` with them |
| ``done`` without the Assignment report and with no issue (``asked``) | stays ``planning``: the assigner waits for a reply (``waiting``) |
| ``done`` with the report and no issue (``no_issues``) | ``failed``: "the assigner created no issues"; the items ``triaged`` |
| ``failed`` / ``cancelled`` | ``failed`` with its error (or "cancelled"), naming the issues made already; the items ``triaged`` |

**A failed request whose planning run goes on is planning again** (JSW-177, ``goes_on``), and takes its items back in the same
transaction; when one of them is in another request by now, or gone from the list otherwise, nothing goes on, and the refusal
says which (``kept_from``, which the run's ``go_on`` says beforehand).

A run moves its request only once its keys are read from Jira (``Run.keys_kept_at``): normally at its end, in the
same save as its status (``setup_runs.read_made``, JSW-144), so ``after_run`` moves the request before its syncs; when
Jira didn't answer then, by ``setup_runs.keep_made`` in ``after_run``, after the syncs, and the sweep in between leaves
the request planning. A run whose ``after_run`` never ran, or couldn't read Jira, has its keys read by ``advance`` after
``KEYS_GRACE`` (each sweep until Jira answers), one whose end nobody read (lost, or it broke) at once; whichever keeps them
first wins, the other leaves them. ``jsw run relink``
(``setup_runs.relink``) reads them again. Each request moves once, under its row's lock (``_move``). ``stop`` ends a planning request whose assigner waits for a
reply nobody will give, or stopped on the usage limit and nobody wants it to go on: ``failed``, its items ``triaged``, and
the run closed (``Run.reply_closed``: it goes on from nowhere after that).

Every change emits its event through ``core.events.emit``, last in its transaction, with its actor (``by``):
``backlog_item.<added|edited|triaged|merged|rejected|reopened|in_request|returned|planned>`` and
``backlog_request.<made|edited|discarded|planning|planned|failed|team_changed>``.

**A request's team** (JSW-61, ``core.teams``): chosen at ``plan`` (none: the station's default team), changed any time
after (``teams.change_request_team``, planning or planned); every run of its issues takes its role's profile from it.
"""

from __future__ import annotations

import logging
import re
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Q

from . import go_on, liveness, teams
from .events import emit
from .models import BacklogItem, BacklogRequest, BacklogRequestItem, Event, JiraIssue, Project, Run

log = logging.getLogger(__name__)

TITLE_MAX = 300
TEXT_MAX = 20_000  # an item's what or why
REFS_MAX = 50
REF_MAX = 300
BY_MAX = 100
REASON_MAX = 2000
# How long a run that ended with its report may wait for after_run to filter its keys before advance does it itself.
KEYS_GRACE = timedelta(minutes=10)
EDITABLE = ("new", "triaged")  # an item's fields, and the states merge and reject start from
TAG_FIELDS = {"tags", "add_tags", "remove_tags"}  # an edit's, in any state (backlog 1020)
ITEM_FIELDS = ("title", "what", "why", "urgency", "impact", "source", "refs", "run")
STATUS_ORDER = [s for s, _ in BacklogItem.STATUSES]
CHOICES = {"urgency": [c for c, _ in BacklogItem.URGENCIES], "impact": [c for c, _ in BacklogItem.IMPACTS],
           "source": [c for c, _ in BacklogItem.SOURCES]}


class BacklogRefused(ValueError):
    """Why the backlog won't do it; ``status`` is the HTTP answer the API gives (409: not in this state, 400: a bad
    value, 403: not yours to do)."""

    def __init__(self, reason: str, status: int = 409):
        super().__init__(reason)
        self.status = status


def _request_max() -> int:
    from .setup_runs import REQUEST_MAX

    return REQUEST_MAX


# --- values ---------------------------------------------------------------------------------------


def _text(value, field: str, limit: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise BacklogRefused(f"{field} must be text", 400)
    value = value.strip()
    if required and not value:
        raise BacklogRefused(f"say the {field}", 400)
    if len(value) > limit:
        raise BacklogRefused(f"the {field} is longer than {limit} characters", 400)
    return value


def _choice(value, field: str) -> str:
    if value not in CHOICES[field]:
        raise BacklogRefused(f"{field} must be one of {', '.join(CHOICES[field])}", 400)
    return value


def _refs(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [part for part in value.replace(",", "\n").splitlines()]
    if not isinstance(value, list) or not all(isinstance(ref, str) for ref in value):
        raise BacklogRefused("refs must be a list of text", 400)
    refs = list(dict.fromkeys(ref.strip() for ref in value if ref.strip()))
    if len(refs) > REFS_MAX:
        raise BacklogRefused(f"at most {REFS_MAX} refs", 400)
    if any(len(ref) > REF_MAX for ref in refs):
        raise BacklogRefused(f"a ref is longer than {REF_MAX} characters", 400)
    return refs


def _run(project: Project, value) -> Run | None:
    if value in (None, ""):
        return None
    try:
        pk = int(value)
    except (TypeError, ValueError):
        raise BacklogRefused("run must be a run's id", 400) from None
    run = project.runs.filter(pk=pk).first()
    if run is None:
        raise BacklogRefused(f"no run {pk} for this project", 400)
    return run


def _by(by: str) -> str:
    by = (by or "").strip()
    if not by:
        raise BacklogRefused("say who you are (by)", 400)
    return by[:BY_MAX]


def _values(project: Project, data: dict, fields) -> dict:
    """The item fields ``data`` names, checked."""
    out = {}
    for field in fields:
        if field not in data:
            continue
        value = data[field]
        if field == "title":
            out[field] = _text(value, "title", TITLE_MAX, required=True)
        elif field in ("what", "why"):
            out[field] = _text(value, field, TEXT_MAX)
        elif field in CHOICES:
            out[field] = _choice(value, field)
        elif field == "refs":
            out[field] = _refs(value)
        elif field == "run":
            out[field] = _run(project, value)
    return out


# --- items ----------------------------------------------------------------------------------------


def _lock(item: BacklogItem) -> BacklogItem:
    """The item, held against other writes of it. ``no_key``: not against a row that only points at it. A tag's merge
    gives its items the other tag, which checks each item at commit, with the event's lock held; a full lock would make
    it wait for this edit, and this edit's own event for it (JSW-173)."""
    return BacklogItem.objects.select_for_update(no_key=True).get(pk=item.pk)


def _lock_items(**which) -> dict[int, BacklogItem]:
    """Several items, held as ``_lock`` holds one, by their ids. Only they, never their project (which their own order would
    join), and always in one order: a request that goes on holds its items while it waits for the project's lock, so
    whatever takes the same items must wait for them with nothing of that in hand (JSW-177)."""
    rows = BacklogItem.objects.select_for_update(no_key=True, of=("self",)).filter(**which).order_by("pk")
    return {item.pk: item for item in rows}


def _emit_item(what: str, item: BacklogItem, by: str, **extra) -> None:
    emit(f"backlog_item.{what}", item, {"by": by, "status": item.status, **extra})


def adder(actor) -> dict:
    """Who adds an item, as the app knows it (JSW-100): ``add``'s ``added`` from a request's actor
    (``core.actors.Actor``), never from the body."""
    if actor.kind == "agent":
        return {"added_kind": "agent", "added_session": actor.session}
    if actor.kind == "run":
        return {"added_kind": "run", "added_run": actor.run}
    return {"added_kind": "staff"}


COMMAND = {"added_kind": "command"}  # manage.py backlog: its ``by`` is what it was told


def add(project: Project, data: dict, *, by: str, user=None, idea=None, added: dict | None = None) -> BacklogItem:
    """A new item: ``title`` (required), ``what``, ``why``, ``urgency``, ``impact``, ``source``, ``refs``, ``run``,
    ``tags`` (names from the project's list).
    ``idea``: the idea it is promoted from (``core.ideas.promote``). ``added``: who adds it (``adder``; none: the
    command line, ``COMMAND``)."""
    from . import backlog_tags  # it reads the backlog's refusal: imported here, not at the top

    if not isinstance(data, dict):
        raise BacklogRefused("body must be an object", 400)
    by = _by(by)
    if "title" not in data:
        raise BacklogRefused("say the title", 400)
    values = _values(project, data, ITEM_FIELDS)
    with transaction.atomic():
        tags = backlog_tags.resolve(project, data.get("tags"))
        item = BacklogItem.objects.create(project=project, by=by, user=user if user and user.is_authenticated else None,
                                          idea=idea, **(added or COMMAND), **values)
        item.tags.set(tags)
        _emit_item("added", item, by, title=item.title, source=item.source,
                   **({"tags": [tag.name for tag in tags]} if tags else {}))
    return item


def only_tags(data) -> bool:
    """Whether an edit changes an item's tags and nothing else: any state takes it, and so does whoever may add items
    (``core.backlog_views``)."""
    return isinstance(data, dict) and bool(data) and set(data) <= TAG_FIELDS


def edit(item: BacklogItem, data: dict, *, by: str) -> BacklogItem:
    """A new or triaged item's fields (``ITEM_FIELDS``); ``refs`` replaces its refs, ``add_refs`` adds to them (after
    ``refs``, when both are given). Its tags alike: ``tags`` replaces them, then ``add_tags``, then ``remove_tags``; an
    edit of its tags alone (``only_tags``) goes in any state."""
    from . import backlog_tags

    if not isinstance(data, dict):
        raise BacklogRefused("body must be an object", 400)
    by = _by(by)
    values = _values(item.project, data, ITEM_FIELDS)
    adding = _refs(data["add_refs"]) if "add_refs" in data else []
    with transaction.atomic():
        asked = backlog_tags.asked(item.project, data)  # held before the item, as a merge or a removal holds them
        item = _lock(item)
        if item.status not in EDITABLE and not only_tags(data):
            raise BacklogRefused(f"item {item.pk} is {item.get_status_display()}: only a new or triaged item is edited")
        if adding:
            values["refs"] = _refs([*values.get("refs", item.refs), *adding])
        changed = [field for field, value in values.items() if getattr(item, field) != value]
        said = {"refs": {"was": list(item.refs), "now": values["refs"]}} if "refs" in changed else {}
        tags_were = sorted(item.tags.all(), key=lambda tag: tag.name)  # as edited sorts them, not the database
        tags = backlog_tags.edited(tags_were, asked)
        if tags != tags_were:
            changed.append("tags")
            said["tags"] = {"was": [tag.name for tag in tags_were], "now": [tag.name for tag in tags]}
        if not changed:
            return item
        for field in values.keys() & set(changed):
            setattr(item, field, values[field])
        item.save()
        if "tags" in changed:
            # The difference only: the list as read a moment ago may have a tag that is removed by now.
            item.tags.remove(*(tag for tag in tags_were if tag not in tags))
            item.tags.add(*(tag for tag in tags if tag not in tags_were))
        _emit_item("edited", item, by, fields=changed, **said)
    return item


ISSUE_KEY = re.compile(r"^[A-Z][A-Z0-9_]*-[1-9][0-9]*$")


def issue_key(value) -> str:
    """A Jira issue key, as ``done_by_issue`` takes it: well-formed (``APP-12``, upper-cased), synced or not."""
    key = value.strip().upper() if isinstance(value, str) else ""
    if not ISSUE_KEY.match(key):
        raise BacklogRefused(f"say the issue's key (issue: a key such as APP-12, not {value!r})", 400)
    return key


def done_by_issue(item: BacklogItem, key: str, *, by: str, via: str) -> BacklogItem:
    """The item is done by the work of issue ``key`` (JSW-127): a new or triaged item → ``planned`` with
    ``issue_keys`` ``[key]``; a planned one gets ``key`` added to its keys (already there: nothing changes). Refused
    while it is in a request (the request's run plans it), and when merged or rejected (reopen it first). ``via``: the
    route that said so (``jsw``, ``app``; later ``convert``, ``request``), recorded on the ``planned`` event."""
    by = _by(by)
    key = issue_key(key)
    with transaction.atomic():
        item = _lock(item)
        if item.status == "in_request":
            raise BacklogRefused(f"item {item.pk} is in request {item.request_id}: its request's run plans it")
        if item.status in ("merged", "rejected"):
            raise BacklogRefused(f"item {item.pk} is {item.get_status_display()}: reopen it first")
        if item.status == "planned" and key in item.issue_keys:
            return item
        keys = [*item.issue_keys, key] if item.status == "planned" else [key]
        item.status, item.issue_keys = "planned", keys
        item.save()
        _emit_item("planned", item, by, keys=keys, issue=key, via=via)
    return item


def triage(item: BacklogItem, *, by: str) -> BacklogItem:
    by = _by(by)
    with transaction.atomic():
        item = _lock(item)
        if item.status != "new":
            raise BacklogRefused(f"item {item.pk} is {item.get_status_display()}: only a new item is triaged")
        item.status = "triaged"
        item.save()
        _emit_item("triaged", item, by)
    return item


def merge(item: BacklogItem, into: BacklogItem | int, *, by: str) -> BacklogItem:
    """``item`` is a duplicate of ``into``: merged, pointing at it; ``into`` lists it."""
    by = _by(by)
    into_pk = into.pk if isinstance(into, BacklogItem) else into
    with transaction.atomic():
        found = _lock_items(pk__in={item.pk, into_pk})  # both at once: a request that goes on may want the two (JSW-177)
        item, target = found[item.pk], found.get(into_pk)
        if target is None or target.project_id != item.project_id:
            raise BacklogRefused(f"no item {into_pk} in this project", 400)
        if target.pk == item.pk:
            raise BacklogRefused("an item isn't merged into itself", 400)
        if item.status not in EDITABLE:
            raise BacklogRefused(f"item {item.pk} is {item.get_status_display()}: only a new or triaged item is merged")
        if target.status in ("merged", "rejected"):
            raise BacklogRefused(f"item {target.pk} is {target.get_status_display()}: merge into an item that is not")
        item.status, item.merged_into = "merged", target
        item.save()
        _emit_item("merged", item, by, into=target.pk)
    return item


def reject(item: BacklogItem, *, reason: str, by: str) -> BacklogItem:
    by = _by(by)
    reason = _text(reason, "reason", REASON_MAX, required=True)
    with transaction.atomic():
        item = _lock(item)
        if item.status == "in_request":
            raise BacklogRefused(f"item {item.pk} is in request {item.request_id}: take it out of the request first")
        if item.status not in EDITABLE:
            raise BacklogRefused(f"item {item.pk} is {item.get_status_display()}: only a new or triaged item is rejected")
        item.status, item.reject_reason = "rejected", reason
        item.save()
        _emit_item("rejected", item, by, reason=reason)
    return item


def reopen(item: BacklogItem, *, by: str) -> BacklogItem:
    by = _by(by)
    with transaction.atomic():
        item = _lock(item)
        if item.status not in ("merged", "rejected"):
            raise BacklogRefused(f"item {item.pk} is {item.get_status_display()}: only a merged or rejected item is "
                                 "reopened")
        was, merged_into, reason = item.status, item.merged_into_id, item.reject_reason
        item.status, item.merged_into, item.reject_reason = "new", None, ""
        item.save()
        _emit_item("reopened", item, by, was=was, **({"from": merged_into} if merged_into else {"reason": reason}))
    return item


# --- requests -------------------------------------------------------------------------------------


def prefill(items: list[BacklogItem]) -> str:
    """A request's first text: each item's title, what, why and refs, in the order chosen."""
    parts = []
    for item in items:
        part = [f"## {item.title}"]
        if item.what:
            part += ["", item.what]
        if item.why:
            part += ["", f"Why: {item.why}"]
        if item.refs:
            part += ["", "Refs: " + ", ".join(item.refs)]
        parts.append("\n".join(part))
    return "\n\n".join(parts)


def _ids(value) -> list[int]:
    if not isinstance(value, list) or not value:
        raise BacklogRefused("say which items (a list of their ids)", 400)
    try:
        ids = [int(v) for v in value]
    except (TypeError, ValueError):
        raise BacklogRefused("items must be item ids", 400) from None
    if len(set(ids)) != len(ids):
        raise BacklogRefused("an item is named twice", 400)
    return ids


def _locked_items(project: Project, ids: list[int]) -> list[BacklogItem]:
    found = _lock_items(project=project, pk__in=ids)
    missing = [pk for pk in ids if pk not in found]
    if missing:
        raise BacklogRefused(f"no item {missing[0]} in this project", 400)
    return [found[pk] for pk in ids]


def _place(req: BacklogRequest, items: list[BacklogItem]) -> None:
    BacklogRequestItem.objects.filter(request=req).delete()
    BacklogRequestItem.objects.bulk_create(
        [BacklogRequestItem(request=req, item=item, position=i) for i, item in enumerate(items)])


def _take(req: BacklogRequest, item: BacklogItem, by: str) -> None:
    if item.status != "triaged":
        hint = " (triage it first)" if item.status == "new" else ""
        raise BacklogRefused(f"item {item.pk} is {item.get_status_display()}: a request takes triaged items{hint}")
    item.status, item.request = "in_request", req
    item.save()


def _return(item: BacklogItem) -> None:
    item.status, item.request = "triaged", None
    item.save()


def make_request(project: Project, item_ids, *, title: str, by: str, triage: bool = False) -> BacklogRequest:
    """A draft request of triaged items, in the order given, its text prefilled from them; on the epic its items share
    (JSW-76). ``triage``: a new item is triaged on the way (backlog 1020), else it is refused."""
    from . import epics  # epics reads the backlog's refusal: imported here, not at the top

    by = _by(by)
    title = _text(title, "title", TITLE_MAX, required=True)
    ids = _ids(item_ids)
    with transaction.atomic():
        items = _locked_items(project, ids)
        fresh = [item for item in items if triage and item.status == "new"]
        for item in fresh:
            item.status = "triaged"
        req = BacklogRequest.objects.create(project=project, title=title, text=prefill(items), by=by)
        for item in items:
            _take(req, item, by)
        _place(req, items)
        emit("backlog_request.made", req, {"by": by, "items": ids, "title": title})
        if epic := epics.shared_epic(project.pk, "item", ids):  # JSW-76: its items' one epic is the request's
            epics.follow(project, "request", req.pk, epic, by=by, via="items")
        for item in fresh:
            emit("backlog_item.triaged", item, {"by": by, "status": "triaged", "request": req.pk})
        for item in items:
            _emit_item("in_request", item, by, request=req.pk)
    return req


def _lock_request(req: BacklogRequest | int) -> BacklogRequest:
    return BacklogRequest.objects.select_for_update().get(pk=req.pk if isinstance(req, BacklogRequest) else req)


def _draft(req: BacklogRequest) -> None:
    if req.status != "draft":
        raise BacklogRefused(f"request {req.pk} is {req.status}: only a draft is changed")


def edit_request(req: BacklogRequest, data: dict, *, by: str) -> BacklogRequest:
    """A draft's ``title``, ``text`` (at most ``setup_runs.REQUEST_MAX`` characters, the assigner's limit) and
    ``items`` (their ids, in the new order: one it drops is triaged again, one it adds must be triaged)."""
    if not isinstance(data, dict):
        raise BacklogRefused("body must be an object", 400)
    by = _by(by)
    title = _text(data["title"], "title", TITLE_MAX, required=True) if "title" in data else None
    text = None
    if "text" in data:
        text = _text(data["text"], "text", 10 * _request_max())
        if len(text) > _request_max():
            raise BacklogRefused(f"the request is longer than {_request_max()} characters, the assigner's limit "
                                 f"({len(text)})", 400)
    ids = _ids(data["items"]) if "items" in data else None
    with transaction.atomic():
        req = _lock_request(req)
        _draft(req)
        changed, returned, taken = [], [], []
        if title is not None and title != req.title:
            req.title = title
            changed.append("title")
        if text is not None and text != req.text:
            req.text = text
            changed.append("text")
        if ids is not None:
            before = list(req.entries.values_list("item_id", flat=True))
            if ids != before:
                items = _locked_items(req.project, ids)
                for item in BacklogItem.objects.select_for_update().filter(pk__in=set(before) - set(ids)):
                    _return(item)
                    returned.append(item)
                for item in items:
                    if item.pk not in before:
                        _take(req, item, by)
                        taken.append(item)
                _place(req, items)
                changed.append("items")
        if not changed:
            return req
        req.save()
        emit("backlog_request.edited", req, {"by": by, "fields": changed,
                                             **({"items": ids} if "items" in changed else {})})
        for item in returned:
            _emit_item("returned", item, by, request=req.pk, why="taken out of the request")
        for item in taken:
            _emit_item("in_request", item, by, request=req.pk)
    return req


def discard_request(req: BacklogRequest, *, by: str) -> BacklogRequest:
    by = _by(by)
    with transaction.atomic():
        req = _lock_request(req)
        _draft(req)
        items = list(BacklogItem.objects.select_for_update().filter(request=req))
        for item in items:
            _return(item)
        req.status = "discarded"
        req.save()
        emit("backlog_request.discarded", req, {"by": by})
        for item in items:
            _emit_item("returned", item, by, request=req.pk, why="the request was discarded")
    return req


_STATION_DEFAULT = object()


def plan(req: BacklogRequest, *, by: str, profile=None, team=_STATION_DEFAULT, agent=None) -> BacklogRequest:
    """Queue the assigner with the draft's text: ``planning``, its run kept. A refusal (an instance's, another
    main-checkout run live for the project, the text's length) is the request's: it stays a draft. An instance's is its
    ``InstanceRefused``, raised before anything is read. ``team`` (JSW-61): the team its runs take their profiles from;
    none given (or None), the station's default team, as Plan it presets it (none either: the built-in default).
    ``profile``: the assigner run's own pick, over its team's. ``agent``: the agent session planning it, whose run the
    assigner's is (JSW-111)."""
    from . import instance_guard

    # First, as the assigner's own: an instance never plans (JSW-126), its 403 the app's usual one.
    instance_guard.refuse("start an assigner run", path=f"/projects/{req.project.slug}/backlog")
    by = _by(by)
    with transaction.atomic():
        req = _lock_request(req)
        _draft(req)
        if not req.entries.exists():
            raise BacklogRefused(f"request {req.pk} has no items")
        _start_planning(req, by=by, profile=profile, team=team, agent=agent)
    return req


def _start_planning(req: BacklogRequest, *, by: str, profile, team, agent) -> None:
    """``plan``'s queueing, in the caller's transaction with ``req`` locked: the team, the assigner's run, ``planning``.
    A refusal raises ``BacklogRefused``, so the caller's transaction leaves nothing behind."""
    from .profiles import ProfileRefused
    from .setup_runs import RunRefused, queue_assigner
    from .epics import assigner_text
    from .teams import station_default

    req.team = station_default() if team is _STATION_DEFAULT or team is None else team
    try:
        # On an epic (JSW-76): "Epic: <KEY>" first, so the assigner files what it creates under it.
        run = queue_assigner(req.project, by=by[:40], request=assigner_text(req), profile=profile,
                             backlog_request=req, agent=agent)
    except (RunRefused, ProfileRefused) as exc:
        raise BacklogRefused(str(exc)) from None
    req.status, req.run, req.error = "planning", run, ""
    req.save()
    emit("backlog_request.planning", req, {"by": by, "run": run.pk, "team": req.team.name if req.team else None})


def title_of(text: str) -> str:
    """A prompt's request title: its first line, cut to ``TITLE_MAX``."""
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return first[:TITLE_MAX].rstrip()


def plan_prompt(project: Project, text, *, by: str, epic=None, profile=None, team=_STATION_DEFAULT,
                agent=None) -> BacklogRequest:
    """The project page's **New issue** (JSW-145): a request holding only ``text`` (no items), titled by its first line
    (``title_of``), on ``epic`` (one of the project's epics' keys; none: on none), planned at once as ``plan`` plans a
    draft (its ``team``, ``profile`` and ``agent`` alike). One transaction: a refusal (an instance's, an empty prompt,
    one over the assigner's limit, an epic not the project's, another main-checkout run live for the project) leaves no
    request behind. Its run's end moves it as any request's (``_move``): it has no item to plan or to return."""
    from . import epics, instance_guard

    instance_guard.refuse("start an assigner run", path=f"/projects/{project.slug}/new-issue")  # first, as plan's
    by = _by(by)
    text = _text(text, "prompt", 10 * _request_max(), required=True)
    if len(text) > _request_max():
        raise BacklogRefused(f"the prompt is longer than {_request_max()} characters, the assigner's limit "
                             f"({len(text)})", 400)
    if epic is not None and not isinstance(epic, str):
        raise BacklogRefused("epic must be an epic's key, or null", 400)
    epic = (epic or "").strip()
    if epic and not epics.epics_qs(project).filter(key=epic).exists():
        raise BacklogRefused(epics.not_an_epic(epic), 400)
    title = title_of(text)
    with transaction.atomic():
        req = BacklogRequest.objects.create(project=project, title=title, text=text, by=by)
        emit("backlog_request.made", req, {"by": by, "items": [], "title": title, "via": "prompt"})
        if epic:
            epics.follow(project, "request", req.pk, epic, by=by, via="prompt")
        req = _lock_request(req)
        _start_planning(req, by=by, profile=profile, team=team, agent=agent)
    return req


# --- a request's run ends -------------------------------------------------------------------------


def _stands(rows: list[Run]) -> Run | None:
    """The run of a plan that says where its request stands: the last that counts, else the first of all, which never ran."""
    return next((run for run in reversed(rows) if go_on.counts(run)), rows[0] if rows else None)


def made(rows: list[Run]) -> list[str]:
    """The issues of a whole plan, each run's own, in the order they were made."""
    return list(dict.fromkeys(key for run in rows for key in run.issue_keys or []))


def _unread(run: Run) -> bool:
    """A run that ended and could have made issues, which nobody has read from Jira yet."""
    return run.keys_kept_at is None and not liveness.is_busy(run) and go_on.counts(run)


def waiting_for_reply(rows: list[Run]) -> bool:
    """The assigner ended its last run with a question: done with no Assignment report and, read from Jira, no issue created
    in the whole plan (JSW-128: a report without its line that created issues planned them). The human's reply is a
    revision of it."""
    from .setup_runs import ASSIGNMENT_MARKER

    run = _stands(rows)
    return (run is not None and run.status == "done" and run.marker != ASSIGNMENT_MARKER and not made(rows)
            and not any(_unread(one) for one in rows))


def _on_the_limit(rows: list[Run]) -> bool:
    run = _stands(rows)
    return run is not None and not liveness.is_busy(run) and run.outcome == "limit_stopped"


def _outcome(rows: list[Run]) -> tuple[str, list[str], str] | None:
    """What a planning request becomes, by its plan's runs: ``(status, keys, error)``; None while it stays planning."""
    run = _stands(rows)
    if run is None:
        return "failed", [], "its assigner run is gone"
    if any(liveness.is_busy(one) for one in rows) or _on_the_limit(rows):
        return None  # under way, or an interruption (JSW-47): its resume plans on
    if any(_unread(one) for one in rows):
        return None  # after_run (or the catch-up) reads them first
    keys = made(rows)
    if run.status == "done":
        if keys:
            return "planned", keys, ""  # with the report's line or without it (JSW-128)
        if waiting_for_reply(rows):
            return None  # no issue and no report: it asked, the reply is a revision
        return "failed", [], "the assigner created no issues"
    why = run.error or ("cancelled" if run.status == "cancelled" else f"its assigner run {run.pk} failed")
    return "failed", keys, _with_made(why, keys)


def _with_made(why: str, keys: list[str]) -> str:
    return f"{why} (issues it made already: {', '.join(keys)})" if keys else why


def _move(req_pk: int, *, by: str = "") -> BacklogRequest | None:
    """Move one planning request on, once, under its lock; None when it stays (or isn't planning)."""
    with transaction.atomic():
        req = BacklogRequest.objects.select_for_update().filter(pk=req_pk).first()
        if req is None or req.status != "planning":
            return None
        rows = go_on.plan(req.run) if req.run_id else []
        found = _outcome(rows)
        if found is None:
            return None
        status, keys, error = found
        items = list(BacklogItem.objects.select_for_update().filter(request=req))
        for item in items:
            if status == "planned":
                item.status, item.issue_keys = "planned", keys
                item.save()
            else:
                _return(item)
        req.status, req.issue_keys, req.error = status, keys, error[:2000]
        req.save()
        actor = by or "assigner"
        emit(f"backlog_request.{status}", req, {"by": actor, "run": rows[-1].pk if rows else None,
                                                **({"keys": keys} if keys else {}), **({"error": req.error} if error else {})})
        for item in items:
            if status == "planned":
                _emit_item("planned", item, actor, request=req.pk, keys=keys)
            else:
                _emit_item("returned", item, actor, request=req.pk, why=req.error)
    return req


def _chain_root(run: Run) -> Run:
    seen = set()
    while run.revises_id and run.pk not in seen:
        seen.add(run.pk)
        run = Run.objects.get(pk=run.revises_id)
    return run


def request_of(run: Run) -> BacklogRequest | None:
    """The backlog request ``run``'s revision chain plans, if any."""
    return BacklogRequest.objects.filter(run=_chain_root(run)).order_by("-pk").first()


def run_ended(run: Run) -> None:
    """An assigner run ended (``setup_runs.after_run``, a cancel, a run that broke): the request it plans moves on.
    Then whatever else waits in the project. Never raises."""
    try:
        if run.kind != "assigner":
            return
        root = _chain_root(run)
        for pk in BacklogRequest.objects.filter(run=root, status="planning").values_list("pk", flat=True):
            _move(pk)
        advance(run.project)
    except Exception:  # noqa: BLE001 - the run's own outcome is kept; advance() catches up later
        log.exception("backlog: after run %s ended", run.pk)


def _catch_up(req_pk: int) -> BacklogRequest | None:
    """One planning request moved on, if its run has ended. Each of its plan's runs whose issues ``after_run`` never read from
    Jira (the app went down between the two, or Jira didn't answer) has them read here once it has been finished for
    ``KEYS_GRACE``: before that, ``after_run`` may still be reading; one whose end nobody read at all (``Run.usage``, which
    every end keeps: it was lost, or broke) at once. ``keep_made`` keeps them once: an ``after_run``
    that ends after this leaves them as they are (JSW-128)."""
    from django.utils import timezone

    from .setup_runs import keep_made

    req = BacklogRequest.objects.filter(pk=req_pk, status="planning").select_related("run").first()
    if req is None:
        return None
    for run in go_on.plan(req.run) if req.run_id else []:
        if not _unread(run) or run.finished is None:
            continue
        nobody_reads = run.status != "done" and not run.usage
        if nobody_reads or timezone.now() - run.finished > KEYS_GRACE:
            log.info("backlog: run %s ended with its issues unread: reading them", run.pk)
            keep_made(run)
    return _move(req_pk)


def advance(project: Project) -> int:
    """Every planning request of ``project`` whose run has ended moves on (a run that ended while the app was down, or
    was finished by the liveness sweep). Idempotent: how many moved."""
    moved = 0
    for pk in project.backlog_requests.filter(status="planning").values_list("pk", flat=True):
        moved += _catch_up(pk) is not None
    return moved


def _items_back(req: BacklogRequest, *, lock: bool = False) -> tuple[list[BacklogItem], str]:
    """A failed request's items, in its order, and why it can't have them back ("" when it can)."""
    ids = list(req.entries.values_list("item_id", flat=True))
    found = _lock_items(pk__in=ids) if lock else {item.pk: item for item in BacklogItem.objects.filter(pk__in=ids).order_by("pk")}
    for item in found.values():
        if item.request_id == req.pk:  # taken back already, in the transaction that asks
            continue
        if item.request_id is not None:
            free = "take it out of that one first, or " if item.request.status == "draft" else ""  # only a draft is changed
            return [], (f"item {item.pk} ({item.title}) of its backlog request {req.pk} is in request {item.request_id} by now: "
                        f"{free}plan a new request without it")
        if item.status != "triaged":
            return [], (f"item {item.pk} ({item.title}) of its backlog request {req.pk} is {item.get_status_display()} by now: "
                        "plan a new request")
    return [found[pk] for pk in ids if pk in found], ""


def kept_from(run: Run) -> str:
    """Why ``run``, a planning run, can't go on because of its backlog request ("" when it can)."""
    req = request_of(run)
    return _items_back(req)[1] if req is not None and req.status == "failed" else ""


def goes_on(run: Run, queue, *, by: str) -> Run:
    """The run that ``queue`` queues to go on with ``run``, a planning run; the backlog request it plans, when that had failed
    with it, is planning again, its items taken back in the same transaction (JSW-177): all of it, or nothing. The request is
    read under its lock whatever it was a moment ago: ``run``'s own end may be failing it just now (``_move``)."""
    req = request_of(run)
    if req is None:
        return queue()
    with transaction.atomic():
        req = _lock_request(req)
        if req.status != "failed":
            return queue()
        items, reason = _items_back(req, lock=True)
        if reason:
            raise BacklogRefused(reason)
        for item in items:
            _take(req, item, by)
        queued = queue()
        req.status, req.error, req.issue_keys = "planning", "", []
        req.save()
        emit("backlog_request.planning", req, {"by": by, "run": queued.pk, "team": req.team.name if req.team else None,
                                               "again": True})
        for item in items:
            _emit_item("in_request", item, by, request=req.pk)
    return queued


def can_stop(rows: list[Run]) -> bool:
    return waiting_for_reply(rows) or _on_the_limit(rows)


def stop(req: BacklogRequest, *, by: str) -> BacklogRequest:
    """End a planning request whose assigner waits for a reply nobody will give, or stopped on the usage limit and isn't
    wanted to go on: failed, its items triaged again. A request whose run is live is stopped by cancelling the run."""
    by = _by(by)
    req = BacklogRequest.objects.get(pk=req.pk)
    if req.status != "planning":
        raise BacklogRefused(f"request {req.pk} is {req.status}: only a planning request is stopped")
    rows = go_on.plan(req.run)
    if not can_stop(rows):
        if (busy := next((one for one in reversed(rows) if liveness.is_busy(one)), None)) is not None:
            raise BacklogRefused(f"request {req.pk}'s assigner run {busy.pk} is still going: cancel the run instead")
        raise BacklogRefused(f"request {req.pk}'s assigner run {rows[-1].pk} ended, and its issues aren't read from "
                             "Jira yet: read it again in a minute")
    from . import asks

    with transaction.atomic():
        req = _lock_request(req)
        # The project's lock, as a reply's queue_run takes it: a reply queued meanwhile, or one after this, is decided
        # against what this transaction leaves (the run's question closed).
        Project.objects.select_for_update().filter(pk=req.project_id).first()
        rows = go_on.plan(req.run)
        if req.status != "planning" or not can_stop(rows):
            raise BacklogRefused(f"request {req.pk} has moved on: read it again")
        waiting, keys, asked = _stands(rows), made(rows), waiting_for_reply(rows)
        items = list(BacklogItem.objects.select_for_update().filter(request=req))
        for item in items:
            _return(item)
        req.status, req.issue_keys = "failed", keys
        req.error = _with_made(f"stopped by {by} while the assigner waited for a reply" if asked else
                               f"stopped by {by} after its planning run had stopped on the usage limit", keys)
        req.save()
        # It goes on from nowhere now, neither here nor from the Setup tab: that would plan issues no request records.
        Run.objects.filter(pk=waiting.pk).update(reply_closed=(
            f"backlog request {req.pk} stopped waiting for this reply ({by})" if asked else
            f"backlog request {req.pk}, which it planned, was stopped ({by})")[:300])
        asks.expire_for_run(waiting.pk, "its backlog request stopped waiting")
        emit("backlog_request.failed", req, {"by": by, "error": req.error, "stopped": True})
        for item in items:
            _emit_item("returned", item, by, request=req.pk, why=req.error)
    return req


# --- reading --------------------------------------------------------------------------------------


def issues(project_id: int, keys: list[str]) -> list[dict]:
    """The planned issues as the Jira read model has them now (derived on read, never stored on the item); ``story``:
    the issue is a story (JSW-73, ``stories.is_story``), whose page is ``/stories/<KEY>``."""
    from .stories import stories_among

    if not keys:
        return []
    found = {i.key: i for i in JiraIssue.objects.filter(project_id=project_id, key__in=keys)}
    story_keys = stories_among(project_id, keys)  # an id is a project to the ORM's filter
    return [{"key": key, "summary": found[key].summary if key in found else "",
             "status": found[key].status if key in found else "", "known": key in found,
             "story": key in story_keys}
            for key in keys]


def history(subject) -> list[dict]:
    events = Event.objects.filter(subject_type=subject.__class__.__name__, subject_id=subject.pk).order_by("id")
    return [{"id": e.pk, "type": e.type, "payload": e.payload, "created": e.created} for e in events]


def _epic(project_id: int, kind: str, pk: int) -> dict | None:
    from .epics import brief_of

    return brief_of(project_id, kind, pk)


def added_by(item: BacklogItem) -> dict:
    """Who added it, as the app knew it (JSW-100): ``kind`` (``staff``, ``agent``, ``run``, ``command``, or
    "" from before), the agent ``session`` (``{id, label, role, name, conversation}``) or the job's ``run`` (``{id, kind,
    job, node, issue, conversation}``), each null when it isn't that."""
    from .agents import name_of

    session, run = item.added_session, item.added_run
    return {
        "kind": item.added_kind,
        "session": {"id": session.pk, "label": session.label, "role": session.role,
                    "name": name_of(session),
                    "conversation": session.conversation_id or None} if session is not None else None,
        "run": {"id": run.pk, "kind": run.kind, "job": run.job_id, "node": run.job_node or None,
                "issue": run.issue_key or None, "conversation": run.session_id or None} if run is not None else None,
    }


def item_payload(item: BacklogItem, *, detail: bool = False) -> dict:
    out = {
        "id": item.pk, "project": item.project.slug, "title": item.title, "what": item.what, "why": item.why,
        "urgency": item.urgency, "impact": item.impact, "source": item.source, "by": item.by,
        "added_by_user": item.user.get_username() if item.user_id else "",
        "run": item.run_id, "refs": item.refs, "status": item.status,
        "merged_into": item.merged_into_id, "request": item.request_id, "issue_keys": item.issue_keys,
        "issues": issues(item.project_id, item.issue_keys), "reject_reason": item.reject_reason,
        "idea": item.idea_id, "created": item.created, "updated": item.updated,
        "epic": _epic(item.project_id, "item", item.pk),  # JSW-76
        "added_by": added_by(item),  # JSW-100
        "tags": [tag.name for tag in item.tags.all()],  # backlog 1020
    }
    if detail:
        target = item.merged_into
        out["merged_into_item"] = {"id": target.pk, "title": target.title, "status": target.status} if target else None
        out["merged_items"] = [{"id": i.pk, "title": i.title, "status": i.status}
                               for i in item.merged_items.order_by("pk")]
        out["requests"] = [{"id": e.request_id, "title": e.request.title, "status": e.request.status}
                           for e in item.entries.select_related("request").order_by("request_id")]
        out["history"] = history(item)
    return out


def _run_brief(run: Run | None) -> dict | None:
    from .setup_runs import payload

    return payload(run) if run is not None else None


def request_payload(req: BacklogRequest, *, detail: bool = False) -> dict:
    rows = go_on.plan(req.run) if req.run_id else []
    current = rows[-1] if rows else None
    entries = req.entries.select_related("item").order_by("position")
    out = {
        "id": req.pk, "project": req.project.slug, "title": req.title, "text": req.text, "text_max": _request_max(),
        "status": req.status,
        "items": [{"id": e.item_id, "title": e.item.title, "status": e.item.status, "position": e.position}
                  for e in entries],
        "run": req.run_id, "current_run": current.pk if current else None,
        "waiting_for_reply": req.status == "planning" and waiting_for_reply(rows),
        "can_stop": req.status == "planning" and can_stop(rows),  # JSW-177: nobody has to go on with it
        "issue_keys": req.issue_keys, "issues": issues(req.project_id, req.issue_keys), "error": req.error,
        "by": req.by, "created": req.created, "updated": req.updated,
        # JSW-61: the team its runs take their profiles from (null: the station's default team, else the built-in), and
        # its switches since Plan it.
        "team": teams.brief(req.team), "team_changes": teams.changes(req),
        "epic": _epic(req.project_id, "request", req.pk),  # JSW-76
    }
    if detail:
        out["run_detail"] = _run_brief(current)
        out["history"] = history(req)
    return out


def counts(project: Project) -> dict:
    found = dict(project.backlog_items.values_list("status").annotate(n=Count("pk")).values_list("status", "n"))
    return {status: found.get(status, 0) for status in STATUS_ORDER}


def _multi(value) -> list[str]:
    if value is None or value == "":
        return []
    values = value if isinstance(value, list) else [value]
    return [part.strip() for v in values for part in str(v).split(",") if part.strip()]


def list_items(project: Project, filters: dict | None = None) -> dict:
    """The project's items, newest first, filtered (``status``, ``urgency``, ``impact``, ``source``: one value or
    several, comma-separated; ``tag``: the items that have all of them; ``q``: text in the title, what, why or by), and
    the counts per status. A read: the
    liveness sweep moves a request whose run ended unseen (``advance``)."""
    from . import backlog_tags

    filters = filters or {}
    qs = project.backlog_items.select_related("project", "user", "added_session__user", "added_run").prefetch_related(
        "tags").order_by("-created", "-pk")
    for field in ("status", "urgency", "impact", "source"):
        values = _multi(filters.get(field))
        allowed = STATUS_ORDER if field == "status" else CHOICES[field]
        bad = [v for v in values if v not in allowed]
        if bad:
            raise BacklogRefused(f"{field} must be one of {', '.join(allowed)}", 400)
        if values:
            qs = qs.filter(**{f"{field}__in": values})
    for tag in backlog_tags.resolve(project, _multi(filters.get("tag")), lock=False):
        qs = qs.filter(tags=tag)
    if q := str(filters.get("q") or "").strip():
        qs = qs.filter(Q(title__icontains=q) | Q(what__icontains=q) | Q(why__icontains=q) | Q(by__icontains=q))
    return {"items": [item_payload(item) for item in qs], "counts": counts(project)}


def list_requests(project: Project) -> dict:
    """The project's requests, newest first (a read: ``advance`` is the liveness sweep's)."""
    reqs = project.backlog_requests.select_related("project", "run", "team").order_by("-created", "-pk")
    return {"requests": [request_payload(req) for req in reqs]}


def read_request(req: BacklogRequest) -> dict:
    """A request in full, as it stands (a read: one whose run ended unseen is moved by the liveness sweep)."""
    return request_payload(req, detail=True)
