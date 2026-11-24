"""The workspace overview: every project's history, issues and conversations read as one dashboard.

A port of the GitHub Web Viewer's ``src/data/overview.ts`` (its rules kept):

- **Unmeasured is not zero.** Token sums cover measured records only; when no project collects
  sessions, the conversation figures are ``None``, not 0.
- **The window is anchored on the data**, not the clock: the last day any record names. An
  import is a snapshot of a moment; a clock window would shrink to nothing as it ages.
- **Days as written.** A timestamp's day is its first 10 characters, never re-zoned.
- **A pie needs two non-zero slices**; otherwise ``slices`` is ``None`` and the card shows bars.

``build_overview`` is a pure function of plain dicts; ``load_overview`` reads them from the
database.
"""

import re
from collections import Counter, defaultdict
from datetime import date, timedelta

WINDOW_DAYS = 30
# Past this many days, a day axis carries the active days alone instead of every day.
FILL_LIMIT_DAYS = 92


def day_of(ts: str | None) -> str | None:
    return ts[:10] if ts and len(ts) >= 10 else None


def days_ending_at(last: str, n: int) -> list[str]:
    end = date.fromisoformat(last)
    return [(end - timedelta(days=n - 1 - i)).isoformat() for i in range(n)]


def fill_days(days: list[str]) -> list[str]:
    """Every day from the first to the last while the span is short; the active days alone after."""
    if not days:
        return []
    days = sorted(set(days))
    first, last = date.fromisoformat(days[0]), date.fromisoformat(days[-1])
    span = (last - first).days + 1
    if span > FILL_LIMIT_DAYS:
        return days
    return [(first + timedelta(days=i)).isoformat() for i in range(span)]


def tally(entries) -> Counter:
    """entries: (timestamp, value) pairs → per-day sums."""
    out = Counter()
    for ts, value in entries:
        d = day_of(ts)
        if d:
            out[d] += value
    return out


def trend(entries, window_days, prior_days) -> dict:
    entries = list(entries)
    totals = tally(entries)
    values = [totals.get(d, 0) for d in window_days]
    recent = sum(values)
    prior = sum(totals.get(d, 0) for d in prior_days)
    return {
        "days": window_days,
        "values": values,
        # All time, not the window: the headline is a census of the data.
        "total": sum(v for _, v in entries),
        "change_pct": ((recent - prior) / prior) * 100 if prior > 0 else None,
    }


def breakdown(totals: dict[str, tuple[str, int]]) -> dict:
    grand = sum(v for _, v in totals.values())
    shares = sorted(
        (
            {"id": k, "label": label, "value": v, "percent": (v / grand) * 100 if grand else 0}
            for k, (label, v) in totals.items()
        ),
        key=lambda s: (-s["value"], s["label"]),
    )
    nonzero = [s for s in shares if s["value"] > 0]
    return {
        "shares": shares,
        "slices": [{"id": s["id"], "label": s["label"], "value": s["value"]} for s in nonzero]
        if len(nonzero) >= 2
        else None,
        "total": sum(s["value"] for s in shares),
    }


def build_overview(projects: list[dict]) -> dict:
    """projects: [{slug, name, key, commit_count, collects, commits: [date],
    issues: [(created, status)], conversations: [(first_ts, token_total_or_None)]}]."""
    collecting = [p for p in projects if p["collects"]]

    commit_entries = [(d, 1) for p in projects for d in p["commits"]]
    issue_entries = [(c, 1) for p in projects for c, _ in p["issues"]]
    session_entries = [(ts, 1) for p in collecting for ts, _ in p["conversations"]]
    token_entries = [(ts, tok) for p in collecting for ts, tok in p["conversations"] if tok is not None]

    dated = [day_of(ts) for ts, _ in commit_entries + issue_entries + session_entries]
    dated = [d for d in dated if d]
    last_day = max(dated) if dated else None
    span = days_ending_at(last_day, WINDOW_DAYS * 2) if last_day else []
    prior_days, window_days = span[:WINDOW_DAYS], span[WINDOW_DAYS:]

    # commits per project per day, on one shared axis
    commit_tallies = {p["slug"]: tally((d, 1) for d in p["commits"]) for p in projects}
    commit_axis = fill_days([d for t in commit_tallies.values() for d in t])
    # releases: v* tags on a commit's refs
    releases = defaultdict(list)
    for p in projects:
        for d, refs in p.get("tags", []):
            for tag in refs:
                releases[day_of(d)].append({"slug": p["slug"], "project_name": p["name"], "tag": tag})

    token_tallies = {
        p["slug"]: tally((ts, tok) for ts, tok in p["conversations"] if tok is not None) for p in collecting
    }
    token_axis = fill_days([d for t in token_tallies.values() for d in t])

    by_status = defaultdict(int)
    for p in projects:
        for _, status in p["issues"]:
            by_status[status] += 1

    return {
        "projects": [{"slug": p["slug"], "name": p["name"], "key": p["key"]} for p in projects],
        "totals": {
            "projects": len(projects),
            "commits": sum(p["commit_count"] or len(p["commits"]) for p in projects),
            "issues": len(issue_entries),
            "conversations": None if not collecting else len(session_entries),
            "tokens": None if not collecting else sum(v for _, v in token_entries),
        },
        "window": {"from": window_days[0], "to": window_days[-1]} if window_days else None,
        "trends": {
            "commits": trend(commit_entries, window_days, prior_days),
            "issues": trend(issue_entries, window_days, prior_days),
            "conversations": trend(session_entries, window_days, prior_days),
            "tokens": trend(token_entries, window_days, prior_days),
        },
        "commits_by_day": {
            "days": commit_axis,
            "series": [
                {"id": p["slug"], "label": p["key"] or p["slug"],
                 "values": [commit_tallies[p["slug"]].get(d, 0) for d in commit_axis]}
                for p in projects
            ],
            "releases": [{"day": d, "tags": releases[d]} for d in commit_axis if d in releases],
        },
        "tokens_by_day": {
            "days": token_axis,
            "series": [
                {"id": p["slug"], "label": p["key"] or p["slug"],
                 "values": [token_tallies[p["slug"]].get(d, 0) for d in token_axis]}
                for p in collecting
            ],
        },
        "issues_by_project": breakdown({p["slug"]: (p["name"], len(p["issues"])) for p in projects}),
        "issues_by_status": breakdown({s: (s, n) for s, n in by_status.items()}),
    }


RELEASE_TAG = re.compile(r"^v?\d+\.\d+\.\d+$")


def _tags(refs) -> list[str]:
    """The release tags a commit's ``%D`` decorations name (``tag: v1.2.3`` → ``v1.2.3``)."""
    return [r[5:].strip() for r in refs or [] if r.startswith("tag: ") and RELEASE_TAG.match(r[5:].strip())]


def load_overview() -> dict:
    from .models import Commit, Conversation, JiraIssue, Project

    projects = []
    for p in Project.objects.order_by("slug"):
        commits = list(Commit.objects.filter(project=p).values_list("date", "refs"))
        convs = []
        for first_ts, skill_turns, *tok in Conversation.objects.filter(project=p).values_list(
            "first_ts", "skill_turns", "tokens_in", "tokens_out", "tokens_cache_read", "tokens_cache_write"
        ):
            convs.append((first_ts, None if skill_turns is None else sum(v or 0 for v in tok)))
        projects.append({
            "slug": p.slug,
            "name": p.name,
            "key": p.jira_key,
            "commit_count": p.commit_count,
            "collects": p.collects_conversations,
            "commits": [d for d, _ in commits],
            "tags": [(d, _tags(refs)) for d, refs in commits if _tags(refs)],
            "issues": list(JiraIssue.objects.filter(project=p).values_list("created", "status")),
            "conversations": convs,
        })
    return build_overview(projects)
