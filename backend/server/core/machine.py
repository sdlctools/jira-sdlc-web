"""The plugin's story machine, as the app reads it (JSW-86: the plugin's ``stories-spec.md`` §17, step 2).

``repos.sh next <KEY>`` prints one issue's state and its next action, for every kind of issue (a single issue, a
story's feature, a story); ``repos.sh story <STORY>`` prints a story with its features, what it waits for and its
open findings. States and actions are fields, never prose to interpret: the plugin decides, the app reads. Nothing in
the app calls them yet; step 5 of the build moves the app's own story rules (``core/stories.py``, ``core/landing.py``)
onto them. Until then these parsers are what the contract test holds the plugin to.

The plugin's contracts: ``contract: repos-next`` and ``contract: repos-story`` in repos.sh, their cases in
``skills/_shared/contracts/repos-next.txt`` and ``repos-story.txt`` (``core/tests/test_contracts.py``).

**The records** (JSW-87, step 3a): a verdict the machine gates on is a GitHub commit status a script posts on the exact
commit (``jsw/review``: ``repos.sh record review``); the lander's (JSW-88, step 3b) is ``jsw/land`` on its commit. ``parse_record`` is the validity rule both members apply, the
machine in ``machine/facts.jq`` (``review_of``) and the app in ``core/records.py``; its cases are ``record-review.txt``.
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


def parse_record(status: dict, bot: str) -> str:
    """A record the machine posts, as the validity rules read it (the plugin's stories-spec.md §10): a ``jsw/review``
    commit status (``context``, ``state``, ``description``, ``creator``: the poster's login) reads ``approved``,
    ``changes-requested`` or ``invalid``; a ``jsw/land`` one (JSW-88: the lander's, on its commit) ``landed`` or
    ``invalid``. ``invalid`` is a look-alike: another context, an unknown version or shape, a state that disagrees with
    its text, or posted by any account but ``bot`` (the project's PAT account, which every role shares). States are
    GitHub's, either case.

    The plugin's contracts: ``contract: record-review`` and ``contract: record-land`` in repos.sh, their cases in
    ``skills/_shared/contracts/record-review.txt`` and ``record-land.txt`` (``core/tests/test_contracts.py``).
    """
    if status.get("context") == LAND_CONTEXT:
        ok = (bot and status.get("creator") == bot and str(status.get("state") or "").lower() == "success"
              and LAND_RE.match(str(status.get("description") or "")))
        return "landed" if ok else "invalid"
    m = REVIEW_RE.match(str(status.get("description") or ""))
    if (status.get("context") != REVIEW_CONTEXT or not bot or status.get("creator") != bot or m is None
            or str(status.get("state") or "").lower() != RECORD_STATES[m.group(1)]):
        return "invalid"
    return "approved" if m.group(1) == "approved" else "changes-requested"


def record_run(description: str) -> tuple[str, str] | None:
    """The run a record names: ``("app", "<run id>")`` (a run the app started) or ``("session", "<session id>")``
    (headless); None when it names none."""
    m = REVIEW_RE.match(description or "")
    if m is None:
        return None
    kind, _, ident = m.group(2).partition(":")
    return kind, ident
