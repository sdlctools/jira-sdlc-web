"""JSW-21: merging from the app, through a landing queue.

The plugin's real ``gh.sh`` runs a fake ``gh`` (``FAKE_GH``, on ``PATH``): it keeps each PR's state in
``$HOME/gh/state.json``, logs every call it gets, merges, answers ``pr view`` and the Actions API (a
commit's runs, a run's jobs) from files, refuses ``pr checks`` as GitHub refuses the project's PAT
(JSW-28), and fails a merge when ``$HOME/gh/fail-merge-<slug>-<n>`` exists. ``repos.sh`` is a fake
too (``FAKE_REPOS``): its ``next`` (the story machine, JSW-92) prints ``$HOME/gh/next-<KEY>.txt``, else reads the issue's
PRs from ``$HOME/gh/prs-<KEY>.json`` and their state from the same file. A ``$HOME/gh/paused-<KEY>`` file pauses it
(JSW-32): a state not merged reads ``conflict``, with the file's text as its reason; ``$HOME/gh/unknown-<KEY>`` makes it
an ``unknown`` read (exit 4). Its ``conflicts`` verb prints ``$HOME/gh/conflicts-<KEY>.tsv`` (rows after the header: with
six columns, the header with ``sensitive`` and ``recipe``, JSW-33), else the root's clean row, and logs each call;
``$HOME/gh/conflicts-fail-<KEY>`` makes it fail (exit 1).
"""

import json
import os
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.utils import timezone

from core import landing as landings
from core.git_sync import sync_project_git
from core.instances import sync_project_instances
from core.landing import LandingRefused, behind, merge_check, queue_landing, run_landing
from core.models import Event, Instance, JiraIssue, Landing, Project, Run
from core.tests.stack_doc import record_branches
from core.tests.test_instances import GIT, _git, home, make_repo, staff  # noqa: F401 - fixtures

FAKE_GH = r"""#!/usr/bin/env python3
import json, os, sys
home = os.environ["HOME"]
d = os.path.join(home, "gh")
args = sys.argv[1:]
with open(os.path.join(d, "log"), "a") as log:
    log.write(" ".join(args) + (" token" if os.environ.get("GH_TOKEN") else " NO-TOKEN")
              + (f" landing={os.environ['JSW_LANDING']}" if os.environ.get("JSW_LANDING") else "") + "\n")
state_path = os.path.join(d, "state.json")
state = json.load(open(state_path)) if os.path.exists(state_path) else {}
def flag(name):
    return args[args.index(name) + 1] if name in args else ""
def name(slug, n):
    return slug.replace("/", "_") + "-" + n
if args[:2] == ["pr", "merge"]:
    n, slug = args[2], flag("-R")
    if "--merge" not in args:
        sys.exit("a merge strategy is required")
    if os.path.exists(os.path.join(d, "fail-merge-" + name(slug, n))):
        sys.stderr.write("GraphQL: Pull request is not mergeable: the base branch policy prohibits the merge\n")
        sys.exit(1)
    view = os.path.join(d, "view-" + name(slug, n) + ".json")
    head = json.load(open(view)).get("headRefOid") if os.path.exists(view) else "a" * 40
    if "--match-head-commit" in args and flag("--match-head-commit") != head:
        sys.stderr.write("GraphQL: Head branch was modified. Review and try the merge again. (mergePullRequest)\n")
        sys.exit(1)
    state[f"{slug}#{n}"] = "MERGED"
    json.dump(state, open(state_path, "w"))
    sys.exit(0)
if args[:2] == ["pr", "comment"]:  # merge by policy's record on the PR (JSW-44)
    if os.path.exists(os.path.join(d, "fail-comment")):
        sys.exit("GraphQL: Resource not accessible by personal access token (addComment)")
    sys.exit(0)
if args[:2] == ["pr", "checks"]:  # the PAT can't read check runs: the app must never ask (JSW-28)
    sys.stderr.write("GraphQL: Resource not accessible by personal access token (repository.pullRequest.statusCheckRollup)\n")
    sys.exit(1)
if args[:2] == ["pr", "view"]:
    n, slug = args[2], flag("-R")
    path = os.path.join(d, "view-" + name(slug, n) + ".json")
    if os.path.exists(path):
        print(open(path).read())
        sys.exit(0)
    print(json.dumps({"files": [{"path": "README.md"}], "additions": 3, "deletions": 1, "changedFiles": 1,
                      "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN", "headRefOid": "a" * 40}))
    sys.exit(0)
if args[:1] == ["api"] and "/actions/" in args[1]:
    # actions/runs?head_sha=<sha> from runs-<sha>.json, actions/runs/<id>/jobs from jobs-<id>.json; a file
    # actions-error holds the stderr line of a refusal (a 403).
    if os.path.exists(os.path.join(d, "actions-error")):
        sys.stderr.write(open(os.path.join(d, "actions-error")).read())
        sys.exit(1)
    if args[1].endswith("/actions/runs?per_page=100"):  # the plain list (contracts/gh.txt): runs-plain.json, else none
        path, empty = os.path.join(d, "runs-plain.json"), {"total_count": 0, "workflow_runs": []}
    elif "head_sha=" in args[1]:
        sha = args[1].split("head_sha=")[1].split("&")[0]
        path, empty = os.path.join(d, "runs-" + sha + ".json"), {"total_count": 0, "workflow_runs": []}
    else:
        path, empty = os.path.join(d, "jobs-" + args[1].split("/runs/")[1].split("/")[0] + ".json"), {"jobs": []}
    print(open(path).read() if os.path.exists(path) else json.dumps(empty))
    sys.exit(0)
if args[:1] == ["api"] and "/commits/" in args[1]:  # a head's full sha (merge by policy's record read, JSW-92)
    short = args[1].split("/commits/")[1]
    print((short * 4)[:40])
    sys.exit(0)
if args[:2] == ["api", "graphql"] and "pullRequest(number:" in flag("-f"):  # how a PR merged (contracts/gh.txt, pr-merged):
    # merged-at-<slug>-<n>, else now once it has; its head merged-head-<slug>-<n>, else the head every PR has here; by
    # merged-by-<slug>-<n>, else the PAT's account, bot
    import datetime, re
    owner, repo, n = re.search(r'owner: "([^"]+)", name: "([^"]+)"\) { pullRequest\(number: ([0-9]+)\)', flag("-f")).groups()
    path = os.path.join(d, "merged-at-" + name(owner + "/" + repo, n))
    if os.path.exists(path) and open(path).read() == "fail":
        sys.exit("gh: Bad Gateway (HTTP 502)")
    def of(what, other):
        found = os.path.join(d, f"merged-{what}-" + name(owner + "/" + repo, n))
        return open(found).read() if os.path.exists(found) else other
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    at = of("at", now if state.get(f"{owner}/{repo}#{n}") == "MERGED" else "")
    print("\t".join([at, of("head", "a" * 40), of("by", "bot") if at else "", "bot"]))
    sys.exit(0)
if args[:2] == ["api", "graphql"]:  # a commit's jsw/review (contracts/gh.txt, review-status): review-<sha>.json, else none
    import re
    oid = re.search(r'oid: "([0-9a-f]{40})"', flag("-f")).group(1)
    path = os.path.join(d, "review-" + oid + ".json")
    context = json.load(open(path)) if os.path.exists(path) else None
    print(json.dumps({"data": {"viewer": {"login": "bot"}, "repository": {"object": {"status": {"context": context}}}}}))
    sys.exit(0)
if args[:1] == ["api"] and "/branches/" in args[1]:
    print(open(os.path.join(d, "tip")).read().strip() if os.path.exists(os.path.join(d, "tip")) else "0" * 40)
    sys.exit(0)
sys.exit("fake gh: unexpected " + " ".join(args))
"""

FAKE_REPOS = r"""#!/usr/bin/env bash
exec python3 - "$@" <<'PY'
import json, os, re, sys
d = os.path.join(os.environ["HOME"], "gh")
state_path = os.path.join(d, "state.json")
state = json.load(open(state_path)) if os.path.exists(state_path) else {}
if sys.argv[1] == "land" and "--check" in sys.argv:  # the lander's rule: covers-<sha> holds what it covers
    sha = sys.argv[sys.argv.index("--commit") + 1]
    covers = os.path.join(d, f"covers-{sha}")
    # JSW-102: check=unknown for as many reads as the file says ("N"), or after K reads that answer ("K N")
    unknown = os.path.join(d, f"check-unknown-{sha}")
    counts = [int(x) for x in open(unknown).read().split()] if os.path.exists(unknown) else [0]
    skip, left = (counts if len(counts) == 2 else [0, counts[0]])
    if skip > 0:
        open(unknown, "w").write(f"{skip - 1} {left}")
    elif left > 0:
        open(unknown, "w").write(str(left - 1))
        print(f"commit={sha}\nrecord=landed\ncovers=-\ncheck=unknown: web {sha[:12]}: GitHub's commit-to-PR index has "
              "none yet (it fills after a merge): read again")
        sys.exit(4)
    if not os.path.exists(covers) or os.path.exists(os.path.join(d, f"not-lander-{sha}")):
        print(f"commit={sha}\nrecord=none\ncovers=-\ncheck=not-lander: its subject isn't '<KEY>: land <members>'")
        sys.exit(1)
    print(f"commit={sha}\nrecord=landed\ncovers={open(covers).read().strip()}\ncheck=lander: 1 lander commit(s)")
    sys.exit(0)
if sys.argv[1] == "land":  # the lander (JSW-88): the pointers onto the root's branch; its PR opened when none
    key = sys.argv[2]
    with open(os.path.join(d, "land-log"), "a") as log:
        log.write(" ".join(sys.argv[1:]) + "\n")
    if os.path.exists(os.path.join(d, f"nothing-{key}")):
        print(f"result=nothing\nkey={key}\nbranch=-\ncommit=-\nmembers=-\npr=-\nreason={key} is stopped, not landing: decide")
        sys.exit(0)
    if os.path.exists(os.path.join(d, f"refuse-land-{key}")):
        print(f"result=refused\nkey={key}\nbranch=-\ncommit=-\nmembers=-\npr=-\nreason=landing is locked by someone")
        sys.exit(1)
    prs = json.load(open(os.path.join(d, f"prs-{key}.json")))
    root = next(p for p in prs if p["repo"] == ".")
    state[f"{root['slug']}#{root['n']}"] = state.get(f"{root['slug']}#{root['n']}", "OPEN") if state.get(f"{root['slug']}#{root['n']}", "none") != "none" else "OPEN"
    json.dump(state, open(state_path, "w"))
    open(os.path.join(d, f"landed-{key}"), "w").write("staged")
    lander = "c" * 40   # the lander's commit: the landing PR's head now, covering what was approved under it
    view = os.path.join(d, "view-" + root["slug"].replace("/", "_") + "-" + str(root["n"]) + ".json")
    under = json.load(open(view)).get("headRefOid", "a" * 40) if os.path.exists(view) else ""
    json.dump({"files": [], "additions": 0, "deletions": 0, "changedFiles": 1, "mergeable": "MERGEABLE",
               "mergeStateStatus": "CLEAN", "headRefOid": lander}, open(view, "w"))
    open(os.path.join(d, f"covers-{lander}"), "w").write(under or "base")
    print(f"result=landed\nkey={key}\nbranch=feature/{key}-x\ncommit={lander}\nmembers=web\n"
          f"pr={root['url']}\nrecord=v1 landed · {key} · web\nreason=moved web on feature/{key}-x")
    sys.exit(0)
if sys.argv[1] == "next":  # the machine's read (JSW-92): next-<KEY>.txt, else one built from the PRs' state
    key = sys.argv[2]
    path = os.path.join(d, f"next-{key}.txt")
    if os.path.exists(path):
        print(open(path).read(), end="")
        sys.exit(0)
    found = os.path.join(d, f"prs-{key}.json")
    prs = json.load(open(found)) if os.path.exists(found) else []
    states = [state.get(f"{p['slug']}#{p['n']}", "none") for p in prs]
    st = "merged" if states and all(s == "MERGED" for s in states) else "approved" if "OPEN" in states else "in-progress"
    act = ("merge", "user") if st == "approved" else ("-", "-")
    why = f"fake next reads {st}"
    paused = os.path.join(d, f"paused-{key}")  # the pause is the machine's conflict (JSW-92)
    if st != "merged" and os.path.exists(paused):
        st, act, why = "conflict", ("resolve", "model"), open(paused).read().strip()
    code = 0
    if os.path.exists(os.path.join(d, f"unknown-{key}")):  # a fetch failed: the state can't be read (exit 4)
        st, act, why, code = "unknown", ("retry", "-"), "conflicts unknown for app: fetch failed", 4
    print(f"key={key}\nkind=single\nstory=-\nbranch=feature/{key}-x\nbase=development\nstate={st}\naction={act[0]}\n"
          f"who={act[1]}\ncode=-\nfrom=-\nrefresh=at-gates\nbehind=no\nblocked_by=-\nnotice=-\nreason={why}")
    for p in prs:  # checks= (contracts/repos-next.txt): a PR's `checks`, "<why> <workflow>…"
        if p.get("checks"):
            print(f"checks={p['slug']}#{p['n']} {p['checks']}")
    print("repo\tslug\tpr\tstate\tbase\thead\treview\tci")
    for p, s in zip(prs, states):
        head = os.path.join(d, "head-" + p["slug"].replace("/", "_") + "-" + str(p["n"]))  # a push since (a lander's)
        print("\t".join([p["repo"], p["slug"], str(p["n"]), s, p.get("base", "development"),
                         open(head).read().strip() if os.path.exists(head) else "a" * 12, "success", p.get("ci", "-")]))
    sys.exit(code)
if sys.argv[1] == "merge":  # repos.sh merge through the app's entry (JSW-92: contracts/repos-merge.txt, user-entry.txt)
    key = sys.argv[2]
    names = ("JSW_ENTRY", "JSW_ENTRY_SECRET", "JSW_URL", "JSW_RUN", "JSW_USER_SH", "JSW_TOKEN", "CLAUDE_CODE_SESSION_ID",
             "JSW_HOLDER")
    with open(os.path.join(d, "merge-log"), "a") as log:
        log.write(json.dumps({"argv": sys.argv[1:], "env": {k: os.environ.get(k) for k in names}, "cwd": os.getcwd()}) + "\n")
    answers = os.path.join(d, f"merge-{key}.json")  # [{exit, out}]: each call takes the first; none left, it merges
    queue = json.load(open(answers)) if os.path.exists(answers) else []
    if queue:
        first = queue.pop(0)
        json.dump(queue, open(answers, "w"))
        print(first["out"], end="")
        sys.exit(first["exit"])
    prs = json.load(open(os.path.join(d, f"prs-{key}.json")))
    out = [f"entry={os.environ.get('JSW_ENTRY')} user", f"key={key}"]
    for p in sorted(prs, key=lambda p: p["repo"] == "."):  # the members first, the root's last
        if state.get(f"{p['slug']}#{p['n']}") == "OPEN":
            state[f"{p['slug']}#{p['n']}"] = "MERGED"
            out.append(f"merged={p['repo']} {p['slug']}#{p['n']} {'b' * 12}")
    json.dump(state, open(state_path, "w"))
    print("\n".join([*out, "landed=-", f"notice={key} ready-for-done", "state=merged"]))
    sys.exit(0)
branch = sys.argv[sys.argv.index("--branch") + 1]
key = re.search(r"[A-Z]+-\d+", branch).group(0)
if sys.argv[1] == "conflicts":
    with open(os.path.join(d, "conflicts-log"), "a") as log:
        log.write(" ".join(sys.argv[1:]) + "\n")
    if os.path.exists(os.path.join(d, f"conflicts-fail-{key}")):
        sys.exit("fatal: unable to access origin")
    rows = os.path.join(d, f"conflicts-{key}.tsv")
    text = open(rows).read().rstrip("\n") if os.path.exists(rows) else ".\torigin/development\tclean\t-"
    six = all(line.count("\t") == 5 for line in text.splitlines())
    print("repo\tagainst\tresult\tfiles" + ("\tsensitive\trecipe" if six else ""))
    print(text)
    sys.exit(0)
sys.exit("fake repos.sh: unexpected " + " ".join(sys.argv[1:]))
PY
"""


def _executable(path: Path, text: str) -> Path:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture
def gh(tmp_path, home, monkeypatch, settings):  # noqa: F811
    """The fake gh on PATH (behind the plugin's real gh.sh) and the fake repos.sh; ``$HOME/gh`` is their state."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _executable(bin_dir / "gh", FAKE_GH)
    settings.JSW_REPOS_SH = _executable(tmp_path / "fake-repos.sh", FAKE_REPOS)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    state = home / "gh"
    state.mkdir()
    return state


@pytest.fixture
def project(tmp_path, home, gh):  # noqa: F811
    repo = make_repo(tmp_path)
    (repo / ".jst").mkdir()
    # The whole credential group (JSW-37: the plugin refuses a partial set), dummy values.
    (repo / ".jst" / "jira-sdlc-tools.local.env").write_text("GITHUB_PAT_TOKEN = fake-pat-token\n" + "".join(
        f"JIRA_{r}_EMAIL = {r.lower()}@example.invalid\nJIRA_{r}_TOKEN = fake\n" for r in ("ASSIGNER", "EXECUTOR", "REVIEWER")))
    p = Project.objects.create(slug="demo", name="Demo", repo_path=str(repo), jira_key="DEM")
    sync_project_git(p)
    sync_project_instances(p)
    return p


def _row(project, key):
    return Instance.objects.get(project=project, issue_key=key)


def _prs(gh, key, *prs, state="OPEN"):  # noqa: F811
    (gh / f"prs-{key}.json").write_text(json.dumps(list(prs)))
    path = gh / "state.json"
    known = json.loads(path.read_text()) if path.exists() else {}
    known.update({f"{p['slug']}#{p['n']}": state for p in prs if p["repo"] == "." or state != "none"})
    path.write_text(json.dumps(known))


def _pr(repo, n, slug="o/app"):
    return {"repo": repo, "slug": slug, "n": n, "url": f"https://github.com/{slug}/pull/{n}"}


def _approve(instance, outcome="approved"):
    return Run.objects.create(project=instance.project, kind="reviewer", status="done", outcome=outcome,
                              marker="APPROVED — looks good" if outcome == "approved" else "CHANGES REQUESTED — no",
                              checkout_path=instance.worktree_path, issue_key=instance.issue_key, instance=instance,
                              finished=timezone.now())


def _merges(gh):  # noqa: F811
    log = gh / "log"
    return [line.split()[2] + " " + line.split()[4] for line in (log.read_text() if log.exists() else "").splitlines()
            if line.startswith("pr merge")]


def _land(instance):
    landing = queue_landing(instance, by="s")
    run_landing(landing.pk)
    landing.refresh_from_db()
    return landing


def _merge_calls(gh):  # noqa: F811
    log = gh / "merge-log"
    return [json.loads(line) for line in (log.read_text() if log.exists() else "").splitlines()]


def _answers(gh, key, *answers):  # noqa: F811
    """repos.sh merge's next answers for ``key``, in order (``(exit, out)``); once they are used up it merges."""
    (gh / f"merge-{key}.json").write_text(json.dumps([{"exit": code, "out": out} for code, out in answers]))


@pytest.mark.django_db
def test_a_landing_runs_repos_sh_merge_with_its_own_entry_and_records_what_it_merged(project, gh, monkeypatch):  # noqa: F811
    """JSW-92: the landing is the plugin's merge, as the user's user.sh merge is: repos.sh merge <KEY> with the landing's
    entry (its id, its secret, where the app is) and nothing of a run or a session, whatever the worker's own
    environment holds. The app keeps only what merge printed (contracts/repos-merge.txt)."""
    monkeypatch.setenv("JSW_RUN", "77")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "a-conversation")
    monkeypatch.setenv("JSW_USER_SH", "1")
    from core.models import UserEntry

    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    (gh / "tip").write_text("a" * 40)
    landing = _land(one)
    assert landing.status == "done", landing.error
    [call] = _merge_calls(gh)
    assert call["argv"][:2] == ["merge", "DEM-1"] and "--land" not in call["argv"] and call["cwd"] == one.worktree_path
    env = call["env"]
    [entry] = UserEntry.objects.filter(landing=landing)  # the app's confirmed entry, one per merge call
    assert (entry.command, entry.issue_key, entry.started, entry.requested_by) == ("merge", "DEM-1", "user", "s")
    assert env["JSW_ENTRY"] == str(entry.pk) and env["JSW_ENTRY_SECRET"] == entry.secret and len(entry.secret) >= 32
    assert env["JSW_URL"].startswith("http")
    assert (env["JSW_RUN"], env["JSW_USER_SH"], env["JSW_TOKEN"], env["CLAUDE_CODE_SESSION_ID"]) == (None,) * 4
    assert landing.merged == ["o/app#11"]
    assert [s["step"] for s in landing.steps] == ["merge", "notice", "merged", "conflicts"]
    assert landing.tips == [{"repo": ".", "slug": "o/app", "base": "development", "sha": "a" * 40}]
    assert [e.type for e in Event.objects.filter(subject_type="Landing")] == [
        "landing.queued", "landing.started", *["landing.step"] * 4, "landing.finished"]


@pytest.mark.django_db
def test_two_landings_run_in_order_and_the_second_says_it_waits(project, gh):  # noqa: F811
    one, two = _row(project, "DEM-1"), _row(project, "DEM-2")
    _prs(gh, "DEM-1", _pr(".", 11))
    _prs(gh, "DEM-2", _pr(".", 12))
    first, second = queue_landing(one, by="s"), queue_landing(two, by="s")
    assert landings.landing_payload(second)["after"] == ["DEM-1"]
    with pytest.raises(LandingRefused, match="already queued"):
        queue_landing(one, by="s")
    run_landing(first.pk)
    assert landings.landing_payload(Landing.objects.get(pk=second.pk))["after"] == []
    run_landing(second.pk)
    assert [c["argv"][1] for c in _merge_calls(gh)] == ["DEM-1", "DEM-2"]
    assert set(Landing.objects.values_list("status", flat=True)) == {"done"}


@pytest.mark.django_db
def test_a_refused_merge_fails_the_landing_with_merges_reason(project, gh):  # noqa: F811
    """What merge refuses is merge's to say: no approval on a head, a push since, a conflict. The app keeps no copy of
    those rules and never pauses: the landing fails with the reason, and Merge is asked again later."""
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _answers(gh, "DEM-1", (1, "key=DEM-1\nlanding=1 user\nerror=DEM-1: no jsw/review success covers o/app#11's head "
                              "456789abcdef: review it first\n"))
    landing = _land(one)
    assert landing.status == "failed" and landing.merged == [] and landing.tips == []
    assert landing.error == "not merged: DEM-1: no jsw/review success covers o/app#11's head 456789abcdef: review it first"
    assert landing.steps[-1]["ok"] is False


@pytest.mark.django_db
def test_a_storys_qa_hold_refuses_another_issues_landing_naming_the_story(project, gh):  # noqa: F811
    """Item 250: the hold is merge's own check (under the landing lock): the app's landing of another issue merges
    nothing, and its reason names the story."""
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _answers(gh, "DEM-1", (1, "key=DEM-1\nlanding=1 user\nerror=landing is held for DEM-40's QA "
                              "(JST_STORY_QA_ON_REFRESH=hold) since 5s ago (refs/jsw/lock/landing): it lands first\n"))
    landing = _land(one)
    assert landing.status == "failed" and landing.merged == [] and "held for DEM-40's QA" in landing.error
    assert json.loads((gh / "state.json").read_text())["o/app#11"] == "OPEN"


@pytest.mark.django_db
def test_ci_still_running_is_waited_for_by_its_field_then_the_merge_runs_again(project, gh, settings):  # noqa: F811
    """The CI wait is the app's: merge stops on ``ci=pending`` (a field, never the error's words) and the landing runs it
    again until it merges, or the bound passes."""
    settings.JSW_LANDING_CI_WAIT_S, settings.JSW_LANDING_CI_POLL_S = 30, 1
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    pending = ("key=DEM-1\nlanding=1 user\nci=pending o/app#11 0123456789ab\nerror=the words may change: never read\n")
    _answers(gh, "DEM-1", (1, pending))
    landing = _land(one)
    assert landing.status == "done", landing.error
    assert len(_merge_calls(gh)) == 2 and landing.merged == ["o/app#11"]
    assert [s["step"] for s in landing.steps][:2] == ["ci", "merge"]
    assert landing.steps[0]["detail"].startswith("o/app#11: waiting on its CI on 0123456789ab")

    settings.JSW_LANDING_CI_WAIT_S = 0
    two = _row(project, "DEM-2")
    _prs(gh, "DEM-2", _pr(".", 12))
    _answers(gh, "DEM-2", (1, pending.replace("DEM-1", "DEM-2").replace("#11", "#12")))
    landing = _land(two)
    assert landing.status == "failed" and landing.error.startswith(
        "not merged: o/app#12: no finished CI on 0123456789ab after 1 min")
    red = "key=DEM-2\nlanding=1 user\nci=red o/app#12 0123456789ab\nerror=DEM-2: o/app#12's CI failed\n"
    settings.JSW_LANDING_CI_WAIT_S = 30
    _answers(gh, "DEM-2", (1, red))
    landing = _land(two)
    assert landing.status == "failed" and landing.error == "not merged: DEM-2: o/app#12's CI failed"
    assert len([c for c in _merge_calls(gh) if c["argv"][1] == "DEM-2"]) == 2  # red is never waited for


@pytest.fixture
def clock(monkeypatch):
    """The landing's own clock: a sleep moves it on by that long, and takes none."""
    now = SimpleNamespace(at=1000.0, monotonic=lambda: now.at, sleep=lambda s: setattr(now, "at", now.at + s))
    monkeypatch.setattr(landings, "time", now)
    return now


WAY_ON = ("close the pull request on GitHub and open it again (this starts the check, and the approval stays on the "
          "commit), then Merge again")


@pytest.mark.django_db
def test_a_check_that_never_starts_is_said_once_after_five_minutes_and_is_the_reason_at_the_end(  # noqa: F811
        project, gh, settings, clock):
    """JSW-178 (item 1071): a required check with no run on the head is waited for as before; once that has lasted five
    minutes on the same head the Landing tab says which, on which commit, and what to do, once; the landing goes on to its
    end, and if it still hasn't started that is its reason, in place of "no finished CI"."""
    settings.JSW_LANDING_CI_WAIT_S, settings.JSW_LANDING_CI_POLL_S = 1800, 30
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    never = ("key=DEM-1\nci=pending o/app#11 0123456789ab\nunstarted=o/app#11 contracts.yml lint.yml\n"
             "error=never read\n")
    _answers(gh, "DEM-1", *[(1, never)] * 61)
    landing = _land(one)
    assert landing.status == "failed" and landing.merged == []
    assert landing.error == ("not merged: o/app#11: contracts.yml, lint.yml still not started on 0123456789ab after "
                             f"30 min: {WAY_ON}")
    said = [s for s in landing.steps if s["step"] == "ci" and "not started" in s["detail"]]
    assert [(s["step"], s["ok"]) for s in said] == [("ci", True)]
    assert said[0]["detail"] == (f"o/app#11: contracts.yml, lint.yml not started on 0123456789ab after 5 min: {WAY_ON} "
                                 "if this landing has stopped meanwhile")
    assert [s["step"] for s in landing.steps] == ["ci", "ci", "merge"]
    assert 1800 <= clock.at - 1000 < 1900 and len(_merge_calls(gh)) == 61


@pytest.mark.django_db
def test_a_check_that_starts_in_time_or_on_a_new_head_is_never_said_not_started(project, gh, settings, clock):  # noqa: F811
    """The five minutes are one head's: a check that starts within them, or a head that moved, starts them anew; and what
    GitHub can't tell yet is no check that never started."""
    settings.JSW_LANDING_CI_WAIT_S, settings.JSW_LANDING_CI_POLL_S = 3600, 60
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))

    def says(head, unstarted=True):
        return 1, (f"key=DEM-1\nci=pending o/app#11 {head}\n" + ("unstarted=o/app#11 ci.yml\n" if unstarted else "")
                   + "error=never read\n")
    a, b = "0123456789ab", "89abcdef0123"
    _answers(gh, "DEM-1", *[says(a)] * 4, *[says(a, False)] * 7, *[says(a)] * 4, *[says(b)] * 4)
    landing = _land(one)
    assert landing.status == "done", landing.error
    assert not [s for s in landing.steps if "started" in s["detail"]]


@pytest.mark.django_db
def test_what_github_cant_tell_yet_is_waited_for_within_the_same_wait(project, gh, settings, clock):  # noqa: F811
    settings.JSW_LANDING_CI_WAIT_S, settings.JSW_LANDING_CI_POLL_S = 600, 60
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    untold = "key=DEM-1\nci=pending o/app#11 0123456789ab\nerror=DEM-1: GitHub can't tell yet what o/app#11's CI reads\n"
    _answers(gh, "DEM-1", *[(1, untold)] * 20)
    landing = _land(one)
    assert landing.status == "failed" and landing.merged == []
    assert landing.error == ("not merged: o/app#11: no finished CI on 0123456789ab after 10 min (DEM-1: GitHub can't tell "
                             "yet what o/app#11's CI reads)")


@pytest.mark.django_db
def test_red_again_on_the_landers_commit_says_which_merged_and_what_is_red(project, gh, settings, clock):  # noqa: F811
    """JSW-178: the workspace's check was red before the merge (judged after the land), and is red on the lander's commit
    too: the members have merged, the workspace's PR hasn't, and the landing says both."""
    settings.JSW_LANDING_CI_WAIT_S, settings.JSW_LANDING_CI_POLL_S = 600, 60
    record_branches(os.path.join(project.repo_path, "lib"))
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11), _pr("lib", 7, "o/lib"))
    (gh / "state.json").write_text(json.dumps({"o/lib#7": "MERGED", "o/app#11": "OPEN"}))
    red = ("DEM-1 is merging, its next step the model's (execute): lib#7 merged, their pointers on app#11: merge it last; "
           "CI is red on app#11 (contracts.yml): fix it first")
    _answers(gh, "DEM-1", (1, f"key=DEM-1\nmerged=lib o/lib#7 {'c' * 12}\nci=pending o/app#11 eeeeeeeeeeee\n"
                              "unstarted=o/app#11 contracts.yml\nlanded=eeeeeeeeeeee\nerror=not started\n"),
             (1, f"key=DEM-1\nerror={red}\n"))
    landing = _land(one)
    assert landing.status == "failed" and landing.merged == ["o/lib#7"]
    assert landing.error == f"partly merged: o/lib#7 merged; still open: o/app#11. It stopped on: {red}"


@pytest.mark.django_db
def test_every_members_base_tip_is_kept_across_the_ci_waits_calls(project, gh, settings):  # noqa: F811
    """Review run 571, finding 3: the members merge on the first call, the landing PR's CI is pending after the
    lander's push, and the call after the wait merges only the root. What every call merged is the landing's: its
    tips (each base, the members' too), the read after it and the other worktrees' recheck."""
    settings.JSW_LANDING_CI_WAIT_S, settings.JSW_LANDING_CI_POLL_S = 30, 1
    for member in ("lib", "web"):  # each member's base is its own stack.d/stack.conf's (JSW-148, JSW-151)
        record_branches(os.path.join(project.repo_path, member))
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    (gh / "tip").write_text("a" * 40)
    _answers(gh, "DEM-1", (1, f"key=DEM-1\nlanding=1 user\nmerged=lib o/lib#7 {'c' * 12}\n"
                              f"merged=web o/web#9 {'d' * 12}\nlanded=eeeeeeeeeeee\n"
                              "ci=pending o/app#11 0123456789ab\nerror=the landing PR's CI is running\n"))
    landing = _land(one)
    assert landing.status == "done", landing.error
    assert landing.merged == ["o/lib#7", "o/web#9", "o/app#11"]
    assert sorted((t["repo"], t["slug"]) for t in landing.tips) == [(".", "o/app"), ("lib", "o/lib"), ("web", "o/web")]
    assert [s["step"] for s in landing.steps][-1] == "conflicts"  # the recheck ran


@pytest.mark.django_db
def test_a_members_tip_needs_its_own_branch_record_never_the_roots(project, gh, settings):  # noqa: F811
    """JSW-148: a merged member PR whose base the machine didn't name is read at the member's own base; a member that
    records none is a failed tip step naming /stack:survey, never the root's base taken for it."""
    settings.JSW_LANDING_CI_WAIT_S, settings.JSW_LANDING_CI_POLL_S = 30, 1
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    (gh / "tip").write_text("a" * 40)
    _answers(gh, "DEM-1", (0, f"key=DEM-1\nlanding=1 user\nmerged=lib o/lib#7 {'c' * 12}\n"
                              f"merged=. o/app#11 {'e' * 12}\nlanded=-\nstate=merged\n"))
    landing = _land(one)
    assert landing.status == "done", landing.error
    assert [(t["repo"], t["base"]) for t in landing.tips] == [(".", "development")]
    said = [s["detail"] for s in landing.steps if s["step"] == "tip"]
    assert any("no lib/stack.d/stack.conf" in d and "/stack:survey" in d for d in said), said


@pytest.mark.django_db
def test_a_hotfix_lands_into_production_each_repos_tip_read_on_its_own_production(project, gh, settings):  # noqa: F811
    """JSW-149: a hotfix with members. Each member's PR merged into its own production (lib's main, web's live: each
    repo's own stack.d/stack.conf), the lander's commit on the workspace's hotfix branch, and its landing PR into the
    workspace's main merged last, once its CI passed. The app keeps no hotfix rule of its own: the bases are the
    machine's (repos.sh next's rows), each tip is read on them, and a worktree based on development isn't behind them."""
    from core.models import MachineAnswer

    settings.JSW_LANDING_CI_WAIT_S, settings.JSW_LANDING_CI_POLL_S = 30, 1
    one = _row(project, "DEM-1")
    MachineAnswer.objects.create(project=project, issue_key="DEM-1", kind="single", state="approved", answer={
        "key": "DEM-1", "kind": "single", "branch": "hotfix/DEM-1-prod-fix", "base": "main", "state": "approved",
        "repos": [{"repo": ".", "slug": "o/app", "pr": "11", "state": "OPEN", "base": "main"},
                  {"repo": "lib", "slug": "o/lib", "pr": "7", "state": "OPEN", "base": "main"},
                  {"repo": "web", "slug": "o/web", "pr": "9", "state": "OPEN", "base": "live"}]})
    _prs(gh, "DEM-1", _pr(".", 11))
    (gh / "tip").write_text("a" * 40)
    _answers(gh, "DEM-1",
             (1, f"entry=1 user\nkey=DEM-1\nmerged=lib o/lib#7 {'c' * 12}\nmerged=web o/web#9 {'d' * 12}\n"
                 "landed=eeeeeeeeeeee\nci=pending o/app#11 eeeeeeeeeeee\nerror=the landing PR's CI is running\n"),
             (0, f"entry=2 user\nkey=DEM-1\nmerged=. o/app#11 {'f' * 12}\nlanded=-\nnotice=DEM-1 ready-for-done\n"
                 "state=merged\n"))
    landing = _land(one)
    assert landing.status == "done", landing.error
    assert landing.merged == ["o/lib#7", "o/web#9", "o/app#11"]
    assert [s["step"] for s in landing.steps][:5] == ["merge", "merge", "land", "ci", "merge"]
    assert sorted((t["repo"], t["base"]) for t in landing.tips) == [(".", "main"), ("lib", "main"), ("web", "live")]
    reads = sorted(line.split()[1] for line in (gh / "log").read_text().splitlines() if "/branches/" in line)
    assert reads == ["repos/o/app/branches/main", "repos/o/lib/branches/main", "repos/o/web/branches/live"]
    assert not landings.same_base("main", "development") and not landings.same_base("live", "development")


@pytest.mark.django_db
def test_a_story_lands_with_land_and_a_lands_qa_stop_is_said(project, gh):  # noqa: F811
    from core.models import MachineAnswer

    one = _row(project, "DEM-1")
    MachineAnswer.objects.create(project=project, issue_key="DEM-1", kind="story", state="approved")
    _prs(gh, "DEM-1", _pr(".", 11))
    _answers(gh, "DEM-1", (0, "story=DEM-1\nlanding=1 user\nrefreshed=yes\nqa=-\nlanded=-\nstate=qa\n"
                              "reason=QA again on the refreshed heads\n"))
    landing = _land(one)
    assert _merge_calls(gh)[0]["argv"][:3] == ["merge", "DEM-1", "--land"]
    assert landing.status == "failed" and landing.error == ("not landed: repos.sh merge stopped at qa: QA again on the "
                                                            "refreshed heads")


@pytest.mark.django_db
def test_merge_needs_only_a_free_worktree_and_the_app_keeps_no_approval_rules(project, gh, staff):  # noqa: F811
    """JSW-92: the approval rules (the reviewer's verdict, an executor run since it, a push since it) are repos.sh
    merge's, read on GitHub's jsw/review records when the landing runs; the queue refuses only what is the app's."""
    one = _row(project, "DEM-1")
    executor = Run.objects.create(project=project, kind="executor", status="running", checkout_path=one.worktree_path)
    with pytest.raises(LandingRefused, match="executor run is running"):
        queue_landing(one, by="s")
    Run.objects.filter(pk=executor.pk).update(status="done")
    base = f"/api/v1/projects/demo/instances/{one.pk}"
    assert staff.post(f"{base}/landings/", {}, format="json").status_code == 201  # no reviewer run asked for
    again = staff.post(f"{base}/landings/", {}, format="json")
    assert again.status_code == 409 and "already queued" in again.json()["error"]
    queued = Landing.objects.get()
    assert staff.post(f"/api/v1/projects/demo/landings/{queued.pk}/cancel/", {}, format="json").status_code == 200
    assert run_landing(queued.pk)["skipped"] == "not queued"
    for gone in ("moved_since", "heads_refusal", "refusal_detail", "LandingPaused", "run_lander", "land_check",
                 "landing_ci", "MAX_ROUNDS"):
        assert not hasattr(landings, gone), gone


@pytest.mark.django_db
def test_a_lost_landing_is_failed_and_no_longer_blocks_the_next(project, gh):  # noqa: F811
    from core import liveness

    one = _row(project, "DEM-1")
    _approve(one)
    stuck = queue_landing(one, by="s")
    Landing.objects.filter(pk=stuck.pk).update(status="running", started=timezone.now(),
                                               heartbeat_at=timezone.now() - liveness.RUNNING_LOST_AFTER * 2)
    assert liveness.sweep(project) == {"landings": [stuck.pk]}
    stuck.refresh_from_db()
    assert stuck.status == "failed" and stuck.error.startswith("lost: no heartbeat")
    assert queue_landing(one, by="s").status == "queued"


@pytest.mark.django_db
def test_the_check_before_a_merge_shows_red_checks_sensitive_paths_and_the_size(project, gh, staff):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _approve(one)
    head = "b" * 40
    # CI is read from the Actions API for the PR's head commit: each workflow's latest run, then its jobs.
    (gh / f"runs-{head}.json").write_text(json.dumps({"total_count": 4, "workflow_runs": [
        {"id": 7, "workflow_id": 1, "name": "CI", "status": "completed", "conclusion": "failure"},  # re-run as 9
        {"id": 9, "workflow_id": 1, "name": "CI", "status": "completed", "conclusion": "failure"},
        {"id": 8, "workflow_id": 2, "name": "lint-yaml", "status": "completed", "conclusion": "startup_failure",
         "html_url": "https://ci/run/8"},
        {"id": 10, "workflow_id": 3, "name": "docs", "status": "queued", "conclusion": None}]}))
    (gh / "jobs-7.json").write_text(json.dumps({"jobs": [
        {"name": "stale", "status": "completed", "conclusion": "failure", "html_url": "https://ci/old"}]}))
    (gh / "jobs-9.json").write_text(json.dumps({"jobs": [
        {"name": "backend", "status": "completed", "conclusion": "failure", "html_url": "https://ci/1"},
        {"name": "ruff", "status": "completed", "conclusion": "success", "html_url": "https://ci/2"},
        {"name": "frontend", "status": "in_progress", "conclusion": None, "html_url": "https://ci/3"},
        {"name": "pipeline", "status": "completed", "conclusion": "skipped", "html_url": "https://ci/4"},
        {"name": "e2e", "status": "completed", "conclusion": "cancelled", "html_url": "https://ci/5"}]}))
    (gh / "jobs-10.json").write_text(json.dumps({"jobs": [
        {"name": "build", "status": "queued", "conclusion": None, "html_url": "https://ci/6"}]}))
    (gh / "view-o_app-11.json").write_text(json.dumps({
        "files": [{"path": "stack.d/resources.conf"}, {"path": "src/a.py"}, {"path": ".github/workflows/ci.yml"},
                  {"path": "stacked.md"}], "headRefOid": head,
        "additions": 2134, "deletions": 10, "changedFiles": 18, "mergeable": "MERGEABLE", "mergeStateStatus": "UNSTABLE"}))
    check = staff.get(f"/api/v1/projects/demo/instances/{one.pk}/merge-check/").json()
    assert check["error"] == "" and check["refusal"] == "" and check["phase"] == "approved"  # repos.sh next's state
    assert check["review"]["outcome"] == "approved"
    (pr,) = check["prs"]
    assert pr["checks"]["error"] == ""
    assert pr["number"] == 11 and pr["checks"]["counts"] == {"pass": 1, "fail": 2, "pending": 2, "skipping": 1, "cancel": 1}
    assert pr["checks"]["total"] == 7  # run 7's job is gone: run 9 superseded it
    assert pr["checks"]["failing"] == [  # a run that never started its jobs is a row of its own
        {"name": "lint-yaml", "workflow": "lint-yaml", "link": "https://ci/run/8"},
        {"name": "backend", "workflow": "CI", "link": "https://ci/1"},
        {"name": "e2e", "workflow": "CI", "link": "https://ci/5"}]
    assert pr["sensitive"] == ["stack.d/resources.conf", ".github/workflows/ci.yml"]
    assert (pr["additions"], pr["deletions"], pr["changed_files"]) == (2134, 10, 18)
    assert pr["files_complete"] is False  # 4 of 18 listed: a sensitive one could be among the rest
    log = (gh / "log").read_text()
    assert f"api repos/o/app/actions/runs?head_sha={head}&per_page=100 token" in log
    assert "pr checks" not in log  # refused for a fine-grained PAT: never asked
    # No runs at all is an empty list, not an error.
    (gh / f"runs-{head}.json").unlink()
    assert merge_check(one)["prs"][0]["checks"] == {"error": "", "counts": dict.fromkeys(landings.CHECK_BUCKETS, 0),
                                                    "failing": [], "pending": [], "total": 0}
    # A refusal (the PAT without Actions: read) is an error, never "0 checks".
    (gh / "actions-error").write_text("gh: Resource not accessible by personal access token (HTTP 403)\n")
    assert merge_check(one)["prs"][0]["checks"] == {
        "error": "CI: actions runs: gh: Resource not accessible by personal access token (HTTP 403)",
        "counts": None, "failing": [], "pending": [], "total": None}


@pytest.mark.django_db
def test_the_merge_check_shows_the_runs_githubs_filtered_list_misses(project, gh):  # noqa: F811
    """JSW-178 (item 1071): an empty filtered list, whatever count it gives, is looked up in the plain list by the exact
    commit; what is left open is a pending row by name, never "no checks"."""
    one, head = _row(project, "DEM-1"), "a" * 40
    ran = {"id": 9, "workflow_id": 1, "name": "Contracts", "path": ".github/workflows/contracts.yml", "event": "pull_request",
           "head_sha": head, "run_number": 3, "run_attempt": 1, "status": "completed", "conclusion": "success"}
    _prs(gh, "DEM-1", _pr(".", 11))

    def checks(count, *plain):
        (gh / f"runs-{head}.json").write_text(json.dumps({"total_count": count, "workflow_runs": []}))
        (gh / "runs-plain.json").write_text(json.dumps({"total_count": 900, "workflow_runs": list(plain)}))
        found = merge_check(one)["prs"][0]["checks"]
        return found["error"], found["counts"]["pass"], found["counts"]["pending"], found["pending"], found["total"]
    other = {**ran, "id": 10, "head_sha": "b" * 40, "conclusion": "failure"}
    for count in (1, 2, 0):  # 25 December's three answers
        assert checks(count, {**ran, "id": 11, "run_number": 4, "event": "push"}, ran, other) == ("", 2, 0, [], 2)
    assert checks(2, other) == ("", 0, 1, ["2 runs GitHub counts and doesn't list yet"], 1)
    assert checks(0, other) == ("", 0, 0, [], 0)  # no gate, no run anywhere: no checks
    _prs(gh, "DEM-1", {**_pr(".", 11), "ci": "pending", "checks": "unstarted contracts.yml"})
    assert checks(0, other) == ("", 0, 1, ["contracts.yml: not started yet"], 1)
    _prs(gh, "DEM-1", {**_pr(".", 11), "ci": "pending", "checks": "untold contracts.yml"})
    assert checks(1, other) == ("", 0, 1, ["contracts.yml: GitHub can't tell yet"], 1)


@pytest.mark.django_db
def test_the_merge_check_names_what_is_judged_after_the_members_merge(project, gh):  # noqa: F811
    """JSW-178 (item 406): the workspace's red check that only the merge can turn green is named as such, on the head the
    machine read; a head that moved since is no longer the one it read."""
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", {**_pr(".", 11), "ci": "after-land", "checks": "after-land contracts.yml"}, _pr("lib", 7, "o/lib"))
    (gh / f"runs-{'a' * 40}.json").write_text(json.dumps({"total_count": 2, "workflow_runs": [
        {"id": 5, "workflow_id": 1, "name": "Contracts", "path": ".github/workflows/contracts.yml", "status": "completed",
         "conclusion": "failure", "html_url": "https://ci/5"},
        {"id": 6, "workflow_id": 2, "name": "Nightly", "path": ".github/workflows/nightly.yml", "status": "completed",
         "conclusion": "failure", "html_url": "https://ci/6"}]}))
    root, member = merge_check(one)["prs"]
    assert (root["ci"], root["after_land"]) == ("after-land", ["contracts.yml"])
    assert root["checks"]["failing"] == [  # another workflow's red is never said to be judged later
        {"name": "Contracts", "workflow": "Contracts", "link": "https://ci/5", "after_land": True},
        {"name": "Nightly", "workflow": "Nightly", "link": "https://ci/6"}]
    assert (member["ci"], member["after_land"]) == ("-", [])
    (gh / "view-o_app-11.json").write_text(json.dumps({"files": [], "changedFiles": 0, "headRefOid": "b" * 40}))
    root, _ = merge_check(one)["prs"]
    assert (root["ci"], root["after_land"]) == ("-", [])


@pytest.mark.django_db
def test_a_workflow_run_on_push_and_on_pull_request_counts_twice_and_a_rerun_is_pending(project, gh):  # noqa: F811
    """Item 162 (absorbed by JSW-92): runs are kept per workflow and event, newest by run number then attempt, as the
    plugin's machine reads CI: a failing pull_request run is never hidden by a passing push run of the same workflow."""
    head = "c" * 40
    (gh / f"runs-{head}.json").write_text(json.dumps({"total_count": 2, "workflow_runs": [
        {"id": 21, "workflow_id": 5, "name": "md", "event": "push", "run_number": 3, "run_attempt": 1,
         "status": "completed", "conclusion": "success"},
        {"id": 22, "workflow_id": 5, "name": "md", "event": "pull_request", "run_number": 4, "run_attempt": 1,
         "status": "completed", "conclusion": "failure", "html_url": "https://ci/22"}]}))
    checks = landings._checks(project, "o/app", head)
    assert checks["counts"]["pass"] == 1 and checks["counts"]["fail"] == 1
    # the failing run re-run: same id, its attempt up, running again: pending, not the old failure
    (gh / f"runs-{head}.json").write_text(json.dumps({"total_count": 2, "workflow_runs": [
        {"id": 21, "workflow_id": 5, "name": "md", "event": "push", "run_number": 3, "run_attempt": 1,
         "status": "completed", "conclusion": "success"},
        {"id": 22, "workflow_id": 5, "name": "md", "event": "pull_request", "run_number": 4, "run_attempt": 2,
         "status": "in_progress", "conclusion": None}]}))
    checks = landings._checks(project, "o/app", head)
    assert (checks["counts"]["pass"], checks["counts"]["fail"], checks["counts"]["pending"]) == (1, 0, 1)


@pytest.mark.django_db
def test_the_checks_are_an_error_when_a_runs_jobs_or_the_head_commit_cant_be_read(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    (gh / f"runs-{'a' * 40}.json").write_text(json.dumps({"workflow_runs": [
        {"id": 5, "workflow_id": 1, "name": "CI", "status": "completed", "conclusion": "success"}]}))
    (gh / "jobs-5.json").write_text("<html>rate limited</html>")
    assert merge_check(one)["prs"][0]["checks"]["error"] == "CI: actions jobs of CI: not JSON"
    (gh / "view-o_app-11.json").write_text(json.dumps({"files": [], "changedFiles": 0}))  # no headRefOid
    assert merge_check(one)["prs"][0]["checks"] == {"error": "CI: the PR's head commit is unknown", "counts": None,
                                                    "failing": [], "pending": [], "total": None}


def _commit_on_development(project):
    _git(project.repo_path, *GIT, "commit", "-q", "--allow-empty", "-m", "DEM-1 landed")
    return subprocess.run(["git", "-C", project.repo_path, "rev-parse", "development"], capture_output=True,
                          text=True, check=True).stdout.strip()


@pytest.mark.django_db
def test_after_a_landing_the_other_worktrees_show_behind_until_they_merge_it(project, gh, staff):  # noqa: F811
    one, two = _row(project, "DEM-1"), _row(project, "DEM-2")
    _prs(gh, "DEM-1", _pr(".", 11))
    _approve(one)
    tip = _commit_on_development(project)  # what the merge left on development
    (gh / "tip").write_text(tip)
    assert _land(one).status == "done"
    assert behind(two) == [{"repo": ".", "base": "development", "key": "DEM-1", "sha": tip}]
    assert behind(Instance.objects.get(pk=one.pk)) == []  # its own landing doesn't count
    listed = {i["issue_key"]: i for i in staff.get("/api/v1/projects/demo/instances/").json()["instances"]}
    assert listed["DEM-2"]["behind"][0]["key"] == "DEM-1" and listed["DEM-1"]["behind"] == []
    _git(two.worktree_path, *GIT, "merge", "-q", "--no-edit", "development")  # an executor run's refresh
    assert behind(two) == []
    # A tip the worktree never fetched is behind too.
    (gh / "tip").write_text("f" * 40)
    Landing.objects.filter(status="done").update(tips=[{"repo": ".", "slug": "o/app", "base": "development",
                                                        "sha": "f" * 40}])
    assert behind(two)[0]["sha"] == "f" * 40


@pytest.fixture
def git_calls(monkeypatch):
    """Every git call ``behind`` makes (``landing.safe_git``), counted."""
    calls = []
    real = landings.safe_git

    def counted(path, *args, **kwargs):
        calls.append(args[0])
        return real(path, *args, **kwargs)

    monkeypatch.setattr(landings, "safe_git", counted)
    return calls


def _poll(api) -> dict:
    return {i["issue_key"]: i for i in api.get("/api/v1/projects/demo/instances/").json()["instances"]}


@pytest.mark.django_db
def test_a_poll_with_nothing_changed_runs_no_git_and_a_landing_or_a_refresh_shows_at_once(project, gh, staff,  # noqa: F811
                                                                                          git_calls):
    """JSW-27: the Instances tab and the issue view poll every 3 s; ``behind`` ran git per repo of every instance on
    each one. It runs again only when what it read moved: a landing's tip, the worktree's HEAD, a Refresh."""
    one, two = _row(project, "DEM-1"), _row(project, "DEM-2")
    _prs(gh, "DEM-1", _pr(".", 11))
    _approve(one)
    tip = _commit_on_development(project)
    (gh / "tip").write_text(tip)
    assert _land(one).status == "done"
    git_calls.clear()
    assert _poll(staff)["DEM-2"]["behind"][0]["sha"] == tip and git_calls  # the first poll reads git
    git_calls.clear()
    for _ in range(3):
        assert _poll(staff)["DEM-2"]["behind"][0]["sha"] == tip
    assert git_calls == []  # nothing changed: no git
    _git(two.worktree_path, *GIT, "merge", "-q", "--no-edit", "development")  # a refresh by an executor run
    assert _poll(staff)["DEM-2"]["behind"] == [] and git_calls  # its HEAD moved: shown on the next poll
    git_calls.clear()
    assert _poll(staff)["DEM-2"]["behind"] == [] and git_calls == []
    # Another landing moves the base tip: the next poll shows it.
    Landing.objects.filter(status="done").update(tips=[{"repo": ".", "slug": "o/app", "base": "development",
                                                        "sha": "f" * 40}])
    assert _poll(staff)["DEM-2"]["behind"][0]["sha"] == "f" * 40 and git_calls
    # The instances read again (the tab's Refresh, the sync) reads git again too.
    git_calls.clear()
    sync_project_instances(project)
    git_calls.clear()
    assert _poll(staff)["DEM-2"]["behind"][0]["sha"] == "f" * 40 and git_calls


@pytest.mark.django_db
def test_a_merged_issue_shows_no_behind_its_base(project, gh, staff, git_calls):  # noqa: F811
    """JSW-27: once the machine reads merged (by hand on GitHub, after the latest run), being behind is noise."""
    one, two = _row(project, "DEM-1"), _row(project, "DEM-2")
    _prs(gh, "DEM-1", _pr(".", 11))
    _approve(one)
    (gh / "tip").write_text(_commit_on_development(project))
    assert _land(one).status == "done"
    assert _poll(staff)["DEM-2"]["behind"] != []
    _prs(gh, "DEM-2", _pr(".", 12), state="MERGED")  # DEM-2 merged by hand, its branch never refreshed
    _approve(two)
    assert staff.get(f"/api/v1/projects/demo/instances/{two.pk}/merge-check/").json()["phase"] == "merged"
    git_calls.clear()
    assert _poll(staff)["DEM-2"]["behind"] == [] and git_calls == []
    two.refresh_from_db()
    assert behind(two) == []
    # Work after that read (a new executor run): the read was about the earlier work, and behind shows again.
    Run.objects.create(project=project, kind="executor", status="done", checkout_path=two.worktree_path,
                       issue_key="DEM-2", finished=timezone.now())
    assert _poll(staff)["DEM-2"]["behind"] != []



@pytest.mark.django_db
def test_the_claim_locks_only_the_landings_own_row_as_postgres_requires(project, gh):  # noqa: F811
    """JSW-24: ``Landing.instance`` is nullable, so the claim's join to it is a LEFT OUTER one, and Postgres
    refuses ``FOR UPDATE`` on that side. The suite's guard (``pg_locking``) applies Postgres's rule on SQLite:
    the claim as JSW-21 wrote it raises there, as it did on the stack, and the claim as it is now doesn't. On
    Postgres (CI) the refusal is Postgres's own, and it aborts the transaction: the atomic block is inside the
    ``raises``, so its savepoint rolls back and the test goes on (JSW-28)."""
    from django.db import NotSupportedError, transaction

    one = _row(project, "DEM-1")
    _approve(one)
    landing = queue_landing(one, by="s")
    with pytest.raises(NotSupportedError, match="nullable side of an outer join"):  # JSW-21's line 239
        with transaction.atomic():
            Landing.objects.select_for_update().select_related("project", "instance").filter(pk=landing.pk).first()
    with transaction.atomic():  # a non-null join only (an INNER one) is lockable whole
        assert Landing.objects.select_for_update().select_related("project").get(pk=landing.pk)
    claimed = landings._claim(landing.pk)
    assert claimed.status == "running" and claimed.instance == one and claimed.project == project


@pytest.mark.django_db
def test_a_claim_that_raises_fails_the_landing_with_its_own_error(project, gh, monkeypatch):  # noqa: F811
    """JSW-24: the claim's error is the landing's, at once, not liveness's "Dagster hasn't held it" later."""
    from django.db import NotSupportedError

    one = _row(project, "DEM-1")
    _approve(one)
    landing = queue_landing(one, by="s")

    def claim(landing_id):
        raise NotSupportedError("FOR UPDATE cannot be applied to the nullable side of an outer join")

    monkeypatch.setattr(landings, "_claim", claim)
    result = run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "failed" and landing.finished is not None
    assert landing.error == ("the claim failed: NotSupportedError: FOR UPDATE cannot be applied to the nullable "
                             "side of an outer join")
    assert result == {"landing": landing.pk, "key": "DEM-1", "status": "failed", "error": landing.error, "merged": []}
    assert [e.type for e in Event.objects.filter(subject_type="Landing")] == ["landing.queued", "landing.finished"]
    assert _merges(gh) == []
    assert queue_landing(one, by="s").status == "queued"  # a failed landing doesn't block the next


@pytest.mark.django_db
def test_a_claim_that_raises_on_a_row_no_longer_queued_raises_again(project, gh, monkeypatch):  # noqa: F811
    """Nothing to finish (another run claimed it, or liveness did): the op fails with the claim's error."""
    one = _row(project, "DEM-1")
    _approve(one)
    landing = queue_landing(one, by="s")
    Landing.objects.filter(pk=landing.pk).update(status="running")

    def claim(landing_id):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(landings, "_claim", claim)
    with pytest.raises(RuntimeError, match="went away"):
        run_landing(landing.pk)
    assert Landing.objects.get(pk=landing.pk).status == "running"


@pytest.mark.django_db
def test_an_issue_merged_outside_the_app_isnt_offered_merge_once_the_machine_says_merged(project, gh, staff):  # noqa: F811
    """JSW-25: JSW-24 was merged by hand on GitHub, so the app had no landing of it: its row offered Merge and the
    issue read "approved, not merged yet". The machine, read where it is read anyway (the merge check), says merged."""
    one = _row(project, "DEM-1")
    JiraIssue.objects.create(project=project, key="DEM-1", status="In Review")
    _prs(gh, "DEM-1", _pr(".", 11), state="MERGED")  # merged on GitHub, by hand
    _approve(one)
    base = f"/api/v1/projects/demo/instances/{one.pk}"
    # Before the machine reads it, the app can't know: nothing waits on its runs alone (JSW-92, review run 571).
    assert staff.get("/api/v1/issues/DEM-1/work/").json()["waiting_on"] == ""
    row = next(i for i in staff.get("/api/v1/projects/demo/instances/").json()["instances"] if i["issue_key"] == "DEM-1")
    assert (row["machine"], row["landing_refusal"]) == (None, "")
    calls = len((gh / "log").read_text().splitlines()) if (gh / "log").exists() else 0

    check = staff.get(f"{base}/merge-check/").json()  # JSW-92: the machine's read, kept (repos.sh next)
    assert (check["phase"], check["reason"]) == ("merged", "fake next reads merged")
    assert check["refusal"] == "already merged: repos.sh next reads merged (fake next reads merged)"

    row = next(i for i in staff.get("/api/v1/projects/demo/instances/").json()["instances"] if i["issue_key"] == "DEM-1")
    assert row["landing_refusal"].startswith("already merged")
    refused = staff.post(f"{base}/landings/", {}, format="json")
    assert refused.status_code == 409 and refused.json()["error"] == check["refusal"]
    with pytest.raises(LandingRefused, match="already merged"):
        queue_landing(one, by="s")
    work = staff.get("/api/v1/issues/DEM-1/work/").json()
    assert (work["live"], work["waiting_on"]) == ("", "")
    assert {r["key"]: r["group"] for r in staff.get("/api/v1/active/").json()["rows"]}["DEM-1"] == "rest"
    # Reading the instances, the issue and the Active page ran no machine read and called no GitHub.
    assert (len((gh / "log").read_text().splitlines()) if (gh / "log").exists() else 0) == calls
    assert Landing.objects.count() == 0

    # Known merged now (the machine's read): the sync's machine read leaves it alone.
    from core.machine import tracked

    assert "DEM-1" not in tracked(project)

    # New work after it (an executor run, a new approval): that read was about the earlier work, so Merge is offered.
    Run.objects.create(project=project, kind="executor", status="done", checkout_path=one.worktree_path,
                       issue_key="DEM-1", finished=timezone.now())
    _approve(one)
    one.refresh_from_db()
    assert landings.merged_by_machine(one) is False and landings.refusal(one) == ""


@pytest.mark.django_db
def test_the_sync_learns_an_approved_issue_merged_by_hand(project, gh, staff):  # noqa: F811
    """JSW-27: until someone opened its merge row, an issue merged by hand on GitHub still read "Approved, not merged
    yet". The sync's machine read (``machine.read_project``, every tracked issue not merged yet; JSW-93, where
    ``repos.sh gate`` was read for the approved ones) reads it merged, and a merged one isn't read again."""
    from core.machine import answer_of, read_project
    from core.tests.test_issue_work import machine_says

    one = _row(project, "DEM-1")
    JiraIssue.objects.create(project=project, key="DEM-1", status="In Review")
    _prs(gh, "DEM-1", _pr(".", 11), state="MERGED")  # merged on GitHub, by hand
    _approve(one)
    machine_says(project, "DEM-1", "approved", "merge", "user")  # its last read, before the merge by hand
    assert staff.get("/api/v1/issues/DEM-1/work/").json()["waiting_on"] == "approved"
    assert "DEM-1" in read_project(project)["read"]
    one.refresh_from_db()
    assert answer_of(project, "DEM-1").state == "merged" and landings.merged_by_machine(one)
    assert one.merged_outside_at is not None  # no landing of the app's merged it (JSW-44)
    work = staff.get("/api/v1/issues/DEM-1/work/").json()
    assert (work["live"], work["waiting_on"]) == ("", "")
    assert {r["key"]: r["group"] for r in staff.get("/api/v1/active/").json()["rows"]}["DEM-1"] == "rest"
    # Known merged now: the next sync doesn't read it again.
    assert "DEM-1" not in read_project(project)["read"]


@pytest.mark.django_db
def test_a_landing_reads_the_machine_again_and_a_merged_issue_isnt_queued_twice(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    assert _land(one).status == "done"
    from core.machine import answer_of

    assert answer_of(project, "DEM-1").state == "merged"  # read again once it merged (repos.sh next)
    with pytest.raises(LandingRefused, match="already merged: repos.sh next reads merged"):
        queue_landing(one, by="s")
