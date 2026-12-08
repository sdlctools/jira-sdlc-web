"""An issue's work in one read, and every project's issues in flight (JSW-23).

The issue view (``GET issues/<KEY>/work/``) makes the issue, not the project, the center of its work: its runs are
found by the key (``Run.issue_key`` for the executor's, the reviewer's and QA's (JSW-51), ``Run.issue_keys`` for the assigner run that
created it), with or without an instance, so a wiped worktree's runs, transcripts and PRs stay readable. Its landings
are found by ``Landing.issue_key``, its conversations by ``Conversation.issue_key``. Writes stay on the project-scoped
endpoints, unchanged.

Its instances come live first, then the wiped and gone ones (JSW-26), each newest first; the first is the one shown
unless another is asked for. The read stays cheap: it never runs ``./stack status`` (the instances' status endpoint refreshes that), and only the
instance it shows (the newest, or the one asked for) gets ``InstanceSerializer``'s git-reading fields (``behind``,
``landing_refusal``); the others carry ``null`` there.

The Active page (``GET active/``) lists every project's issues in flight: an issue with an instance whose Jira status
isn't its project's Done, and any issue with a run, op or landing queued or running. They come in four groups:
waiting on you (a run's question or permission, an issue paused by a merge conflict (JSW-32), a reviewer-approved issue
not merged yet: no landing of it done, and ``repos.sh gate`` not read as merged since), running, the rest, and the
quiet ones: no stack and no run, nothing going (an old worktree whose issue never left review), which the page folds
away (JSW-25).

**A station's work** (JSW-46, ``core.station_copies``): the issue view lists every station's copied runs of the issue
(``station_runs``, read only, each with its station's badge), and Active adds a row per station issue (``station`` is
its badge; the hub's own rows say ``station: null``), shown while a copied run is live and for a day after the latest
ended, unless the issue is Done here. An open card on a station's run is ``waiting_on: "station"``: answered there.

**Its request** (JSW-61): the backlog request it (or its parent) was planned from, with its team (``core.teams``).

**Its stages** (JSW-57, ``core.issue_stages``): the issue view's strip, ``stages``, derived on each read from the same
records: done, now (and what the user does), still to come, skipped (and why), unknown.
"""

import re

from django.db.models import Count, Q, Sum

from . import instance_guard, station_copies
from .conflicts import summary as conflict_summary
from .landing import landing_payload
from .landing import paused as landing_paused
from .qa import issue_state as qa_state
from .models import Conversation, Instance, InstanceOp, JiraIssue, Landing, MachineAnswer, Project, Run, RunAsk
from .serializers import ConversationSerializer, InstanceSerializer, JiraIssueSerializer, done_status
from .setup_runs import CHANGE_KINDS, LIVE, WORKTREE_KINDS, payload

KEY_RE = re.compile(r"^(?P<project>[A-Z][A-Z0-9_]*)-[0-9]+$")
HISTORY = 20  # runs of each kind, and landings, the read lists (newest first)
OP_LIVE = ("queued", "running")
GROUPS = ("waiting", "running", "rest", "quiet")


def project_of(key: str) -> Project | None:
    """The project an issue key belongs to: its synced issue's, else any row naming the key, else by its prefix."""
    issue = JiraIssue.objects.filter(key=key).select_related("project").first()
    if issue is not None:
        return issue.project
    for model in (Instance, Run, Landing):
        row = model.objects.filter(issue_key=key).select_related("project").order_by("-pk").first()
        if row is not None:
            return row.project
    found = KEY_RE.match(key or "")
    return Project.objects.filter(jira_key=found["project"]).order_by("slug").first() if found else None


def assigner_runs_of(project: Project, key: str) -> list[Run]:
    """The project's assigner runs that created ``key`` (``Run.issue_keys``, ``setup_runs.made_by``: normally one),
    newest first. Filtered here rather than with ``issue_keys__contains``, which SQLite (the tests') lacks."""
    runs = project.runs.filter(kind="assigner").order_by("-created", "-pk")
    return [run for run in runs if key in (run.issue_keys or [])]


def request_brief(project: Project, key: str) -> dict | None:
    """The backlog request the issue (or its parent) was planned from (JSW-61, ``teams.request_of``): its team, and who
    switched it when."""
    from . import teams

    req = teams.request_of(project, key)
    if req is None:
        return None
    return {"id": req.pk, "title": req.title, "status": req.status, "project": project.slug,
            "team": teams.brief(req.team), "team_changes": teams.changes(req)}


def _latest_brief(run: Run, *, asking: bool) -> dict:
    """The Active row's run: its kind, status and time, and (JSW-47) what its stream last showed, quiet minutes, a
    limit stop and a scheduled resume's not-before time."""
    from . import run_activity

    return {"id": run.pk, "kind": run.kind, "status": run.status, "created": run.created, "outcome": run.outcome,
            "activity": run.activity or {}, "last_line_at": run.last_line_at,
            "quiet_min": run_activity.quiet_min(run, waiting=asking) if run.status == "running" else None,
            "limit": run_activity.limit_payload(run), "not_before": run.not_before}


def live_state(project: Project, key: str, instance_ids: list[int], done: bool) -> dict:
    """What is going on for the issue now. ``live``: ``waiting`` (on the human), ``running``, or ""."""
    live_runs = list(project.runs.filter(status__in=LIVE, kind__in=WORKTREE_KINDS, issue_key=key))
    asking = RunAsk.objects.filter(setup_run__in=[r for r in live_runs if r.status == "running"], status="pending").exists()
    running = (bool(live_runs)
               or InstanceOp.objects.filter(instance_id__in=instance_ids, status__in=OP_LIVE).exists()
               or project.landings.filter(issue_key=key, status__in=LIVE).exists())
    # Approved and not merged yet: the issue's latest worktree run is an approving review, and no landing of it is
    # done since (an executor run after the approval needs the reviewer again first: that isn't a merge waiting). A
    # landing's own review (of its landing PR) is queued after the landing, so that landing counts too (JSW-25). Nor
    # is it waiting when repos.sh gate, read since the approval, says merged: merged by hand, outside the app.
    # A QA run after the approval (JSW-51) pushes nothing: it leaves the approval waiting as it was.
    latest = (project.runs.filter(kind__in=CHANGE_KINDS, issue_key=key).order_by("-created", "-pk")
              .only("pk", "kind", "outcome", "created", "requested_by").first())
    # a landing's own reviewer run (before JSW-87) names it: "landing <pk>"
    own = re.match(r"^landing (\d+)$", latest.requested_by or "") if latest is not None else None
    approved = (not done and latest is not None and latest.kind == "reviewer" and latest.outcome == "approved"
                and not project.landings.filter(issue_key=key, status="done")
                .filter(Q(created__gt=latest.created) | Q(pk=int(own.group(1)) if own else None)).exists()
                and not Instance.objects.filter(pk__in=instance_ids, gate_phase="merged",
                                                gate_read_at__gt=latest.created).exists()
                # the story machine's read (JSW-92): merged since that approval
                and not MachineAnswer.objects.filter(project=project, issue_key=key, state="merged",
                                                     read_at__gt=latest.created).exists())
    # Paused by a merge conflict (JSW-32): the gate's ``conflict`` waits on a human, before any approval does; so does
    # a resolution whose review didn't approve (JSW-33, ``landing.paused``).
    paused = any(landing_paused(i) for i in Instance.objects.filter(pk__in=instance_ids)
                 .exclude(state__in=Instance.RETIRED).select_related("project"))
    waiting = "ask" if asking else "conflict" if paused and not running else "approved" if approved and not running else ""
    return {"live": "waiting" if waiting else "running" if running else "", "waiting_on": waiting, "running": running}


def _where(shown: Instance | None, runs: list[Run], landings: list[Landing]) -> dict:
    """The issue's branch and worktree: its instance's, else its latest landing's, else its latest run's."""
    if shown is not None:
        return {"branch": shown.branch, "worktree": shown.worktree_path}
    if landings:
        return {"branch": landings[0].branch, "worktree": landings[0].worktree_path}
    latest = max(runs, key=lambda r: r.created, default=None)
    return {"branch": "", "worktree": latest.checkout_path if latest is not None else ""}


def _station_only(key: str, station_runs: list[dict]) -> dict | None:
    """An issue only a station's copies name: their runs, nothing of this hub's own."""
    project = station_copies.project_of(key)
    if project is None or not station_runs:
        return None
    return {"key": key, "project": project, "issue": None, "done_status": "", "done": False, "subtasks": [],
            "instances": [], "shown": None, "runs": {"assigner": [], **{k: [] for k in WORKTREE_KINDS}},
            "landings": [], "conversations": [], "where": {"branch": "", "worktree": ""}, "prs": [],
            "cost": {"usd": None, "measured": 0, "runs": 0}, "read_only": "", "station_runs": station_runs, "stages": [],
            "request": None,
            "live": "", "waiting_on": "", "running": False}


def issue_work(key: str, instance_id: int | None = None) -> dict | None:
    """Everything the issue view shows, in one read; ``None`` when nothing here names the issue."""
    station_runs = station_copies.issue_runs(key)
    project = project_of(key)
    if project is None:
        return _station_only(key, station_runs)
    issue = JiraIssue.objects.filter(project=project, key=key).prefetch_related("status_changes").first()
    instances = list(project.instances.filter(issue_key=key).order_by("-created", "-pk"))
    instances.sort(key=lambda i: i.retired)  # the live one first, then the wiped and gone ones, newest first (JSW-26)
    shown = next((i for i in instances if i.pk == instance_id), instances[0] if instances else None)
    by_kind = {kind: list(project.runs.filter(kind=kind, issue_key=key).select_related("profile")
                          .order_by("-created", "-pk")[:HISTORY]) for kind in WORKTREE_KINDS}
    assigner = assigner_runs_of(project, key)[:HISTORY]
    landings = list(project.landings.filter(issue_key=key).order_by("-created", "-pk")[:HISTORY])
    conversations = list(Conversation.objects.filter(project=project, issue_key=key)
                         .select_related("project", "claudeconversation", "museconversation").order_by("-first_ts"))
    if issue is None and not (instances or assigner or landings or conversations or any(by_kind.values())):
        return _station_only(key, station_runs)

    done_of: dict = {}
    status = issue.status if issue is not None else ""
    done = status != "" and status == done_status(project, done_of)
    worktree_runs = project.runs.filter(kind__in=WORKTREE_KINDS, issue_key=key)
    cost = worktree_runs.aggregate(usd=Sum("cost_usd"), measured=Count("cost_usd"), runs=Count("pk"))
    prs = list(dict.fromkeys([*worktree_runs.exclude(pr_url="").order_by("created").values_list("pr_url", flat=True),
                              *(url for landing in reversed(landings) for url in landing.merged or [])]))
    context = {"full_ids": {shown.pk} if shown is not None else set(), "_done_status": done_of}
    qa = qa_state(project, key, shown)
    from .issue_stages import stages  # it reads core.timeline, which reads this module
    from .stories import is_story, kind_of

    return {
        "key": key,
        "project": {"slug": project.slug, "name": project.name, "jira_key": project.jira_key, "jira_url": project.jira_url},
        # As the Jira sync last saw it; null when it hasn't seen the issue yet.
        "issue": JiraIssueSerializer(issue).data if issue is not None else None,
        "done_status": done_status(project, done_of),
        "done": done,
        "subtasks": list(JiraIssue.objects.filter(project=project, parent_key=key).order_by("key")
                         .values("key", "summary", "status")),
        # JSW-73: it is a story (``stories.is_story``), whose page is /stories/<KEY>.
        "story": is_story(project, key),
        # JSW-96: its Jira parent's kind ("epic", "story", "issue"; "" without a parent), the page its link opens.
        "parent_kind": kind_of(project, issue.parent_key) if issue is not None and issue.parent_key else "",
        "instances": InstanceSerializer(instances, many=True, context=context).data,
        "shown": shown.pk if shown is not None else None,
        "runs": {"assigner": [payload(r) for r in assigner], **{k: [payload(r) for r in v] for k, v in by_kind.items()}},
        "landings": [landing_payload(landing) for landing in landings],
        "conversations": ConversationSerializer(conversations, many=True).data,
        "where": _where(shown, [*by_kind["executor"], *by_kind["reviewer"]], landings),
        "prs": prs,
        # The executor's and the reviewer's runs only: an assigner run plans several issues at once.
        # Unmeasured is not zero: ``usd`` is null when no run's cost was read.
        "cost": {"usd": cost["usd"] if cost["measured"] else None, "measured": cost["measured"], "runs": cost["runs"]},
        # Why this app doesn't act on the issue ("" = it does): on an instance, every issue but its own worktree's (JSW-29).
        "read_only": instance_guard.issue_refusal(project, key),
        # JSW-51: its QA (the setting, the latest QA run, what the executor said, the reviewer's hold under "required").
        "qa": qa,
        # JSW-57: the stage strip under the title, derived on each read (core.issue_stages): done, now, still to come.
        "stages": stages(project, key, instances=instances, done=done, qa=qa),
        # Every station's copied runs of the issue (JSW-46), newest first: read only, acted on at their station.
        "station_runs": station_runs,
        # JSW-61: the backlog request it (or its parent) was planned from, its team and the team's switches; null: none.
        "request": request_brief(project, key),
        **live_state(project, key, [i.pk for i in instances], done),
    }


def active_issues() -> dict:
    """Every project's issues in flight, grouped: waiting on you, running, the rest, the quiet ones."""
    found: dict[tuple[int, str], Project] = {}
    instances: dict[tuple[int, str], list[Instance]] = {}
    # A wiped or gone instance isn't in flight (JSW-26); its issue is when something else of it is.
    for instance in (Instance.objects.filter(kind="issue").exclude(issue_key="").exclude(state__in=Instance.RETIRED)
                     .select_related("project")):
        found[(instance.project_id, instance.issue_key)] = instance.project
        instances.setdefault((instance.project_id, instance.issue_key), []).append(instance)
    live = [*Run.objects.filter(status__in=LIVE, kind__in=WORKTREE_KINDS).exclude(issue_key="").select_related("project"),
            *Landing.objects.filter(status__in=LIVE).select_related("project")]
    for row in live:
        found[(row.project_id, row.issue_key)] = row.project
    for op in (InstanceOp.objects.filter(status__in=OP_LIVE).exclude(instance__issue_key="")
               .select_related("instance__project")):
        found[(op.instance.project_id, op.instance.issue_key)] = op.instance.project

    issues = {i.key: i for i in JiraIssue.objects.filter(key__in={key for _, key in found})}
    kinds = _kinds(issues.values())
    done_of: dict = {}
    rows = []
    for (project_id, key), project in found.items():
        issue = issues.get(key) if issues.get(key) is not None and issues[key].project_id == project_id else None
        status = issue.status if issue is not None else ""
        done = status != "" and status == done_status(project, done_of)
        own = sorted(instances.get((project_id, key), []), key=lambda i: (i.created, i.pk), reverse=True)
        state = live_state(project, key, [i.pk for i in own], done)
        if done and not state["running"]:
            continue  # Done, with nothing going: not in flight
        latest = project.runs.filter(kind__in=WORKTREE_KINDS, issue_key=key).order_by("-created", "-pk").first()
        rows.append({
            "key": key,
            "summary": issue.summary if issue is not None else "",
            "project": {"slug": project.slug, "name": project.name, "jira_key": project.jira_key},
            "status": status,
            "kind": kinds.get(issue.pk, "issue") if issue is not None else "issue",  # JSW-96: the page it opens
            "stack": {"n": own[0].n, "state": own[0].state} if own else None,
            "merge": conflict_summary(own[0]) if own else None,  # JSW-32: the pause and the pairwise warnings
            "latest_run": (_latest_brief(latest, asking=state["waiting_on"] == "ask") if latest is not None else None),
            "read_only": instance_guard.issue_refusal(project, key),  # JSW-29
            "group": ("waiting" if state["waiting_on"] else "running" if state["running"]
                      else "quiet" if latest is None and (not own or own[0].state == "no_stack") else "rest"),
            "station": None,  # this hub's own (JSW-46)
            **state,
        })
    rows.extend(_station_rows(done_of))
    # Each group's most recently active first (its latest run), then by key.
    rows.sort(key=lambda r: r["key"])
    rows.sort(key=lambda r: r["latest_run"]["created"].timestamp() if r["latest_run"] and r["latest_run"]["created"]
              else 0, reverse=True)
    rows.sort(key=lambda r: GROUPS.index(r["group"]))
    # Every run queued or running, of any kind: what a hub shows as a station's live runs (JSW-45).
    return {"rows": rows, "live": any(r["live"] for r in rows),
            "live_runs": Run.objects.filter(status__in=LIVE).count()}


def _kinds(issues) -> dict[int, str]:
    from .stories import kinds_of  # it reads this module

    return kinds_of(issues)


def _station_rows(done_of: dict) -> list[dict]:
    """Each station's issues in flight (JSW-46): one row per (station, issue), its latest copied run, read only."""
    from django.utils import timezone

    now = timezone.now()
    groups = {k: v for k, v in station_copies.active_groups(now).items() if station_copies.in_flight(v, now)}
    issues = {i.key: i for i in JiraIssue.objects.filter(key__in={key for _, key in groups})}
    kinds = _kinds(issues.values())
    briefs: dict[int, dict] = {}
    rows = []
    for (station_id, key), copies in groups.items():
        latest = copies[0]
        project = latest.project
        issue = issues.get(key) if project is not None and issues.get(key) is not None and issues[key].project_id == project.pk else None
        status = issue.status if issue is not None else ""
        state = station_copies.live_of(copies)
        if status != "" and project is not None and status == done_status(project, done_of) and not state["running"]:
            continue  # Done here, with nothing going on the station
        brief = briefs.setdefault(station_id, station_copies.station_brief(latest.station, now))
        rows.append({
            "key": key,
            "summary": issue.summary if issue is not None else "",
            "project": ({"slug": project.slug, "name": project.name, "jira_key": project.jira_key} if project is not None
                        else {"slug": latest.project_slug, "name": latest.project_slug, "jira_key": key.rsplit("-", 1)[0]}),
            "status": status, "kind": kinds.get(issue.pk, "issue") if issue is not None else "issue",
            "stack": None, "merge": None,
            "latest_run": station_copies.latest_brief(latest),
            "read_only": f"{brief['name']}'s work: act on it there",
            "group": "waiting" if state["waiting_on"] else "running" if state["running"] else "rest",
            "station": {**brief, "link": station_copies.link_of(latest, latest.station)},
            **state,
        })
    return rows
