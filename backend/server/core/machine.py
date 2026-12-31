"""The plugin's story machine, as the app reads it (JSW-86: the plugin's ``stories-spec.md`` §17, step 2).

``repos.sh next <KEY>`` prints one issue's state and its next action, for every kind of issue (a single issue, a
story's feature, a story); ``repos.sh story <STORY>`` prints a story with its features, what it waits for and its
open findings. States and actions are fields, never prose to interpret: the plugin decides, the app reads. Nothing in
the app calls them yet; step 5 of the build moves the app's own story rules (``core/stories.py``, ``core/landing.py``)
onto them. Until then these parsers are what the contract test holds the plugin to.

The plugin's contracts: ``contract: repos-next`` and ``contract: repos-story`` in repos.sh, their cases in
``skills/_shared/contracts/repos-next.txt`` and ``repos-story.txt`` (``core/tests/test_contracts.py``).

**The records** (JSW-87, step 3a): a verdict the machine gates on is a GitHub commit status a script posts on the exact
commit (``jsw/review``: ``repos.sh record review``); the lander's (JSW-88, step 3b) is ``jsw/land`` on its commit; a
story's QA round (JSW-90, step 3d) is ``jsw/qa`` on each head of the story (``repos.sh record qa``), the user's QA
override included. ``parse_record`` is the validity rule both members apply, the machine in ``machine/facts.jq``
(``review_of``, ``qa_of``) and the app in ``core/records.py``; its cases are ``record-review.txt``, ``record-land.txt``
and ``record-qa.txt``. A story's findings are comments on it, read by their first line (``parse_finding``,
``story-findings.txt``); ``parse_story`` lists the open ones.
"""

import logging
import re

from django.conf import settings
from django.db import transaction
from django.utils import timezone

log = logging.getLogger(__name__)

# Layer 1 (a branch), the feature's blocked, and layer 2 (a story, until its QA gate is passed).
BRANCH_STATES = {"ready", "in-progress", "in-review", "approved", "merging", "landing", "merged", "conflict",
                 "stopped", "unknown", "blocked"}
STORY_STATES = {"planned", "collecting", "refresh", "qa", "failed", "stopped", "unknown"}
ACTIONS = {"cut", "execute", "review", "merge", "land", "resolve", "refresh", "qa", "confirm-fixes", "decide", "retry",
           "-"}
WHO = {"script", "model", "user", "-"}
FEATURE_KINDS = {"feature", "refresh", "fixes"}
REPO_COLUMNS = ("repo", "slug", "pr", "state", "base", "head", "review", "ci")
FEATURE_COLUMNS = ("key", "kind", "state", "action", "who", "code", "by", "reason")


def _list(value: str) -> list[str]:
    """A comma-separated field: ``-`` is none."""
    return [] if value in ("", "-") else value.split(",")


def _split(out: str, columns: tuple[str, ...]) -> tuple[dict[str, list[str]], list[dict]]:
    """key=value lines (every value of a key, in order), then the TSV rows after the header naming ``columns``."""
    fields: dict[str, list[str]] = {}
    rows: list[dict] = []
    header = "\t".join(columns)
    in_rows = False
    for line in out.splitlines():
        if line == header:
            in_rows = True
            continue
        if in_rows:
            cells = line.split("\t")
            if len(cells) == len(columns):
                rows.append(dict(zip(columns, cells)))
            continue
        key, sep, value = line.partition("=")
        if sep and key and " " not in key:
            fields.setdefault(key, []).append(value)
    return fields, rows


def parse_next(out: str) -> dict:
    """``repos.sh next <KEY> --role <role>``'s output.

    The key=value fields (``key``, ``kind``, ``story``, ``branch``, ``base``, ``state``, ``action``, ``who``,
    ``code``, ``from``, ``refresh``, ``behind``, ``notice``, ``reason``) as given, ``-`` included, except
    ``blocked_by``, a list; then ``repos``: one dict per repo row (``repo slug pr state base head review ci``). ``pr``
    is an int, or None for ``-``. ``checks``: what the ci column can't say of an open PR's checks (JSW-178), ``{slug, pr,
    why, workflows}`` each: ``after-land`` (judged after the land), ``unstarted`` (no run on the head yet) or ``untold``
    (GitHub can't tell yet). ``error`` is set instead when it refused (exit 1): no such issue, or a sub-task
    whose parent isn't a Story. A line this can't read is left out rather than guessed at.
    """
    fields, rows = _split(out, REPO_COLUMNS)
    one = {k: v[0] for k, v in fields.items()}
    result = {k: one.get(k, "") for k in ("key", "kind", "story", "branch", "base", "state", "action", "who", "code",
                                          "from", "refresh", "behind", "notice", "reason", "error")}
    result["blocked_by"] = _list(one.get("blocked_by", ""))
    result["repos"] = [{**r, "pr": int(r["pr"]) if r["pr"].isdigit() else None} for r in rows]
    result["checks"] = []
    for line in fields.get("checks", []):
        ref, why, *workflows = line.split(" ") if " " in line else (line, "")
        slug, _, n = ref.rpartition("#")
        if slug and n.isdigit() and why and workflows:
            result["checks"].append({"slug": slug, "pr": int(n), "why": why, "workflows": workflows})
    return result


def checks_named(answer: dict, row: dict, why: str) -> list[str]:
    """The workflows ``answer`` (:func:`parse_next`'s) names for ``row``'s PR under ``why`` (``after-land``,
    ``unstarted``, ``untold``)."""
    return [w for c in answer.get("checks") or [] if (c["slug"], c["pr"], c["why"]) == (row["slug"], row["pr"], why)
            for w in c["workflows"]]


def parse_story(out: str) -> dict:
    """``repos.sh story <STORY> --role <role>``'s output.

    ``story``, ``branch`` (``""`` for ``-``), ``state``, ``action``, ``who``, ``code``, ``qa`` as given; ``round``,
    ``rounds`` and ``findings`` (how many are open) as ints; ``waiting``: ``{key, reason}`` per feature the story
    waits on that no rule will move; ``open_findings``: ``{id, first}`` per open finding (the comment's id and its
    first line), oldest first; ``features``: one dict per feature row, in dependency order, ``by`` a list. ``error``
    is set instead when the key isn't a Story with sub-tasks (exit 1). JSW-92, the story's QA as fields (never its
    reason): ``qa_result``, the ``jsw/qa`` result on the story's heads now (``passed``, ``failed``, ``incomplete``,
    ``invalid``, ``""`` for ``-``); ``plans``: ``{plan, result}`` per plan of its round, in order (``plan`` a feature's
    key or ``findings``; ``result`` what its run recorded on these heads, ``""`` while none has: the plans left).
    ``hold``: the project's landing lock held for this story (JST_STORY_QA_ON_REFRESH=hold), ``{state, since}``:
    ``state`` ``held`` or ``expired`` (past JST_QA_HOLD_TTL: other landings no longer wait, the user's release-hold
    still releases it), ``since`` its start as given (UTC ISO 8601, ``""`` when the lock doesn't say); ``None`` for
    ``-`` (free, or another story's or a landing's).
    """
    fields, rows = _split(out, FEATURE_COLUMNS)
    one = {k: v[0] for k, v in fields.items()}

    def number(key: str) -> int:
        value = one.get(key, "")
        return int(value) if value.isdigit() else 0

    def pair(line: str, a: str, b: str) -> dict:
        first, _, rest = line.partition(" ")
        return {a: first, b: rest}

    return {
        **{k: one.get(k, "") for k in ("story", "state", "action", "who", "code", "qa", "error")},
        "branch": "" if one.get("branch", "-") == "-" else one["branch"],
        "round": number("round"), "rounds": number("rounds"), "findings": number("findings"),
        "waiting": [pair(v, "key", "reason") for v in fields.get("waiting", [])],
        "open_findings": [pair(v, "id", "first") for v in fields.get("finding", [])],
        "qa_result": "" if one.get("qa_result", "-") == "-" else one["qa_result"],
        "plans": [{"plan": p["plan"], "result": "" if p["result"] in ("", "-") else p["result"]}
                  for p in (pair(v, "plan", "result") for v in fields.get("plan", []))],
        "hold": _hold(one.get("hold", "-")),
        "features": [{**r, "by": _list(r["by"])} for r in rows],
    }


def _hold(value: str) -> dict | None:
    state, _, since = value.partition(" ")
    if state not in ("held", "expired"):
        return None
    return {"state": state, "since": "" if since in ("", "-") else since}


REVIEW_CONTEXT = "jsw/review"
# contract: record-review — v1 <verdict> · reviewer · run <app:<id> | session:<id>>[ · kept over a clean refresh of …]
REVIEW_RE = re.compile(r"^v1 (approved|changes requested) · reviewer · run (app:[0-9]+|session:[0-9a-f-]{36})"
                       r"( · kept over a clean refresh of [0-9a-f]{12})?$")
RECORD_STATES = {"approved": "success", "changes requested": "failure"}


LAND_CONTEXT = "jsw/land"
# contract: record-land — v1 landed · <KEY> · <the members it moved, space-separated>
LAND_RE = re.compile(r"^v1 landed · [A-Z][A-Z0-9]*-[0-9]+ · [^ ·]+( [^ ·]+)*$")


QA_CONTEXT = "jsw/qa"
# contract: record-qa — v1 <passed|failed|incomplete> · round <n> · run <app:<id> | session:<id>>[ · kept over a clean
# refresh of <sha12>], or the user's override: v1 passed · round <n> · override by the user: <reason>
QA_RE = re.compile(r"^v1 (passed|failed|incomplete) · round [0-9]+ · (?:run (app:[0-9]+|session:[0-9a-f-]{36})"
                   r"( · kept over a clean refresh of [0-9a-f]{12})?|(override by the user: .+))$")
QA_STATES = {"passed": "success", "failed": "failure", "incomplete": "error"}


def parse_record(status: dict, bot: str) -> str:
    """A record the machine posts, as the validity rules read it (the plugin's stories-spec.md §10): a ``jsw/review``
    commit status (``context``, ``state``, ``description``, ``creator``: the poster's login) reads ``approved``,
    ``changes-requested`` or ``invalid``; a ``jsw/land`` one (JSW-88: the lander's, on its commit) ``landed`` or
    ``invalid``; a ``jsw/qa`` one (JSW-90: a story's QA round) ``passed``, ``failed``, ``incomplete``, ``override`` (the
    user's "Land without passing QA") or ``invalid``. ``invalid`` is a look-alike: another context, an unknown version or
    shape, a state that disagrees with its text, or posted by any account but ``bot`` (the project's PAT account, which
    every role shares). States are GitHub's, either case. A QA record kept over a clean refresh reads as the record it
    keeps: whether that refresh still verifies is the machine's to say (``repos.sh story``), not this rule's.

    The plugin's contracts: ``contract: record-review``, ``contract: record-land`` and ``contract: record-qa`` in
    repos.sh, their cases in ``skills/_shared/contracts/record-review.txt``, ``record-land.txt`` and ``record-qa.txt``
    (``core/tests/test_contracts.py``).
    """
    if status.get("context") == LAND_CONTEXT:
        ok = (bot and status.get("creator") == bot and str(status.get("state") or "").lower() == "success"
              and LAND_RE.match(str(status.get("description") or "")))
        return "landed" if ok else "invalid"
    if status.get("context") == QA_CONTEXT:
        m = QA_RE.match(str(status.get("description") or ""))
        if (not bot or status.get("creator") != bot or m is None
                or str(status.get("state") or "").lower() != QA_STATES[m.group(1)]):
            return "invalid"
        return "override" if m.group(4) else m.group(1)
    m = REVIEW_RE.match(str(status.get("description") or ""))
    if (status.get("context") != REVIEW_CONTEXT or not bot or status.get("creator") != bot or m is None
            or str(status.get("state") or "").lower() != RECORD_STATES[m.group(1)]):
        return "invalid"
    return "approved" if m.group(1) == "approved" else "changes-requested"


def record_run(description: str) -> tuple[str, str] | None:
    """The run a record names: ``("app", "<run id>")`` (a run the app started) or ``("session", "<session id>")``
    (headless); None when it names none (a QA override names the user, no run)."""
    m = REVIEW_RE.match(description or "")
    run = m.group(2) if m else None
    if m is None:
        q = QA_RE.match(description or "")
        run = q.group(2) if q else None
    if run is None:
        return None
    kind, _, ident = run.partition(":")
    return kind, ident


# contract: story-findings — a story comment's first line: a finding, a dismissal of one, or findings taken into a
# fixes feature
FINDING_RE = re.compile(r"^Finding: (\S.*)$")
DISMISSED_RE = re.compile(r"^Finding dismissed: ([0-9]+)(?: · (.+)| (.+))?$")
TAKEN_RE = re.compile(r"^Findings taken: ([0-9]+(?:,[0-9]+)*) · into ([A-Za-z][A-Za-z0-9]*-[0-9]+)(?: .+)?$")


def parse_finding(first: str) -> dict | None:
    """A story comment's first line, as the plugin's story machine reads it (stories-spec.md §9, JSW-90):
    ``{"kind": "finding", "text"}`` (a problem a run recorded outside its own feature; the comment's id is the
    finding's), ``{"kind": "dismissed", "id", "reason"}`` (the user dismissed that finding), ``{"kind": "taken", "ids",
    "into"}`` (the user's confirm-fixes took them into the fixes feature ``into``), or None: no finding line. A finding
    is open until a dismissal or a taking names it; ``parse_story``'s ``open_findings`` are the machine's own count.

    The plugin's contract: ``contract: story-findings`` (machine/qa.sh, machine/facts.jq), its cases in
    ``skills/_shared/contracts/story-findings.txt``.
    """
    line = (first or "").strip()
    if m := FINDING_RE.match(line):
        return {"kind": "finding", "text": m.group(1)}
    if m := DISMISSED_RE.match(line):
        return {"kind": "dismissed", "id": m.group(1), "reason": m.group(2) or m.group(3) or ""}
    if m := TAKEN_RE.match(line):
        return {"kind": "taken", "ids": m.group(1).split(","), "into": m.group(2)}
    return None


# --- reading the machine (JSW-92) -------------------------------------------------------------------------------------

READ_TIMEOUT_S = 240
# What an answer's change is told by: a read that moves none of these emits nothing.
SHOWN = ("kind", "story", "branch", "state", "action", "who", "code", "notice")


def said(code, out: str, err: str) -> str:
    """What a refused ``repos.sh`` verb says: its ``error=`` line, else stderr's first line, else its exit."""
    for line in (out or "").splitlines():
        if line.startswith("error="):
            return line[len("error="):][:500]
    first = next((ln.strip() for ln in (err or out or "").splitlines() if ln.strip()), "")
    return first[:500] or ("timed out" if code is None else f"exit {code}")


def repos(project, *args: str, timeout: int = READ_TIMEOUT_S) -> tuple[int | None, str, str]:
    """``repos.sh <args> --role <JSW_JIRA_ROLE>`` in the project's main checkout, with the landing's environment
    (``stack_env``, the proxy and SSH agent), beating the row it runs for."""
    from .landing import _run

    return _run(["bash", str(settings.JSW_REPOS_SH), *args, "--role", settings.JSW_JIRA_ROLE], project.repo_path,
                timeout)


def _shown(answer: dict) -> dict:
    return {k: answer.get(k, "") for k in SHOWN}


def read_next(project, key: str, *, by: str = ""):
    """``repos.sh next <KEY>``, kept on the issue's ``MachineAnswer``: the one read every kind of issue's state and next
    action come from. An unknown read (exit 4) is kept as it was read (``state=unknown``: the app shows it and acts on
    nothing), its kind and story kept from before when it couldn't say, and ``known`` (with ``known_reason``) the last
    state read completely, which it never replaces: a pause reads that (review run 571: one failed read never lifts a
    conflict). A refusal (exit 1) or no answer keeps the last answer and says why in ``error``. An event (``machine.answer``) when what it shows moved, or a read now fails or reads
    again. After it, what the move asks of the app (``_followups``, JSW-93: where ``repos.sh gate``'s reads acted
    before): merged found outside the app, a conflict pause that starts or lifts."""
    from .events import emit
    from .models import MachineAnswer

    code, out, err = repos(project, "next", key)
    answer = parse_next(out)
    error = answer["error"] or ("" if answer["key"] == key else f"repos.sh next printed no answer: {said(code, out, err)}")
    with transaction.atomic():
        row, _ = MachineAnswer.objects.select_for_update().get_or_create(project=project, issue_key=key)
        before = (_shown(row.answer), bool(row.error))
        was = {"state": row.state, "known": row.known, "known_reason": row.known_reason}
        if not error:
            row.answer = answer
            row.kind = answer["kind"] if answer["kind"] not in ("", "-") else row.kind
            row.story = (answer["story"] if answer["story"] not in ("", "-") else
                         row.story if answer["kind"] in ("", "-") else "")
            row.state = answer["state"]
            if answer["state"] != "unknown":
                row.known, row.known_reason = answer["state"], answer["reason"][:500]
        row.exit_code, row.error, row.read_at = code, error[:2000], timezone.now()
        row.save()
        if (_shown(row.answer), bool(row.error)) != before:
            emit("machine.answer", row, {"key": key, **_shown(row.answer), "exit": code, "error": error[:300],
                                         "by": by})
    if not error:
        _followups(project, key, was, row)
    return row


# The known states a conflict lifts into: a resolution's review (or the merge) is next. merged, stopped and the rest
# are the machine's own answer, not a resolution.
LIFTS = ("in-progress", "in-review", "approved", "merging", "landing")


def _followups(project, key: str, was: dict, row) -> None:
    """What a read that moved asks of the app, for each live worktree of the issue (JSW-93: what ``repos.sh gate``'s
    reads did before step 6 deleted it). The machine reads ``merged`` now and didn't: when no landing of the app
    merged it, it was merged outside the app (``landing.merged_outside``); any other complete state clears that.
    ``known`` moves into ``conflict``: a pause starts (``resolutions.paused_now``: a grant may start the resolver);
    out of it into a state that reviews or merges (``LIFTS``): it lifted (``resolutions.lifted``: its review runs).
    An unknown read moves neither (``known`` keeps the last complete state). Best effort, after the read's
    transaction: never raises."""
    from . import landing, resolutions
    from .models import Instance

    try:
        ids = list(Instance.objects.filter(project=project, kind="issue", issue_key=key)
                   .exclude(state__in=Instance.RETIRED).values_list("pk", flat=True))
        if not ids:
            return
        if row.state not in ("merged", "unknown"):
            Instance.objects.filter(pk__in=ids).exclude(merged_outside_at=None).update(merged_outside_at=None)
        for pk in ids:
            if row.state == "merged" and was["state"] != "merged":
                landing.merged_outside(pk, (row.answer or {}).get("reason", ""))
            if row.known == "conflict" and was["known"] != "conflict":
                resolutions.paused_now(pk)
            elif was["known"] == "conflict" and row.known in LIFTS:
                resolutions.lifted(pk, was["known_reason"])
    except Exception:  # noqa: BLE001 - the answer is kept whatever this does; resolutions.advance() catches up
        log.exception("after repos.sh next moved for %s", key)


def read_story(project, key: str, *, by: str = ""):
    """``repos.sh story <STORY>``, kept on the story's ``Story`` row (``plan``: ``parse_story``'s answer). Same rules
    as ``read_next``: an unknown read is kept as read, a refusal keeps the last answer. An event (``story.read``) when
    the story's state, action or a feature's state moved, or a read now fails or reads again."""
    from .events import emit
    from .models import Story

    code, out, err = repos(project, "story", key)
    answer = parse_story(out)
    error = answer["error"] or ("" if answer["story"] == key else f"repos.sh story printed no answer: "
                                                                   f"{said(code, out, err)}")

    def states(a: dict) -> dict:
        return {"state": a.get("state", ""), "action": a.get("action", ""), "who": a.get("who", ""),
                "branch": a.get("branch", ""), "features": {f["key"]: f["state"] for f in a.get("features") or []}}

    with transaction.atomic():
        story, _ = Story.objects.select_for_update().get_or_create(project=project, issue_key=key)
        before = (states(story.plan or {}), bool(story.plan_error))
        if not error:
            story.plan = answer
        story.plan_exit, story.plan_error, story.plan_read_at = code, error[:2000], timezone.now()
        story.save()
        if (states(story.plan or {}), bool(story.plan_error)) != before:
            emit("story.read", story, {"key": key, **states(story.plan or {}), "exit": code, "error": error[:300],
                                       "by": by})
    return story


def answer_of(project, key: str):
    """``key``'s kept ``MachineAnswer``, or None (never read)."""
    from .models import MachineAnswer

    return MachineAnswer.objects.filter(project=project, issue_key=key).first()


def waits_for_merge(row) -> bool:
    """The kept answer asks the user to merge (``action=merge``, ``who=user``: approved, or merging the landing PR):
    "Waiting on you: approved" (review run 571: never the app's own rule from its runs)."""
    answer = (row.answer or {}) if row is not None else {}
    return answer.get("action") == "merge" and answer.get("who") == "user"


def kinds(project, keys) -> dict[str, str]:
    """``{key: kind}`` for the keys among ``keys`` the machine has read (single, feature or story)."""
    from .models import MachineAnswer

    return dict(MachineAnswer.objects.filter(project=project, issue_key__in=list(keys)).exclude(kind="")
                .values_list("issue_key", "kind"))


def stories(project, keys=None) -> set[str]:
    """The stories among ``keys`` (every one the machine read when None), as the machine last read them."""
    from .models import MachineAnswer

    found = MachineAnswer.objects.filter(project=project, kind="story")
    if keys is not None:
        found = found.filter(issue_key__in=list(keys))
    return set(found.values_list("issue_key", flat=True))


def story_of(project, key: str) -> str:
    """The story the machine last read ``key`` a feature of ("" for any other)."""
    from .models import MachineAnswer

    return MachineAnswer.objects.filter(project=project, issue_key=key, kind="feature").values_list(
        "story", flat=True).first() or ""


def tracked(project) -> list[str]:
    """The issues the app reads the machine for: each live issue worktree's, each issue an assigner (or convert) run made, and each
    story a read named, while the machine doesn't read them merged (a merged one is read again when something of it
    moves: ``moved``)."""
    from .convert import MAKER_KINDS
    from .models import Instance, MachineAnswer, Run

    keys = set(project.instances.filter(kind="issue").exclude(state__in=Instance.RETIRED).exclude(issue_key="")
               .values_list("issue_key", flat=True))
    for issue_keys in Run.objects.filter(project=project, kind__in=MAKER_KINDS).values_list("issue_keys", flat=True):
        keys.update(issue_keys or [])
    keys.update(MachineAnswer.objects.filter(project=project).exclude(story="").values_list("story", flat=True))
    merged = set(MachineAnswer.objects.filter(project=project, issue_key__in=keys, state="merged", error="")
                 .values_list("issue_key", flat=True))
    return sorted(keys - merged)


def read_project(project) -> dict:
    """Every tracked issue's ``next`` read again, then each story's ``story`` (the instances' sync, every 15 minutes):
    how the app learns a PR opened, a verdict, a merge done by hand. Then what the stories' answers ask for
    (``core.stories.after_read``), and an issue it now reads merged has its instance stopped (``core.landed_stops``).
    ``{read, failed, stories, landed_stops}``."""
    from . import stories as story_steps
    from .landed_stops import stop_landed

    read, failed = [], []
    for key in tracked(project):
        row = read_next(project, key, by="sync")
        (failed if row.error else read).append(key)
    found = []
    for key in sorted(stories(project, read)):
        story = read_story(project, key, by="sync")
        found.append(key)
        if not story.plan_error:
            story_steps.after_read(project, story)
    return {"read": read, "failed": failed, "stories": found, "landed_stops": stop_landed(project)}
