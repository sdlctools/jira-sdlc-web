"""The plugin's contracts with this app (JSW-60): every case of every file in the plugin's
``skills/_shared/contracts/`` (at ``JSW_PLUGIN_ROOT``: the member checkout here, the commit CI pins, the commit a
workspace landing PR records), through the parser that reads it.

The plugin's ``scripts/check-contracts.sh`` checks that its scripts still print each case, and its skills still name
each marker; these check that the app still reads them as it should. A contract file or a case this module doesn't
know fails: a new format is read here, in the same issue, before it lands (``test_every_contract_is_read_here``).
The format of the files is the folder's ``README.md``. A planned contract (``# planned:``, JSW-85) is designed in the
plugin but not built: it is loaded here and read by nothing until the issue that builds it drops the mark
(``test_planned_contracts_are_not_read_yet``).
"""

import json
import re
import subprocess
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.utils import timezone

from core import (conflicts, context_limit, convert, credential_profiles, epics, events, instance_ops, instances, issue_review, jira_sync, jobs, jst_config,
                  landing, lead_start, machine, merge_screen, playgrounds, qa, records, resolutions, resources, setup_runs,
                  stack_branches, stack_conf, statuscheck, stories, version)
from core.models import Run

CONTRACTS = Path(settings.JSW_PLUGIN_ROOT) / "skills/_shared/contracts"
# The stack plugin's own cases (JSW-151): stack.d/stack.conf, beside jira-sdlc in the plugins repo.
STACK_CONTRACTS = Path(settings.JSW_PLUGIN_ROOT).parent / "stack" / "skills/_shared/contracts"
HEADER_KEYS = ("contract", "kind", "planned", "source", "parser", "checked-by", "literal", "shape", "what")


@dataclass
class Case:
    name: str
    attrs: dict
    lines: list[str]
    stdout: str = ""
    stderr: str = ""
    code: int | None = None
    text: str = field(default="")


def load(name: str, folder: Path = CONTRACTS) -> tuple[dict[str, list[str]], dict[str, Case]]:
    """A contract file: its header (``key: [values]``) and its cases by name, in order."""
    header: dict[str, list[str]] = {}
    found: dict[str, Case] = {}
    case, last = None, ""
    for line in (folder / f"{name}.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("=== "):
            words = line[4:].split()
            case = Case(words[0], dict(w.split("=", 1) for w in words[1:] if "=" in w), [])
            found[case.name] = case
        elif case is None:
            key, sep, value = line[2:].partition(": ")
            if line.startswith("# ") and sep and key in HEADER_KEYS:
                header.setdefault(key, []).append(value)
            elif line.startswith("# ") and last:
                header[last][-1] += " " + line[2:]  # a value goes on over lines (what:'s prose)
                continue
            last = key if line.startswith("# ") and sep and key in HEADER_KEYS else last
        else:
            case.lines.append(line)
    for case in found.values():
        while case.lines and not case.lines[-1].strip():
            case.lines.pop()
        while case.lines and not case.lines[0].strip():
            case.lines.pop(0)
        case.text = "\n".join(case.lines) + "\n"
        if header.get("kind") == ["script"]:
            assert case.lines and case.lines[-1].startswith("exit="), f"{name}/{case.name}: no exit= line"
            case.code = int(case.lines[-1][5:])
            body = case.lines[:-1]
            case.stderr = "".join(f"{ln[8:]}\n" for ln in body if ln.startswith("stderr: "))
            out = [ln for ln in body if not ln.startswith("stderr: ")]
            case.stdout = "".join(f"{ln}\n" for ln in out)
    return header, found


def cases(name: str) -> dict[str, Case]:
    return load(name)[1]


def ran(case: Case):
    """A fake ``_run``: the case's exit code, stdout and stderr, whatever it was asked."""
    return lambda *args, **kwargs: (case.code, case.stdout, case.stderr)


# --- what each case reads as: one entry per case of every contract ----------------------------------------------

# repos.sh land (JSW-88): the lander's result, or (check-*) land --check's verdict.
LAND = {"landed": ("result", "landed"), "relanded": ("result", "landed"), "nothing": ("result", "nothing"),
        "single": ("result", "nothing"), "refused": ("result", "refused"), "unknown": ("result", "unknown"),
        "check-lander": ("check", "lander"), "check-base": ("check", "lander"),
        "check-two-parents": ("check", "lander"), "check-hand": ("check", "not-lander"),
        "check-unknown": ("check", "unknown")}
CONFLICTS = {
    "clean": [(".", "origin/development", "clean"), ("app", "origin/development", "clean")],
    "against-branch": [(".", "origin/development", "clean"), (".", "feature/XX-12-two", "clean"),
                       ("app", "origin/development", "clean"), ("app", "feature/XX-12-two", "conflict")],
    "error": [(".", "origin/development", "clean"), (".", "feature/XX-99-gone", "error"),
              ("app", "origin/development", "clean")],
    "behind": [(".", "origin/development", "clean"), ("app", "origin/development", "behind")],
    "conflict": [(".", "origin/development", "clean"), ("app", "origin/development", "conflict")],
    "sensitive-recipe": [(".", "origin/development", "clean"), ("app", "origin/development", "conflict")],
    "gitlink": [(".", "origin/development", "gitlink")],
}
SYNC = {"synced": {"synced": "app server"}, "conflict": {"conflict": "app", "files": "README.md", "synced": ""},
        "pushed-nothing": {"pushed": ""}}
REMOVE = {"safe": [], "dirty": ["server dirty 1 uncommitted or untracked path(s)"]}
RESOLUTIONS = {"resolutions-hand", "since-approved", "since-resolution-review", "since-full"}  # the reviewer's only
STACK_RESOURCES = {"ok": ("rows", []), "clash": ("rows", ["port_block"]), "bad-conf": ("error", None),
                   # item 504: another project's conf whose block can't be read is a row of its own, naming the file
                   "bad-other": ("rows", ["other_conf"])}
JIRA = {"raw-get": "json", "issue-view": "json", "comment-list": "json", "issue-edit": "", "comment-add": "",
        "auth": (502, "auth"), "not-found": (404, "not_found"), "validation": (400, "validation"),
        "forbidden": (403, "forbidden"),
        # An issue's epic set or cleared (JSW-75): a write, nothing on stdout; both at once a usage error.
        "epic-set": "", "epic-clear": "", "epic-both": (502, "jira"),
        # A new Epic (JSW-76): stdout is its key alone, which core/epics.py reads.
        "issue-create": "key"}
STATUSCHECK = {"credentials-project": "project", "credentials-profile": "profile", "credentials-default": "profile",
               "credentials-missing-profile": "error", "credentials-partial": "error",
               "credentials-owner-mismatch": "error", "credentials-open-profile": "error",
               "credentials-team-file": "error"}
# statuscheck's CI gate rows (JSW-89): each case's two rows and their statuses, never a FAIL
STATUSCHECK_CI = {"ci-required": ("OK", "INFO"), "ci-required-missing": ("WARN", "WARN")}
# JSW-178: the workspace's checks judged after the land (JST_CI_AFTER_LAND), each name that changes nothing said, never FAIL
STATUSCHECK_AFTER_LAND = {"ci-after-land-none": "INFO", "ci-after-land": "OK", "ci-after-land-ignored": "WARN"}
# JSW-90: story QA's settings row (JST_QA, JST_STORY_QA_ON_REFRESH, JST_STORY_QA_ROUNDS), INFO or WARN, never FAIL
STATUSCHECK_QA = {"qa-defaults": "INFO", "qa-set": "INFO", "qa-invalid": "WARN"}
# The user's commands' ask rule row (JSW-91): user_ask, OK or WARN, never FAIL.
STATUSCHECK_ASK = {"ask-missing": "WARN", "ask-present": "OK", "ask-unreadable": "WARN"}
# The worktrees folder's row (JSW-132): the folder a Stack tab run is told (STACK_WORKTREES_DIR), "" when none.
STATUSCHECK_WORKTREES = {"worktrees-unset": ("WARN", ""), "worktrees-missing": ("WARN", ""),
                         "worktrees-present": ("INFO", "/lab/own-worktrees")}
# The branch rows (JSW-148): base_branch and production_branch from stack.d/stack.conf (JSW-151), no branch_pair row. Each case's
# two statuses, and the document the FAIL's detail is the reader's message for (None: no document).
STATUSCHECK_BRANCHES = {"branches-read": (("INFO", "INFO"), "MEMBERS=none\nBASE_BRANCH=development\nPRODUCTION_BRANCH=main\nRELEASE_BUMP=minor\nRELEASE_MEMBERS=none\n"),
                        "branches-missing": (("FAIL", "INFO"), None),
                        "branches-same": (("FAIL", "INFO"), "MEMBERS=none\nBASE_BRANCH=main\nPRODUCTION_BRANCH=main\nRELEASE_BUMP=minor\nRELEASE_MEMBERS=none\n")}
# user.sh (JSW-91): never parsed here (inside an app run it refuses): every case and its exit code.
USER_COMMANDS = {"merge": 0, "merge-members": 0, "merge-not-covered": 1, "merge-in-app-run": 1, "land": 0,
                 "land-qa-required": 1, "relink": 0, "confirm-fixes": 0, "dismiss": 0, "override": 0, "unknown": 4}
GH = {"actions-runs", "actions-jobs", "pr-view", "base-tip", "pr-merged", "review-status", "api-error"}
# What a head's checks read (JSW-178): the one way, read here as the plugin's machine reads it; `want` and `reads` are the
# case's own words.
GH_CI = {"ci-count-one", "ci-count-two", "ci-count-none", "ci-plain-red", "ci-plain-newer-attempt", "ci-untold",
         "ci-unstarted", "ci-one-unstarted", "ci-filtered-enough", "ci-plain-fails", "ci-short-red", "ci-plain-empty"}
LINKS = {"list": {"key": "XX-2", "blocks": ["XX-3"], "blocked_by": ["XX-1"]}, "add": "", "remove": "",
         "remove-none": 4, "self": 2, "not-found": 4}
GH_MERGE = {"merge-refused": "refused", "merge-landing": "merged"}
# repos.sh merge through the app's landing (JSW-92): each case's exit
MERGE = {"merge-landing": 0, "merge-ci-pending": 1, "merge-ci-untold": 1, "merge-landed-ci-pending": 1, "merge-held": 1,
         "merge-after-failed": 0, "merge-partly-unknown": 4, "merge-unanswered": 4, "merge-landed-unanswered": 4,
         "merge-unread": 4, "merge-other": 0}
# The app's confirmed entry (JSW-92, contracts/user-entry.txt): each case's exit and, when it ran, the line it shows.
ENTRY = {"dismiss": (0, "dismissed"), "confirm-fixes": (0, "fixes"), "override": (0, "recorded"),
         "release-hold": (0, "hold"), "relink": (0, "link"), "merge-unknown": (1, None), "merge-other-key": (1, None),
         "merge-wrong-secret": (1, None), "merge-conversation": (1, None), "merge-in-app-run": (1, None),
         "merge-used": (1, None), "dismiss-used": (1, None)}
# The story machine (JSW-86): repos.sh next — (kind, state, action, who, exit), error= cases by their exit code.
NEXT = {
    "single-in-review": ("single", "in-review", "review", "model", 0),
    "single-approved": ("single", "approved", "merge", "user", 0),
    "single-behind": ("single", "approved", "merge", "user", 0),
    "landing": ("single", "landing", "land", "script", 0),
    "merging": ("single", "merging", "merge", "user", 0),
    "merged": ("single", "merged", "-", "-", 0),
    "feature-ready": ("feature", "ready", "cut", "script", 0),
    "feature-blocked": ("feature", "blocked", "-", "-", 3),
    "conflict": ("feature", "conflict", "resolve", "model", 0),
    "stopped": ("single", "stopped", "decide", "user", 5),
    "unknown": ("single", "unknown", "retry", "-", 4),
    "story-collecting": ("story", "collecting", "-", "-", 0),
    "story-approved": ("story", "approved", "merge", "user", 0),
    "single-after-land": ("single", "approved", "merge", "user", 0),
    "not-an-issue": ("error", 1),
}
# repos.sh story — the story's state, then each feature's (key, kind, state), in the order it prints them.
STORY = {
    "collecting": ("collecting", [("XX-41", "feature", "merged"), ("XX-42", "feature", "ready"),
                                  ("XX-43", "feature", "in-review"), ("XX-44", "feature", "blocked")]),
    "waiting": ("collecting", [("XX-41", "feature", "merged"), ("XX-42", "feature", "stopped"),
                               ("XX-43", "feature", "merged"), ("XX-44", "feature", "blocked")]),
    "refresh-feature": ("collecting", [("XX-41", "feature", "merged"), ("XX-43", "feature", "merged"),
                                       ("XX-45", "refresh", "conflict")]),
    "failed": ("failed", [("XX-41", "feature", "merged"), ("XX-43", "feature", "merged"), ("XX-45", "refresh", "merged")]),
    "qa-passed": ("in-review", [("XX-41", "feature", "merged"), ("XX-43", "feature", "merged"),
                                ("XX-45", "refresh", "merged"), ("XX-46", "fixes", "merged")]),
    "unknown": ("unknown", [("XX-41", "feature", "merged"), ("XX-42", "feature", "ready"),
                            ("XX-43", "feature", "unknown"), ("XX-44", "feature", "blocked")]),
    "qa-round": ("qa", [("XX-61", "feature", "merged"), ("XX-62", "feature", "merged")]),
    "qa-cut": ("qa", [("XX-61", "feature", "merged"), ("XX-62", "feature", "merged")]),
    "held": ("qa", [("XX-41", "feature", "merged")]),
    "not-a-story": ("error", 1),
}
# The playground verbs (JSW-120, story JSW-119): New playground runs playground, its page diff (PG3a JSW-122); to-issue is
# the assigner's to run (its playground mode, JSW-121), which Convert to issue starts (JSW-123): nothing here reads it. Each case's exit code and its key=value lines as those issues will read them.
PLAYGROUND = {"made": (0, {"playground": "tab-layout", "bootstrap": "ok", "members": "app server", "instance": "128"}),
              # JSW-133: repos.sh playground starts the instance after the clone (no hook for a stack project)
              "start-failed": (3, {"bootstrap": "failed", "instance": "129", "urls": "-"}),
              "single": (0, {"members": "", "instance": "-", "bootstrap": "absent", "urls": "-"}),
              "exists": (1, {}), "invalid-name": (1, {}), "not-main": (1, {}),
              # item 410: the project's ./stack clone makes it; failed after its worktree, or refused (its reason relayed)
              "clone-failed": (3, {"bootstrap": "skipped", "instance": "130", "urls": "-"}), "clone-refused": (1, {}),
              # JSW-129: jira-sdlc's own part failing after a clone that worked: made, not ready, never "nothing made"
              "after-clone-failed": (3, {"bootstrap": "skipped", "instance": "131", "members": "app server", "urls": "-"}),
              "old-stack": (1, {})}  # a ./stack under an older contract: refused (no compatibility, JSW-133)
# repos.sh diff: each block's repo and changed=, in order ("error" for a block that couldn't be read)
DIFF = {"clean": (0, [(".", "no"), ("app", "no"), ("server", "no")]),
        "member": (0, [(".", "no"), ("app", "yes"), ("server", "no")]),
        "error": (4, [(".", "error"), ("app", "yes"), ("server", "no")])}
# repos.sh deliver (JSW-132): a stack skill's branch, delivered at its run's end (core/setup_runs.py deliver). Each case's
# exit code and the PR URLs its rows give, members first, the root's last.
DELIVER = {"delivered": (0, ["https://github.com/dl/app/pull/21", "https://github.com/dl/parent/pull/21"]),
           "again": (0, ["https://github.com/dl/app/pull/21", "https://github.com/dl/parent/pull/21"]),
           "diverged-open": (1, ["https://github.com/dl/app/pull/21"]),
           "replaced": (0, ["https://github.com/dl/app/pull/22", "https://github.com/dl/parent/pull/22"]),
           "diverged-no-pr": (1, []), "no-branch": (1, []), "nothing": (1, []),
           "unknown": (4, ["https://github.com/dl/app/pull/22"]),
           "single": (0, ["https://github.com/acme/solo/pull/22"]),
           # a contract-3 stack/build: the .jst hooks' removal committed first, a removed= line parse_deliver skips (JSW-137)
           "hooks": (0, ["https://github.com/dlhk/parent/pull/60"])}
TO_ISSUE = {"pushed": (0, {"branch": "feature/XX-1-x", "renamed": "app server .", "pushed": "app server ."}),
            "dirty": (1, {}), "exists": (1, {})}
# The assigner's playground mode (JSW-121, story JSW-119): its note's first line, and the marker its run ends on, read by
# Convert to issue (JSW-123, ``core.convert``): each case's key and PR URLs.
CONVERT = {"note": ("", []), "not-converted": ("", []),
           "converted": ("XX-9", ["https://github.com/acme/app/pull/31", "https://github.com/acme/server/pull/12"]),
           "converted-single": ("XX-10", ["https://github.com/acme/solo/pull/4"]),
           "near-miss-no-pr": ("", []), "near-miss-lower-key": ("", []), "near-miss-no-reason": ("", [])}
# A repo's branches (JSW-148): each case's document read as written on its === line, or refused (reads=invalid).
EXPECTED = {
    "repos-conflicts": set(CONFLICTS), "repos-sync": set(SYNC),
    "repos-remove-check": set(REMOVE), "repos-resolutions": RESOLUTIONS,
    "repos-next": set(NEXT), "repos-story": set(STORY),
    "jira-links": set(LINKS),
    "stack-resources": set(STACK_RESOURCES), "jira": set(JIRA), "statuscheck": set(STATUSCHECK) | set(STATUSCHECK_CI) | set(STATUSCHECK_AFTER_LAND) | set(STATUSCHECK_QA) | set(STATUSCHECK_ASK) | set(STATUSCHECK_WORKTREES) | set(STATUSCHECK_BRANCHES),
    "gh": GH | GH_CI,
    "gh-merge": set(GH_MERGE), "credential-profile": {"written"}, "env-template": {"set", "commented"},
    "jsw-api": {"handshake", "mine", "landing", "entry-confirm", "playground", "playground-agent", "backlog", "backlog-tags", "run-show", "run-cancel", "run-resume", "relink",
                "machine", "login-request", "lead-threads"},
    "repos-merge": set(MERGE), "user-entry": set(ENTRY),
    "qa-plan-line": {"plan", "plan-in-markdown", "none", "last-counts", "near-miss", "owed"},
    "resolve-markers": {"note", "resolved", "not-resolved", "near-miss-no-sha", "near-miss-upper-sha"},
    "reviewer-note": {"note-resolution-review", "note-qa-report"},
    "reviewer-report": {"report-heading", "near-miss-no-title", "near-miss-in-a-sentence"},
    "record-review": {"approved", "changes-requested", "headless", "kept-over-refresh", "not-the-bot",
                      "state-disagrees", "unknown-version"},
    "record-land": {"landed", "one-member", "not-the-bot", "failure-state"},
    "record-qa": {"passed", "failed", "incomplete", "override", "kept-over-refresh", "state-disagrees", "not-the-bot"},
    "story-findings": {"finding", "finding-by-a-run", "dismissed", "dismissed-by-hand", "taken", "not-a-finding",
                       "lower-case"},
    "repos-land": set(LAND),
    "qa-markers": {"note", "passed", "failed", "incomplete", "not-needed", "near-miss-count", "near-miss-no-reason"},
    "setup-markers": {"survey-written", "survey-not-written", "written", "untried", "trial-failed", "trial-failed-step-words",
                      "skipped", "not-written", "in-a-sentence",
                      # /stack:release's (JSW-143)
                      "release-written", "release-not-written", "release-nothing", "release-in-a-sentence"},
    "lead-start": {"start", "start-with-threads", "start-first", "handover-late"},
    "stack-verbs": {"urls", "step-failed", "not-done", "status-instance", "status-none", "status-main", "near-miss-old-urls"},
    "stack-main-verbs": {"clone-made", "clone-bootstrap-failed", "discarded", "discarded-already", "would-lose", "updated",
                         "up-to-date", "busy", "busy-unknown", "near-miss-in-a-sentence"},
    "machine-rules": {"format", "layer1-facts", "layer2-facts", "refresh-facts"},
    "user-commands": set(USER_COMMANDS),
    "repos-playground": set(PLAYGROUND), "repos-diff": set(DIFF), "repos-to-issue": set(TO_ISSUE),
    "repos-deliver": set(DELIVER),
    "convert-markers": set(CONVERT),
    "assigner-report": {"report", "report-heading", "report-after-a-sentence", "near-miss-in-a-sentence",
                        "near-miss-question", "note"},
    "run-marks": {"handover", "job", "context-limit", "near-miss-in-a-sentence", "near-miss-lower-case"},
}


def planned() -> set[str]:
    """The contract files marked planned: designed in the plugin, not built, so not read here yet."""
    return {p.stem for p in CONTRACTS.glob("*.txt") if "planned" in load(p.stem)[0]}


def test_every_contract_is_read_here():
    """Every contract file, and every case in it, has its reading below: a new one fails until it does."""
    assert CONTRACTS.is_dir(), f"no contracts at {CONTRACTS}: JSW_PLUGIN_ROOT predates JSW-60"
    assert {p.stem for p in CONTRACTS.glob("*.txt")} - planned() == set(EXPECTED)
    for name, want in EXPECTED.items():
        header, found = load(name)
        assert header["contract"] == [name]
        assert set(found) == want, f"{name}: the cases changed: {sorted(set(found) ^ want)}"


def test_planned_contracts_are_not_read_yet():
    """A planned contract loads as any file (its header, its cases, a script case's exit code), and nothing here reads
    it: the issue that builds it drops ``planned:`` and adds its reading to EXPECTED, together."""
    for name in planned():
        header, found = load(name)
        assert header["contract"] == [name] and header["kind"][0] in {"script", "marker", "file", "record"}
        assert header["planned"][0] and found, f"{name}: a planned contract names its step and has cases"
        assert name not in EXPECTED, f"{name}: still planned in the plugin, but read here"


# --- the scripts ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", CONFLICTS)
def test_repos_conflicts(name, monkeypatch):
    case = cases("repos-conflicts")[name]
    rows = conflicts.parse_conflicts(case.stdout)
    assert [(r["repo"], r["against"], r["result"]) for r in rows] == CONFLICTS[name]
    monkeypatch.setattr(conflicts, "_run", ran(case))
    read, error = conflicts.read_conflicts("/nowhere", "feature/XX-11-one", [])
    assert read == rows and error == ""  # exit 4 with error rows is a table, kept as it is
    if name == "error":
        assert rows[1]["reason"] == "origin has no feature/XX-99-gone" and rows[1]["files"] == []
    if name == "sensitive-recipe":
        app = rows[1]
        assert app["files"] == [".github/workflows/ci.yml", "core/migrations/0002_ours.py"]
        assert app["sensitive"] == [".github/workflows/ci.yml"]
        assert app["recipes"] == ["migration-number:core/migrations/0002_ours.py"]
    if name == "gitlink":
        assert rows[0]["recipes"] == ["gitlink:app"] and rows[0]["base"]


@pytest.mark.parametrize("name", SYNC)
def test_repos_sync(name):
    case = cases("repos-sync")[name]
    assert merge_screen.parse_values(case.stdout) == SYNC[name]
    assert case.code == (1 if name == "conflict" else 0)  # _sync: 0 synced, 1 with conflict= the screen's next


@pytest.mark.parametrize("name", REMOVE)
def test_repos_remove_check(name):
    case = cases("repos-remove-check")[name]
    assert instance_ops.unsafe_rows(case.stdout) == REMOVE[name]
    assert (case.code == 0) == (name == "safe") and f"safe={'yes' if name == 'safe' else 'no'}" in case.lines


@pytest.mark.parametrize("name", NEXT)
def test_repos_next(name):
    case = cases("repos-next")[name]
    got = machine.parse_next(case.stdout)
    want = NEXT[name]
    if want[0] == "error":
        assert case.code == want[1] and got["error"] and not got["state"] and not got["repos"]
        return
    kind, state, action, who, code = want
    assert case.code == code and got["error"] == ""
    assert (got["kind"], got["state"], got["action"], got["who"]) == (kind, state, action, who)
    assert got["state"] in machine.BRANCH_STATES | machine.STORY_STATES
    assert got["action"] in machine.ACTIONS and got["who"] in machine.WHO and got["reason"]
    assert got["repos"] and got["repos"][0]["repo"] == "." and all(r["state"] for r in got["repos"])
    if name == "feature-blocked":
        assert got["blocked_by"] == ["XX-42", "XX-43"] and got["branch"] == "feature/XX-44-the-last"
    if name == "conflict":
        assert got["from"] == "in-review" and got["behind"] == "yes"
    if name == "single-behind":  # JSW-89: development moved, and the branch merges clean with it: information, at gates
        assert got["behind"] == "yes" and got["refresh"] == "at-gates"
    if name == "stopped":
        assert got["code"] == "half-merged" and [r["state"] for r in got["repos"]] == ["none", "MERGED", "OPEN"]
    if name == "merged":
        assert got["notice"] == "ready-for-done" and got["repos"][1] == {
            "repo": "app", "slug": "acme/app", "pr": 11, "state": "MERGED", "base": "development",
            "head": "0123456789ab", "review": "success", "ci": "-"}
    if name == "unknown":
        assert got["repos"][1]["state"] == "error" and got["repos"][1]["pr"] is None
    if name == "single-after-land":  # JSW-178: the workspace's check that only the merge can turn green, by name
        assert [(r["repo"], r["ci"]) for r in got["repos"]] == [(".", "after-land"), ("app", "green")]
        assert got["checks"] == [{"slug": "acme/parent", "pr": 4, "why": "after-land", "workflows": ["contracts.yml"]}]
    else:
        assert got["checks"] == []


@pytest.mark.parametrize("name", STORY)
def test_repos_story(name):
    case = cases("repos-story")[name]
    got = machine.parse_story(case.stdout)
    want = STORY[name]
    if want[0] == "error":
        assert case.code == want[1] and got["error"] and not got["features"]
        return
    state, features = want
    assert case.code == (4 if name == "unknown" else 0) and got["error"] == ""
    assert (got["story"], got["branch"]) == (("XX-60", "feature/XX-60-the-qa-story") if name in ("qa-round", "qa-cut")
                                             else ("XX-40", "feature/XX-40-the-story")) and got["state"] == state
    # JSW-92: the landing hold, the Release button's word (never read from a reason)
    assert got["hold"] == ({"state": "held", "since": "2026-12-08T20:00:00Z"} if name == "held" else None)
    assert [(f["key"], f["kind"], f["state"]) for f in got["features"]] == features
    assert all(f["kind"] in machine.FEATURE_KINDS and f["reason"] for f in got["features"])
    assert got["findings"] == len(got["open_findings"])
    if name == "collecting":
        assert got["open_findings"] == [{"id": "10231", "first": "Finding: the settings page shows no hint for an empty list"}]
        assert got["features"][3]["by"] == ["XX-42", "XX-43"] and (got["round"], got["rounds"]) == (0, 3)
    if name == "waiting":
        assert got["waiting"] == [{"key": "XX-42", "reason": "Done in Jira, nothing merged"},
                                  {"key": "XX-44", "reason": "depends on XX-50, which is not in the story"}]
        assert got["features"][1]["code"] == "done-not-merged" and got["features"][3]["by"] == ["XX-50"]
    # JSW-92: the story's QA as fields, never its reason: the jsw/qa result on its heads and the round's plans
    assert got["qa_result"] == {"failed": "failed", "qa-passed": "passed"}.get(name, "")
    if name == "failed":
        assert (got["action"], got["who"], got["qa"], got["round"]) == ("confirm-fixes", "user", "required", 1)
        assert got["plans"] == [{"plan": "findings", "result": ""}]
    if name == "qa-passed":
        assert got["round"] == 2 and got["findings"] == 0 and got["plans"] == []
    if name == "qa-round":
        assert (got["action"], got["who"]) == ("qa", "model")
        assert got["plans"] == [{"plan": "XX-61", "result": "passed"}, {"plan": "XX-62", "result": ""}]
    if name == "qa-cut":  # review run 571: no worktree yet, the script's cut (the app runs advance on it)
        assert (got["action"], got["who"]) == ("cut", "script")
        assert stories.script_due(got) == "XX-60 cut" and not stories.needs_worktree(got)


@pytest.mark.parametrize("name", LINKS)
def test_jira_links(name):
    case = cases("jira-links")[name]
    want = LINKS[name]
    if isinstance(want, dict):
        assert case.code == 0 and stories.parse_links(case.stdout) == want
    elif want == "":
        assert case.code == 0 and case.stdout == ""  # a write prints nothing
    else:
        assert case.code == want and case.stderr.startswith("jira: ")


def test_repos_resolutions_are_the_reviewers():
    header, found = load("repos-resolutions")
    assert header["parser"][0].startswith("none")  # not run by the app: nothing here may start parsing it unnoticed
    assert all(c.code == 0 for c in found.values())


def test_user_commands_are_the_users():
    """user.sh (JSW-91, stories-spec §11): the user's merge, Land and story decisions. The app never runs or parses it:
    inside an app run it refuses (``merge-in-app-run``), and the app's own landing queue and buttons are the route."""
    header, found = load("user-commands")
    assert header["parser"][0].startswith("none")  # nothing here may start parsing it unnoticed
    for name, code in USER_COMMANDS.items():
        assert found[name].code == code, name
    assert found["merge-in-app-run"].stdout.startswith("error=inside an app run: ")


def test_machine_rules_are_not_read_yet():
    """The story machine's declarations (JSW-103; refresh's, JSW-89): nothing outside the plugin reads them yet. The app's machine (JSW-92)
    will read them, and so will a machine editor adopted for the platform; until then this only holds
    the file's shape: each facts case a list of ``<name>\t<what it means>``, the facts' names the rules' vocabulary."""
    header, found = load("machine-rules")
    assert header["parser"][0].startswith("none")  # nothing here may start parsing it unnoticed
    for name in ("layer1-facts", "layer2-facts", "refresh-facts"):
        lines = [line for line in found[name].lines if line]
        assert lines and all(re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+\t.+", line) for line in lines), name
        assert "read.complete" in {line.split("\t")[0] for line in lines}, f"{name}: the unknown gate's fact"


def _values(text: str) -> dict[str, str]:
    """``key=value`` lines, the last of a key winning (as the merge screen's ``parse_values`` reads them)."""
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


@pytest.mark.parametrize("name", PLAYGROUND)
def test_repos_playground(name):
    """``repos.sh playground`` (JSW-120), run by New playground's make (JSW-122, ``instance_ops.make_playground``)."""
    header, found = load("repos-playground")
    assert "core/playgrounds.py" in header["parser"][0]
    case, (code, want) = found[name], PLAYGROUND[name]
    got = playgrounds.parse_playground(case.stdout)
    assert case.code == code
    if code == 1:
        assert got["error"] and not got["worktree"] and not got["playground"]  # refused: error= alone, nothing made
        return
    assert got["error"] == "" and got["branch"] == f"playground/{got['playground']}"
    assert got["worktree"].endswith(f"/worktree-playground-{got['playground']}")
    assert bool(got["reason"]) == (code == 3)
    shown = {"playground": got["playground"], "bootstrap": got["bootstrap"], "members": " ".join(got["members"]),
             "instance": str(got["instance"]) if got["instance"] is not None else "-",
             "urls": "-" if not got["urls"] else "set"}
    for key, value in want.items():
        assert shown[key] == value, key
    if name == "made":
        assert got["urls"] == {"web app": "http://i128.localhost:1"} and got["members"] == ["app", "server"]


@pytest.mark.parametrize("name", DIFF)
def test_repos_diff(name):
    """``repos.sh diff`` (JSW-120): a playground's page and its Discard's confirm (JSW-122, ``playgrounds.changes``)."""
    header, found = load("repos-diff")
    assert "core/playgrounds.py" in header["parser"][0]
    case, (code, want) = found[name], DIFF[name]
    blocks = playgrounds.parse_diff(case.stdout)
    assert case.code == code
    assert [(b["repo"], "error" if b["error"] else ("yes" if b["changed"] else "no")) for b in blocks] == want
    for block in blocks:
        if block["error"]:
            assert block["changed"] is None  # unknown, never "no changes"
            continue
        assert block["ahead"] == len(block["commits"]) and block["behind"] == 0
        assert all(f["status"] and f["path"] for f in block["files"])
    if name == "member":
        app = blocks[1]
        assert app["commits"] == [{"sha": "<sha>", "subject": "tab layout"}]
        assert app["files"] == [{"status": "A", "path": "tabs.txt"}]
        assert app["uncommitted"] == [{"status": "??", "path": "notes.txt"}]
    if name == "error":
        assert blocks[0]["error"] == "no origin/nope here (run with --fetch)" and blocks[0]["base"] == "nope"


@pytest.mark.parametrize("name", TO_ISSUE)
def test_repos_to_issue(name):
    header, found = load("repos-to-issue")
    assert header["parser"][0].startswith("none")
    case, (code, want) = found[name], TO_ISSUE[name]
    values = _values(case.stdout)
    assert case.code == code
    if code == 1:
        assert list(values) == ["error"] and "nothing renamed" in values["error"]
        return
    assert values["from"].startswith("playground/") and values["renamed"].split()[-1] == "."  # the root last
    for key, value in want.items():
        assert values[key] == value, key


@pytest.mark.parametrize("name", CONVERT)
def test_convert_markers(name):
    """The assigner's playground mode (JSW-121), as Convert to issue (JSW-123) sends its note and reads its marker."""
    header, found = load("convert-markers")
    assert "core/convert.py" in header["parser"][0]
    case = found[name]
    if name == "note":
        assert case.attrs["reads"] == "convert" and case.lines[0] == convert.MODE_LINE
        assert convert.note_for("\n".join(case.lines[1:])) == "\n".join(case.lines)  # what the app sends
        return
    marker, outcome, key, urls = convert.convert_marker(case.text)
    assert outcome == ("" if case.attrs["reads"] == "-" else case.attrs["reads"])
    assert (key, urls) == CONVERT[name]
    assert bool(marker) == bool(outcome)
    if outcome:
        assert marker == case.lines[-1]


@pytest.mark.parametrize("name", STACK_RESOURCES)
def test_stack_resources(name, monkeypatch):
    case = cases("stack-resources")[name]
    monkeypatch.setattr(resources, "_run", ran(case))
    result = resources.run_check("/nowhere/resources.conf", [], "/nowhere")
    kind, failing = STACK_RESOURCES[name]
    assert result["exit_code"] == case.code
    if kind == "error":
        assert "is not KEY=value" in result["error"]
    else:
        extra = ["other_conf"] if name == "bad-other" else []
        assert [r["name"] for r in result["rows"]] == ["keys", "port_block", *extra, "others"]
        assert [r["name"] for r in result["rows"] if r["status"] == "FAIL"] == failing


@pytest.mark.parametrize("name", JIRA)
def test_jira(name, monkeypatch):
    case = cases("jira")[name]
    done = subprocess.CompletedProcess(["jira.sh"], case.code, case.stdout, case.stderr)
    monkeypatch.setattr(issue_review, "run_jira", lambda *a, **k: done)
    monkeypatch.setattr(jira_sync, "run_jira", lambda *a, **k: done)
    want = JIRA[name]
    if isinstance(want, tuple):
        with pytest.raises(issue_review.ReviewError) as caught:
            issue_review._jira(None, "assigner", "issue", "view", "XX-1")
        assert (caught.value.status, caught.value.reason) == want
        assert case.stderr.strip() in str(caught.value)  # its reason, as jira.sh said it
        with pytest.raises(jira_sync.JiraError):
            jira_sync.jira_get(None, "/issue/XX-1")
    elif want == "key":
        assert epics.parse_created(issue_review._jira(None, "assigner", "issue", "create")) == "XX-71"
    elif want == "json":
        assert isinstance(issue_review._json(issue_review._jira(None, "assigner", "raw"), name), dict)
        assert isinstance(jira_sync.jira_get(None, "/search/jql"), dict)
    else:
        assert issue_review._jira(None, "assigner", "issue", "edit", "XX-1") == ""  # a write prints nothing


def test_the_approval_line_the_app_writes_is_the_one_it_reads():
    """The approval comment is the app's own line, posted with jira.sh issue comment add (contracts/jira.txt)."""
    assert "`Issue approved by <name> at <UTC>`" in load("jira")[0]["what"][0]
    first = f"{issue_review.APPROVAL_MARKER} by lead-3 for admin at 2026-11-30T04:41:46Z (jira-sdlc-web)."
    comment = {"id": "1", "body": {"type": "doc", "version": 1, "content": [
        {"type": "paragraph", "content": [{"type": "text", "text": first}]}]}}
    assert issue_review.approval_of([comment])["by"] == "lead-3 for admin"


@pytest.mark.parametrize("name", STATUSCHECK)
def test_statuscheck(name):
    case = cases("statuscheck")[name]
    report = statuscheck.parse_output(case.stdout)
    assert report["title"].startswith("jira-sdlc statuscheck")
    assert [r["name"] for r in report["rows"]] == ["credentials"]
    row = report["rows"][0]
    assert (row["status"] == "FAIL") == bool(row["remedy"])
    source = statuscheck.credential_source({"executor": report})
    assert source["source"] == STATUSCHECK[name]
    if name in ("credentials-profile", "credentials-default"):
        assert source["owners"] == ["acme"]
        assert source["profile"] == {"credentials-profile": "acme", "credentials-default": "dflt"}[name]
    if name in ("credentials-missing-profile", "credentials-owner-mismatch", "credentials-open-profile"):
        assert source["profile"] == {"credentials-missing-profile": "nosuch", "credentials-owner-mismatch": "acme",
                                     "credentials-open-profile": "loose"}[name]


@pytest.mark.parametrize("name", STATUSCHECK_CI)
def test_statuscheck_ci_rows(name):
    """The Setup tab's checklist reads the CI gate's rows as any row: ``ci_required`` and ``ci_required_features``,
    OK, INFO or WARN, never a FAIL (so never a remedy)."""
    report = statuscheck.parse_output(cases("statuscheck")[name].stdout)
    assert [r["name"] for r in report["rows"]] == ["ci_required", "ci_required_features"]
    assert tuple(r["status"] for r in report["rows"]) == STATUSCHECK_CI[name]
    assert not any(r["remedy"] for r in report["rows"])


@pytest.mark.parametrize("name", STATUSCHECK_AFTER_LAND)
def test_statuscheck_ci_after_land_row(name):
    """The Setup tab reads the after-land row (JSW-178) as any row: ``ci_after_land``, no remedy."""
    report = statuscheck.parse_output(cases("statuscheck")[name].stdout)
    assert [r["name"] for r in report["rows"]] == ["ci_after_land"]
    assert report["rows"][0]["status"] == STATUSCHECK_AFTER_LAND[name] and not report["rows"][0]["remedy"]
    assert statuscheck._section_of("ci_after_land") == statuscheck._section_of("ci_required")


@pytest.mark.parametrize("name", STATUSCHECK_QA)
def test_statuscheck_story_qa_row(name):
    """The Setup tab reads story QA's settings row (JSW-90) as any row: ``story_qa``, INFO or WARN, never a remedy."""
    report = statuscheck.parse_output(cases("statuscheck")[name].stdout)
    assert [r["name"] for r in report["rows"]] == ["story_qa"]
    assert report["rows"][0]["status"] == STATUSCHECK_QA[name] and not report["rows"][0]["remedy"]
    assert "JST_QA=" in report["rows"][0]["detail"] and "JST_STORY_QA_ROUNDS=" in report["rows"][0]["detail"]


@pytest.mark.parametrize("name", STATUSCHECK_ASK)
def test_statuscheck_user_ask_row(name):
    """The Setup tab reads the user's commands' ask rule row (JSW-91) as any row: ``user_ask``, OK or WARN, no remedy."""
    report = statuscheck.parse_output(cases("statuscheck")[name].stdout)
    assert [r["name"] for r in report["rows"]] == ["user_ask"]
    assert report["rows"][0]["status"] == STATUSCHECK_ASK[name] and not report["rows"][0]["remedy"]
    assert "Bash(*user.sh*)" in report["rows"][0]["detail"]


@pytest.mark.parametrize("name", STATUSCHECK_WORKTREES)
def test_statuscheck_worktrees_dir_row(name):
    """A Stack tab run's worktrees folder is the ``worktrees_dir`` row's (JSW-132, ``setup_runs.worktrees_dir_from``):
    the folder when it is present, nothing when it is unset or missing. The case's scratch folder is ``<LAB>``."""
    report = statuscheck.parse_output(cases("statuscheck")[name].stdout.replace("<LAB>", "/lab"))
    assert [r["name"] for r in report["rows"]] == ["worktrees_dir"]
    status, folder = STATUSCHECK_WORKTREES[name]
    assert report["rows"][0]["status"] == status and not report["rows"][0]["remedy"]
    assert setup_runs.worktrees_dir_from(report["rows"]) == folder


@pytest.mark.parametrize("name", STATUSCHECK_BRANCHES)
def test_statuscheck_branch_rows(name, tmp_path):
    """The branch rows (JSW-148, JSW-151) sit in the checklist's GitHub section; no ``branch_pair``. A FAIL's detail is
    word for word the app's own reader's message for the same stack.conf (``core.stack_conf``: one rule, one wording),
    and its remedy names /stack:survey; production then reads unread."""
    report = statuscheck.parse_output(cases("statuscheck")[name].stdout)
    assert [r["name"] for r in report["rows"]] == ["base_branch", "production_branch"]
    statuses, document = STATUSCHECK_BRANCHES[name]
    assert tuple(r["status"] for r in report["rows"]) == statuses
    assert all(statuscheck._section_of(r["name"]) == "github" for r in report["rows"])
    base, production = report["rows"]
    if document is not None:
        (tmp_path / "stack.d").mkdir()
        (tmp_path / "stack.d" / "stack.conf").write_text(document, encoding="utf-8")
    if statuses[0] == "INFO":
        found = stack_branches.branches_of(str(tmp_path))
        assert (base["detail"], production["detail"]) == (f"{found.base} (stack.d/stack.conf)",
                                                           f"{found.production} (stack.d/stack.conf)")
        assert not base["remedy"]
        return
    with pytest.raises(stack_branches.BranchesError) as refused:
        stack_branches.branches_of(str(tmp_path))
    assert base["detail"] == str(refused.value)
    assert "/stack:survey" in base["remedy"] and production["detail"] == "unread (see base_branch)"


def _gh_from(*named: str):
    """A fake ``landing.gh``: each named case of contracts/gh.txt answers the call it is the answer to."""
    found = cases("gh")
    calls = {
        "actions-runs": ("api", "repos/acme/app/actions/runs?head_sha=0123456789abcdef0123456789abcdef01234567"
                                "&per_page=100"),
        "actions-jobs": ("api", "repos/acme/app/actions/runs/501/jobs?per_page=100"),
        "pr-view": ("pr", "view", "7", "-R", "acme/app", "--json",
                    "files,additions,deletions,changedFiles,mergeable,mergeStateStatus,headRefOid"),
        "base-tip": ("api", "repos/acme/app/branches/development", "--jq", ".commit.sha"),
        "pr-merged": ("api", "graphql", "-f", 'query=query { viewer { login } repository(owner: "acme", name: "app"'
                      ') { pullRequest(number: 7) { mergedAt headRefOid mergedBy { login } } } }', "--jq",
                      "[.data.repository.pullRequest.mergedAt, .data.repository.pullRequest.headRefOid,"
                      " .data.repository.pullRequest.mergedBy.login, .data.viewer.login] | @tsv"),
        "review-status": ("api", "graphql", "-f", f"query={records.status_query('acme/app', SHA)}"),
    }
    answers = {calls[n]: found[n] for n in named if n in calls}

    def gh(project, *args, **kwargs):
        case = answers.get(args) or found["api-error"]
        return case.code, case.stdout, case.stderr
    return gh


SHA = "0123456789abcdef0123456789abcdef01234567"


def test_gh_ci_rows(monkeypatch):
    monkeypatch.setattr(landing, "gh", _gh_from("actions-runs", "actions-jobs"))
    rows, why = landing._ci_rows(None, "acme/app", SHA)
    assert why == ""
    assert [(r["name"], r["workflow"], r["bucket"]) for r in rows] == [("backend", "CI", "pass"),
                                                                       ("frontend", "CI", "pending")]
    assert rows[0]["link"].endswith("/job/9001")
    checks = landing._checks(None, "acme/app", SHA)
    assert checks["total"] == 2 and checks["counts"]["pending"] == 1 and checks["error"] == ""


@pytest.mark.parametrize("name", sorted(GH_CI))
def test_gh_ci_reading(monkeypatch, name):
    """What a head's checks read (JSW-178, contracts/gh.txt): the filtered list, then the plain one when it leaves
    something open, both as one; the same cases the plugin's machine reads (check-contracts.sh)."""
    case = cases("gh")[name]
    want, lines, asked = case.attrs["want"].split(","), case.stdout.splitlines(), []

    def gh(project, *args, **kwargs):
        path = {f"repos/acme/app/actions/runs?head_sha={SHA}&per_page=100": "filtered",
                "repos/acme/app/actions/runs?per_page=100": "plain"}.get(args[1])
        if path is None:  # a run's jobs: none listed, so the run is a row of its own
            return 0, '{"jobs": []}', ""
        asked.append(path)
        if path == "filtered":
            return 0, lines[0], ""
        if case.attrs.get("plain") == "empty":  # asked for, and it answers nothing, with no error (JSW-179)
            return 0, "", ""
        return (0, lines[1], "") if len(lines) > 1 else (case.code, "", case.stderr)
    monkeypatch.setattr(landing, "gh", gh)
    runs, missing, why = landing.head_runs(None, "acme/app", SHA, want)
    checks = landing._checks(None, "acme/app", SHA, want)
    reads = ("unknown" if checks["error"] else "red" if checks["failing"] else
             "pending" if checks["counts"]["pending"] else "green")
    assert reads == case.attrs["reads"], checks
    assert (runs is None) == (reads == "unknown") == bool(why)
    for kind in ("unstarted", "untold"):
        assert missing.get(kind, []) == [w for w in case.attrs.get(kind, "").split(",") if w]
    second = ["plain"] if len(lines) > 1 or case.stderr or "plain" in case.attrs else []
    assert asked == ["filtered", *second] * 2  # read twice here: each time each list once, the plain one only when asked for


def test_a_full_page_with_a_higher_count_is_more_than_one_page(monkeypatch):
    """Only a full first page is "more than one page" (JSW-178): unknown, and the plain list isn't asked."""
    run = {"name": "CI", "path": ".github/workflows/ci.yml", "event": "push", "head_sha": SHA, "status": "completed",
           "conclusion": "success"}
    asked = []

    def gh(project, *args, **kwargs):
        asked.append(args[1])
        return 0, json.dumps({"total_count": 101, "workflow_runs": [{**run, "id": i, "run_number": i} for i in range(100)]}), ""
    monkeypatch.setattr(landing, "gh", gh)
    assert landing._checks(None, "acme/app", SHA, ["ci.yml"])["error"] == "CI: actions runs: 101 runs, more than one page"
    assert len(asked) == 1


def test_gh_review_status(monkeypatch):
    """A head's jsw/review as the app reads it (JSW-87): the viewer and the newest status, its state as GitHub's."""
    monkeypatch.setattr(landing, "gh", _gh_from("review-status"))
    viewer, status = records.read_status(None, "acme/app", SHA)
    assert viewer == "sdlctools-bot"
    assert status == {"context": "jsw/review", "state": "success", "description": "v1 approved · reviewer · run app:412",
                      "created": "2026-12-02T00:01:01Z", "creator": "sdlctools-bot"}
    assert machine.parse_record(status, viewer) == "approved"
    monkeypatch.setattr(landing, "gh", _gh_from())
    with pytest.raises(records.RecordUnreadable, match="Not Found"):  # unknown, never "no record"
        records.read_status(None, "acme/app", SHA)


def test_gh_api_error_is_never_no_checks(monkeypatch):
    monkeypatch.setattr(landing, "gh", _gh_from())
    rows, why = landing._ci_rows(None, "acme/app", SHA)
    assert rows is None and "Not Found" in why
    assert landing._checks(None, "acme/app", SHA)["total"] is None
    assert cases("gh")["api-error"].code != 0


def test_gh_pr_view(monkeypatch):
    monkeypatch.setattr(landing, "gh", _gh_from("pr-view"))
    view = landing._view(None, "acme/app", 7)
    assert view["error"] == "" and view["head"] == SHA
    assert view["sensitive"] == [".github/workflows/ci.yml"] and view["files_complete"]
    assert (view["additions"], view["deletions"], view["changed_files"]) == (12, 3, 2)


def test_gh_base_tip(monkeypatch):
    from core import machine

    monkeypatch.setattr(landing, "gh", _gh_from("base-tip"))
    monkeypatch.setattr(machine, "answer_of", lambda project, key: SimpleNamespace(
        answer={"repos": [{"slug": "acme/app", "base": "development"}]}))
    progress = SimpleNamespace(step=lambda *a, **k: None)
    merged = [{"repo": "app", "slug": "acme/app", "number": 7, "commit": "0123456789ab"}]
    tips = landing.base_tips(SimpleNamespace(project=None, issue_key="XX-5", instance=None), merged, progress)
    assert tips == [{"repo": "app", "slug": "acme/app", "base": "development",
                     "sha": "89abcdef0123456789abcdef0123456789abcdef"}]


def test_gh_pr_merged(monkeypatch):
    """When a PR merged (JSW-163), on which commit and by whom, beside this app's own account (JSW-179): all as GitHub has it, or
    why it isn't known, never a guess (no time: it hasn't merged)."""
    monkeypatch.setattr(landing, "gh", _gh_from("pr-merged"))
    merge, why = landing.merged_pr(None, "acme/app", 7)
    assert (merge["at"].isoformat(), merge["head"], merge["by"], merge["me"], why) == (
        "2026-12-24T16:02:11+00:00", SHA, "ada", "sdlctools-bot", "")
    monkeypatch.setattr(landing, "gh", _gh_from())
    merge, why = landing.merged_pr(None, "acme/app", 7)
    assert merge is None and "Not Found" in why
    for answer, why in (("null\n", "null"), ("2026-12-24T16:02:11Z\t\t\t\n", "2026-12-24T16:02:11Z")):
        monkeypatch.setattr(landing, "gh", lambda *a, answer=answer, **k: (0, answer, ""))
        assert landing.merged_pr(None, "acme/app", 7) == (None, why)
    monkeypatch.setattr(landing, "gh", lambda *a, **k: (0, f"\t{SHA}\t\tbot\n", ""))
    assert landing.merged_pr(None, "acme/app", 7) == ({"at": None, "head": SHA, "by": "", "me": "bot"}, "")  # it hasn't merged
    monkeypatch.setattr(landing, "gh", lambda *a, **k: (0, f"2026-12-24T16:02:11Z\t{SHA}\t\tbot\n", ""))
    assert landing.merged_pr(None, "acme/app", 7)[0]["by"] == ""  # GitHub names nobody: said as unknown, still merged


def test_gh_merge_and_the_lander_are_no_longer_the_apps():
    """JSW-92: the app's landing runs repos.sh merge (contracts/repos-merge.txt), which runs gh.sh pr merge and the
    lander itself: the app parses neither any more, so nothing here may start reading them unnoticed."""
    for name in ("gh-merge", "repos-land"):
        header, _found = load(name)
        assert header["parser"][0].startswith("none"), name
    for gone in ("merge", "parse_land", "run_lander", "lander_covers", "land_check"):
        assert not hasattr(landing, gone), gone


@pytest.mark.parametrize("name", MERGE)
def test_repos_merge(name):
    """repos.sh merge's answers as the landing reads them (``parse_merge``): what merged, the CI field its wait reads
    (never the error's words), advance's notices, and where it stopped."""
    case = cases("repos-merge")[name]
    assert case.code == MERGE[name]
    found = landing.parse_merge(case.stdout)
    if name == "merge-landing":
        assert found["entry"] == {"id": 7, "started": "user"} and found["state"] == "merged"
        assert found["merged"] == [{"repo": ".", "slug": "acme/parent", "number": 31, "commit": "89abcdef0123"}]
        assert found["notices"] == [{"key": "XX-5", "notice": "ready-for-done"}] and found["landed"] == ""
        return
    if name == "merge-landed-ci-pending":  # review run 575: stopped on the landing PR's CI, the lander's commit named
        assert found["merged"] == [{"repo": "app", "slug": "acme/app", "number": 11, "commit": "0123456789ab"}]
        assert found["landed"] == "89abcdef0123" and found["error"]
        assert found["ci"] == {"state": "pending", "slug": "acme/parent", "number": 4, "head": "89abcdef0123"}
        assert found["unstarted"] == {"slug": "acme/parent", "number": 4, "workflows": ["ci.yml"]}  # JSW-178
        return
    if name == "merge-after-failed":  # item 1018: the set merged, what failed after it is no refusal
        assert found["state"] == "merged" and not found.get("error") and len(found["merged"]) == 1
        assert found["after"].startswith("advance XX-5 answered exit 4")
        return
    if name == "merge-partly-unknown":  # item 1018: one merged, then a read failed: which is said
        assert found["merged"] == [{"repo": "app", "slug": "acme/app", "number": 11, "commit": "0123456789ab"}]
        assert not found.get("state") and "acme/app#11 merged" in found["error"]
        return
    if name == "merge-unread":  # JSW-179: it speaks of its own call alone, and names nothing merged or asked for
        assert (found["merged"], found["unanswered"]) == ([], []) and not found.get("landed")
        assert found["error"].endswith(": this call merged nothing, run it again") and "nothing done" not in found["error"]
        return
    if name == "merge-other":  # JSW-179: asked for, and merged by somebody else: whose, on which commit; never among merged
        assert found["others"] == [{"repo": "app", "slug": "acme/app", "number": 11, "commit": "0123456789ab", "by": "ada"}]
        assert [row["slug"] for row in found["merged"]] == ["acme/parent"] and found["state"] == "merged"
        assert landing.parse_merge("other=. acme/parent#4 0123456789ab -\n")["others"][0]["by"] == ""  # GitHub names nobody
        return
    if name == "merge-landed-unanswered":  # JSW-179: the lander's push unanswered, then a read: what may be there is named
        assert [row["slug"] for row in found["merged"]] == ["acme/app"] and not found.get("landed") and found["error"]
        assert found["unanswered"] == [{"what": "land", "slug": "acme/parent", "number": None, "commit": "89abcdef0123"}]
        return
    assert found["merged"] == [] and found["error"] and not found.get("landed")  # no lander ran
    if name == "merge-ci-pending":
        assert found["ci"] == {"state": "pending", "slug": "acme/parent", "number": 33, "head": "456789abcdef"}
        assert found["entry"] == {"id": 10, "started": "policy"} and found["unstarted"] is None  # it runs
    elif name == "merge-ci-untold":  # JSW-178: waited for as a running check is, never taken for one that didn't start
        assert found["ci"] == {"state": "pending", "slug": "acme/app", "number": 11, "head": "0123456789ab"}
        assert found["unstarted"] is None and "can't tell yet" in found["error"]
    else:
        assert found["ci"] is None
    if name == "merge-held":
        assert "held for XX-40's QA" in found["error"]  # item 250: the story named


@pytest.mark.parametrize("name", ENTRY)
def test_user_entry(name):
    """A user command through the app's confirmed entry (``core.entries.parse_command``): the entry's line first and
    the command's own lines when it ran; a refusal's reason, shown as is, and no entry line."""
    from core import entries

    case = cases("user-entry")[name]
    code, shows = ENTRY[name]
    assert case.code == code
    found = entries.parse_command(case.stdout)
    if code == 0:
        assert found["entry"]["started"] == "user" and found["entry"]["id"] and not found["error"]
        assert found["lines"][shows]
    else:
        assert found["entry"] is None and found["error"]
    if name.startswith("merge"):
        assert landing.parse_merge(case.stdout)["error"] == found["error"]


@pytest.mark.django_db
def test_jsw_api_entry_confirm(tmp_path, client):
    """JSW-92: entry check's call is served with the one header it sends, and its answer has the keys repos.sh reads."""
    from urllib.parse import urlsplit

    from core import entries
    from core.models import Project, StoryAction

    route, sends, reads = [line for line in cases("jsw-api")["entry-confirm"].stdout.splitlines() if line]
    method, url = route.split()
    header = sends.removeprefix("sends ")
    project = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), jira_key="APP")
    action = StoryAction.objects.create(project=project, issue_key="APP-5", kind="dismiss", target="APP-5",
                                        status="running", requested_by="admin")
    row = entries.mint(project, "APP-5", "dismiss", by="admin", story_action=action)
    parts = urlsplit(url.replace("<id>", str(row.pk)).replace("<KEY>", "APP-5").replace("<command>", "dismiss"))
    meta = {"HTTP_" + header.upper().replace("-", "_"): row.secret}
    assert method == "GET"
    answer = client.get(parts.path + "?" + parts.query, **meta).json()
    for key in reads.removeprefix("reads ").split():
        assert key.lstrip(".") in answer, key
    assert (answer["confirmed"], answer["key"], answer["command"], answer["started"]) == (True, "APP-5", "dismiss", "user")


@pytest.mark.django_db
def test_credential_profile_as_the_app_writes_it(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(credential_profiles, "_guard", lambda: None)
    written = cases("credential-profile")["written"]
    values = {k: jst_config.get_value(written.text, k) for k in (*jst_config.CREDENTIAL_KEYS,
                                                                  credential_profiles.OWNERS_KEY)}
    assert all(values.values())
    credential_profiles.create_profile({"name": "contract", **values}, by="test")
    text = credential_profiles.profile_path("contract").read_text()
    assert {k: jst_config.get_value(text, k) for k in values} == values


def stack_conf_cases() -> dict[str, Case]:
    """The stack plugin's stack.d/stack.conf cases (JSW-151, stack contract 4), as a contract file's."""
    return load("stack-conf", STACK_CONTRACTS)[1]


def _canon(items) -> str:
    return ",".join(items) or "none"


@pytest.mark.skipif(not (STACK_CONTRACTS / "stack-conf.txt").is_file(), reason="the plugin predates JSW-151")
def test_stack_conf_cases_are_read_as_they_say():
    """Every case of the stack plugin's contracts/stack-conf.txt, through ``core.stack_conf.parse``: the values its ===
    line names, or refused; and the same through ``conf_of`` on a checkout holding it (JSW-151)."""
    header, found = load("stack-conf", STACK_CONTRACTS)
    assert header["contract"] == ["stack-conf"] and found
    assert "/stack:survey" in " ".join(header["what"])
    for name, case in found.items():
        if case.attrs.get("reads") == "invalid":
            with pytest.raises(stack_conf.StackConfError):
                stack_conf.parse(case.text, "stack.d/stack.conf")
            continue
        conf = stack_conf.parse(case.text, "stack.d/stack.conf")
        got = {"members": _canon(conf.members), "base": conf.base, "production": conf.production, "bump": conf.bump,
               "release": _canon(conf.release)}
        assert got == {k: case.attrs[k] for k in got}, name


def test_stack_conf_none_names_the_survey(tmp_path):
    """No ``stack.d/stack.conf``: refused, naming /stack:survey (no fallback: never stack.d/STACK.md)."""
    (tmp_path / "stack.d").mkdir()
    (tmp_path / "stack.d" / "STACK.md").write_text("Branches: . base=development production=main\n", encoding="utf-8")
    with pytest.raises(stack_conf.StackConfError, match="/stack:survey"):
        stack_conf.conf_of(str(tmp_path))
    with pytest.raises(stack_branches.BranchesError, match="/stack:survey"):
        stack_branches.branches_of(str(tmp_path))


def test_env_template_has_every_key_the_app_reads():
    template = jst_config.local_template()
    assert template, "the plugin's local env template is missing"
    found = cases("env-template")
    keys = [k for c in found.values() for k in c.lines if k.strip()]
    assert set(keys) == set(jst_config.LOCAL_KEYS)
    for key in found["set"].lines:
        assert jst_config.get_value(template, key) is not None, key
    # Commented out (JSW-71): no line sets the key, so a project made from it runs on its profile, and the app still
    # reads its placeholder.
    for key in found["commented"].lines:
        assert jst_config.get_value(template, key) is None, key
        assert jst_config.template_placeholder(template, key), key
    assert set(jst_config.CREDENTIAL_KEYS) <= set(found["commented"].lines)


def test_jsw_api_handshake():
    case = cases("jsw-api")["handshake"]
    assert json.loads(case.stdout) == {"api": version.API_VERSION, "events": events.EVENTS_VERSION}


@pytest.mark.django_db
def test_jsw_api_mine(tmp_path, monkeypatch):
    """JSW-111: ``wait --mine``'s call is served, its keys are in the answer, and run.queued carries the one it reads."""
    from urllib.parse import parse_qs, urlsplit

    from core.models import Event, Project
    from core.setup_runs import queue_run
    from core.tests.test_agents import client, token_for

    route, reads, event, landing_reads, landing_event = [
        line for line in cases("jsw-api")["mine"].stdout.splitlines() if line]
    method, url = route.split()
    parts = urlsplit(url)
    query = {k: v[0].replace("<N>", "0") for k, v in parse_qs(parts.query).items()}
    token, session = token_for(scopes=("read", "run"), label="manager-2")
    repo = tmp_path / "app"
    repo.mkdir()
    project = Project.objects.create(slug="app", name="App", repo_path=str(repo), jira_key="APP")
    run = queue_run(project, "survey", by="manager-2 for s", agent=session)
    assert method == "GET"
    answer = client(token).get(parts.path, query).json()

    def at(doc, path):  # jq's .a.b and .a[].b, as jsw reads them
        for key in path.lstrip(".").split("."):
            key = key.removesuffix("[]")
            doc = [d[key] for d in doc] if isinstance(doc, list) else doc[key]
        return doc

    keys = reads.split()[1:]
    assert at(answer, keys[0]) == session.pk and at(answer, keys[1]) == [run.pk] and at(answer, keys[2]) == []
    kind, path = event.split()[1:]
    queued = Event.objects.get(type=kind.replace("run.", "setup_run."), subject_id=run.pk)  # a survey is a setup step
    assert at({"payload": queued.payload}, path) == session.pk

    # JSW-116: its landings, and the landing.queued that names the session that asked for it.
    from core.landing import queue_landing
    from core.models import Instance

    worktree = tmp_path / "worktree-APP-7"
    worktree.mkdir()
    instance = Instance.objects.create(project=project, worktree_path=str(worktree), branch="feature/APP-7-a",
                                       issue_key="APP-7", n=12, state="absent", checked_at=timezone.now())
    monkeypatch.setattr("core.landing.refusal", lambda _instance: "")  # what a landing checks first isn't this test's
    landing = queue_landing(instance, by="manager-2 for s", agent=session)
    answer = client(token).get(parts.path, query).json()
    assert at(answer, landing_reads.split()[1]) == [landing.pk]
    kind, path = landing_event.split()[1:]
    assert at({"payload": Event.objects.get(type=kind, subject_id=landing.pk).payload}, path) == session.pk


@pytest.mark.django_db
def test_jsw_api_landing(tmp_path, monkeypatch):
    """JSW-116: what ``wait --landing`` reads (a landing by its id, an issue's newest by its work) and ``merge``'s id."""
    from core import merge_policy
    from core.models import Instance, Landing, Project
    from core.tests.test_agents import client, token_for

    lines = [line for line in cases("jsw-api")["landing"].stdout.splitlines() if line]
    pairs = list(zip(lines[::2], lines[1::2]))
    token, session = token_for(scopes=("read", "merge"), label="manager-2")
    repo = tmp_path / "app"
    repo.mkdir()
    project = Project.objects.create(slug="app", name="App", repo_path=str(repo), jira_key="APP")
    instance = Instance.objects.create(project=project, worktree_path=str(tmp_path), branch="feature/APP-7-a",
                                       issue_key="APP-7", n=12, state="absent", checked_at=timezone.now())
    row = Landing.objects.create(project=project, instance=instance, issue_key="APP-7", worktree_path=str(tmp_path),
                                 branch="feature/APP-7-a", requested_by="s", status="failed", error="the gate")
    monkeypatch.setattr(merge_policy, "find_instance", lambda _project, _key, _raw: instance)
    monkeypatch.setattr(merge_policy, "merge", lambda _instance, **_kw: row)  # the queue's checks aren't this test's
    api = client(token)

    def at(doc, path):  # jq's .a.b and .a[0].b
        for key in path.lstrip(".").split("."):
            key, _, index = key.partition("[")
            doc = doc[key]
            if index:
                doc = doc[int(index.rstrip("]"))]
        return doc

    assert [route.split()[0] for route, _ in pairs] == ["GET", "GET", "POST"]
    for route, reads in pairs:
        method, url = route.split()
        url = url.replace("<id>", str(row.pk)).replace("<KEY>", "APP-7")
        answer = (api.get(url) if method == "GET" else api.post(url, {}, format="json")).json()
        for key in reads.removeprefix("reads ").split():
            assert at(answer, key) is not None or key == ".error", (url, key, answer)
        assert row.pk in (answer.get("id"), at(answer, ".landings[0].id") if "landings" in answer else None), url


@pytest.mark.django_db
def test_jsw_api_playground(tmp_path, settings, monkeypatch):
    """JSW-124: what ``playground say`` posts and prints, and what ``playground chat`` and ``list`` read, as the app
    answers them: a lead's message queued as the next turn, the chat read back, the playground among /active's."""
    from core import playground_chat
    from core.models import Instance, Project
    from core.tests.test_agents import lead_for

    lines = [line for line in cases("jsw-api")["playground"].stdout.splitlines() if line]
    repo = tmp_path / "app"
    repo.mkdir()
    wt = tmp_path / "wt"
    wt.mkdir()
    project = Project.objects.create(slug="app", name="App", repo_path=str(repo), jira_key="APP")
    row = Instance.objects.create(project=project, kind="playground", branch="playground/tab-layout",
                                  worktree_path=str(wt), n=7, state="running", checked_at=timezone.now())
    api, _ = lead_for()

    def at(doc, path):  # jq's .a.b and .a[].b (a list's first item)
        for key in path.lstrip(".").split("."):
            key, _, index = key.partition("[")
            doc = doc[key]
            if index:
                doc = doc[0]
        return doc

    answers = {}
    method = url = ""
    for line in lines:
        word, _, rest = line.partition(" ")
        if word in ("GET", "POST"):
            method, url = word, rest.replace("<id>", str(row.pk))
            sent = {}
        elif word == "sends":
            # `fresh` (backlog 688, --fresh) is a yes: a first message starts a session either way; so is `anyway`.
            sent = {key.lstrip("."): True if key in (".fresh", ".anyway") else "Move the tabs to the left." for key in rest.split()}
        elif word == "reads":
            response = api.post(url, sent, format="json") if method == "POST" else api.get(url)
            assert response.status_code in (200, 201), (url, response.json())
            answers[(method, url)] = answer = response.json()
            for key in rest.split():
                at(answer, key)  # a key the app doesn't answer raises here
    posted = answers[("POST", f"/api/v1/playgrounds/{row.pk}/chat/")]
    assert posted["status"] == "queued" and posted["id"] == playground_chat.turns(row).get().pk
    assert posted["revises"] is None
    chat = answers[("GET", f"/api/v1/playgrounds/{row.pk}/chat/")]
    assert chat["turns"][0]["unfinished_subagents"] == []  # it is queued
    assert chat["turns"][0]["message"] == "Move the tabs to the left." and chat["live"] == posted["id"]
    assert at(answers[("GET", "/api/v1/active/")], ".playgrounds[].id") == row.pk


@pytest.mark.django_db
def test_jsw_api_playground_agent(tmp_path, settings):
    """``playground agent``: a lead's subagent linked by the route and the keys jsw sends, answered with those it prints;
    a second time says it was linked."""
    from core.models import Instance, Project
    from core.tests import claude_files as cf
    from core.tests.test_agents import lead_for

    settings.JSW_DATA_ROOT = tmp_path / "data"
    route, sends, reads = [line for line in cases("jsw-api")["playground-agent"].stdout.splitlines() if line]
    project = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), jira_key="APP")
    row = Instance.objects.create(project=project, kind="playground", branch="playground/tab-layout", worktree_path=str(tmp_path),
                                  n=7, state="running", checked_at=timezone.now())
    api, _ = lead_for("conv-1")
    cf.subagent("/work/main", "conv-1", "a1", cf.Script(timezone.now()).user("Go.").says("Done."), meta={})
    method, url = route.split()
    given = {"agent": "a1", "session": "conv-1"}
    body = {key.lstrip("."): given[key.lstrip(".")] for key in sends.split()[1:]}
    assert method == "POST"
    answers = [api.post(url.replace("<id>", str(row.pk)), body, format="json") for _ in range(2)]
    assert [(r.status_code, r.json()["linked"]) for r in answers] == [(201, True), (200, False)]
    for path in reads.split()[1:]:
        doc = answers[0].json()
        for key in path.lstrip(".").split("."):
            assert key in doc, path
            doc = doc[key]


@pytest.mark.django_db
def test_jsw_api_login_request():
    """Backlog 49: ``jsw login --request`` and ``--wait``, each route served with what jsw sends, answered with what it
    reads; and the header that tells a session its end is near."""
    from datetime import timedelta

    from django.contrib.auth.models import User
    from rest_framework.test import APIClient

    from core import login_requests
    from core.front_door import ENDS_IN_HEADER
    from core.models import AgentSession

    lines = [line for line in cases("jsw-api")["login-request"].stdout.splitlines() if line]
    api = APIClient(HTTP_X_JSW_CONVERSATION="conv-1")
    given = {"again": True, "label": "deploys", "scopes": ["read"], "lane": [], "hours": 12, "replaces": "", "wait": 0}

    def call(route, sends, reads):
        method, url = route.split()
        assert method == "POST"
        answer = api.post(url, {key: given[key] for key in (word.lstrip(".") for word in sends.split()[1:])}, format="json")
        assert answer.status_code in (200, 201), answer.content
        for path in reads.split()[1:]:
            doc = answer.json()
            for key in path.lstrip(".").split("."):
                assert key in doc, path
                doc = doc[key]
        return answer.json()

    asked = call(*lines[:3])
    given["secret"] = asked["secret"]
    assert call(*lines[3:6]) == {"state": "pending"}
    admin = User.objects.create(username="admin", is_staff=True)
    login_requests.allow(asked["request"]["id"], {}, user=admin)
    assert call(*lines[3:6]) == {"state": "allowed"}
    token = call(*lines[6:9])["token"]
    assert lines[9:] == [f"header {ENDS_IN_HEADER}"]
    now = timezone.now()
    AgentSession.objects.update(created=now - timedelta(hours=11), expires_at=now + timedelta(minutes=5))
    whoami = api.get("/api/v1/agent/me/", headers={"Authorization": f"Bearer {token}"})
    assert 0 < int(whoami.headers[ENDS_IN_HEADER]) <= 300


@pytest.mark.django_db
def test_jsw_api_lead_threads():
    """Backlog 992: each call of ``jsw lead thread``, served with what jsw sends and answered with what it reads; the
    header that tells the lead the user changed them, still there after the list; and a change confirmed by its number."""
    from core import lead_threads
    from core.front_door import THREADS_HEADER
    from core.tests.test_agents import lead_for

    lines = [line for line in cases("jsw-api")["lead-threads"].stdout.splitlines() if line]
    assert lines.pop() == f"header {THREADS_HEADER}"
    api, _ = lead_for()
    told = lead_threads.add({"text": "Call the printer.", "waits_on": "lead", "ref": "https://example.com/a"}, by="s", session=None)
    values = {"text": "Pick the blue.", "waits_on": "user", "ref": "", "ending": "The dark one."}
    called, method, url = [], "", ""
    for line in lines:
        word, _, rest = line.partition(" ")
        if word in ("GET", "POST", "PATCH"):
            method, url, sent = word, rest.replace("<id>", str(told.pk)).replace("<status>", "all"), {}
        elif word == "sends":
            sent = {key.lstrip("."): values[key.lstrip(".")] for key in rest.split()}
        else:
            answer = getattr(api, method.lower())(url, **({} if method == "GET" else {"data": sent, "format": "json"}))
            assert answer.status_code in (200, 201), (url, answer.content)
            called.append((method, url.rstrip("/").rsplit("/", 1)[-1]))
            for path in rest.split():
                doc = answer.json()
                for key in path.lstrip(".").split("."):
                    doc = doc[key.removesuffix("[]")]
                    doc = doc[0] if key.endswith("[]") else doc
            if method == "GET":
                assert answer.headers[THREADS_HEADER] == api.get("/api/v1/agent/me/").headers[THREADS_HEADER] == "1"
                values["changes"] = [change["number"] for change in answer.json()["changed"]]
    assert called == [("GET", "?status=all"), ("POST", "read"), ("POST", "threads"), ("PATCH", str(told.pk)), ("POST", "close"),
                      ("POST", "reopen")]
    assert THREADS_HEADER not in api.get("/api/v1/agent/me/").headers


@pytest.mark.django_db
def test_jsw_api_backlog(tmp_path):
    """JSW-127: the lead's writes on a backlog item (``jsw backlog edit|merge|reject|reopen|done``), each route served
    with what jsw sends, answered with the item's keys the lead reads, in the order the case lists them."""
    from core import backlog
    from core.models import BacklogItem, Project
    from core.tests.test_agents import lead_for

    lines = [line for line in cases("jsw-api")["backlog"].stdout.splitlines() if line]
    project = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), jira_key="APP")
    item, other = (BacklogItem.objects.create(project=project, title=t, by="s", refs=["APP-1"]) for t in ("A", "B"))
    api, _ = lead_for(label="lead-3")
    values = {"title": "A2", "what": "More.", "why": "Because.", "urgency": "now", "impact": "high", "refs": [],
              "add_refs": ["APP-9"], "into": other.pk, "reason": "a duplicate", "issue": "APP-12"}
    answers = {}
    method = url = ""
    for line in lines:
        word, _, rest = line.partition(" ")
        if word in ("PATCH", "POST"):
            method, url = word, rest.replace("<slug>", "app").replace("<id>", str(item.pk))
            sent = {}
        elif word == "sends":
            sent = {key.lstrip("."): values[key.lstrip(".")] for key in rest.split()}
        elif word == "reads":
            route = url.rstrip("/").rsplit("/", 1)[-1]
            # Each route from the state it acts on: reopen a merged or rejected one, else merged or rejected it first.
            status = BacklogItem.objects.get(pk=item.pk).status
            if route == "reopen" and status not in ("merged", "rejected"):
                backlog.reject(item, reason="first", by="s")
            elif route != "reopen" and status in ("merged", "rejected"):
                backlog.reopen(item, by="s")
            response = api.patch(url, sent, format="json") if method == "PATCH" else api.post(url, sent, format="json")
            assert response.status_code == 200, (url, response.json())
            answers[route] = answer = response.json()
            for key in rest.split():
                assert key.lstrip(".") in answer, (url, key)
    assert list(answers) == [str(item.pk), "merge", "reject", "reopen", "done"]
    assert (answers[str(item.pk)]["title"], answers[str(item.pk)]["refs"]) == ("A2", ["APP-9"])  # refs cleared first
    assert (answers["merge"]["status"], answers["merge"]["merged_into"]) == ("merged", other.pk)
    assert (answers["reject"]["status"], answers["reject"]["reject_reason"]) == ("rejected", "a duplicate")
    assert answers["reopen"]["status"] == "new"
    assert (answers["done"]["status"], answers["done"]["issue_keys"]) == ("planned", ["APP-12"])


@pytest.mark.django_db
def test_jsw_api_backlog_tags(tmp_path):
    """Backlog 1020: an item's tags and the project's list of them (``jsw backlog add|edit|list --tag``, ``jsw backlog
    tags …``), each route served with what jsw sends, in the case's order, answered with the keys a session reads."""
    from core import backlog_tags
    from core.models import BacklogItem, Project
    from core.tests.test_agents import lead_for

    project = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), jira_key="APP")
    for name in ("chat", "runs"):
        backlog_tags.make(project, name, by="s")
    item = BacklogItem.objects.create(project=project, title="A", by="s")
    item.tags.set(project.backlog_tags.filter(name="chat"))
    api, _ = lead_for(label="lead-3")
    values = {"title": "B", "tags": ["chat"], "add_tags": ["runs"], "remove_tags": ["chat"], "into": "runs"}
    new_names, url, method, sent, called = iter(["docs", "live-chat"]), "", "", {}, []

    def read(value, path):
        for part in path.strip(".").split("."):
            value = value[part.removesuffix("[]")]
            if part.endswith("[]"):
                assert value, (url, path)
                value = value[0]

    for line in [line for line in cases("jsw-api")["backlog-tags"].stdout.splitlines() if line]:
        word, _, rest = line.partition(" ")
        if word == "sends":
            sent = {k: next(new_names) if k == "name" else values[k] for k in (key.lstrip(".") for key in rest.split())}
        elif word == "reads":
            tag = "chat" if "live-chat" not in project.backlog_tags.values_list("name", flat=True) else "live-chat"
            tag = "docs" if method == "DELETE" else tag
            at = url.replace("<slug>", "app").replace("<id>", str(item.pk)).replace("<tag>", tag)
            answer = getattr(api, method.lower())(at, **({"data": sent, "format": "json"} if sent else {}))
            assert answer.status_code in (200, 201), (method, at, answer.json())
            for path in rest.split():
                read(answer.json(), path)
            called.append(method)
        else:
            method, url, sent = word, rest, {}
    assert called == ["GET", "POST", "PATCH", "GET", "POST", "PATCH", "POST", "DELETE"]
    assert list(item.tags.values_list("name", flat=True)) == ["runs"]
    assert backlog_tags.list_tags(project) == {"tags": [{"name": "runs", "open": 2, "total": 2}]}  # chat became live-chat, then runs


@pytest.mark.django_db
def test_jsw_api_machine(tmp_path, settings, monkeypatch):
    """Jobs version 2: each call of ``jsw machine``, in the case's order, answered with the keys jsw reads."""
    from core import job_blocks
    from core.models import Event, Project
    from core.tests.job_world import Path as Way
    from core.tests.job_world import World
    from core.tests.test_agents import lead_for

    monkeypatch.setattr(job_blocks, "AGENTS", world := World(Way()))
    Project.objects.create(slug="app", name="App", repo_path=str(tmp_path))
    api, _ = lead_for()
    ids, answer, called = {}, None, []
    given = {"machine": "web-research", "input": {"topic": "Tea"}, "answer": "approve", "note": "n", "relayed": True,
             "data": [{"id": "q1", "text": "Who?"}]}

    def read(value, path):
        for part in path.strip(".").split("."):
            value = value[part.removesuffix("[]")]
            if part.endswith("[]"):
                assert value, path
                value = value[0]
        return value

    calls = [[]]
    for line in cases("jsw-api")["machine"].stdout.splitlines():
        if line.startswith(("GET ", "POST ")):
            calls.append([])
        calls[-1].append(line)
    for url, *rest in calls[1:]:
        method, route = url.split(" ")
        route = route.replace("<slug>", "app").replace("<id>", str(ids.get("job"))).replace("<card>", str(ids.get("card")))
        sends = [key.lstrip(".") for line in rest if line.startswith("sends ") for key in line.split()[1:]]
        answer = api.get(route) if method == "GET" else api.post(route, {key: given[key] for key in sends}, format="json")
        called.append(route)
        if route.endswith("/retry/"):
            assert (answer.status_code, answer.json()["error"]) == (409, f"job {ids['job']} is ended: only a stuck job is tried again")
            continue
        assert answer.status_code in (200, 201), (route, answer.json())
        for line in rest:
            if line.startswith("reads "):
                [read(answer.json(), path) for path in line.split()[1:]]
            elif line.startswith("event "):
                _, kind, path = line.split()
                event = Event.objects.filter(type=kind, subject_type="MachineJob", subject_id=ids["job"]).last()
                read({"payload": event.payload}, path)
        if method == "POST" and "job" not in ids:
            ids["job"] = answer.json()["id"]
            world.turn(Project.objects.get())  # its planner answers: the card
        if "waiting=1" in route:
            ids["card"] = answer.json()["jobs"][0]["card"]["id"]
    assert len(called) == 8


@pytest.mark.django_db
def test_jsw_api_run_show(tmp_path, client):
    """``run show``: the run's detail, with the subagents that stopped in it and never finished, as the contract says."""
    from core.models import Project
    from core.tests import claude_files as cf

    route, reads = [line for line in cases("jsw-api")["run-show"].stdout.splitlines() if line]
    project = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), jira_key="APP")
    now = timezone.now()
    run = Run.objects.create(project=project, kind="executor", status="done", session_id="s1", started=now, finished=now)
    cf.subagent(str(tmp_path), "s1", "a1", cf.Script(now).user("Go.").limit(), meta={"description": "Reader 1"})
    answer = client.get(route.split()[1].replace("<id>", str(run.pk))).json()
    assert all(key.lstrip(".") in answer for key in reads.split()[1:])
    assert answer["unfinished_subagents"] == [{"id": "a1", "description": "Reader 1", "state": "limit", "parent": ""}]
    assert set(answer["go_on"]) == {"from", "how", "refused"}


def _jsw(api, case: str, project, run, bodies: dict):
    """What a verb calls, one route after another, as the contract has it, each answer holding every key jsw reads: the
    answers by their route. ``bodies``: what is sent to the routes that take something, only keys the contract names."""
    answers, url, sends = {}, "", set()
    lines = [line for line in cases("jsw-api")[case].stdout.splitlines() if line]
    for i, line in enumerate(lines):
        word, _, rest = line.partition(" ")
        if word in ("GET", "POST"):
            method, route = word, rest
            url = rest.replace("<id>", str(run.pk)).replace("<slug>", project.slug).replace("<KEY>", run.issue_key)
            sends = set()
        elif word == "sends":
            sends = {key.lstrip(".") for key in rest.split()}
        elif word == "reads":
            body = bodies.get(route, {})
            assert set(body) == sends, (route, "every key the contract names is tried")
            response = api.post(url, body, format="json") if method == "POST" else api.get(url)
            assert response.status_code in (200, 201), (url, response.json())
            answers[route] = response.json()
            for path in rest.split():
                value = answers[route]
                for key in path.replace("[0]", ".0").strip(".").split("."):
                    value = value[int(key)] if key == "0" else value[key]
    return answers


@pytest.mark.django_db
def test_jsw_api_run_cancel_and_run_resume(tmp_path):
    """JSW-177: ``run cancel`` and ``run resume``, by a session with the ``run`` scope on the issue: recorded under its name."""
    from core.models import Event, Instance, Project
    from core.tests.test_agents import client, token_for

    project = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), jira_key="APP")
    row = Instance.objects.create(project=project, worktree_path=str(tmp_path), branch="feature/APP-7-a", issue_key="APP-7",
                                  state="running", checked_at=timezone.now())
    run = Run.objects.create(project=project, kind="executor", status="running", issue_key="APP-7", instance=row,
                             checkout_path=str(tmp_path), session_id="s1", pid=4_194_304, started=timezone.now(),
                             heartbeat_at=timezone.now())
    token, session = token_for(scopes=["read", "run"], lane=["APP-7"])
    api = client(token)
    cancelled = _jsw(api, "run-cancel", project, run, {})["/api/v1/projects/<slug>/runs/<id>/cancel/"]
    assert (cancelled["status"], cancelled["finished"], cancelled["error"]) == ("cancelled", None, f"cancelled by {session.label} for s")
    assert Event.objects.get(type="run.cancelled").payload["by"] == f"{session.label} for s"
    Run.objects.filter(pk=run.pk).update(finished=timezone.now() - timedelta(days=2, hours=1))
    old = _jsw(api, "run-show", project, run, {})["/api/v1/runs/<id>/"]["ended_long_ago"]  # what `run resume` says of it
    assert (old["days"], old["issue_done"], old["request_failed"]) == (2, "", None) and old["ended"].endswith("Z")
    route = "/api/v1/projects/<slug>/runs/<id>/resume/"
    answers = _jsw(api, "run-resume", project, run, {route: {"now": False, "note": "The port is 5432.", "anyway": True}})
    assert answers["/api/v1/issues/<KEY>/work/"]["runs"]["executor"][0]["go_on"] == {"from": run.pk, "how": "continue", "refused": ""}
    assert (answers[route]["revises"], answers[route]["note"], answers[route]["status"]) == (run.pk, "The port is 5432.", "queued")


@pytest.mark.django_db
def test_jsw_api_relink(tmp_path, monkeypatch):
    """JSW-128: what ``run relink`` calls and reads, as the app answers it: the run's project from its detail, then the
    relink route (the lead's), answered with the run read again and ``relinked``."""
    from core.models import Project
    from core.tests.test_agents import lead_for

    lines = [line for line in cases("jsw-api")["relink"].stdout.splitlines() if line]
    project = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), jira_key="APP")
    run = Run.objects.create(project=project, kind="assigner", status="done", started=timezone.now(),
                             finished=timezone.now())
    monkeypatch.setattr(setup_runs, "world_keys", lambda _run: ["APP-12"])
    api, _ = lead_for()
    url = ""
    for line in lines:
        word, _, rest = line.partition(" ")
        if word in ("GET", "POST"):
            method, url = word, rest.replace("<id>", str(run.pk)).replace("<slug>", "app")
        elif word == "reads":
            response = api.post(url, {}, format="json") if method == "POST" else api.get(url)
            assert response.status_code == 200, (url, response.json())
            answer = response.json()
            for key in rest.split():
                assert key.lstrip(".") in answer, (url, key)
    assert (answer["issue_keys"], answer["relinked"]["now"]) == (["APP-12"], ["APP-12"])


# --- the skills' markers ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(EXPECTED["assigner-report"]))
def test_assigner_report(name):
    """JSW-128: the assigner's report line (it tells the report from a question; Jira is the record), and the note's
    first line a backlog request's run is started with."""
    case = cases("assigner-report")[name]
    if name == "note":
        assert case.lines[0] == setup_runs.REQUEST_LINE.format(id=75) and case.attrs["reads"] == "request"
        return
    got = setup_runs.assignment_of(case.text)
    assert (got == setup_runs.ASSIGNMENT_MARKER) == (case.attrs["reads"] == "report")


@pytest.mark.parametrize("name", sorted(EXPECTED["run-marks"]))
def test_run_marks(name):
    """JSW-128: a handover's brief and a job's output end with their mark (``run_mark``); the brief is stored without
    it (``late_text``), and a job's prompts ask for its own."""
    case = cases("run-marks")[name]
    assert (setup_runs.run_mark(case.text) or "-") == case.attrs["reads"]
    if name == "handover":
        assert setup_runs.RUN_MARKS["handover"] not in lead_start.late_text(case.text)
    if name == "context-limit":  # the app's own message asks for it, and the run's report is kept without it
        assert context_limit.MARK in context_limit.TOLD.format(begins="", context=1, limit=1, mark=context_limit.MARK)
        assert context_limit.report_of([{"result": case.text}]).endswith("the export's rows.")
    if name == "job":
        assert setup_runs.RUN_MARKS["job"] in jobs.JOB_FRAME and setup_runs.RUN_MARKS["job"] in jobs.AGENT_PROMPT


@pytest.mark.parametrize("name", sorted(EXPECTED["qa-plan-line"]))
def test_qa_plan_line(name):
    case = cases("qa-plan-line")[name]
    kind, _ = qa.plan_line(case.text)
    assert kind == ("" if case.attrs["reads"] == "-" else case.attrs["reads"])


@pytest.mark.parametrize("name", sorted(EXPECTED["resolve-markers"]))
def test_resolve_markers(name):
    case = cases("resolve-markers")[name]
    if name == "note":
        assert case.lines[0] == resolutions.MODE_LINE and resolutions.SENSITIVE_LINE in case.lines
        return
    _, outcome = resolutions.resolver_marker(case.text)
    assert outcome == ("" if case.attrs["reads"] == "-" else case.attrs["reads"])


@pytest.mark.parametrize("name", sorted(EXPECTED["reviewer-note"]))
def test_reviewer_note(name):
    case = cases("reviewer-note")[name]
    if name == "note-resolution-review":
        assert case.attrs["reads"] == "resolution-review" and case.lines[0] == resolutions.REVIEW_LINE
    else:
        assert case.attrs["reads"] == "qa-report"
        assert case.lines[0].startswith("qa-report=/") and case.lines[0].endswith(f"/{qa.REPORT}")
    # The verdict is the jsw/review record (JSW-87), and its report's verdict line is gone (JSW-93): nothing reads it.
    assert not hasattr(setup_runs, "review_verdict") and not hasattr(setup_runs, "VERDICT_LINE_RE")


@pytest.mark.parametrize("name", sorted(EXPECTED["reviewer-report"]))
def test_reviewer_report(name):
    """The reviewer's report's own line (JSW-93): what tells its report from a later reply (``report_rank``)."""
    case = cases("reviewer-report")[name]
    text = "\n".join(case.lines)
    assert bool(setup_runs.REVIEW_STATUS_RE.search(text)) == (case.attrs["reads"] == "report")


@pytest.mark.parametrize("name", sorted(EXPECTED["record-review"]))
def test_record_review(name):
    """Each case of the jsw/review record, through the validity rule the machine applies too (``parse_record``); a
    case's ``creator`` is ``bot`` (the PAT's account) or another."""
    case = cases("record-review")[name]
    status = dict(line.split("=", 1) for line in case.lines)
    status["creator"] = "acme-bot" if status["creator"] == "bot" else "someone"
    assert machine.parse_record(status, "acme-bot") == case.attrs["reads"]
    assert machine.parse_record({**status, "creator": "acme-bot"}, "") == "invalid"  # no viewer read: nothing counts
    if case.attrs["reads"] != "invalid":
        kind, ident = machine.record_run(status["description"])
        assert (kind, ident) in {("app", "412"), ("session", "4f1c2a9e-0b7d-4c3e-9a51-6d2f8e0b1c47")}


@pytest.mark.parametrize("name", sorted(EXPECTED["record-land"]))
def test_record_land(name):
    """Each case of the jsw/land record (JSW-88: the lander's, on its commit), through the same validity rule."""
    case = cases("record-land")[name]
    status = dict(line.split("=", 1) for line in case.lines)
    status["creator"] = "acme-bot" if status["creator"] == "bot" else "someone"
    assert machine.parse_record(status, "acme-bot") == case.attrs["reads"]
    assert machine.parse_record({**status, "creator": "acme-bot"}, "") == "invalid"


@pytest.mark.parametrize("name", sorted(EXPECTED["record-qa"]))
def test_record_qa(name):
    """Each case of the jsw/qa record (JSW-90: a story's QA round, the user's override included), through the same
    validity rule; a passed, failed or incomplete record names its run, an override none."""
    case = cases("record-qa")[name]
    status = dict(line.split("=", 1) for line in case.lines)
    status["creator"] = "acme-bot" if status["creator"] == "bot" else "someone"
    assert machine.parse_record(status, "acme-bot") == case.attrs["reads"]
    assert machine.parse_record({**status, "creator": "acme-bot"}, "") == "invalid"
    assert machine.parse_record({**status, "context": "jsw/review"}, "acme-bot") == "invalid"  # a QA text is no review
    if case.attrs["reads"] in {"passed", "failed", "incomplete"}:
        assert machine.record_run(status["description"]) in {
            ("app", "415"), ("session", "4f1c2a9e-0b7d-4c3e-9a51-6d2f8e0b1c47")}
    if case.attrs["reads"] == "override":
        assert machine.record_run(status["description"]) is None


@pytest.mark.parametrize("name", sorted(EXPECTED["story-findings"]))
def test_story_findings(name):
    """Each case of a story's findings line (JSW-90), as ``parse_finding`` reads it: its kind, or none."""
    case = cases("story-findings")[name]
    got = machine.parse_finding(case.lines[0])
    want = case.attrs["reads"]
    assert (got or {}).get("kind", "-") == want
    if name == "dismissed":
        assert got == {"kind": "dismissed", "id": "10240", "reason": "not this story's: filed as its own issue"}
    if name == "taken":
        assert got == {"kind": "taken", "ids": ["10231", "10240"], "into": "XX-46"}
    if name == "finding":
        assert got["text"].startswith("QA round 1, plan XX-43 step 4: ")


@pytest.mark.parametrize("name", LAND)
def test_repos_land(name):
    """The lander's cases, kept as the plugin's (JSW-92: the app runs it only through repos.sh merge, never reads it)."""
    case = cases("repos-land")[name]
    kind, want = LAND[name]
    assert any(line.startswith(f"{kind}={want}") for line in case.stdout.splitlines()), case.stdout

@pytest.mark.parametrize("name", sorted(EXPECTED["qa-markers"]))
def test_qa_markers(name):
    case = cases("qa-markers")[name]
    if name == "note":
        keys = [line.split("=", 1)[0] for line in case.lines]
        assert keys == ["plan", "evidence", "previous", "since"]  # note_for's, and the evidence= prompt() adds
        return
    _, outcome = qa.marker_of(case.text)
    assert outcome == ("" if case.attrs["reads"] == "-" else case.attrs["reads"])


@pytest.mark.parametrize("name", sorted(EXPECTED["setup-markers"]))
def test_setup_markers(name):
    """The stack plugin's markers (JSW-132): the outcome, and the branch to deliver (none on a NOT WRITTEN)."""
    header, found = load("setup-markers")
    assert "core/setup_runs.py" in header["parser"][0]
    assert all(s.startswith("plugins/stack/skills/") for s in header["source"])  # the stack plugin's skills
    case = found[name]
    marker, outcome, branch = setup_runs.marker_of(case.text)
    assert outcome == ("" if case.attrs["reads"] == "-" else case.attrs["reads"])
    if outcome in ("", "not_written"):
        assert branch == ""
        return
    assert branch.startswith("stack/")
    if outcome == "trial_failed":
        assert setup_runs.trial_step(marker) in ("start", "clone (scratch main checkout)")


@pytest.mark.parametrize("name", DELIVER)
def test_repos_deliver(name):
    header, found = load("repos-deliver")
    assert "core/setup_runs.py" in header["parser"][0]
    case, (code, urls) = found[name], DELIVER[name]
    assert case.code == code
    answer = setup_runs.parse_deliver(case.stdout)
    assert [r["url"] for r in answer["rows"]] == urls
    assert all(r["action"] in ("created", "exists") and r["pr"] for r in answer["rows"])
    assert bool(answer["error"]) == (code != 0)
    if name not in ("no-branch", "nothing"):  # refused before its rows: no branch= or base=
        assert answer["branch"] in ("stack/build", "stack/survey") and answer["base"] == "development"


def test_lead_start_line_and_handover(settings):
    found = cases("lead-start")
    start = found["start"]
    code = start.lines[0].split()[1]
    after = "\n".join(start.lines[1:])
    line = lead_start.start_line(code, instructions=None, after=after)
    assert line.endswith(lead_start.sh_quote(start.text.rstrip("\n")))
    older = found["start-with-threads"]  # a brief that still has the section goes on the line as it is
    line = lead_start.start_line(code, instructions=None, after="\n".join(older.lines[1:]))
    assert line.endswith(lead_start.sh_quote(older.text.rstrip("\n")))
    assert found["start-first"].lines == [f"{lead_start.LEAD_SKILL} {code}"]
    assert lead_start.start_line(code, instructions=None).endswith(lead_start.sh_quote(found["start-first"].lines[0]))
    assert found["handover-late"].lines == [f"{lead_start.HANDOVER_SKILL} mode=late"]
    assert setup_runs.prompt(Run(kind="handover")) == found["handover-late"].text


def test_stack_main_verbs():
    """The stack contract's main checkout verbs (item 410; contract 3 since JSW-133), each ending on one JSON line: the Discard reads discard's
    (``instance_ops.DISCARDED_RE``), repos.sh playground clone's; a near-miss is none."""
    for name, case in cases("stack-main-verbs").items():
        reads = case.attrs["reads"]
        assert bool(instance_ops.DISCARDED_RE.search(case.text)) == (reads == "discarded"), name
        if reads == "-":
            continue
        line = json.loads([ln for ln in case.text.splitlines() if ln.startswith("{")][-1])
        key = "busy" if reads == "unknown" else reads
        assert list(line) == [key], name
        if reads == "unknown":
            assert list(line["busy"].values()) == [None]  # can't tell is null, never idle


def test_stack_verbs():
    """A project's ./stack (stack contract 4, JSW-133): a start's last line (its N and its URLs), a failed step, and
    status's first line, which names the instance (``instances.parse_status_instance``: the Instances tab's N and owner).
    An old contract's URL line (no N) gives no N."""
    found = cases("stack-verbs")
    assert instance_ops.parse_urls(found["urls"].text) == {
        "web app": "http://i69.localhost:23206", "API docs": "http://i69.localhost:23204/api/docs/"}
    assert instance_ops.parse_start_instance(found["urls"].text) == 69
    assert instance_ops.failed_step(found["step-failed"].text) == found["step-failed"].attrs["reads"]
    why = instance_ops.not_done(found["not-done"].text)  # its failed step's alone
    assert why.startswith("NOT DONE: ") and found["not-done"].attrs["reads"] in why and "notice" not in why
    assert instance_ops.not_done(found["step-failed"].text) == ""
    for name in ("status-instance", "status-none", "status-main"):
        got = instances.parse_status_instance(found[name].text)
        assert str(got["instance"]) == found[name].attrs["reads"], name
    assert instances.parse_status_instance(found["status-instance"].text)["owner"] == "/home/u/proj-worktrees/worktree-JSW-133"
    assert instance_ops.parse_start_instance(found["near-miss-old-urls"].text) is None
