"""An issue's stages (JSW-57): the strip under the issue view's title, from the plan to Done.

**Derived, never stored.** Each read computes the stages from what the app already records: the timeline's entries
(``core.timeline.entries``: the runs with their roles and actors, the ``issue.approved`` events, the landings and
resolutions, Jira's status changes), the issue's QA state (``core.qa.issue_state``), the story machine's kept answer
(``repos.sh next``, ``MachineAnswer``) and the pause (``core.landing.paused``). There is no stage model and no migration: the issue
lifecycle stays the plugin's and Jira's (``AGENTS.md``).

**Where the flow is comes from the machine** (JSW-93: from ``repos.sh gate`` before). The landing stages read the
issue's ``MachineAnswer`` as last read, after the issue's latest executor run (an earlier read is about earlier work):
``landing`` means the member PRs are merged and the lander is next, ``merging`` with every member repo's PR merged
(its repo rows) that the workspace's landing PR is what is left (``last``), ``merged`` that every PR is; ``conflict``
(or a resolution under way or not approved) is the pause. Python never decides the state itself.

The stages, in order (``id``):

| id | what it is | done when |
| -- | -- | -- |
| ``planned`` | the assigner run that made the issue (``Run.issue_keys``) | that run named it |
| ``approved`` | the review screen's ``issue.approved`` event (JSW-17) | the event is recorded |
| ``executor`` | the executor's runs (resolve mode aside); a converted issue's convert run first | its latest run is done, and no review asked for changes since |
| ``qa`` | the QA runs (JSW-51) | the latest QA run covers the latest executor run; skipped as ``Run.qa`` says |
| ``reviewer`` | the reviewer's runs (a landing's and a resolution's aside) | its latest run approved, after the latest executor run |
| ``member_prs`` | with members: the member PRs | the machine reads ``landing``, ``last`` or ``merged`` |
| ``landing_review`` | with members: the landing's reviewer runs (from before JSW-88's lander) | an approving one, and the machine past ``landing`` |
| ``landing_pr`` | with members: the workspace's landing PR | the machine reads ``merged`` |
| ``pr_merged`` | a single repo (no members): its PR, in place of the three above | the machine reads ``merged`` |
| ``resolution`` | a merge-conflict pause: the conflict, its resolver, its review (JSW-32/33) | its review approved; shown only once there was one, at the point where it paused the flow |
| ``done`` | Jira's status is the project's Done | the Jira read model says so |

**A converted issue** (JSW-123: a playground's Convert to issue made it): its work came first, in the playground, and the
convert run that made the issue pushed it and opened its PRs. So that run is its plan (``planned``) and also counts as
the executor's first run (``executor`` done, ``reason`` ``converted``); ``approved`` is skipped (``converted``: approval
is information only, and no executor run is left for it to come before) unless it was given; the review is next, as
for any issue, and a review asking for changes makes the executor's revision next.

Past review (the machine reads ``landing``, ``last`` or ``merged``), ``executor``, ``qa`` and ``reviewer`` ask for
nothing: each is done with its last run (whatever it said), or not recorded without one.

**A run that stopped isn't a failure of its stage** (JSW-177): one stopped on the usage limit waits for its reset (``action``
``resume``), one somebody cancelled waits to be continued (``continue``), and one that reached its context limit for its next
round; ``stopped`` says which, when the window resets and who cancelled it. Only a run that failed makes its stage ``failed``.
One that never had a conversation, with a run before it to go on from, isn't counted at all (``_standing``, ``core.go_on``).

Each stage's ``state``: ``done``; ``now`` (something of it is going, ``doing``, or the user acts: ``action``); ``next``
(still to come); ``skipped`` (``reason`` says why); ``unknown`` (the app recorded nothing, but later work shows it
happened outside the app: never filled in). ``tone`` is ``warning`` (done, with something to look at: QA failed while
only reported) or ``failed`` (the now stage's latest try failed). Repeated runs never add a stage: ``run`` is its
latest, ``count`` how many it had. ``who`` is the timeline's (``timeline.who``); ``at`` when it was done, or since
when it is going. The ``now`` stage is the first one not done (a live one, and an open pause, always are).
"""

from __future__ import annotations

from datetime import datetime
from datetime import timezone as dt_timezone

from . import go_on, liveness, timeline
from .landing import landed
from .landing import paused as landing_paused
from .models import Instance, MachineAnswer, Project, Run, RunAsk
from .setup_runs import prs_in

LIVE = ("queued", "running")
QA_SKIPS = ("none", "off", "no_browser", "no_plan", "refused")  # Run.qa's states that mean no QA run (JSW-51)
QA_DONE = ("qa_passed", "qa_not_needed")
PAST_REVIEW = ("landing", "last", "merged")  # the machine's phases (``_phase``) once the member PRs are merged


def _phase(answer: MachineAnswer) -> str:
    """The machine's answer as the landing stages read it: its state as read, but ``merging`` whose member repos'
    PRs (every row with a PR but the root's, ``.``) all read ``MERGED`` is ``last``: the workspace's landing PR is what
    is left (the machine's own repo rows; contracts/repos-next.txt)."""
    state = answer.state
    members = [r for r in (answer.answer or {}).get("repos") or [] if r.get("repo") != "." and r.get("pr") is not None]
    if state == "merging" and members and all(r.get("state") == "MERGED" for r in members):
        return "last"
    return state


def _stage(sid: str, **fields) -> dict:
    return {"id": sid, "state": "next", "tone": "", "at": None, "who": None, "count": 0, "run": None, "landing": None,
            "prs": [], "doing": "", "action": "", "ask": None, "station": None, "reason": "", "note": "", "stopped": None,
            "first_at": None, **fields}


def _run_ref(entry: dict) -> dict:
    d = entry["detail"]
    return {"id": d["run"], "kind": d["kind"], "role": d["role"], "status": d["status"], "outcome": d["outcome"],
            "marker": d["marker"], "station": entry["station"], "link": d.get("link", ""), "cost_usd": entry["cost_usd"],
            "created": d["created"], "finished": d["finished"], "limit_resume": d["limit_resume"],
            "not_before": d["not_before"]}


def _prs(urls) -> list[dict]:
    """``[{url, slug, number}]`` of a list of PR addresses, once each, in order."""
    return prs_in("\n".join(u for u in urls if u))


def _run_prs(entries: list[dict]) -> list[dict]:
    return _prs(u for e in entries for u in [*(p.get("url", "") for p in e["detail"]["prs"]), e["detail"]["pr_url"]])


def _live(stage: dict, entry: dict, asks: dict[int, int]) -> dict:
    """A stage whose latest run is queued or running: what it does, and the card it waits on."""
    d = entry["detail"]
    stage.update(state="live", doing=d["status"], at=d["started"] or d["created"], run=_run_ref(entry))
    if entry["station"] != timeline.HUB:
        stage["station"] = entry["station"]
        if d.get("waiting"):
            stage["action"] = "station"  # answered on the station that runs it (JSW-46)
    elif entry["detail"]["run"] in asks:
        stage.update(action="answer", ask=asks[entry["detail"]["run"]])
    return stage


def _finished(stage: dict, entry: dict) -> dict:
    d = entry["detail"]
    stage.update(at=d["finished"] or d["created"], who=entry["who"], run=_run_ref(entry))
    if entry["station"] != timeline.HUB:
        stage["station"] = entry["station"]
    return stage


# What the user does about a run that stopped, by why (``timeline``'s ``interrupted``). Nothing here failed.
STOPPED = {"limit": "resume", "cancelled": "continue", "full": "start"}


def _failed(stage: dict, entry: dict) -> dict:
    """The latest try ended without its result: it stopped (``STOPPED``), and waits to go on, or it failed."""
    d = entry["detail"]
    _finished(stage, entry)
    why = d["interrupted"]
    if why not in STOPPED:
        return {**stage, "state": "failed", "action": "start", "note": d["error"] or d["marker"] or d["status"]}
    stopped = {"why": why, "by": d["cancelled_by"], "resets_at": (d["limit"] or {}).get("resets_at")}
    return {**stage, "state": "pending", "action": _way_on(entry, why), "stopped": stopped,
            "note": d["error"] or d["status"] if why == "full" else ""}


def _way_on(entry: dict, why: str) -> str:
    """What the user can do about a run that stopped: go on with it only where the rule lets it (``core.go_on``), else start a
    new one; nothing ("") while its process still ends, or once its worktree was wiped and the issue has no other."""
    if entry["station"] != timeline.HUB:
        return "start" if why == "cancelled" else STOPPED[why]  # Continue is this hub's own
    run = Run.objects.select_related("instance").get(pk=entry["detail"]["run"])
    if liveness.is_busy(run) or (run.instance is not None and run.instance.retired and not Instance.objects.filter(
            project=run.project_id, issue_key=run.issue_key).exclude(state__in=Instance.RETIRED).exists()):
        return ""
    way = go_on.answer(run)
    return STOPPED[why] if why == "full" or (way.run is not None and not way.refused) else "start"


def _standing(entries: list[dict]) -> list[dict]:
    """A role's runs without the last ones that ended before they had a conversation, when one before them has: the stage
    stands where that one left it."""
    while entries and entries[-1]["station"] == timeline.HUB and entries[-1]["detail"]["status"] in ("failed", "cancelled"):
        run = Run.objects.get(pk=entries[-1]["detail"]["run"])
        if go_on.session_made(run) or go_on.conversation(run).run is None:
            break
        entries = entries[:-1]
    return entries


def _first_done(entries: list[dict], ok) -> object:
    done = [e["detail"]["finished"] or e["at"] for e in entries if ok(e)]
    return min(done) if done else None


def _behind(stage: dict, latest: dict, entries: list[dict]) -> dict:
    """Past review (the machine reads the PRs merged): a stage before the merge asks for nothing more, whatever its last
    run said (changes requested, a failure, a review left stale by a later executor run). It shows what the app
    recorded of it, its last run, as done; that run's own outcome is in its summary."""
    return {**_finished(stage, latest), "state": "done", "first_at": _first_done(entries, lambda e: True)}


# --- the stages ------------------------------------------------------------------------------------------------------


def _planned(plans: list[dict], asks: dict[int, int]) -> dict:
    stage = _stage("planned", count=len(plans))
    if not plans:
        return {**stage, "state": "unknown", "reason": "not_recorded"}
    if plans[-1]["detail"]["status"] in LIVE:
        return _live(stage, plans[-1], asks)
    # Every one of them named the issue in its report (``Run.issue_keys``): it made it, however it ended.
    stage = _finished(stage, plans[-1])
    return {**stage, "state": "done", "first_at": plans[0]["at"]}


def _approved(events: list[dict], later: bool, converted: bool = False) -> dict:
    stage = _stage("approved", count=len(events))
    if events:
        return {**stage, "state": "done", "at": events[-1]["at"], "who": events[-1]["who"], "first_at": events[0]["at"]}
    if converted:  # its work was done before the issue: nothing waits for an approval (JSW-123)
        return {**stage, "state": "skipped", "reason": "converted"}
    if later:  # the executor ran without an approval the app recorded
        return {**stage, "state": "unknown", "reason": "not_recorded"}
    return {**stage, "state": "pending", "action": "approve"}


def _executor(builds: list[dict], reviews: list[dict], asks: dict[int, int], later: bool, past: bool) -> dict:
    stage = _stage("executor", count=len(builds), prs=_run_prs(builds))
    if not builds:
        if later:
            return {**stage, "state": "unknown", "reason": "not_recorded"}
        return {**stage, "state": "pending", "action": "start"}
    latest = builds[-1]
    if latest["detail"]["status"] in LIVE:
        return _live(stage, latest, asks)
    if past:  # the work merged: no revision, no new start
        return _behind(stage, latest, builds)
    review = reviews[-1] if reviews else None
    if review is not None and review["at"] > latest["at"] and review["detail"]["outcome"] == "changes_requested":
        # The reviewer asked for changes: the executor's revision is next.
        stage = _finished(stage, latest)
        return {**stage, "state": "pending", "action": "revise", "note": review["detail"]["marker"],
                "run": _run_ref(review), "at": review["detail"]["finished"] or review["at"]}
    if latest["detail"]["status"] != "done":
        return _failed(stage, latest)
    stage = _finished(stage, latest)
    return {**stage, "state": "done", "reason": "converted" if latest["detail"]["kind"] == "convert" else "",
            "first_at": _first_done(builds, lambda e: e["detail"]["status"] == "done")}


def _qa(runs: list[dict], qa: dict, executor: dict, asks: dict[int, int], past: bool) -> dict:
    stage = _stage("qa", count=len(runs))
    hub = [e for e in runs if e["station"] == timeline.HUB]
    if runs and runs[-1]["detail"]["status"] in LIVE:
        return _live(stage, runs[-1], asks)
    mode, current = qa.get("mode", "off"), qa.get("current", "")
    said = qa.get("executor") or {}
    if current == "run" and hub:
        latest = hub[-1]
        outcome = latest["detail"]["outcome"]
        if latest["detail"]["status"] != "done" or not outcome:
            return _behind(stage, latest, hub) if past else _failed(stage, latest)
        stage = {**_finished(stage, latest), "state": "done",
                 "first_at": _first_done(hub, lambda e: e["detail"]["outcome"] in QA_DONE)}
        if outcome not in QA_DONE:  # failed or incomplete: the reviewer waits for it only when QA is required
            if mode == "required" and not past:
                return {**stage, "state": "failed", "action": "qa", "note": latest["detail"]["marker"]}
            return {**stage, "tone": "warning", "note": latest["detail"]["marker"]}
        return stage
    if current in QA_SKIPS:
        return {**stage, "state": "skipped", "reason": f"qa_{current}", "who": None,
                "note": said.get("reason") or said.get("station") or ""}
    if mode == "off":
        return {**stage, "state": "skipped", "reason": "qa_off"}
    if past:  # the PRs merged: never still to come
        return _behind(stage, runs[-1], runs) if runs else {**stage, "state": "unknown", "reason": "not_recorded"}
    if executor["state"] != "done" or current == "queued":
        return {**stage, "state": "pending"}
    return {**stage, "state": "unknown", "reason": "not_recorded"}


def _reviewer(reviews: list[dict], builds: list[dict], qa: dict, asks: dict[int, int], past: bool) -> dict:
    stage = _stage("reviewer", count=len(reviews))
    if not reviews:
        if past:  # the PRs merged with no reviewer run the app knows of: reviewed outside it, never "start" it
            return {**stage, "state": "unknown", "reason": "not_recorded"}
        return {**stage, "state": "pending", "action": "start", "note": qa.get("hold") or ""}
    latest = reviews[-1]
    if latest["detail"]["status"] in LIVE:
        return _live(stage, latest, asks)
    stale = bool(builds) and builds[-1]["at"] > latest["at"]
    if past and (stale or latest["detail"]["outcome"] != "approved"):  # the work merged: no new start, no revision
        return _behind(stage, latest, reviews)
    if stale:  # the executor ran since: its work needs the reviewer again
        return {**_finished(stage, latest), "state": "pending", "action": "start", "who": None,
                "note": qa.get("hold") or ""}
    if latest["detail"]["outcome"] == "approved":
        return {**_finished(stage, latest), "state": "done",
                "first_at": _first_done(reviews, lambda e: e["detail"]["outcome"] == "approved")}
    if latest["detail"]["outcome"] == "changes_requested":
        return {**_finished(stage, latest), "state": "pending", "who": None}  # the executor's revision comes first
    return _failed(stage, latest)


def _step_time(value) -> datetime | None:
    """A landing step's ``at``: ``core.landing`` stores it as an ISO string. Every stage time is an aware datetime (the
    resolution stage's place compares them), so it is parsed; a time it can't place is None, never guessed."""
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else None
    try:
        at = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return at.astimezone(dt_timezone.utc) if at.tzinfo is not None else None


def _merge_time(landing: dict, prs: list[dict]) -> datetime | None:
    """When a landing merged ``prs``: its last ok ``merge`` step naming one of them (``<slug>#<n>``), else its last ok
    merge step, else when it finished."""
    d = landing["detail"]
    merges = [(s, _step_time(s.get("at"))) for s in d["steps"] if s["step"] == "merge" and s["ok"]]
    merges = [(s, at) for s, at in merges if at is not None]
    named = [(s, at) for s, at in merges if any(f"{p['slug']}#{p['number']}" in s["detail"] for p in prs)]
    for found in (named, merges):
        if found:
            return found[-1][1]
    return d["finished"] or landing["at"]


def _merged_stage(stage: dict, landings: list[dict], want: set[str], exclude: set[str], outside) -> dict:
    """A merge stage the machine reads as done: the landing that merged its PRs (``want``; unknown, any it merged but
    ``exclude``), else merged outside the app."""
    def ours(urls):
        return [u for u in urls if u in want] if want else [u for u in urls if u not in exclude]

    landing = next((e for e in reversed(landings) if ours(e["detail"]["merged"])), None)
    if landing is None:  # no landing of the app's merged it: by hand on GitHub, or a session's own gh (JSW-44)
        return {**stage, "state": "done", "at": outside, "reason": "outside", "first_at": outside}
    prs = _prs(ours(landing["detail"]["merged"]))
    at = _merge_time(landing, prs)
    return {**stage, "state": "done", "at": at, "who": landing["who"], "landing": landing["detail"]["landing"],
            "prs": prs, "first_at": at}


def _merge_pending(stage: dict, landing: dict | None, ready: bool) -> dict:
    """A merge stage the machine doesn't read as done yet: a landing at it, its failure, or the user's Merge."""
    if landing is not None and landing["detail"]["status"] in LIVE:
        return {**stage, "state": "live", "doing": "landing", "at": landing["detail"]["started"] or landing["at"],
                "landing": landing["detail"]["landing"], "who": landing["who"]}
    if not ready:
        return {**stage, "state": "pending"}
    if landing is not None and landing["detail"]["status"] == "failed":
        return {**stage, "state": "failed", "action": "merge", "landing": landing["detail"]["landing"],
                "note": landing["detail"]["error"], "at": landing["detail"]["finished"]}
    return {**stage, "state": "pending", "action": "merge"}


def _landing_review(runs: list[dict], phase: str, asks: dict[int, int]) -> dict:
    stage = _stage("landing_review", count=len(runs))
    latest = runs[-1] if runs else None
    if latest is not None and latest["detail"]["status"] in LIVE:
        return _live(stage, latest, asks)
    approved = latest is not None and latest["detail"]["outcome"] == "approved"
    if phase == "merged" or (phase == "last" and approved):
        if latest is None:
            return {**stage, "state": "unknown", "reason": "not_recorded"}
        return {**_finished(stage, latest), "state": "done",
                "first_at": _first_done(runs, lambda e: e["detail"]["outcome"] == "approved")}
    stage = _finished(stage, latest) if latest is not None else stage
    return {**stage, "state": "pending", "who": None}


def _resolution(entries: list[dict], instance: Instance | None, asks: dict[int, int], runs: dict[int, dict]) -> dict | None:
    """The merge-conflict pause, while it is open (the machine's ``conflict``, or a resolution not approved yet), and once
    there was one, as done. ``None`` when the issue was never paused."""
    resolutions = [e for e in entries if e["kind"] == "resolution"]
    why = landing_paused(instance) if instance is not None and not instance.retired else ""
    if not resolutions and not why:
        return None
    # When it began: its first resolution (the pause's own entry moves with each machine read), else the pause now.
    times = [e["at"] for e in resolutions] or [e["at"] for e in entries if e["kind"] == "paused"]
    started = min(times) if times else None
    stage = _stage("resolution", count=len(resolutions), first_at=started)
    latest = resolutions[-1] if resolutions else None
    d = latest["detail"] if latest is not None else {}
    run_id = d.get("review_run") or d.get("resolver_run")
    run = runs.get(run_id) if run_id else None
    if run is not None:
        stage["run"] = _run_ref(run)
    if not why:
        return {**stage, "state": "done", "at": d.get("finished") or latest["at"], "who": latest["who"]}
    # Open: the issue is paused, nothing reviews, lands or merges before its resolution review approves.
    stage.update(state="now", note=why, at=started)
    if run is not None and run["detail"]["status"] in LIVE:
        live = _live(dict(stage), run, asks)
        return {**live, "state": "now"}
    if latest is not None and d["status"] == "resolving" and d.get("screen"):
        return {**stage, "doing": "screen", "action": "resolve"}  # the user's merge screen is open
    return {**stage, "action": "resolve", "tone": "failed" if d.get("status") == "failed" else "",
            "note": d.get("error") or why}


def _done(statuses: list[dict], done: bool) -> dict:
    stage = _stage("done")
    if done:
        at = next((e["at"] for e in reversed(statuses) if e["detail"].get("done")), None)
        return {**stage, "state": "done", "at": at, "first_at": at}
    return {**stage, "state": "pending", "action": "done"}


def _pending_asks(entries: list[dict]) -> dict[int, int]:
    """Each running hub run's first pending card: the one the now stage names."""
    running = [e["detail"]["run"] for e in entries if e["kind"] == "run" and e["station"] == timeline.HUB
               and e["detail"]["status"] == "running"]
    found: dict[int, int] = {}
    for run_id, ask_id in (RunAsk.objects.filter(setup_run_id__in=running, status="pending").order_by("pk")
                           .values_list("setup_run_id", "pk")):
        found.setdefault(run_id, ask_id)
    return found


def stages(project: Project, key: str, *, instances: list[Instance], done: bool, qa: dict) -> list[dict]:
    """The issue's stages, in order (the module's table): each with its state, its latest run, landing or PRs, and,
    for the now stage, what is going or what the user does."""
    every = timeline.entries(project, key)
    runs = [e for e in every if e["kind"] == "run" and key in e["issue_keys"]]
    roles: dict[str, list[dict]] = {}
    for entry in runs:
        roles.setdefault(entry["detail"]["role"], []).append(entry)
    hub_runs = {e["detail"]["run"]: e for e in runs if e["station"] == timeline.HUB}
    asks = _pending_asks(every)
    # A converted issue (JSW-123): the convert run that made it did the executor's part too (the module's docstring).
    made = [e for e in roles.get("plan", []) if e["detail"]["kind"] == "convert" and e["detail"]["status"] == "done"]
    builds = _standing(sorted([*made, *roles.get("build", [])], key=lambda e: e["at"]))
    reviews = _standing(roles.get("review", []))
    checks = _standing(roles.get("qa", []))
    landing_reviews = roles.get("landing_review", [])
    landings = [e for e in every if e["kind"] == "landing"]
    latest_landing = landings[-1] if landings else None

    # The machine as last read for the issue, once read after its latest executor run; the live instance (else its
    # newest) for the pause and merged outside the app.
    instance = next((i for i in instances if not i.retired), instances[0] if instances else None)
    answer = MachineAnswer.objects.filter(project=project, issue_key=key).first() if instance is not None else None
    phase = ""
    if answer is not None and answer.read_at is not None and (not builds or answer.read_at > builds[-1]["at"]):
        phase = _phase(answer)
    if phase != "merged" and instance is not None and landed(project, key) is not None:
        phase = "merged"  # the landing merged the set, and the read after it failed
    outside = instance.merged_outside_at if instance is not None and phase == "merged" else None

    later = bool(builds or reviews or landings or phase)
    # The machine past review: the PRs merged, so a stage before the merge with no run the app recorded happened outside
    # it (or not at all); it is not recorded, never still to come.
    past = phase in PAST_REVIEW
    executor = _executor(builds, reviews, asks, bool(reviews or landings or past), past)
    reviewer = _reviewer(reviews, builds, qa, asks, past)
    found = [
        _planned(roles.get("plan", []), asks),
        _approved([e for e in every if e["kind"] == "approved"], later, converted=bool(made)),
        executor,
        _qa(checks, qa, executor, asks, past),
        reviewer,
    ]
    member_urls = {p["url"] for p in executor["prs"]}
    review_ready = reviewer["state"] == "done"
    if project.members:
        members = _stage("member_prs", prs=executor["prs"])
        if phase in PAST_REVIEW:
            members = _merged_stage(members, landings, member_urls, set(), outside)
        else:
            members = _merge_pending(members, latest_landing, review_ready)
        landing_pr_urls = [p for p in _run_prs(landing_reviews) if p["url"] not in member_urls]
        review = _landing_review(landing_reviews, phase, asks)
        if review["state"] == "pending" and phase in ("landing", "last"):
            review = _merge_pending(review, latest_landing, True)  # the landing runs the reviewer, then merges
        pr = _stage("landing_pr", prs=landing_pr_urls)
        if phase == "merged":
            pr = _merged_stage(pr, landings, {p["url"] for p in landing_pr_urls}, member_urls, outside)
            pr["prs"] = pr["prs"] or landing_pr_urls
        else:
            pr = _merge_pending(pr, latest_landing, review["state"] == "done")
        found += [members, review, pr]
    else:
        merged = _stage("pr_merged", prs=executor["prs"])
        if phase == "merged":
            merged = _merged_stage(merged, landings, member_urls, set(), outside)
        else:
            merged = _merge_pending(merged, latest_landing, review_ready)
        found.append(merged)
    found.append(_done([e for e in every if e["kind"] == "status"], done))

    resolution = _resolution(every, instance, asks, hub_runs)
    if resolution is not None:
        # At the point where it paused the flow: after the last stage done before the pause began.
        start = resolution["first_at"]
        at = 0
        for i, stage in enumerate(found):
            if stage["state"] == "done" and stage["first_at"] is not None and start is not None \
                    and stage["first_at"] <= start:
                at = i + 1
        found.insert(at, resolution)
    return _settle(found, done, paused=resolution is not None and resolution["state"] == "now")


def _settle(found: list[dict], done: bool, *, paused: bool) -> list[dict]:
    """Each stage's own reading becomes its place in the flow: a live one is now; with nothing live and no pause, the
    first one waiting is now (with its action; ``tone`` ``failed`` when its latest try failed), the rest still to come.
    Jira's Done leaves nothing to do: a stage it passed that the app never recorded is unknown."""
    now_given = paused or any(s["state"] == "live" for s in found)
    for stage in found:
        state = stage.pop("state")
        stage.pop("first_at")
        if state == "live":
            state = "now"
        elif state in ("pending", "failed"):
            if done:
                state, stage["reason"] = "unknown", "not_recorded"
            elif not now_given:
                stage["tone"] = "failed" if state == "failed" else stage["tone"]
                state, now_given = "now", True
            else:
                state = "next"
        if state != "now":
            stage.update(action="", ask=None, doing="", stopped=None)
        if state in ("next", "unknown"):
            stage["tone"] = ""
        stage["state"] = state
    return found
