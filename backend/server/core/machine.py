"""The plugin's story machine, as the app reads it (JSW-86: the plugin's ``stories-spec.md`` §17, step 2).

``repos.sh next <KEY>`` prints one issue's state and its next action, for every kind of issue (a single issue, a
story's feature, a story); ``repos.sh story <STORY>`` prints a story with its features, what it waits for and its
open findings. States and actions are fields, never prose to interpret: the plugin decides, the app reads. Nothing in
the app calls them yet; step 5 of the build moves the app's own story rules (``core/stories.py``, ``core/landing.py``)
onto them. Until then these parsers are what the contract test holds the plugin to.

The plugin's contracts: ``contract: repos-next`` and ``contract: repos-story`` in repos.sh, their cases in
``skills/_shared/contracts/repos-next.txt`` and ``repos-story.txt`` (``core/tests/test_contracts.py``).
"""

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
