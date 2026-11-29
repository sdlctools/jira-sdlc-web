"""A recap: what happened in a window, gathered by code from what the app already keeps (JSW-56, ``jsw recap``).

Generic, not a lead's: any window (``since`` / ``until``), a session's (``session``: its label or id, from its
exchange to its end), a conversation's (``conversation``: its id), narrowed to an issue (``issue``) or a project
(``project``). No model is called: a model only reads the result. The sources, the app's facts first and the
transcript last:

1. **the event outbox** (``core.events``), each event with its author (``by``): a lead's writes are recorded as
   ``lead-4 for admin``, so a session's own are marked ``mine``; the syncs' heartbeats and a live run's activity left
   out, as every reader does;
2. **runs** started or ended in the window, and the ones live now: outcome, report (clipped), PRs, their pending cards;
3. **git**: commits on the base branch of the project's main checkout and of each member (``git log``, read-only,
   ``core.safe_git``), and the PRs the window's runs opened and its landings merged;
4. **Jira**: issues whose status moved (``JiraStatusChange``, the sync's read model);
5. **the transcript** of the window's conversation: its last turns (what the user and the assistant said, tools left
   out) and its last compaction summary.

For a session that is a lead, a ``handover`` field: its brief (``models.LeadHandover``: the text, who wrote it, when,
how), or ``missing`` with its reason in words ("lead-4 ended without a handover"); with a brief, every fact after it is
marked ``after_handover`` and counted. Read scope: anyone the front door lets in may ask for any window.

``markdown`` renders it; ``for_line`` renders a lead's predecessor's recap for the next lead's start line, under
``LINE_MAX`` bytes (Linux refuses a single argument over 128 KiB), cutting the transcript's turns first, then the
facts, never the handover, and saying what it cut.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import events as outbox
from .models import AgentSession, Commit, Conversation, Event, JiraStatusChange, Landing, Project, Run, RunAsk
from .safe_git import safe_git

DEFAULT_WINDOW = timedelta(hours=24)
EVENTS_MAX = 300
RUNS_MAX = 100
COMMITS_MAX = 100
JIRA_MAX = 200
TURNS_MAX = 12
REPORT_MAX = 1_500
TURN_MAX = 2_000
COMPACTION_MAX = 8_000
# A single argument's limit is 128 KiB (MAX_ARG_STRLEN); the line carries the instructions as another one.
LINE_MAX = 64_000
LIVE = ("queued", "running")


class RecapRefused(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# --- the window ----------------------------------------------------------------------------------------------------


def _when(value, what: str) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        when = value
    else:
        when = parse_datetime(str(value).strip().replace(" ", "T"))
        if when is None:
            try:
                when = datetime.fromisoformat(str(value).strip())
            except ValueError:
                raise RecapRefused(f"{what} must be an ISO 8601 date or time (2026-11-29, 2026-11-29T18:00Z)") from None
    return timezone.make_aware(when) if timezone.is_naive(when) else when


def _parse_ts(text: str) -> datetime | None:
    """A time as git, Jira or a transcript wrote it (ISO, an offset or Z, maybe ``+0200``); None when unreadable."""
    if not text:
        return None
    raw = str(text).strip().replace("Z", "+00:00")
    if len(raw) > 5 and raw[-5] in "+-" and raw[-3] != ":" and raw[-5:].replace("+", "").replace("-", "").isdigit():
        raw = raw[:-2] + ":" + raw[-2:]  # Jira's +0200
    try:
        when = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return timezone.make_aware(when) if timezone.is_naive(when) else when


def find_session(value) -> AgentSession:
    """A session by its id, else the newest one with that label (a label is unique only among live sessions)."""
    value = str(value or "").strip()
    if not value:
        raise RecapRefused("session: a session's label or id")
    found = (AgentSession.objects.select_related("user").filter(pk=int(value)).first() if value.isdigit() else None)
    found = found or AgentSession.objects.select_related("user").filter(label=value).order_by("-created", "-pk").first()
    if found is None:
        raise RecapRefused(f"no session {value}", 404)
    return found


def window(params, now=None) -> dict:
    """``{since, until, session, conversation, issue, project, default}`` from the query's filters: a session's window
    is its exchange (or its creation) to its end (or now), a conversation's its transcript's first to last turn; an
    explicit ``since`` / ``until`` narrows either. With none of them: the last 24 hours (``default``)."""
    now = now or timezone.now()
    since, until = _when(params.get("since"), "since"), _when(params.get("until"), "until")
    session = find_session(params["session"]) if params.get("session") else None
    conversation = str(params.get("conversation") or "").strip()
    if session is not None and conversation and session.conversation_id and conversation != session.conversation_id:
        raise RecapRefused(f"{session.label} is bound to conversation {session.conversation_id}, not {conversation}")
    if session is None and conversation:
        session = (AgentSession.objects.select_related("user").filter(conversation_id=conversation)
                   .order_by("-created", "-pk").first())
    conversation = conversation or (session.conversation_id if session is not None else "")
    start = end = None
    if session is not None:
        start, end = session.exchanged_at or session.created, session.revoked_at
    elif conversation:
        rows = list(Conversation.objects.filter(session_id=conversation).values_list("first_ts", "last_ts"))
        if not rows and transcript_path(conversation) is None:
            raise RecapRefused(f"no conversation {conversation}: not synced here, and no transcript on this station",
                               404)
        firsts = [t for t in (_parse_ts(a) for a, _ in rows) if t]
        lasts = [t for t in (_parse_ts(b) for _, b in rows) if t]
        start, end = (min(firsts) if firsts else None), (max(lasts) if lasts else None)
    issue = str(params.get("issue") or "").strip().upper()
    project = str(params.get("project") or "").strip()
    if project and not Project.objects.filter(slug=project).exists():
        raise RecapRefused(f"no project {project}", 404)
    default = since is None and start is None
    since = max(filter(None, (since, start))) if (since or start) else (now - DEFAULT_WINDOW if not issue else None)
    until = min(filter(None, (until, end))) if (until or end) else None
    if since is not None and until is not None and until < since:
        raise RecapRefused("until is before since")
    return {"since": since, "until": until, "session": session, "conversation": conversation, "issue": issue,
            "project": project, "default": default and not issue}


def _in(when: datetime | None, w: dict) -> bool:
    return when is not None and (w["since"] is None or when >= w["since"]) and (w["until"] is None or when <= w["until"])


# --- the handover --------------------------------------------------------------------------------------------------


def handover_of(session: AgentSession) -> dict:
    """A lead's ``handover`` field: ``{state: present, text, version, how, by, at, run}``, or ``{state: missing,
    reason}``, the reason in words."""
    from .agents import state as state_of

    brief = session.handovers.order_by("-version").first()
    if brief is not None:
        return {"state": "present", "text": brief.text, "version": brief.version, "how": brief.how, "by": brief.by,
                "at": brief.created, "run": brief.run_id}
    st = state_of(session)
    if st == "live":
        reason = f"{session.label} is live and hasn't written a handover yet"
    elif session.ended_how == "handover":
        after = session.successors.order_by("pk").first()
        reason = f"{session.label} ended without a handover (handed over to {after.label if after else 'the next lead'})"
    elif session.revoked_at is not None:
        reason = f"{session.label} ended without a handover (revoked by {session.revoked_by or 'the user'})"
    else:
        reason = f"{session.label} never started ({st.replace('_', ' ')}), so it has no handover"
    return {"state": "missing", "reason": reason}


# --- the facts -----------------------------------------------------------------------------------------------------


def _by(payload: dict) -> str:
    for key in ("by", "requested_by", "decided_by", "answered_by"):
        if isinstance(payload.get(key), str) and payload[key]:
            return payload[key]
    return ""


def _summary(event: Event) -> str:
    """One line of an event's payload: its few telling fields, never the whole of it."""
    p = event.payload or {}
    parts = []
    for key in ("kind", "status", "outcome", "key", "label", "title", "to", "phase", "reason", "error", "pr_url", "box",
                "version"):
        value = p.get(key)
        if value not in (None, "", [], {}) and not isinstance(value, (dict, list)):
            parts.append(f"{key} {str(value)[:120]}")
    return ", ".join(parts)[:300]


def _events(w: dict, name: str) -> tuple[list[dict], int]:
    params = {k: w[k] for k in ("project", "issue") if w[k]}
    qs = outbox.filtered(params)
    if w["since"] is not None:
        qs = qs.filter(created__gte=w["since"])
    if w["until"] is not None:
        qs = qs.filter(created__lte=w["until"])
    total = qs.count()
    rows = list(qs.order_by("-id")[:EVENTS_MAX])[::-1]
    out = []
    for e in rows:
        by = _by(e.payload or {})
        out.append({"id": e.pk, "at": e.created, "type": e.type, "by": by, "mine": bool(name) and by == name,
                    "key": e.issue_key, "project": e.project.slug if e.project_id else "",
                    "subject": f"{e.subject_type}:{e.subject_id}", "summary": _summary(e)})
    return out, total


def _asks(run: Run) -> list[dict]:
    out = []
    for ask in run.asks.filter(status="pending").order_by("pk"):
        questions = [str(q.get("question") or "")[:300] for q in (ask.questions or []) if isinstance(q, dict)]
        out.append({"id": ask.pk, "kind": ask.kind, "tool": ask.tool_name, "questions": questions})
    return out


def _runs(w: dict) -> tuple[list[dict], int]:
    qs = Run.objects.select_related("project")
    if w["project"]:
        qs = qs.filter(project__slug=w["project"])
    if w["issue"]:
        qs = qs.filter(issue_key=w["issue"])
    span = {}
    if w["since"] is not None:
        span["gte"] = w["since"]
    if w["until"] is not None:
        span["lte"] = w["until"]
    from django.db.models import Q

    if span:  # an empty Q would match nothing once ORed: no window is every run
        in_window = Q(**{f"created__{k}": v for k, v in span.items()}) | Q(**{f"finished__{k}": v for k, v in span.items()})
        qs = qs.filter(in_window | Q(status__in=LIVE)).distinct()
    total = qs.count()
    rows = list(qs.order_by("-created", "-pk")[:RUNS_MAX])[::-1]
    out = []
    for run in rows:
        report = run.report or ""
        out.append({
            "id": run.pk, "kind": run.kind, "status": run.status, "outcome": run.outcome, "key": run.issue_key,
            "project": run.project.slug, "by": run.requested_by, "created": run.created, "finished": run.finished,
            "live": run.status in LIVE, "report": report[:REPORT_MAX] + ("…" if len(report) > REPORT_MAX else ""),
            "prs": run.prs or [], "waiting": _asks(run) if run.status in LIVE else [],
            "at": run.finished or run.created})
    return out, total


def _projects(w: dict) -> list[Project]:
    qs = Project.objects.all().order_by("slug")
    if w["project"]:
        qs = qs.filter(slug=w["project"])
    elif w["issue"]:
        key = w["issue"].rsplit("-", 1)[0]
        qs = qs.filter(jira_key=key) or qs
    return list(qs)


def _git_log(path: str, base: str, w: dict) -> tuple[list[dict], str]:
    """The first-parent commits on ``origin/<base>`` (else ``<base>``) in the window; ``(rows, error)``."""
    if not os.path.isdir(path):
        return [], f"{path} isn't on this station"
    ref = f"origin/{base}"
    if safe_git(path, "rev-parse", "--verify", "--quiet", ref).returncode != 0:
        ref = base
    args = ["log", "--first-parent", f"--max-count={COMMITS_MAX}", "--format=%H%x1f%an%x1f%aI%x1f%s", ref]
    if w["since"] is not None:
        args.append(f"--since={w['since'].isoformat()}")
    if w["until"] is not None:
        args.append(f"--until={w['until'].isoformat()}")
    try:
        done = safe_git(path, *args)
    except (OSError, TimeoutError, Exception) as exc:  # noqa: BLE001 - a source that can't be read is said, not zero
        return [], f"git log in {path}: {exc}"
    if done.returncode != 0:
        return [], f"git log {ref} in {path}: {done.stderr.strip()[:200] or f'exit {done.returncode}'}"
    rows = []
    for line in done.stdout.splitlines():
        sha, author, date, subject = (line.split("\x1f") + ["", "", "", ""])[:4]
        if sha:
            rows.append({"sha": sha, "author": author, "date": date, "subject": subject, "at": _parse_ts(date)})
    return rows, ""


def _git(w: dict, gaps: list[str]) -> list[dict]:
    """Each project's base branch, in its main checkout and in each of its members: ``[{project, repo, base,
    commits}]``. A repo git can't read is a gap, never "no commits"; the read model (``Commit``) stands in for the root
    when git can't run."""
    out = []
    for project in _projects(w):
        base = project.default_base_branch or "development"
        repos = [("", project.repo_path)] + [(m, os.path.join(project.repo_path, m)) for m in (project.members or [])]
        for name, path in repos:
            rows, error = _git_log(path, base, w)
            if error and not name:
                kept = Commit.objects.filter(project=project).order_by("-date")[:COMMITS_MAX * 2]
                rows = [{"sha": c.sha, "author": c.author, "date": c.date, "subject": c.subject, "at": _parse_ts(c.date)}
                        for c in kept if _in(_parse_ts(c.date), w)][:COMMITS_MAX]
                error = f"{error} (the read model's commits shown instead)"
            if error:
                gaps.append(f"{project.slug}{'/' + name if name else ''}: {error}")
            if rows or not error:
                out.append({"project": project.slug, "repo": name or ".", "base": base, "commits": rows})
    return out


def _prs(runs: list[dict], w: dict) -> dict:
    opened = []
    seen = set()
    for run in runs:
        if run["live"] and not _in(run["created"], w):
            continue
        for pr in run["prs"]:
            if pr["url"] not in seen:
                seen.add(pr["url"])
                opened.append({**pr, "run": run["id"], "key": run["key"], "at": run["at"]})
    qs = Landing.objects.select_related("project").filter(status="done")
    if w["project"]:
        qs = qs.filter(project__slug=w["project"])
    if w["issue"]:
        qs = qs.filter(issue_key=w["issue"])
    if w["since"] is not None:
        qs = qs.filter(finished__gte=w["since"])
    if w["until"] is not None:
        qs = qs.filter(finished__lte=w["until"])
    merged = [{"url": url, "key": landing.issue_key, "landing": landing.pk, "by": landing.requested_by,
               "at": landing.finished} for landing in qs.order_by("finished")[:COMMITS_MAX] for url in landing.merged or []]
    return {"listed": opened, "merged": merged}


def _jira(w: dict) -> list[dict]:
    qs = JiraStatusChange.objects.select_related("issue", "issue__project").order_by("-at")
    if w["project"]:
        qs = qs.filter(issue__project__slug=w["project"])
    if w["issue"]:
        qs = qs.filter(issue__key=w["issue"])
    out = []
    # ``at`` is Jira's text: compared as times, so read a bounded slice of the newest.
    for change in qs[:JIRA_MAX * 5]:
        at = _parse_ts(change.at)
        if _in(at, w) or (at is not None and w["since"] is None and w["until"] is None):
            out.append({"key": change.issue.key, "summary": change.issue.summary[:200], "from": change.from_status,
                        "to": change.to_status, "at": at, "project": change.issue.project.slug})
        if len(out) >= JIRA_MAX:
            break
    return out[::-1]


# --- the transcript ------------------------------------------------------------------------------------------------


def transcript_path(conversation: str) -> Path | None:
    """The conversation's transcript on this station: the synced copy, else Claude Code's own file; None."""
    from .conversation_sync import claude_projects_dir

    for copy_path, source in Conversation.objects.filter(session_id=conversation).values_list("copy_path",
                                                                                              "source_path"):
        for candidate in ((Path(settings.JSW_DATA_ROOT) / copy_path) if copy_path else None,
                          Path(source) if source else None):
            if candidate is not None and candidate.is_file():
                return candidate
    root = claude_projects_dir()
    if conversation and root.is_dir():
        found = sorted(root.glob(f"*/{conversation}.jsonl"))
        if found:
            return found[0]
    return None


def read_records(path: Path) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict):
                rows.append(rec)
    return rows


def cwd_of(records: list[dict]) -> str:
    """Where the conversation ran: its records' ``cwd`` (the first one that has it)."""
    return next((str(r["cwd"]) for r in records if isinstance(r.get("cwd"), str) and r["cwd"]), "")


def _transcript(conversation: str, gaps: list[str]) -> dict | None:
    from .transcript import claude_entries

    if not conversation:
        return None
    path = transcript_path(conversation)
    if path is None:
        gaps.append(f"conversation {conversation}: no transcript on this station")
        return {"conversation": conversation, "found": False, "turns": [], "turns_total": 0, "compaction": None}
    records = read_records(path)
    turns, compaction = [], None
    for rec in records:
        if rec.get("isSidechain"):
            continue
        if rec.get("type") == "user" and rec.get("isCompactSummary"):
            text = "\n".join(e["text"] for e in claude_entries({**rec, "isMeta": False}) if e.get("text"))
            compaction = {"at": _parse_ts(rec.get("timestamp") or ""), "text": text[:COMPACTION_MAX]}
            continue
        for entry in claude_entries(rec):
            if entry["kind"] not in ("user", "text"):
                continue
            text = entry["text"].strip()
            if not text or text.startswith("<system-reminder") or text.startswith("<local-command"):
                continue
            turns.append({"at": _parse_ts(entry.get("at") or ""), "role": "user" if entry["kind"] == "user" else
                          "assistant", "text": text[:TURN_MAX] + ("…" if len(text) > TURN_MAX else "")})
    return {"conversation": conversation, "found": True, "turns": turns[-TURNS_MAX:], "turns_total": len(turns),
            "compaction": compaction, "cwd": cwd_of(records)}


# --- the whole recap -----------------------------------------------------------------------------------------------


def recap(params, now=None) -> dict:
    """The recap of the window the query names (``window``), as JSON-able data (times as datetimes)."""
    from .agents import name_of, state

    now = now or timezone.now()
    w = window(params, now)
    session = w["session"]
    name = name_of(session) if session is not None else ""
    gaps: list[str] = []
    events_, events_total = _events(w, name)
    runs, runs_total = _runs(w)
    git = _git(w, gaps)
    jira = _jira(w)
    transcript = _transcript(w["conversation"], gaps)
    handover = handover_of(session) if session is not None and session.role == "lead" else None
    out = {
        "window": {"since": w["since"], "until": w["until"], "default": w["default"], "issue": w["issue"] or None,
                   "project": w["project"] or None, "conversation": w["conversation"] or None,
                   "session": None if session is None else {
                       "id": session.pk, "label": session.label, "name": name, "role": session.role,
                       "state": state(session, now), "conversation_id": session.conversation_id,
                       "started": session.exchanged_at, "ended": session.revoked_at, "ended_how": session.ended_how}},
        "handover": handover,
        "events": events_, "events_total": events_total,
        "by": _authors(events_),
        "runs": runs, "runs_total": runs_total,
        "live": [r["id"] for r in runs if r["live"]],
        "waiting": [{"run": r["id"], "key": r["key"], **ask} for r in runs for ask in r["waiting"]],
        "git": git,
        "prs": _prs(runs, w),
        "jira": jira,
        "transcript": transcript,
        "gaps": gaps,
        "built_at": now,
    }
    if handover is not None and handover["state"] == "present":
        out["after_handover"] = _mark_after(out, handover["at"])
    return out


def _authors(events_: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for e in events_:
        if e["by"]:
            counts[e["by"]] = counts.get(e["by"], 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _mark_after(out: dict, at: datetime) -> dict:
    """Mark each fact after the brief (``after_handover``) and count them: what the brief can't know. A second's slack:
    the brief's own write (its event, in the same transaction) isn't news to it."""
    at = at + timedelta(seconds=1)

    def mark(rows, field="at"):
        n = 0
        for row in rows:
            row["after_handover"] = bool(row.get(field) and row[field] > at)
            n += row["after_handover"]
        return n

    counts = {"events": mark(out["events"]), "runs": mark(out["runs"]), "jira": mark(out["jira"]),
              "commits": sum(mark(repo["commits"]) for repo in out["git"]),
              "turns": mark(out["transcript"]["turns"]) if out["transcript"] else 0}
    return {"since": at, **counts}


# --- JSON and Markdown ---------------------------------------------------------------------------------------------


def as_json(value):
    """The recap with its times as ISO text."""
    if isinstance(value, dict):
        return {k: as_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [as_json(v) for v in value]
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _t(when) -> str:
    if not when:
        return "—"
    if isinstance(when, str):
        when = _parse_ts(when)
        if when is None:
            return "—"
    return timezone.localtime(when, timezone.get_fixed_timezone(0)).strftime("%Y-%m-%d %H:%M UTC")


def _after(row) -> str:
    return " *(after the handover)*" if row.get("after_handover") else ""


def markdown(r: dict, *, turns: int | None = None, events: int | None = None, runs: int | None = None,
             report: int | None = REPORT_MAX, commits: int | None = None, jira: int | None = None,
             compaction: int | None = COMPACTION_MAX) -> str:
    """The recap as Markdown: the handover first, then the facts, the transcript last. Each list can be cut to its
    newest N (``for_line`` does, to fit the line)."""
    w = r["window"]
    s = w["session"]
    out = []
    who = (f"{s['name']} ({s['role']}, {s['state'].replace('_', ' ')})" if s else
           f"conversation {w['conversation']}" if w["conversation"] else "the app")
    scope = ", ".join(x for x in (f"issue {w['issue']}" if w["issue"] else "",
                                  f"project {w['project']}" if w["project"] else "") if x)
    out.append(f"# Recap: {who}{' · ' + scope if scope else ''}")
    out.append(f"Window: {_t(w['since'])} to {_t(w['until']) if w['until'] else 'now'}"
               f"{' (the last 24 hours: no window given)' if w['default'] else ''}. Built {_t(r['built_at'])} by the app "
               "from its records (no model). The live state (jsw status, the open questions, what waits on the user) is "
               "the authority for facts: this is how things were.")
    h = r.get("handover")
    if h is not None:
        out.append("## Handover")
        if h["state"] == "present":
            how = "made later, from its conversation" if h["how"] == "late" else "written by the lead"
            out.append(f"Version {h['version']}, {how}, by {h['by']}, at {_t(h['at'])}.")
            out.append(h["text"].strip())
            a = r.get("after_handover") or {}
            if any(a.get(k) for k in ("events", "runs", "jira", "commits", "turns")):
                out.append(f"After it was written: {a['events']} events, {a['runs']} runs, {a['commits']} commits, "
                           f"{a['jira']} Jira moves, {a['turns']} turns (marked below).")
        else:
            out.append(f"**Missing**: {h['reason']}. The facts and the last turns below stand in for it.")

    waiting = r["waiting"]
    out.append("## Waiting on the user")
    out.append("\n".join(f"- run {a['run']} ({a['key'] or 'no issue'}): {a['kind']} card"
                         + (f": {'; '.join(a['questions'])}" if a["questions"] else f" ({a['tool']})" if a["tool"] else "")
                         for a in waiting) or "Nothing.")

    rows = r["runs"] if runs is None else r["runs"][-runs:] if runs else []
    out.append(f"## Runs ({len(rows)} of {r['runs_total']})")
    lines = []
    for run in rows:
        head = (f"- run {run['id']} {run['kind']} {run['key'] or ''} · {run['status']}"
                f"{' · ' + run['outcome'] if run['outcome'] else ''} · by {run['by'] or '—'} · {_t(run['at'])}"
                f"{_after(run)}")
        lines.append(head)
        if run["prs"]:
            lines.append("  PRs: " + ", ".join(pr["url"] for pr in run["prs"]))
        if run["report"] and report:
            text = run["report"] if len(run["report"]) <= report else run["report"][:report] + "…"
            lines.append("  " + text.strip().replace("\n", "\n  "))
    out.append("\n".join(lines) or "None.")

    evs = r["events"] if events is None else r["events"][-events:] if events else []
    out.append(f"## Events ({len(evs)} of {r['events_total']}, oldest first)")
    if r["by"]:
        out.append("By: " + ", ".join(f"{who} {n}" for who, n in r["by"].items()))
    out.append("\n".join(f"- {_t(e['at'])} {e['type']}{' ' + e['key'] if e['key'] else ''} · {e['by'] or '—'}"
                         f"{' (this session)' if e['mine'] else ''}{': ' + e['summary'] if e['summary'] else ''}"
                         f"{_after(e)}" for e in evs) or "None.")

    out.append("## Git")
    git_lines = []
    quiet = [repo for repo in r["git"] if not repo["commits"]]
    for repo in r["git"]:
        if not repo["commits"]:  # said once, below: a list of empty branches is noise
            continue
        cs = repo["commits"] if commits is None else repo["commits"][:commits] if commits else []
        git_lines.append(f"- {repo['project']} {repo['repo']} on {repo['base']}: {len(repo['commits'])} commits")
        git_lines += [f"  - {c['sha'][:9]} {c['subject'][:160]} ({c['author']}, {_t(c['at'])}){_after(c)}" for c in cs]
    prs = r["prs"]
    git_lines += [f"- PR merged: {p['url']} ({p['key']}, landing {p['landing']}, {_t(p['at'])})" for p in prs["merged"]]
    if quiet:
        git_lines.append(f"- no commits on the base branch of: {', '.join(f'{q['project']}' + ('' if q['repo'] == '.' else '/' + q['repo']) for q in quiet)}")
    out.append("\n".join(git_lines) or "None.")

    js = r["jira"] if jira is None else r["jira"][-jira:] if jira else []
    out.append(f"## Jira ({len(js)} of {len(r['jira'])} status moves)")
    out.append("\n".join(f"- {j['key']} {j['from'] or '—'} → {j['to']} ({_t(j['at'])}): {j['summary'][:120]}{_after(j)}"
                         for j in js) or "None.")

    t = r.get("transcript")
    if t is not None:
        out.append(f"## The conversation's last turns ({t['conversation']})")
        if not t["found"]:
            out.append("No transcript on this station.")
        else:
            c = t.get("compaction")
            if c and compaction:
                text = c["text"] if len(c["text"]) <= compaction else c["text"][:compaction] + "…"
                out.append(f"Last compaction summary ({_t(c['at'])}):\n\n" + text.strip())
            ts = t["turns"] if turns is None else t["turns"][-turns:] if turns else []
            out.append(f"{len(ts)} of {t['turns_total']} turns:")
            out.append("\n".join(f"- **{x['role']}** {_t(x['at'])}{_after(x)}: {x['text'].strip()}" for x in ts)
                       or "None.")
    if r["gaps"]:
        out.append("## Not read")
        out.append("\n".join(f"- {g}" for g in r["gaps"]))
    return "\n\n".join(out).strip() + "\n"


# Tighter each step: the transcript's turns cut first, then the facts; the handover never.
CUTS = (
    ({}, ""),
    ({"turns": 6}, "the conversation's turns but the last 6"),
    ({"turns": 3, "compaction": 3_000}, "the turns but the last 3, the compaction summary clipped"),
    ({"turns": 0, "compaction": 1_000}, "every turn, the compaction summary clipped"),
    ({"turns": 0, "compaction": 0, "events": 100, "report": 400}, "every turn, the compaction summary, the events but "
                                                                    "the last 100, the run reports clipped"),
    ({"turns": 0, "compaction": 0, "events": 30, "report": 0, "runs": 40, "commits": 10, "jira": 40},
     "every turn, the compaction summary, the run reports, the events but the last 30, the runs but the last 40"),
    ({"turns": 0, "compaction": 0, "events": 0, "report": 0, "runs": 10, "commits": 0, "jira": 10},
     "every turn, every event, the commits' lines, the runs but the last 10"),
)


def for_line(session: AgentSession, limit: int = LINE_MAX) -> tuple[str, str]:
    """``(markdown, what was cut)``: ``session``'s recap for the next lead's start line, under ``limit`` bytes."""
    r = recap({"session": str(session.pk)})
    whole = f"jsw recap --session {session.pk}"
    for cut, said in CUTS:
        text = markdown(r, **cut)
        if said:
            text += f"\n_Cut to fit the start line: {said}. The whole recap: `{whole}`._\n"
        if len(text.encode("utf-8")) <= limit:
            return text, said
    # The handover alone is over the limit: it is clipped, and that is said too.
    said = "everything but the handover, and the handover clipped"
    text = markdown(r, turns=0, events=0, runs=0, report=0, commits=0, jira=0, compaction=0)
    tail = f"\n…\n_Cut to fit the start line: {said}. The whole recap: `{whole}`._\n"
    raw = text.encode("utf-8")[: limit - len(tail.encode("utf-8"))]
    return raw.decode("utf-8", errors="ignore") + tail, said
