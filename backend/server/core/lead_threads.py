"""The lead's open threads (backlog 992): what was agreed with or promised to the user, isn't finished, and is written
nowhere else. ``models.LeadThread``, one list, the lead seat's: the next lead has it as it is, and the user sees and
changes it in Settings → Lead.

**Not a second backlog**: what a backlog item, an issue or an idea already says stays there (the lead skill says so).

**Who writes** (``core.agent_views``): the live lead with its own token, and the user (``plan``, as every planning
write); a manager, an ended lead, a job's run and a station are refused. Anyone who may read reads. Every write takes
the seat's lock first, as a handover does (``agents.exchange``), so a lead that ends never writes after the next began.

**What the user changed is told to the lead** (``changed``). Each change the user makes raises ``LeadSeat.threads_rev``
and is kept on its thread (``user_rev``, ``user_change``); ``threads_seen`` is how far a live lead has read. While
there is more, every answer the app gives the live lead says so (``unread``: ``core.front_door``,
``X-Jsw-Threads-Changed``, which ``jsw`` says after any command), so it doesn't hang on the lead remembering to ask.
Reading the list doesn't clear it (a read writes nothing, JSW-68): ``jsw lead thread list`` sends back the ``mark`` its
answer carried once it has printed it (``seen``), so a lost answer, or a change made in between, is told again.

**May be finished** (``may_be_finished``), read each time, never stored, and never acted on: the thread hangs on
something that is done. An issue: Done. An idea or a backlog item: as the epics count them (``epics.item_progress``;
an idea promoted or dropped). A run: its issue is Done. A pull request: a landing of the app merged it, or its run's
issue is Done (GitHub isn't asked on a read). The lead or the user closes it.

Events: ``lead_thread.opened``, ``.edited``, ``.closed``, ``.reopened`` (``docs/events.md``).
"""

from __future__ import annotations

import re

from django.db import transaction
from django.utils import timezone

from . import agents
from .events import emit
from .models import AgentSession, BacklogItem, Idea, JiraIssue, Landing, LeadSeat, LeadThread, Run

TEXT_MAX = 1_000
WAITS_MAX = LeadThread._meta.get_field("waits_on").max_length
REF_MAX = LeadThread._meta.get_field("ref").max_length
ENDING_MAX = LeadThread._meta.get_field("ending").max_length
CLOSED_MAX = 100
USER, LEAD = "user", "lead"
STATUSES = ("open", "closed", "all")
FIELDS = ("text", "waits_on", "ref")
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-[0-9]+$")
ROW_RE = re.compile(r"^(idea|item|run):([0-9]{1,9})$")
PR_RE = re.compile(r"^https://github\.com/([^/\s]+/[^/\s]+)/pull/([0-9]+)$")
ROWS = {"idea": Idea, "item": BacklogItem, "run": Run}
REF_FORMS = ("an issue's key (JSW-12), idea:N, item:N (a backlog item), run:N, a pull request's address, or a page's: "
             "https://… or /projects/…")


class ThreadRefused(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# --- values --------------------------------------------------------------------------------------------------------


def _text(value, what: str, limit: int, *, required: bool = True) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ThreadRefused(f"{what} must be text")
    value = value.replace("\r\n", "\n").strip()
    if "\x00" in value:
        raise ThreadRefused(f"{what} can't hold a NUL character")
    if required and not value:
        raise ThreadRefused(f"say {what}")
    if len(value) > limit:
        raise ThreadRefused(f"{what} is longer than {limit} characters")
    return value


def _ref(value) -> str:
    """What a thread hangs on, as kept; "" for nothing. An idea, an item or a run must exist; an issue may be one the
    Jira sync hasn't read yet."""
    value = _text(value, "what it hangs on (ref)", REF_MAX, required=False)
    if not value:
        return ""
    if KEY_RE.match(value.upper()):
        return value.upper()
    if found := ROW_RE.match(value.lower()):
        kind, pk = found[1], int(found[2])
        if not ROWS[kind].objects.filter(pk=pk).exists():
            raise ThreadRefused(f"there is no {'backlog item' if kind == 'item' else kind} {pk}")
        return f"{kind}:{pk}"
    if re.match(r"^(https?://[^\s/]|/(?!/))[^\s\\]*$", value):
        return value.split("#")[0].rstrip("/") if PR_RE.match(value.split("#")[0].rstrip("/")) else value
    raise ThreadRefused(f"ref is {REF_FORMS} (got {value[:80]!r})")


VALUES = {"text": lambda v: _text(v, "what the thread is (text)", TEXT_MAX),
          "waits_on": lambda v: _text(v, 'who it waits on (waits_on: "user", "lead", or what else)', WAITS_MAX),
          "ref": _ref}


def _body(data) -> dict:
    if not isinstance(data, dict):
        raise ThreadRefused("body must be an object")
    return data


# --- the writes ----------------------------------------------------------------------------------------------------


def _seat(session: AgentSession | None) -> LeadSeat:
    """The seat, locked; ``session``: the lead that writes (None: the user), refused once it isn't the live one."""
    seat, _ = LeadSeat.objects.select_for_update().get_or_create(pk=agents.SEAT_PK)
    if session is not None:
        lead = agents.live_lead()
        if lead is None or lead.pk != session.pk:
            raise ThreadRefused(f"{session.label} isn't the live lead conversation: only the live lead keeps the open "
                                "threads", 403)
    return seat


def _locked(thread_id: int) -> LeadThread:
    row = LeadThread.objects.select_for_update().filter(pk=thread_id).first()
    if row is None:
        raise ThreadRefused(f"there is no thread {thread_id}", 404)
    return row


def _by_user(seat: LeadSeat, row: LeadThread, change: str) -> None:
    """The user's change, for the lead to read. One it never read of a thread it never saw stays ``added``."""
    fresh = row.user_change == "added" and row.user_rev > seat.threads_seen
    seat.threads_rev += 1
    seat.save(update_fields=["threads_rev"])
    row.user_change = "added" if fresh and change != "closed" else change
    row.user_rev = seat.threads_rev


def _said(row: LeadThread, by: str, session: AgentSession | None) -> dict:
    return {"text": row.text, "waits_on": row.waits_on, "ref": row.ref, "by": by, "by_user": session is None}


def add(data, *, by: str, session: AgentSession | None) -> LeadThread:
    """A new open thread: ``{text, waits_on, ref?}``."""
    data = _body(data)
    values = {field: VALUES[field](data.get(field)) for field in FIELDS}
    with transaction.atomic():
        seat = _seat(session)
        row = LeadThread(by=by[:60], **values)
        if session is None:
            _by_user(seat, row, "added")
        row.save()
        emit("lead_thread.opened", row, _said(row, by, session))
    return row


def edit(thread_id: int, data, *, by: str, session: AgentSession | None) -> LeadThread:
    """An open thread's words, who it waits on or what it hangs on (``ref`` "" for nothing): each one given replaces its
    own. The same again changes nothing, and tells nobody."""
    data = _body(data)
    given = [field for field in FIELDS if field in data]
    if not given:
        raise ThreadRefused(f"nothing to change: give {', '.join(FIELDS)}")
    with transaction.atomic():
        seat = _seat(session)
        row = _locked(thread_id)
        if row.closed_at is not None:
            raise ThreadRefused(f"thread {row.pk} is closed: reopen it first", 409)
        # A reference kept as it was isn't checked again: what it names may be gone by now.
        values = {field: VALUES[field](data[field]) for field in given if data[field] != getattr(row, field)}
        was = {field: getattr(row, field) for field, value in values.items() if value != getattr(row, field)}
        if not was:
            return row
        for field in was:
            setattr(row, field, values[field])
        if session is None:
            _by_user(seat, row, "edited")
        row.save()
        emit("lead_thread.edited", row, {**_said(row, by, session), "was": was})
    return row


def close(thread_id: int, data, *, by: str, session: AgentSession | None) -> LeadThread:
    """It is over: ``{ending}``, how it ended in a few words, which the lead always says and the user may leave out."""
    ending = _text(_body(data).get("ending"), "how it ended (ending)", ENDING_MAX, required=session is not None)
    with transaction.atomic():
        seat = _seat(session)
        row = _locked(thread_id)
        if row.closed_at is not None:
            raise ThreadRefused(f"thread {row.pk} was closed already, by {row.closed_by}", 409)
        row.closed_at, row.closed_by, row.ending = timezone.now(), by[:60], ending
        if session is None:
            _by_user(seat, row, "closed")
        row.save()
        emit("lead_thread.closed", row, {**_said(row, by, session), "ending": ending})
    return row


def reopen(thread_id: int, *, by: str, session: AgentSession | None) -> LeadThread:
    with transaction.atomic():
        seat = _seat(session)
        row = _locked(thread_id)
        if row.closed_at is None:
            raise ThreadRefused(f"thread {row.pk} is open", 409)
        ending, row.closed_at, row.closed_by, row.ending = row.ending, None, "", ""
        if session is None:
            _by_user(seat, row, "reopened")
        row.save()
        emit("lead_thread.reopened", row, {**_said(row, by, session), "ending": ending})
    return row


# --- what the user changed since the lead looked -------------------------------------------------------------------


def seen(data, *, session: AgentSession | None) -> int:
    """The live lead read the list up to ``mark`` (the one its answer carried); how many changes it still hasn't read.
    The user's own look is nobody's: refused."""
    mark = _body(data).get("mark")
    if isinstance(mark, bool) or not isinstance(mark, int) or mark < 0:
        raise ThreadRefused("mark is the number the list's answer carried")
    if session is None:
        raise ThreadRefused("only the live lead says it has read the threads", 403)
    with transaction.atomic():
        seat = _seat(session)
        if (upto := min(mark, seat.threads_rev)) > seat.threads_seen:
            read = LeadThread.objects.filter(user_rev__gt=seat.threads_seen, user_rev__lte=upto).count()
            seat.threads_seen = upto
            seat.save(update_fields=["threads_seen"])
            if read:  # the page's "not read yet" goes
                emit("lead_thread.read", seat, {"count": read, "by": agents.name_of(session)})
    return unread()


def unread() -> int:
    """How many threads the user changed since a live lead last read the list."""
    seat = LeadSeat.objects.filter(pk=agents.SEAT_PK).first()
    if seat is None or seat.threads_rev <= seat.threads_seen:
        return 0
    return LeadThread.objects.filter(user_rev__gt=seat.threads_seen).count()


# --- the list ------------------------------------------------------------------------------------------------------


def _rank(row: LeadThread) -> tuple:
    """The user's first, then the lead's, then what waits on something else; each the longest open first."""
    return ({USER: 0, LEAD: 1}.get(row.waits_on, 2), row.created, row.pk)


def listing(status: str = "open", *, session: AgentSession | None = None) -> dict:
    """``GET agent/lead/threads/``: ``{threads, counts: {open, closed}, changed, mark}``. ``status``: ``open`` (the
    default), ``closed`` (the last closed first, ``CLOSED_MAX`` at most) or ``all`` (the open, then the closed).
    ``changed``: the threads the user changed since the lead last read them, whatever ``status`` asks for, closed ones
    too: ``[{id, change, status, text, ending}]``. ``mark``: for the live lead alone, what it sends back once it has
    read them (``seen``); null for anyone else."""
    if status not in STATUSES:
        raise ThreadRefused(f"status is one of {', '.join(STATUSES)}")
    # The mark before the threads: a change made between the two reads is past it, so it is told again, never lost.
    seat = LeadSeat.objects.select_related("session").filter(pk=agents.SEAT_PK).first()
    rev, read = (seat.threads_rev, seat.threads_seen) if seat is not None else (0, 0)
    lead = agents.live_lead() if session is not None else None
    rows: list[LeadThread] = []
    if status != "closed":
        rows += sorted(LeadThread.objects.filter(closed_at__isnull=True), key=_rank)
    if status != "open":
        rows += LeadThread.objects.filter(closed_at__isnull=False).order_by("-closed_at", "-pk")[:CLOSED_MAX]
    changed = LeadThread.objects.filter(user_rev__gt=read).order_by("user_rev")
    return {"threads": payloads(rows, read),
            "counts": {"open": LeadThread.objects.filter(closed_at__isnull=True).count(),
                       "closed": LeadThread.objects.filter(closed_at__isnull=False).count()},
            "changed": [{"id": row.pk, "change": row.user_change, "status": _status(row), "text": row.text,
                         "ending": row.ending} for row in changed],
            "mark": rev if lead is not None and session is not None and lead.pk == session.pk else None}


def _status(row: LeadThread) -> str:
    return "open" if row.closed_at is None else "closed"


def payload(row: LeadThread) -> dict:
    seat = LeadSeat.objects.filter(pk=agents.SEAT_PK).first()
    return payloads([row], seat.threads_seen if seat is not None else 0)[0]


def payloads(rows: list[LeadThread], read: int) -> list[dict]:
    """The threads as the page and ``jsw`` show them. ``link`` is what ``ref`` names (``_links``), null without one;
    ``user_change`` what the user did that the lead hasn't read yet, "" when it has read all of it."""
    links = _links({row.ref for row in rows if row.ref})
    out = []
    for row in rows:
        link = dict(links[row.ref]) if row.ref else None
        done = link.pop("done") if link is not None else False
        out.append({"id": row.pk, "text": row.text, "waits_on": row.waits_on, "ref": row.ref, "link": link,
                    "may_be_finished": done and row.closed_at is None, "status": _status(row), "by": row.by,
                    "created": row.created, "closed_at": row.closed_at, "closed_by": row.closed_by, "ending": row.ending,
                    "user_change": row.user_change if row.user_rev > read else ""})
    return out


def _links(refs: set[str]) -> dict[str, dict]:
    """What each ref names: ``{kind, label, title, state, path, url, done}``; ``path`` a page of the app, ``url`` one
    outside it (one of the two, or neither for something the app no longer has). A read per kind, not per thread."""
    from .epics import DONE, IDEA_DONE, item_progress
    from .stories import kinds_of

    def link(kind, label, *, title="", state="", path="", url="", done=False):
        return {"kind": kind, "label": label, "title": title, "state": state, "path": path, "url": url, "done": done}

    ids = {kind: [int(m[2]) for ref in refs if (m := ROW_RE.match(ref)) and m[1] == kind] for kind in ROWS}
    ideas = {row.pk: row for row in Idea.objects.select_related("project").filter(pk__in=ids["idea"])}
    items = {row.pk: row for row in BacklogItem.objects.select_related("project").filter(pk__in=ids["item"])}
    runs = {row.pk: row for row in Run.objects.select_related("project").filter(pk__in=ids["run"])}
    prs = {ref for ref in refs if PR_RE.match(ref)}
    merged = {url for urls in Landing.objects.exclude(merged=[]).values_list("merged", flat=True) for url in urls or []
              } if prs else set()
    pr_keys = dict(Run.objects.filter(pr_url__in=prs).exclude(issue_key="").values_list("pr_url", "issue_key")) if prs else {}
    keys = {ref for ref in refs if KEY_RE.match(ref)} | {row.issue_key for row in runs.values() if row.issue_key}
    keys |= {key for row in items.values() for key in row.issue_keys or []} | set(pr_keys.values())
    issues = {row.key: row for row in JiraIssue.objects.filter(key__in=keys)}
    categories = {key: row.status_category for key, row in issues.items()}
    kinds = kinds_of(issues.values())
    pages = {"epic": "epics", "story": "stories", "issue": "issues"}

    out = {}
    for ref in refs:
        if KEY_RE.match(ref):
            issue = issues.get(ref)
            out[ref] = link("issue", ref, title=issue.summary if issue else "", state=issue.status if issue else "",
                            path=f"/{pages[kinds[issue.pk]] if issue else 'issues'}/{ref}",
                            done=categories.get(ref) == "done")
        elif found := ROW_RE.match(ref):
            kind, pk = found[1], int(found[2])
            row = {"idea": ideas, "item": items, "run": runs}[kind].get(pk)
            if row is None:
                out[ref] = link(kind, str(pk))
            elif kind == "run":
                home = (f"/issues/{row.issue_key}" if row.issue_key else
                        f"/projects/{row.project.slug}/playgrounds/{row.instance_id}" if row.kind == "playground" and row.instance_id
                        else f"/projects/{row.project.slug}")
                out[ref] = link(kind, str(pk), title=row.issue_key, state=row.status, path=home,
                                done=categories.get(row.issue_key) == "done")
            else:
                tab = "ideas?idea" if kind == "idea" else "backlog?item"
                done = row.status in IDEA_DONE if kind == "idea" else item_progress(row, categories) == DONE
                out[ref] = link(kind, str(pk), title=row.title, state=row.status, done=done,
                                path=f"/projects/{row.project.slug}/{tab}={pk}")
        elif found := PR_RE.match(ref):
            landed = ref in merged
            out[ref] = link("pr", f"{found[1]}#{found[2]}", url=ref, state="merged" if landed else "",
                            done=landed or categories.get(pr_keys.get(ref)) == "done")
        else:
            inside = ref.startswith("/")
            out[ref] = link("page", ref, path=ref if inside else "", url="" if inside else ref)
    return out
