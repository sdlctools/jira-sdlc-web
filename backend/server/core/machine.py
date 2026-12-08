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

import re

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
    is an int, or None for ``-``. ``error`` is set instead when it refused (exit 1): no such issue, or a sub-task
    whose parent isn't a Story. A line this can't read is left out rather than guessed at.
    """
    fields, rows = _split(out, REPO_COLUMNS)
    one = {k: v[0] for k, v in fields.items()}
    result = {k: one.get(k, "") for k in ("key", "kind", "story", "branch", "base", "state", "action", "who", "code",
                                          "from", "refresh", "behind", "notice", "reason", "error")}
    result["blocked_by"] = _list(one.get("blocked_by", ""))
    result["repos"] = [{**r, "pr": int(r["pr"]) if r["pr"].isdigit() else None} for r in rows]
    return result


def parse_story(out: str) -> dict:
    """``repos.sh story <STORY> --role <role>``'s output.

    ``story``, ``branch`` (``""`` for ``-``), ``state``, ``action``, ``who``, ``code``, ``qa`` as given; ``round``,
    ``rounds`` and ``findings`` (how many are open) as ints; ``waiting``: ``{key, reason}`` per feature the story
    waits on that no rule will move; ``open_findings``: ``{id, first}`` per open finding (the comment's id and its
    first line), oldest first; ``features``: one dict per feature row, in dependency order, ``by`` a list. ``error``
    is set instead when the key isn't a Story with sub-tasks (exit 1).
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
        "features": [{**r, "by": _list(r["by"])} for r in rows],
    }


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
