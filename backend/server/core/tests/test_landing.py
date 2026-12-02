"""JSW-21: merging from the app, through a landing queue.

The plugin's real ``gh.sh`` runs a fake ``gh`` (``FAKE_GH``, on ``PATH``): it keeps each PR's state in
``$HOME/gh/state.json``, logs every call it gets, merges, answers ``pr view`` and the Actions API (a
commit's runs, a run's jobs) from files, refuses ``pr checks`` as GitHub refuses the project's PAT
(JSW-28), and fails a merge when ``$HOME/gh/fail-merge-<slug>-<n>`` exists. ``repos.sh gate`` is a fake
too (``FAKE_GATE``): it reads the issue's PRs from ``$HOME/gh/prs-<KEY>.json`` and their state from
the same file, and decides the phase as the real one does. A ``$HOME/gh/paused-<KEY>`` file pauses it (JSW-32): a
phase that would review or merge reads ``conflict``, with the file's text as its reason, and ``$HOME/gh/sensitive-<KEY>``
its ``sensitive=`` line (JSW-33); ``$HOME/gh/unknown-<KEY>`` makes it a ``stop`` that couldn't read the state
(``unknown=conflicts``); ``$HOME/gh/fetch-<KEY>`` holds a sha its fetch moves ``origin/<branch>`` to (a push not fetched
yet), and a merge with ``--match-head-commit`` fails unless that is the PR's ``headRefOid``. Its ``conflicts`` verb prints
``$HOME/gh/conflicts-<KEY>.tsv`` (rows after the header), else the root's clean row, and logs each call.
"""

import json
import os
import stat
import subprocess
from pathlib import Path

import pytest
from django.utils import timezone

from core import landing as landings
from core.git_sync import sync_project_git
from core.instances import sync_project_instances
from core.landing import LandingRefused, behind, cancel_landing, merge_check, queue_landing, run_landing
from core.models import Event, Instance, JiraIssue, Landing, Project, Run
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
    if "head_sha=" in args[1]:
        sha = args[1].split("head_sha=")[1].split("&")[0]
        path, empty = os.path.join(d, "runs-" + sha + ".json"), {"total_count": 0, "workflow_runs": []}
    else:
        path, empty = os.path.join(d, "jobs-" + args[1].split("/runs/")[1].split("/")[0] + ".json"), {"jobs": []}
    print(open(path).read() if os.path.exists(path) else json.dumps(empty))
    sys.exit(0)
if args[:1] == ["api"] and "/branches/" in args[1]:
    print(open(os.path.join(d, "tip")).read().strip() if os.path.exists(os.path.join(d, "tip")) else "0" * 40)
    sys.exit(0)
sys.exit("fake gh: unexpected " + " ".join(args))
"""

FAKE_GATE = r"""#!/usr/bin/env bash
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
branch = sys.argv[sys.argv.index("--branch") + 1]
key = re.search(r"[A-Z]+-\d+", branch).group(0)
if sys.argv[1] == "conflicts":
    with open(os.path.join(d, "conflicts-log"), "a") as log:
        log.write(" ".join(sys.argv[1:]) + "\n")
    print("repo\tagainst\tresult\tfiles")
    rows = os.path.join(d, f"conflicts-{key}.tsv")
    print(open(rows).read().rstrip("\n") if os.path.exists(rows) else ".\torigin/development\tclean\t-")
    sys.exit(0)
fetched = os.path.join(d, f"fetch-{key}")  # a push on origin the worktree hasn't fetched: the gate's fetch brings it
if os.path.exists(fetched):
    import subprocess
    subprocess.run(["git", "update-ref", f"refs/remotes/origin/{branch}", open(fetched).read().strip()], check=True)
prs = json.load(open(os.path.join(d, f"prs-{key}.json")))
rows = []
for p in prs:
    s = state.get(f"{p['slug']}#{p['n']}", "none")
    rows.append((p["repo"], p["slug"], str(p["n"]) if s != "none" else "-", s, p.get("base", "development") if s != "none" else "-",
                 p["url"] if s != "none" else "-"))
root = next((r[3] for r in rows if r[0] == "."), "none")
members = [r[3] for r in rows if r[0] != "." and r[3] != "none"]
if not members:
    phase, reason = {"none": ("none", "no PR"), "OPEN": ("review", "PR open"), "MERGED": ("merged", "PR merged")}[root]
elif "OPEN" in members:  # the root's own PR may be open beside them: it merges last (JSW-88)
    phase, reason = ("review", "member PRs open") if root != "MERGED" else ("stop", "root PR merged while members are open")
else:  # where are the pointers? landed-<KEY>: staged on the root's branch by the lander
    staged = os.path.exists(os.path.join(d, f"landed-{key}"))
    if not staged and root != "MERGED":
        phase, reason = "land", "every member PR is merged; the workspace's pointers to land"
    elif root == "OPEN":
        phase, reason = "review-landing", "every member PR is merged and its pointer is on the root PR's branch"
    else:
        phase, reason = "merged", "every member PR is merged and its pointer landed"
paused = os.path.join(d, f"paused-{key}")
extra = ""
if phase in ("review", "land", "review-landing") and os.path.exists(paused):
    phase, reason = "conflict", open(paused).read().strip()
    sens = os.path.join(d, f"sensitive-{key}")
    extra = "sensitive=" + (open(sens).read().strip() if os.path.exists(sens) else "") + "\n"
if os.path.exists(os.path.join(d, f"unknown-{key}")):  # a fetch failed: the state can't be read (JSW-33)
    phase, reason, extra = "stop", "conflicts unknown for app: fetch failed — unknown is not none", "unknown=conflicts\n"
print(f"phase={phase}\nreason={reason}\nroot={root.lower()}\nmembers={'merged' if members else 'n/a'}\n{extra}", end="")
print("repo\tslug\tpr\tstate\tbase\turl")
for r in rows:
    print("\t".join(r))
PY
"""


def _executable(path: Path, text: str) -> Path:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture
def gh(tmp_path, home, monkeypatch, settings):  # noqa: F811
    """The fake gh on PATH (behind the plugin's real gh.sh) and the fake gate; ``$HOME/gh`` is their state."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _executable(bin_dir / "gh", FAKE_GH)
    settings.JSW_REPOS_SH = _executable(tmp_path / "fake-repos.sh", FAKE_GATE)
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


@pytest.mark.django_db
def test_an_approved_issue_is_merged_with_a_merge_commit_and_its_steps_are_recorded(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _approve(one)
    (gh / "tip").write_text("a" * 40)
    landing = _land(one)
    assert landing.status == "done", landing.error
    assert landing.merged == ["https://github.com/o/app/pull/11"]
    assert [s["step"] for s in landing.steps] == ["gate", "merge", "gate", "conflicts"]
    assert landing.tips == [{"repo": ".", "slug": "o/app", "base": "development", "sha": "a" * 40}]
    log = (gh / "log").read_text()
    assert "pr merge 11 -R o/app --merge token" in log and "NO-TOKEN" not in log  # gh.sh gave it the PAT
    # JSW_LANDING for its merge only (JSW-44): gh.sh refuses pr merge without it; no other call has it.
    assert f"pr merge 11 -R o/app --merge token landing={landing.pk}" in log
    assert [line for line in log.splitlines() if "landing=" in line and not line.startswith("pr merge")] == []
    # Each step is an event too (JSW-42): the tab follows the landing as it goes.
    assert [e.type for e in Event.objects.filter(subject_type="Landing")] == [
        "landing.queued", "landing.started", *["landing.step"] * 4, "landing.finished"]
    assert [e.payload["step"] for e in Event.objects.filter(type="landing.step")] == ["gate", "merge", "gate", "conflicts"]


@pytest.mark.django_db
def test_two_approved_issues_land_in_order_and_the_second_says_it_waits(project, gh):  # noqa: F811
    one, two = _row(project, "DEM-1"), _row(project, "DEM-2")
    _prs(gh, "DEM-1", _pr(".", 11))
    _prs(gh, "DEM-2", _pr(".", 12))
    _approve(one), _approve(two)
    first, second = queue_landing(one, by="s"), queue_landing(two, by="s")
    assert landings.landing_payload(second)["after"] == ["DEM-1"]
    assert Event.objects.get(type="landing.queued", subject_id=second.pk).payload["after"] == ["DEM-1"]
    with pytest.raises(LandingRefused, match="already queued"):
        queue_landing(one, by="s")
    run_landing(first.pk)
    assert landings.landing_payload(Landing.objects.get(pk=second.pk))["after"] == []
    run_landing(second.pk)
    assert _merges(gh) == ["11 o/app", "12 o/app"]
    assert set(Landing.objects.values_list("status", flat=True)) == {"done"}


@pytest.mark.django_db
def test_a_failed_merge_stops_the_landing_with_its_reason(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _approve(one)
    (gh / "fail-merge-o_app-11").touch()
    landing = _land(one)
    assert landing.status == "failed"
    assert landing.error == ("gh pr merge o/app#11 failed: GraphQL: Pull request is not mergeable: "
                             "the base branch policy prohibits the merge")
    assert landing.merged == [] and landing.steps[-1]["ok"] is False and landing.tips == []


@pytest.mark.django_db
def test_with_member_repos_one_landing_merges_the_members_runs_the_lander_and_merges_the_landing_pr_last(project, gh):  # noqa: F811
    """JSW-88 (item 168): the root's own PR, open beside the member PRs, is part of the set. The member PRs merge first,
    then the plugin's lander moves the pointers onto the root's branch, then the landing PR merges last, pinned to the
    lander's commit, which the approval covers through it (repos.sh land --check). No reviewer run lands."""
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr("web", 5, slug="o/web"), _pr(".", 9, slug="o/ws"))
    (gh / "view-o_ws-9.json").write_text(json.dumps({"headRefOid": "b" * 40}))
    review = _approve(one)
    Run.objects.filter(pk=review.pk).update(heads={".": "b" * 40, "web": "a" * 40})
    landing = _land(one)
    assert landing.status == "done", landing.error
    assert _merges(gh) == ["5 o/web", "9 o/ws"]  # the members first, the landing PR last
    assert (gh / "land-log").read_text().split("\n")[0].startswith("land DEM-1 --role ")
    steps = [s["step"] for s in landing.steps]
    assert steps.index("land") < steps.index("ci") < len(steps) - 1 - steps[::-1].index("merge")
    assert any(f"--match-head-commit {'c' * 40}" in line for line in (gh / "log").read_text().splitlines()
               if line.startswith("pr merge 9"))
    assert not Run.objects.filter(kind="reviewer", requested_by=f"landing {landing.pk}").exists()


@pytest.mark.django_db
def test_the_landing_pr_waits_for_green_checks_and_a_new_merge_carries_on_past_the_lander(project, gh):  # noqa: F811
    """The workspace's contracts gate (JSW-88): the landing PR merges only on green checks. Red: the landing stops after
    the lander, nothing merged into the workspace; once green, Merge again is allowed (the lander's commit is covered by
    the approval under it) and merges the landing PR."""
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr("web", 5, slug="o/web"), _pr(".", 9, slug="o/ws"))
    (gh / "view-o_ws-9.json").write_text(json.dumps({"headRefOid": "b" * 40}))
    review = _approve(one)
    Run.objects.filter(pk=review.pk).update(heads={".": "b" * 40, "web": "a" * 40})
    (gh / f"runs-{'c' * 40}.json").write_text(json.dumps({"total_count": 1, "workflow_runs": [
        {"id": 7, "name": "Contracts", "workflow_id": 3, "status": "completed", "conclusion": "failure"}]}))
    (gh / "jobs-7.json").write_text(json.dumps({"jobs": [{"name": "contracts", "status": "completed",
                                                          "conclusion": "failure", "html_url": "u"}]}))
    landing = _land(one)
    assert landing.status == "failed" and _merges(gh) == ["5 o/web"] and "failing checks" in landing.error
    (gh / "jobs-7.json").write_text(json.dumps({"jobs": [{"name": "contracts", "status": "completed",
                                                          "conclusion": "success", "html_url": "u"}]}))
    again = _land(_row(project, "DEM-1"))
    assert again.status == "done", again.error
    assert _merges(gh) == ["5 o/web", "9 o/ws"]


def _member_only(project, gh, key="DEM-1"):  # noqa: F811
    """An approved set with work in a member only: the root's branch is the base's commit the assigner pushed, and the
    review kept that as the root's tip. Returns the instance."""
    one = _row(project, key)
    repo = Path(project.repo_path)
    dev = subprocess.run(["git", "-C", str(repo), "rev-parse", "development"], capture_output=True, text=True).stdout.strip()
    _git(repo, "update-ref", "refs/remotes/origin/development", dev)
    _prs(gh, key, _pr("web", 5, slug="o/web"), _pr(".", 9, slug="o/ws"), state="none")
    (gh / "state.json").write_text(json.dumps({"o/web#5": "OPEN"}))
    review = _approve(one)
    Run.objects.filter(pk=review.pk).update(heads={".": dev, "web": "a" * 40})
    return one


@pytest.mark.django_db
def test_member_only_work_lands_when_the_approved_root_tip_is_on_the_base(project, gh):  # noqa: F811
    """JSW-88 review, finding 5: the common landing. The root has no commits of its own, so the approval kept a base
    commit as its tip, and land --check says covers=base: that is covered, and the landing PR merges."""
    one = _member_only(project, gh)
    landing = _land(one)
    assert landing.status == "done", landing.error
    assert _merges(gh) == ["5 o/web", "9 o/ws"]


@pytest.mark.django_db
def test_an_unknown_land_check_is_read_again_and_the_landing_pr_merges_once_it_answers(project, gh, settings):  # noqa: F811
    """JSW-102: right after the queue merges and lands, GitHub may not have caught up, and land --check on the lander's
    commit says check=unknown (exit 4). That is read again, never taken for "not a lander commit": once it answers,
    the landing PR merges."""
    settings.JSW_LANDING_CHECK_WAIT_S, settings.JSW_LANDING_CHECK_POLL_S = 60, 0
    one = _member_only(project, gh)
    (gh / f"check-unknown-{'c' * 40}").write_text("2")
    landing = _land(one)
    assert landing.status == "done", landing.error
    assert _merges(gh) == ["5 o/web", "9 o/ws"]
    checks = [(s["ok"], s["detail"]) for s in landing.steps if s["step"] == "check"]
    assert [ok for ok, _ in checks] == [True, True]
    assert "reads unknown" in checks[0][1] and checks[1][1].endswith("answered")


@pytest.mark.django_db
def test_a_land_check_unknown_past_the_bound_stops_the_landing_saying_it_stayed_unknown(project, gh, settings):  # noqa: F811
    settings.JSW_LANDING_CHECK_WAIT_S, settings.JSW_LANDING_CHECK_POLL_S = 0, 0
    one = _member_only(project, gh)
    (gh / f"check-unknown-{'c' * 40}").write_text("99")
    landing = _land(one)
    assert landing.status == "failed" and _merges(gh) == ["5 o/web"]
    assert landing.error.startswith(f"not merged: whether the landing PR o/ws#9's head {'c' * 12} is a lander commit "
                                    "on the approved ")
    assert "stayed unknown for 1 min (repos.sh land --check: web cccccccccccc: GitHub's commit-to-PR index" in landing.error
    assert "nor a lander commit" not in landing.error
    # What to do when it never answers: look at the tip on GitHub, re-run the reviewer, or merge once GitHub answers
    # (revision 1: never "merge again" alone, which would retry for ever on a commit that is no lander's).
    assert "check the new tip on GitHub" in landing.error and "re-run the reviewer" in landing.error
    # Revision 2: what to check, never that a commit naming no merged PR is never covered (a re-land taking the base's
    # pointer is, and so is any commit once GitHub's index has caught up).
    assert "never covered" not in landing.error and "the base's own pointer" in landing.error


def test_land_check_takes_only_a_proven_lander_as_yes(monkeypatch):
    """JSW-102 revision 2: exit 0 with a covers= line but no check=lander line is no proof: unknown, never covered."""
    monkeypatch.setattr(landings, "_run", lambda *a, **k: (0, f"commit={'c' * 40}\ncovers={'b' * 40}\n", ""))
    assert landings.land_check("/nowhere", "c" * 40)[0] is None
    monkeypatch.setattr(landings, "_run", lambda *a, **k: (
        0, f"commit={'c' * 40}\ncovers={'b' * 40}\ncheck=lander: 1 lander commit(s) of DEM-1\n", ""))
    assert landings.land_check("/nowhere", "c" * 40)[0] == "b" * 40


@pytest.mark.django_db
def test_a_land_check_not_lander_still_stops_the_landing_at_once(project, gh, settings):  # noqa: F811
    """A verdict (exit 1, check=not-lander) is no unknown: no wait, the landing stops, re-run the reviewer."""
    settings.JSW_LANDING_CHECK_WAIT_S, settings.JSW_LANDING_CHECK_POLL_S = 3600, 3600
    one = _member_only(project, gh)
    (gh / f"not-lander-{'c' * 40}").touch()
    landing = _land(one)
    assert landing.status == "failed" and _merges(gh) == ["5 o/web"]
    assert landing.error.endswith("nor a lander commit on it: re-run the reviewer")
    assert not [s for s in landing.steps if s["step"] == "check"]


@pytest.mark.django_db
def test_the_landers_nothing_stops_the_landing_with_its_reason(project, gh):  # noqa: F811
    """JSW-88 review, finding 6: the lander answering nothing while the gate still reads land is no success: the
    landing stops at once with the lander's reason, not after its rounds."""
    one = _member_only(project, gh)
    (gh / "nothing-DEM-1").touch()
    landing = _land(one)
    assert landing.status == "failed" and _merges(gh) == ["5 o/web"]
    assert landing.error == ("not landed: repos.sh gate still reads land, but the lander has nothing to land: "
                             "DEM-1 is stopped, not landing: decide")


@pytest.mark.django_db
def test_a_declared_workflow_with_no_run_yet_holds_the_landing_pr(project, gh, settings):  # noqa: F811
    """JSW-88 review, finding 7: the root declares contracts.yml (JST_CI_REQUIRED). Right after the lander's push no run
    exists yet: that is pending, never no gate. Past the wait the landing stops unmerged; with the run green it merges."""
    settings.JSW_LANDING_CI_WAIT_S = 0
    (Path(project.repo_path) / ".jst" / "jira-sdlc-tools.env").write_text("JST_CI_REQUIRED=contracts.yml\n")
    one = _member_only(project, gh)
    landing = _land(one)
    assert landing.status == "failed" and _merges(gh) == ["5 o/web"]
    assert landing.error == f"not merged: o/ws#9: no finished run of contracts.yml on {'c' * 7} after 1 min"
    (gh / f"runs-{'c' * 40}.json").write_text(json.dumps({"total_count": 1, "workflow_runs": [
        {"id": 8, "name": "Contracts", "path": ".github/workflows/contracts.yml", "event": "pull_request",
         "workflow_id": 4, "run_number": 1, "run_attempt": 1, "status": "completed", "conclusion": "success"}]}))
    (gh / "jobs-8.json").write_text(json.dumps({"jobs": [{"name": "contracts", "status": "completed",
                                                          "conclusion": "success", "html_url": "u"}]}))
    again = _land(_row(project, "DEM-1"))
    assert again.status == "done", again.error
    assert _merges(gh) == ["5 o/web", "9 o/ws"]


def _feature_landing(project, gh):  # noqa: F811
    """A story feature's set: its landing PR targets the story's branch (the gate reads its base off the PR)."""
    one = _member_only(project, gh)
    story = "feature/DEM-9-the-story"
    _prs(gh, "DEM-1", {**_pr("web", 5, slug="o/web"), "base": story}, {**_pr(".", 9, slug="o/ws"), "base": story},
         state="none")
    (gh / "state.json").write_text(json.dumps({"o/web#5": "OPEN"}))
    return one


@pytest.mark.django_db
def test_a_features_landing_pr_waits_for_the_features_list_not_developments(project, gh, settings):  # noqa: F811
    """JSW-88 review 2, finding A (D13): the CI a landing waits for is the list for its PR's base. A feature's landing PR
    into its story's branch reads JST_CI_REQUIRED_FEATURES: empty, it merges with no wait though JST_CI_REQUIRED
    declares contracts.yml (which never runs on a story's branch); declared, it waits for that run."""
    settings.JSW_LANDING_CI_WAIT_S = 0
    env = Path(project.repo_path) / ".jst" / "jira-sdlc-tools.env"
    env.write_text("JST_CI_REQUIRED=contracts.yml\n")
    landing = _land(_feature_landing(project, gh))
    assert landing.status == "done", landing.error
    assert _merges(gh) == ["5 o/web", "9 o/ws"]
    assert [s["detail"] for s in landing.steps if s["step"] == "ci"] == [f"o/ws#9: no checks on {'c' * 7}, none declared"]


@pytest.mark.django_db
def test_a_features_declared_workflow_holds_its_landing_pr(project, gh, settings):  # noqa: F811
    settings.JSW_LANDING_CI_WAIT_S = 0
    env = Path(project.repo_path) / ".jst" / "jira-sdlc-tools.env"
    env.write_text("JST_CI_REQUIRED=contracts.yml\nJST_CI_REQUIRED_FEATURES=feature-ci.yml\n")
    landing = _land(_feature_landing(project, gh))
    assert landing.status == "failed" and _merges(gh) == ["5 o/web"]
    assert landing.error == f"not merged: o/ws#9: no finished run of feature-ci.yml on {'c' * 7} after 1 min"


@pytest.mark.django_db
def test_another_check_failing_stops_at_once_with_its_failure(project, gh, settings):  # noqa: F811
    """While the declared workflow hasn't finished, another check fails: the landing stops at once and names it,
    never a timeout on the declared one (the review's note on landing_ci)."""
    settings.JSW_LANDING_CI_WAIT_S = 1800
    (Path(project.repo_path) / ".jst" / "jira-sdlc-tools.env").write_text("JST_CI_REQUIRED=contracts.yml\n")
    one = _member_only(project, gh)
    (gh / f"runs-{'c' * 40}.json").write_text(json.dumps({"total_count": 2, "workflow_runs": [
        {"id": 8, "name": "Contracts", "path": ".github/workflows/contracts.yml", "event": "pull_request",
         "workflow_id": 4, "run_number": 1, "run_attempt": 1, "status": "in_progress", "conclusion": None},
        {"id": 9, "name": "Lint", "path": ".github/workflows/lint.yml", "event": "pull_request",
         "workflow_id": 5, "run_number": 1, "run_attempt": 1, "status": "completed", "conclusion": "failure"}]}))
    (gh / "jobs-8.json").write_text(json.dumps({"jobs": [{"name": "contracts", "status": "in_progress",
                                                          "conclusion": None, "html_url": "u"}]}))
    (gh / "jobs-9.json").write_text(json.dumps({"jobs": [{"name": "lint", "status": "completed",
                                                          "conclusion": "failure", "html_url": "u"}]}))
    landing = _land(one)
    assert landing.status == "failed" and _merges(gh) == ["5 o/web"]
    assert landing.error == f"not merged: o/ws#9 has failing checks on {'c' * 7}: lint"


@pytest.mark.django_db
def test_the_landers_refusal_stops_the_landing_with_its_reason(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr("web", 5, slug="o/web"), _pr(".", 9, slug="o/ws"), state="none")
    (gh / "state.json").write_text(json.dumps({"o/web#5": "OPEN"}))
    (gh / "refuse-land-DEM-1").touch()
    _approve(one)
    landing = _land(one)
    assert landing.status == "failed" and _merges(gh) == ["5 o/web"]
    assert landing.error == "not landed: the lander refused: landing is locked by someone"


@pytest.mark.django_db
def test_gates_stop_is_the_landings_reason(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11), state="none")
    (gh / "state.json").write_text("{}")
    _approve(one)
    landing = _land(one)
    assert landing.status == "failed" and landing.error == "repos.sh gate stops the landing (none): no PR"


@pytest.mark.django_db
def test_merge_needs_an_approved_review_and_a_free_worktree(project, gh, staff):  # noqa: F811
    one = _row(project, "DEM-1")
    with pytest.raises(LandingRefused, match="hasn't run"):
        queue_landing(one, by="s")
    _approve(one, "changes_requested")
    with pytest.raises(LandingRefused, match="isn't APPROVED"):
        queue_landing(one, by="s")
    executor = Run.objects.create(project=project, kind="executor", status="running", checkout_path=one.worktree_path)
    with pytest.raises(LandingRefused, match="executor run is running"):
        queue_landing(one, by="s")
    Run.objects.filter(pk=executor.pk).update(status="done")
    _approve(one)  # the reviewer, after the executor's fix
    base = f"/api/v1/projects/demo/instances/{one.pk}"
    assert staff.post(f"{base}/landings/", {}, format="json").status_code == 201
    listed = staff.get("/api/v1/projects/demo/instances/").json()["instances"]
    row = next(i for i in listed if i["issue_key"] == "DEM-1")
    assert row["last_landing"]["status"] == "queued" and row["landing_refusal"] == ""
    again = staff.post(f"{base}/landings/", {}, format="json")
    assert again.status_code == 409 and "already queued" in again.json()["error"]
    queued = Landing.objects.get()
    assert staff.post(f"/api/v1/projects/demo/landings/{queued.pk}/cancel/", {}, format="json").status_code == 200
    assert Landing.objects.get().status == "cancelled"
    assert run_landing(queued.pk)["skipped"] == "not queued"
    with pytest.raises(LandingRefused, match="only a queued or paused one"):
        cancel_landing(Landing.objects.get(), by="s")


@pytest.mark.django_db
def test_an_executor_run_since_the_approval_refuses_merge_until_the_reviewer_runs_again(project, gh, staff):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    review = _approve(one)
    refresh = Run.objects.create(project=project, kind="executor", status="done", checkout_path=one.worktree_path,
                                 finished=timezone.now())  # e.g. the row's Refresh, once another issue landed
    with pytest.raises(LandingRefused, match=f"an executor run since the approval \\(run {refresh.pk}, after reviewer "
                                             f"run {review.pk}\\): re-run the reviewer"):
        queue_landing(one, by="s")
    base = f"/api/v1/projects/demo/instances/{one.pk}"
    refused = staff.post(f"{base}/landings/", {}, format="json")
    assert refused.status_code == 409 and "re-run the reviewer" in refused.json()["error"]
    assert "re-run the reviewer" in merge_check(one)["refusal"]

    # Queued after a new approval, then refreshed before it starts: land() refuses, nothing is merged.
    _approve(one)
    landing = queue_landing(one, by="s")
    Run.objects.create(project=project, kind="executor", status="done", checkout_path=one.worktree_path,
                       finished=timezone.now())
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "failed" and _merges(gh) == []
    assert landing.error.startswith("not merged: an executor run since the approval")

    # A failed executor run counts too: it may have pushed before it failed.
    _approve(one)
    Run.objects.create(project=project, kind="executor", status="failed", checkout_path=one.worktree_path,
                       finished=timezone.now())
    with pytest.raises(LandingRefused, match="re-run the reviewer"):
        queue_landing(one, by="s")
    _approve(one)
    assert _land(one).status == "done"


@pytest.mark.django_db
def test_an_issue_with_sub_tasks_isnt_merged_from_the_app(project, gh, staff):  # noqa: F811
    one = _row(project, "DEM-1")
    _approve(one)  # the reviewer's M-ALL-APPROVED verdict starts APPROVED too
    JiraIssue.objects.create(project=project, key="DEM-9", type="Sub-task", parent_key="DEM-1")
    with pytest.raises(LandingRefused, match="DEM-1 has sub-tasks but isn't a story: landing a multistep issue from "
                                             "the app isn't designed"):
        queue_landing(one, by="s")
    refused = staff.post(f"/api/v1/projects/demo/instances/{one.pk}/landings/", {}, format="json")
    assert refused.status_code == 409 and "has sub-tasks" in refused.json()["error"]
    assert Landing.objects.count() == 0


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
    assert check["error"] == "" and check["refusal"] == "" and check["phase"] == "review"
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
    """JSW-27: once the gate reads merged (by hand on GitHub, after the latest run), being behind is noise."""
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
def test_an_issue_merged_outside_the_app_isnt_offered_merge_once_the_gate_says_merged(project, gh, staff):  # noqa: F811
    """JSW-25: JSW-24 was merged by hand on GitHub, so the app had no landing of it: its row offered Merge and the
    issue read "approved, not merged yet". The gate, read where it is read anyway (the merge check), says merged."""
    one = _row(project, "DEM-1")
    JiraIssue.objects.create(project=project, key="DEM-1", status="In Review")
    _prs(gh, "DEM-1", _pr(".", 11), state="MERGED")  # merged on GitHub, by hand
    _approve(one)
    base = f"/api/v1/projects/demo/instances/{one.pk}"
    # Before the gate is read, the app can't know: the approval waits for a merge.
    assert staff.get("/api/v1/issues/DEM-1/work/").json()["waiting_on"] == "approved"
    row = next(i for i in staff.get("/api/v1/projects/demo/instances/").json()["instances"] if i["issue_key"] == "DEM-1")
    assert (row["gate"], row["landing_refusal"]) == (None, "")
    calls = len((gh / "log").read_text().splitlines()) if (gh / "log").exists() else 0

    check = staff.get(f"{base}/merge-check/").json()
    assert (check["phase"], check["reason"]) == ("merged", "PR merged")
    assert check["refusal"] == "already merged: repos.sh gate reads merged (PR merged)"
    one.refresh_from_db()
    assert (one.gate_phase, one.gate_reason) == ("merged", "PR merged") and one.gate_read_at is not None

    row = next(i for i in staff.get("/api/v1/projects/demo/instances/").json()["instances"] if i["issue_key"] == "DEM-1")
    assert row["gate"]["phase"] == "merged" and row["gate"]["merged"] is True
    assert row["landing_refusal"].startswith("already merged")
    refused = staff.post(f"{base}/landings/", {}, format="json")
    assert refused.status_code == 409 and refused.json()["error"] == "already merged: repos.sh gate reads merged (PR merged)"
    with pytest.raises(LandingRefused, match="already merged"):
        queue_landing(one, by="s")
    work = staff.get("/api/v1/issues/DEM-1/work/").json()
    assert (work["live"], work["waiting_on"]) == ("", "")
    assert {r["key"]: r["group"] for r in staff.get("/api/v1/active/").json()["rows"]}["DEM-1"] == "rest"
    # Reading the instances, the issue and the Active page ran no gate and called no GitHub.
    assert (len((gh / "log").read_text().splitlines()) if (gh / "log").exists() else 0) == calls
    assert Landing.objects.count() == 0

    # The instances' sync keeps it.
    sync_project_instances(project)
    one.refresh_from_db()
    assert one.gate_phase == "merged"

    # New work after it (an executor run, a new approval): that read was about the earlier work, so Merge is offered.
    Run.objects.create(project=project, kind="executor", status="done", checkout_path=one.worktree_path,
                       issue_key="DEM-1", finished=timezone.now())
    _approve(one)
    one.refresh_from_db()
    assert landings.merged_by_gate(one) is False and landings.refusal(one) == ""
    assert staff.get("/api/v1/issues/DEM-1/work/").json()["waiting_on"] == "approved"


@pytest.mark.django_db
def test_the_instance_sync_learns_an_approved_issue_merged_by_hand_and_reads_only_those(project, gh, staff,  # noqa: F811
                                                                                        monkeypatch):
    """JSW-27: until someone opened its merge row, an issue merged by hand on GitHub still read "Approved, not merged
    yet". The instance sync reads the gate for the approved instances not known merged, and only for them."""
    one, two = _row(project, "DEM-1"), _row(project, "DEM-2")
    JiraIssue.objects.create(project=project, key="DEM-1", status="In Review")
    _prs(gh, "DEM-1", _pr(".", 11), state="MERGED")  # merged on GitHub, by hand
    _approve(one)
    Run.objects.create(project=project, kind="reviewer", status="done", outcome="changes_requested", instance=two,
                       checkout_path=two.worktree_path, issue_key="DEM-2", finished=timezone.now())
    assert staff.get("/api/v1/issues/DEM-1/work/").json()["waiting_on"] == "approved"
    read = []
    real = landings.read_gate
    monkeypatch.setattr(landings, "read_gate", lambda wt, branch: read.append(branch) or real(wt, branch))

    assert sync_project_instances(project)["gates"] == {"read": 1, "failed": 0}
    assert read == [one.branch]  # not DEM-2's: it isn't approved
    one.refresh_from_db()
    assert (one.gate_phase, one.gate_reason) == ("merged", "PR merged") and landings.merged_by_gate(one)
    work = staff.get("/api/v1/issues/DEM-1/work/").json()
    assert (work["live"], work["waiting_on"]) == ("", "")
    assert {r["key"]: r["group"] for r in staff.get("/api/v1/active/").json()["rows"]}["DEM-1"] == "rest"
    # Known merged now: the next sync reads no gate.
    read.clear()
    assert sync_project_instances(project)["gates"] == {"read": 0, "failed": 0} and read == []
    # A gate that fails is counted, and read again at the next sync.
    _approve(two)
    assert sync_project_instances(project)["gates"] == {"read": 0, "failed": 1}  # no PRs file for DEM-2: gate fails
    assert read == [two.branch] and Instance.objects.get(pk=two.pk).gate_phase == ""


@pytest.mark.django_db
def test_a_landing_keeps_the_gates_last_answer_on_the_instance(project, gh):  # noqa: F811
    one = _row(project, "DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    _approve(one)
    assert _land(one).status == "done"
    one.refresh_from_db()
    assert (one.gate_phase, one.gate_reason) == ("merged", "PR merged")
    with pytest.raises(LandingRefused, match="already merged: repos.sh gate reads merged"):
        queue_landing(one, by="s")
