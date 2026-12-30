"""QA runs (JSW-51): the plugin's ``/jira-sdlc:jira-task-qa`` run headless with Claude in Chrome, between the executor
and the reviewer.

What to check and how is the plugin's (JSW-50): the executor writes a QA plan and names it in its report, the QA skill
follows it in a browser and ends on its marker. The app reads those lines, queues the run, keeps its outcome and
evidence, and holds the reviewer and an agent's merge on it when the project requires QA. The contract (the workspace
``AGENTS.md``):

| line | where | read here |
| -- | -- | -- |
| ``QA plan: <path from the worktree root>`` / ``QA: none, because <reason>`` / ``QA: owed, because <reason>`` | the executor's run report, a line of its own | ``plan_line`` |
| ``plan=``, ``issue=``, ``evidence=``, ``previous=``, ``since=`` | the QA run's note, one ``key=value`` a line (``issue=``: a story's QA run, the feature whose plan it follows, JSW-73) | ``note_for``, ``stories.qa_note``, ``setup_runs.prompt`` |
| ``QA PASSED <n>/<n>``, ``QA FAILED <f>/<n>: …``, ``QA INCOMPLETE <d>/<n>: …``, ``QA NOT NEEDED: …`` | the QA run's last line | ``marker_of`` |
| ``qa-report=<absolute path to report.md>`` | the reviewer run's note, when a report covers the head under review | ``report_line`` |

**When a QA run is queued** (``executor_ended``): an executor run (a new one or a revision, never resolve mode) ends
``done`` with a ``QA plan:`` line, the project's QA setting isn't off, and this station runs QA (``QaSetting``). It runs
in the same worktree, one run at a time there with the executor and the reviewer, and one QA run at a time on the
station (one browser: the ``jsw/browser`` tag in ``pipeline/dagster.yaml``). What the executor's end said is kept on its
run (``Run.qa``): ``queued`` (``run``), ``none`` (``reason``), ``no_plan`` (neither line, a ``QA: owed`` line, or a plan the app can't use),
``off`` (the project's setting), ``no_browser`` (``station``: an event, ``run.qa_skipped``, says why), ``refused``.

**The project's setting** is the ``qa`` grant (``core.grants``): off (no grant, or a deny: the default), ``reported``
(QA runs, nothing waits on it), ``required`` (the reviewer and an agent's merge wait for it), an issue's overriding the
project's either way. With ``required``, a reviewer run is refused until the latest QA result for the worktree's current
heads is ``qa_passed`` or ``qa_not_needed``, or the executor said ``QA: none`` for them (``review_refusal``); an agent's
merge checks the same against the heads its approval covers (``merge_refusal``). The human's Merge isn't held by it.

**Evidence** is the run's ``qa/`` folder (``evidence_dir``: the first run of its session's, so a resume or a follow-up
writes where the run began). ``evidence_files`` lists it and ``evidence_file`` serves one file of it: images and text
only, path-checked, never a file outside it.
"""

from __future__ import annotations

import re
from pathlib import Path

from django.db import transaction

from . import instance_guard
from .events import emit
from .models import Instance, QaSetting, Run

SCOPE = "qa"
MODES = ("reported", "required")  # a ``qa`` allow's value; a deny, or no grant, is off
LABELS = {"off": "QA off", "reported": "QA on (reported, not required)", "required": "QA required"}
PASSING = ("qa_passed", "qa_not_needed")
COMMAND = "/jira-sdlc:jira-task-qa"
# The executor's line (a line of its own; markdown around it aside: a list marker, bold, code).
PLAN_RE = re.compile(r"^QA plan: (?P<plan>\S+)$")
NONE_RE = re.compile(r"^QA: none, because (?P<reason>\S.*)$")
# JSW-114: a run that stopped before its plan (out of time, failing tests) says QA is still owed: never cleared.
OWED_RE = re.compile(r"^QA: owed, because (?P<reason>\S.*)$")
# Exactly the four markers. PASSED is every step (n/n); a near-miss (no count, a count that doesn't add up, FAILED
# with no reason) is no marker, never an outcome.
MARKER_RE = re.compile(r"^QA PASSED (?P<done>\d+)/(?P<n>\d+)$|^QA (?P<word>FAILED|INCOMPLETE) \d+/\d+: \S.*$"
                       r"|^QA NOT NEEDED: \S.*$")
OUTCOME_OF = {"PASSED": "qa_passed", "FAILED": "qa_failed", "INCOMPLETE": "qa_incomplete", "NOT NEEDED": "qa_not_needed"}
QA_TOOLS = ("mcp__claude-in-chrome__*",)  # added to a QA run's --allowedTools
QA_DISALLOWED = ("Edit",)  # QA never edits code
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
               ".webp": "image/webp"}
TEXT_TYPES = (".md", ".txt", ".log", ".json", ".jsonl", ".csv")
FILES_MAX = 500
TEXT_MAX = 400_000
REPORT = "report.md"


class QaRefused(ValueError):
    pass


# --- settings --------------------------------------------------------------------------------------------------------


def station_name() -> str:
    """This station's name, as the issue says "QA: no browser on <station>": ``JSW_STATION_NAME``, else the host's
    (``instance_guard.station_name``, the one an instance's banner and refusals name too, JSW-126)."""
    return instance_guard.station_name()


def station_setting() -> QaSetting:
    return QaSetting.objects.filter(pk=1).first() or QaSetting(pk=1)


def setting_payload() -> dict:
    row = station_setting()
    return {"enabled": row.enabled, "station": station_name(), "updated_by": row.updated_by,
            "updated": row.updated if row.pk and row.updated else None}


def set_station_setting(data: dict, *, by: str) -> dict:
    """``PUT qa-setting/`` (staff): ``{enabled}``. Its QA runs' profile is a team's (JSW-61, Settings → Teams)."""
    if not isinstance(data, dict):
        raise QaRefused("body must be an object")
    unknown = sorted(set(data) - {"enabled"})
    if unknown:
        raise QaRefused(f"unknown field(s): {', '.join(unknown)}"
                        + (" (a QA run's profile is its team's: Settings → Teams)" if "profile" in unknown else ""))
    if "enabled" in data and not isinstance(data["enabled"], bool):
        raise QaRefused("enabled must be true or false")
    with transaction.atomic():
        row, _ = QaSetting.objects.select_for_update().get_or_create(pk=1)
        changed = {}
        if "enabled" in data and data["enabled"] != row.enabled:
            row.enabled, changed["enabled"] = data["enabled"], data["enabled"]
        if changed:
            row.updated_by = by[:40]
            row.save()
            emit("qa.setting_set", row, {"by": by, "changed": changed, "station": station_name()})
    return setting_payload()


def mode(project, issue_key: str = "") -> tuple[str, object]:
    """The issue's QA setting (else the project's): ``off``, ``reported`` or ``required``, and the grant that says so."""
    from . import grants

    found = grants.resolve(project, SCOPE, issue_key)
    if found is None or not found.allow:
        return "off", found
    return (found.value if found.value in MODES else "reported"), found


# --- the executor's end ----------------------------------------------------------------------------------------------


def _bare(line: str) -> str:
    """A report's line without the markdown a model puts around it: a list marker, a quote, bold, code."""
    line = line.strip()
    line = re.sub(r"^(?:[-*+>]\s+|\d+[.)]\s+)", "", line)
    return line.strip("*_` ").strip()


def plan_line(text: str) -> tuple[str, str]:
    """``("plan", path)``, ``("none", reason)``, ``("owed", reason)`` or ``("", "")`` from an executor's report: its
    last such line. ``owed`` (JSW-114): the run stopped before writing its plan, so QA is still owed, never cleared.

    The plugin's contract: ``contract: qa-plan-line`` in jira-task-executor/SKILL.md, its cases in
    ``skills/_shared/contracts/qa-plan-line.txt`` (``core/tests/test_contracts.py``).
    """
    for raw in reversed((text or "").splitlines()):
        line = _bare(raw)
        if m := PLAN_RE.match(line):
            return "plan", m["plan"].strip("`")
        if m := NONE_RE.match(line):
            return "none", m["reason"].strip()
        if m := OWED_RE.match(line):
            return "owed", m["reason"].strip()
    return "", ""


def plan_refusal(worktree: str, plan: str) -> str:
    """Why ``plan`` (a path from the worktree root) can't be given to a QA run ("" when it can)."""
    if plan.startswith(("/", "~")) or ".." in Path(plan).parts:
        return f"the QA plan {plan} isn't a path inside the worktree"
    root = Path(worktree).resolve()
    path = (root / plan).resolve()
    if not path.is_relative_to(root):
        return f"the QA plan {plan} isn't a path inside the worktree"
    if not path.is_file():
        return f"the QA plan {plan} isn't in the worktree"
    return ""


def _keep(run: Run, state: dict, skipped: dict | None = None) -> None:
    """Keep what the executor's end said; ``skipped``: why a plan got no QA run (``run.qa_skipped``)."""
    with transaction.atomic():
        Run.objects.filter(pk=run.pk).update(qa=state)
        run.qa = state
        if skipped is not None:
            emit("run.qa_skipped", run, skipped)


def executor_ended(run: Run) -> Run | None:
    """An executor run ended: queue its QA run when its report names a plan, the setting is on and this station runs
    QA; keep on the run what its end said (``Run.qa``). Best effort: a refusal is kept, never raised."""
    from .resolutions import is_resolver
    from .setup_runs import RunRefused, queue_executor

    if run.kind != "executor" or run.status != "done" or is_resolver(run) or run.instance_id is None:
        return None
    instance = Instance.objects.select_related("project").filter(pk=run.instance_id).first()
    if instance is None:
        return None
    said, value = plan_line(run.report)
    key = run.issue_key
    if said == "none":
        _keep(run, {"state": "none", "reason": value[:500]})
        return None
    if said == "owed":  # no plan yet, and the executor said why: kept as no plan, which clears nothing
        _keep(run, {"state": "no_plan", "reason": f"QA owed: {value}"[:500]})
        return None
    if said == "":
        _keep(run, {"state": "no_plan", "reason": "the executor named no QA plan"})
        return None
    if why := plan_refusal(instance.worktree_path, value):
        _keep(run, {"state": "no_plan", "plan": value, "reason": why})
        return None
    setting, _ = mode(instance.project, key)
    if setting == "off":
        _keep(run, {"state": "off", "plan": value})
        return None
    if not station_setting().enabled:
        station = station_name()
        _keep(run, {"state": "no_browser", "plan": value, "station": station},
              {"key": key, "plan": value, "station": station, "reason": "no_browser",
               "detail": f"QA: no browser on {station} (Settings → QA: this station doesn't run QA)"})
        return None
    try:
        # JSW-111: on its executor's behalf, so the session that ran it watches its QA too.
        qa_run = queue_executor(instance, by=f"run {run.pk}", kind="qa", note=note_for(instance, plan=value),
                                agent=run.agent_session)
    except RunRefused as exc:
        _keep(run, {"state": "refused", "plan": value, "reason": str(exc)[:500]},
              {"key": key, "plan": value, "reason": "refused", "detail": str(exc)[:500]})
        return None
    _keep(run, {"state": "queued", "plan": value, "run": qa_run.pk})
    return qa_run


def latest_executor(instance: Instance) -> Run | None:
    """The worktree's latest executor run that isn't resolve mode."""
    from .resolutions import is_resolver

    for run in instance.own_runs().filter(kind="executor").order_by("-created", "-pk")[:20]:
        if not is_resolver(run):
            return run
    return None


def note_for(instance: Instance, *, plan: str = "") -> str:
    """A QA run's note (``evidence=`` is added to its prompt, from its own folder): ``plan=`` (else the latest
    executor's), and for a rerun ``previous=`` and ``since=``: the previous QA run's evidence and the head it checked."""
    found = ""
    if not plan:
        from .stories import is_story, next_qa, qa_note

        if is_story(instance.project, instance.issue_key):  # the round's plan the machine names (JSW-73, JSW-92)
            found = next_qa(instance, again=True) or ""
            if found == "findings":
                return qa_note(instance, found)  # the open findings: no plan file, no previous evidence
            plan = qa_note(instance, found).splitlines()[0][len("plan="):] if found else ""
        else:
            latest = latest_executor(instance)
            plan = (latest.qa or {}).get("plan", "") if latest is not None else ""
    lines = [f"plan={plan}"] if plan else []
    if found:
        lines.append(f"issue={found}")
    done = instance.own_runs().filter(kind="qa", status="done").exclude(heads={}).order_by("-created", "-pk")
    if found:  # a story's: the previous run of the same feature's plan
        from .stories import plan_of

        previous = next((r for r in done[:50] if plan_of(r) == found), None)
    else:
        previous = done.first()
    if previous is not None and (evidence_dir(previous) / REPORT).is_file():
        since = previous.heads.get(plan_repo(plan, previous.heads))
        if since:
            lines += [f"previous={evidence_dir(previous)}", f"since={since}"]
    return "\n".join(lines)


def plan_repo(plan: str, heads: dict) -> str:
    """The repo a plan's path is in: the member it starts with (``jira-sdlc-web/docs/qa/…``), else the root (``.``)."""
    members = sorted((repo for repo in heads if repo != "."), key=len, reverse=True)
    return next((repo for repo in members if plan.startswith(f"{repo}/")), ".")


# --- the QA run's end ------------------------------------------------------------------------------------------------


def marker_of(text: str) -> tuple[str, str]:
    """``(marker line, outcome)`` from a QA run's final text: its last non-empty line; empty when it isn't a marker.

    The plugin's contract: ``contract: qa-markers`` in jira-task-qa/SKILL.md and _shared/qa-plan.md, its
    cases in ``skills/_shared/contracts/qa-markers.txt`` (``core/tests/test_contracts.py``).
    """
    for raw in reversed([ln.strip() for ln in (text or "").splitlines() if ln.strip()]):
        line = raw.strip("`*").strip()
        m = MARKER_RE.match(line)
        if m is None:
            break
        if m["n"] is not None:  # PASSED: every step
            return (line, "qa_passed") if m["done"] == m["n"] and int(m["n"]) > 0 else ("", "")
        word = m["word"] or "NOT NEEDED"
        return line, OUTCOME_OF[word]
    return "", ""


def chain_root(run: Run) -> Run:
    """The first run of ``run``'s session (a revision resumes its run's session, and writes where it began)."""
    seen = {run.pk}
    while run.revises_id is not None and run.revises_id not in seen:
        seen.add(run.revises_id)
        run = Run.objects.filter(pk=run.revises_id).first() or run
    return run


def evidence_dir(run: Run) -> Path:
    from .setup_runs import run_dir

    return run_dir(chain_root(run)) / "qa"


def ended(run: Run, text: str) -> None:
    """A QA run ended with a marker: its report is ``<evidence>/report.md`` too (the skill writes it; a run that
    didn't gets its final text there, so the reviewer's ``qa-report=`` always names a file)."""
    folder = evidence_dir(run)
    report = folder / REPORT
    if text and not report.exists():
        try:
            folder.mkdir(parents=True, exist_ok=True)
            report.write_text(text, encoding="utf-8")
        except OSError:
            pass


# --- the hold on the reviewer and on an agent's merge ----------------------------------------------------------------


def covers(checked: dict, heads: dict) -> bool:
    """``checked`` (a run's ``heads``) is the same code as ``heads``: every repo of ``heads`` at the same commit."""
    return bool(checked) and bool(heads) and all(checked.get(repo) == sha for repo, sha in heads.items())


def _short(heads: dict) -> str:
    return ", ".join(f"{'the root' if repo == '.' else repo} {sha[:7]}" for repo, sha in sorted(heads.items())) or "?"


def clearance(instance: Instance, heads: dict) -> str:
    """Why QA doesn't clear ``heads`` ("" when it does): the latest QA result for them is ``qa_passed`` or
    ``qa_not_needed``, or the executor said ``QA: none`` for them."""
    from .setup_runs import LIVE

    from .stories import story_clearance

    if (story := story_clearance(instance, heads)) is not None:  # a story's worktree: each feature's plan (JSW-73)
        return story
    if not heads:
        return "the branch's heads can't be read, so no QA result can be matched to them"
    runs = instance.own_runs().filter(kind="qa").order_by("-created", "-pk")
    matched = next((r for r in runs.filter(status="done")[:20] if covers(r.heads, heads)), None)
    if matched is not None and matched.outcome in PASSING:
        return ""
    executor = latest_executor(instance)
    said = (executor.qa or {}) if executor is not None else {}
    if said.get("state") == "none" and covers(executor.heads, heads):
        return ""
    if (live := runs.filter(status__in=LIVE).first()) is not None:
        return f"a QA run is {live.status} (run {live.pk}): wait for its result"
    if matched is not None:
        return f"the QA result for {_short(heads)} is {matched.marker or matched.outcome or 'no marker'} (run {matched.pk})"
    if (latest := runs.first()) is not None and latest.status == "done":
        return (f"the latest QA run (run {latest.pk}, {latest.marker or latest.outcome or 'no marker'}) checked "
                f"{_short(latest.heads)}, not {_short(heads)}: run QA again")
    if latest is not None:
        return f"the latest QA run (run {latest.pk}) is {latest.status}{f': {latest.error[:200]}' if latest.error else ''}"
    state = said.get("state", "")
    if state == "no_browser":
        return f"QA: no browser on {said.get('station') or station_name()}"
    if state == "no_plan":
        return said.get("reason") or "the executor named no QA plan"
    if state == "none":
        return f"the executor's QA: none was for other code than {_short(heads)}"
    if state == "off":
        return "no QA run was queued: QA was off when the executor ended. Run QA"
    if state == "refused":
        return f"the QA run wasn't queued: {said.get('reason', '')}"
    return f"no QA result for {_short(heads)}"


def review_refusal(instance: Instance) -> str:
    """Why a reviewer run can't be queued under ``QA required`` ("" when it can, or QA isn't required): QA must clear
    the worktree's current heads (``origin/<branch>`` as last fetched)."""
    from .landing import branch_heads

    setting, _ = mode(instance.project, instance.issue_key)
    if setting != "required":
        return ""
    heads = branch_heads(instance.worktree_path, instance.branch) if instance.branch else {}
    if why := clearance(instance, heads):
        return f"QA required for {instance.issue_key}: {why}"
    return ""


def moved_refusal(instance: Instance, before: Run) -> str:
    """Why a QA run doesn't go on from ``before`` ("" when it may): the code moved since that one looked at it. Its verdict is
    kept for the code at its end, so it would let code through that only its last steps had seen (JSW-177)."""
    from .landing import branch_heads

    heads = branch_heads(instance.worktree_path, instance.branch) if instance.branch else {}
    if not before.heads or not heads or covers(before.heads, heads):
        return ""
    return (f"the code of {instance.issue_key} moved since QA run {before.pk} looked at it ({_short(before.heads)} then, "
            f"{_short(heads)} now): start a new QA run")


def merge_refusal(instance: Instance, review: Run | None) -> str:
    """Why an agent's merge can't go on under ``QA required`` ("" when it can): QA must clear the heads the approval
    covers (``review.heads``)."""
    setting, _ = mode(instance.project, instance.issue_key)
    if setting != "required":
        return ""
    heads = (review.heads or {}) if review is not None else {}
    if not heads:
        return f"QA required for {instance.issue_key}: the approval kept no heads, so no QA result can be matched to it"
    if why := clearance(instance, heads):
        return f"QA required for {instance.issue_key}: {why}"
    return ""


def report_line(instance: Instance) -> str:
    """``qa-report=<path>`` for a reviewer run's note when a QA report covers the worktree's current heads, else "".

    The plugin's contract: ``contract: reviewer-note`` in jira-task-reviewer/SKILL.md, its cases in
    ``skills/_shared/contracts/reviewer-note.txt`` (``core/tests/test_contracts.py``).
    """
    from .landing import branch_heads

    heads = branch_heads(instance.worktree_path, instance.branch) if instance.branch else {}
    if not heads:
        return ""
    for run in instance.own_runs().filter(kind="qa", status="done").exclude(outcome="").order_by("-created", "-pk")[:20]:
        if covers(run.heads, heads):
            report = evidence_dir(run) / REPORT
            return f"qa-report={report}" if report.is_file() else ""
    return ""


# --- what the issue view shows ---------------------------------------------------------------------------------------


def _brief(run: Run | None) -> dict | None:
    if run is None:
        return None
    return {"id": run.pk, "status": run.status, "outcome": run.outcome, "marker": run.marker, "created": run.created,
            "finished": run.finished, "heads": run.heads or {}, "error": run.error[:300]}


def issue_state(project, key: str, shown: Instance | None) -> dict:
    """The issue's QA: its setting, the latest QA run, what the latest executor's end said, and which of the two is
    the current word (``current``: ``run``, or the executor's ``state``; "" when nothing is known). With an instance
    shown and QA required, ``hold``: why a reviewer run would be refused now ("" = it wouldn't)."""
    from .resolutions import is_resolver

    setting, grant = mode(project, key)
    runs = project.runs.filter(issue_key=key)
    latest = runs.filter(kind="qa").order_by("-created", "-pk").first()
    executor = next((r for r in runs.filter(kind="executor").order_by("-created", "-pk")[:20] if not is_resolver(r)),
                    None)
    said = (executor.qa or {}) if executor is not None else {}
    if latest is not None and (executor is None or latest.created >= (executor.finished or executor.created)):
        current = "run"
    else:
        current = said.get("state", "")
    hold = None
    if shown is not None and not shown.retired and setting == "required":
        hold = review_refusal(shown)
    return {"mode": setting, "from": grant.level if grant is not None and grant.allow else "", "current": current,
            "executor": {**said, "id": executor.pk} if executor is not None and said else None,
            "run": _brief(latest), "station": station_name(), "station_enabled": station_setting().enabled,
            "hold": hold}


# --- evidence --------------------------------------------------------------------------------------------------------


def _kind_of(name: str) -> str:
    suffix = Path(name).suffix.lower()
    return "image" if suffix in IMAGE_TYPES else "text" if suffix in TEXT_TYPES else ""


def evidence_files(run: Run) -> dict:
    """``GET runs/<id>/qa/``: the files of a QA run's ``qa/`` folder that the app serves (images and text, nothing
    else), their kind and size, and its report's text."""
    if run.kind != "qa":
        raise QaRefused(f"run {run.pk} isn't a QA run")
    folder = evidence_dir(run)
    root = folder.resolve() if folder.is_dir() else None
    files = []
    if root is not None:
        for path in sorted(folder.rglob("*")):
            if len(files) >= FILES_MAX:
                break
            if path.is_symlink() or not path.is_file():
                continue
            name = path.relative_to(folder).as_posix()
            if (kind := _kind_of(name)) and path.resolve().is_relative_to(root):
                stat = path.stat()
                files.append({"name": name, "kind": kind, "size": stat.st_size, "gif": name.lower().endswith(".gif")})
    report = folder / REPORT
    text = report.read_text(encoding="utf-8", errors="replace")[:TEXT_MAX] if report.is_file() else None
    return {"run": run.pk, "folder": str(folder), "files": files, "report": text, "outcome": run.outcome,
            "marker": run.marker}


def evidence_file(run: Run, name: str) -> tuple[Path, str]:
    """One file of a QA run's ``qa/`` folder, ``(path, content type)``, or ``QaRefused`` (as a 404): a path outside the
    folder, a link, a file that isn't an image or text."""
    if run.kind != "qa":
        raise QaRefused(f"run {run.pk} isn't a QA run")
    parts = Path(name or "").parts
    if not name or name.startswith(("/", "\\")) or ".." in parts or "\x00" in name:
        raise QaRefused("no such evidence file")
    folder = evidence_dir(run)
    path = folder / name
    if not folder.is_dir() or path.is_symlink() or not path.is_file():
        raise QaRefused("no such evidence file")
    if not path.resolve().is_relative_to(folder.resolve()):
        raise QaRefused("no such evidence file")
    kind = _kind_of(name)
    if kind == "image":
        return path, IMAGE_TYPES[path.suffix.lower()]
    if kind == "text":  # never served as HTML: plain text, whatever it holds
        return path, "text/plain; charset=utf-8"
    raise QaRefused("only images and text are served")

