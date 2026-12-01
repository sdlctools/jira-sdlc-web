"""Stories (JSW-72): what the plugin computes about a story, read here.

A story is a Jira Story whose features are its Sub-tasks, ordered by Jira's "Blocks" links ("B depends on A": A
blocks B). The plugin computes everything about it — readiness, each feature's state, the story's — in
``repos.sh plan``; the app reads that, never the graph itself (AGENTS.md: the plugin holds the process logic). The
story page, its edges edited here and its landing are the follow-up issue's (JSW-73); these are the parsers it reads
them with.
"""

import json

FEATURE_STATES = ("blocked", "ready", "in-progress", "in-review", "approved", "merged", "unknown")
STORY_STATES = ("collecting", "qa", "landing", "merged", "unknown")


def parse_plan(out: str) -> dict:
    """``repos.sh plan <STORY> --role <role>``'s output.

    ``story=`` and ``branch=`` (``-`` when the story has no branch on origin: ``""`` here), one
    ``<KEY> <state> <reason>`` line per feature in dependency order, then the story's own line, its key the
    ``story=`` one. ``error=<reason>`` instead when the key is a feature or Jira couldn't read the story. A line this
    can't read is left out rather than guessed at.

    The plugin's contract: ``contract: repos-plan`` in repos.sh, its cases in
    ``skills/_shared/contracts/repos-plan.txt`` (``core/tests/test_contracts.py``).
    """
    plan: dict = {"story": "", "branch": "", "features": [], "state": "", "reason": "", "error": ""}
    nodes = []
    for line in out.splitlines():
        key, sep, value = line.partition("=")
        if sep and key in ("story", "branch", "error") and " " not in key:
            plan[key] = "" if (key == "branch" and value == "-") else value
            continue
        parts = line.split(" ", 2)
        if len(parts) >= 2 and parts[0]:
            nodes.append({"key": parts[0], "state": parts[1], "reason": parts[2] if len(parts) == 3 else ""})
    for node in nodes:
        if node["key"] == plan["story"]:
            plan["state"], plan["reason"] = node["state"], node["reason"]
        elif node["state"] in FEATURE_STATES:
            plan["features"].append(node)
    return plan


def parse_links(out: str) -> dict:
    """``jira.sh issue link list <KEY>``: ``{key, blocks, blocked_by}``, the issue's "Blocks" links.

    ``blocks``: the issues that depend on KEY; ``blocked_by``: the ones KEY depends on (each sorted).

    The plugin's contract: ``contract: jira-links`` in jira.sh, its cases in
    ``skills/_shared/contracts/jira-links.txt`` (``core/tests/test_contracts.py``).
    """
    data = json.loads(out)
    return {"key": data["key"], "blocks": list(data.get("blocks", [])), "blocked_by": list(data.get("blocked_by", []))}
