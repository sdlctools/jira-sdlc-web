"""JSW-73, JSW-92: the story in the app — read from the plugin's story machine (``repos.sh story`` and ``next``), its
edges edited here, its features started when the machine says to cut them, its QA, and its landing.

The fakes are ``test_landing``'s (the plugin's real ``gh.sh`` over a fake ``gh``, a fake ``repos.sh``), with a fake
``repos.sh`` in front of that one: ``story <KEY>`` and ``next <KEY>`` print ``$HOME/gh/story-<KEY>.txt`` /
``next-<KEY>.txt`` (the exit code from the same name's ``.exit``, else 0; no file: Jira can't read it, exit 4), ``cut <KEY>`` adds a worktree ``wts/worktree-<KEY>``
on ``feature/<KEY>-cut`` (refused, exit 1, when ``cut-refuse-<KEY>`` holds the reason), ``advance <KEY>`` cuts the
worktrees ``advance-cuts-<KEY>`` names (refused when ``advance-refuse`` holds a reason), and each call is logged in
``repos-log``. A fake ``jira.sh`` logs its calls and answers ``issue link add|remove``.
"""

import json
from datetime import timedelta
from pathlib import Path

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core import agents, grants, landing as landings, liveness, qa, stories
from core.git_sync import sync_project_git
from core.instances import sync_project_instances
from core.jira_sync import blocks_links
from core.landing import queue_landing, run_landing
from core.models import Event, Instance, JiraIssue, Landing, MachineAnswer, QaSetting, Run, Story, StoryAction
from core.tests.test_agents import away, client, lead_for, token_for
from core.tests.test_instances import home, staff  # noqa: F401 - fixtures
from core.tests.test_landing import FAKE_REPOS as LANDING_REPOS, _approve, _executable, _pr, _prs, gh, project  # noqa: F401 - fixtures

FAKE_REPOS = r"""#!/usr/bin/env bash
exec python3 - "$@" <<'PY'
import os, subprocess, sys
d = os.path.join(os.environ["HOME"], "gh")
args = sys.argv[1:]
with open(os.path.join(d, "repos-log"), "a") as log:
    log.write(" ".join(args) + "\n")
if args[0] in ("story", "next"):
    key = args[1]
    path = os.path.join(d, f"{args[0]}-{key}.txt")
    if not os.path.exists(path):
        print(f"error=Jira can't read {key}: jira: HTTP 404")
        sys.exit(4)
    sys.stdout.write(open(path).read())
    code = os.path.join(d, f"{args[0]}-{key}.exit")
    sys.exit(int(open(code).read()) if os.path.exists(code) else 0)
if args[0] in ("dismiss", "fixes", "record", "release-hold", "relink"):  # the user's commands (JSW-92): the entry's
    import json                                                               # call, as the app's job makes it
    with open(os.path.join(d, "command-log"), "a") as log:
        log.write(json.dumps({"argv": args, "entry": os.environ.get("JSW_ENTRY"),
                              "secret": os.environ.get("JSW_ENTRY_SECRET"), "url": os.environ.get("JSW_URL"),
                              "run": os.environ.get("JSW_RUN"), "user_sh": os.environ.get("JSW_USER_SH")}) + "\n")
    canned = os.path.join(d, "command-out.txt")
    out = open(canned).read() if os.path.exists(canned) else f"story={args[1]}\ndone=yes\n"
    sys.stdout.write(f"entry={os.environ.get('JSW_ENTRY')} user\n" + out)
    sys.exit(1 if "error=" in out else 0)
if args[0] == "advance":  # the machine's script step (JSW-92): advance-refuse holds a refusal; advance-cuts-<KEY> the
    key = args[1]          # keys it cuts a worktree for; advance-then-<KEY> what story <KEY> answers after it
    refuse = os.path.join(d, "advance-refuse")
    if os.path.exists(refuse):
        print("error=" + open(refuse).read().strip())
        sys.exit(1)
    cuts = os.path.join(d, f"advance-cuts-{key}")
    for cut in (open(cuts).read().split() if os.path.exists(cuts) else []):
        wt = os.path.join(os.path.dirname(os.getcwd()), "wts", f"worktree-{cut}")
        if not os.path.exists(wt):
            subprocess.run(["git", "worktree", "add", "-q", wt, "-b", f"feature/{cut}-cut"], check=True, capture_output=True)
        print(f"did=cut {cut} worktree {wt}")
    then = os.path.join(d, f"advance-then-{key}")
    if os.path.exists(then):
        os.replace(then, os.path.join(d, f"story-{key}.txt"))
    print("state=qa")
    sys.exit(0)
if args[0] == "cut":
    key = args[1]
    refuse = os.path.join(d, f"cut-refuse-{key}")
    if os.path.exists(refuse):
        print("error=" + open(refuse).read().strip())
        sys.exit(1)
    wt = os.path.join(os.path.dirname(os.getcwd()), "wts", f"worktree-{key}")
    branch = f"feature/{key}-cut"
    subprocess.run(["git", "worktree", "add", "-q", wt, "-b", branch], check=True, capture_output=True)
    print(f"cut={key}\nbranch={branch}\nbase=feature/DEM-10-story\nworktree={wt}\nmembers=")
    sys.exit(0)
os.execvp("bash", ["bash", open(os.path.join(d, "landing-repos-path")).read().strip(), *args])
PY
"""

FAKE_JIRA = r"""#!/usr/bin/env bash
exec python3 - "$@" <<'PY'
import json, os, sys
d = os.path.join(os.environ["HOME"], "gh")
with open(os.path.join(d, "jira-log"), "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\n")
if os.path.exists(os.path.join(d, "jira-refuse")):
    sys.stderr.write(open(os.path.join(d, "jira-refuse")).read())
    sys.exit(4)
sys.exit(0)
PY
"""

STORY, A, B, C = "DEM-10", "DEM-1", "DEM-2", "DEM-11"


@pytest.fixture
def repos(project, gh, tmp_path, settings):  # noqa: F811
    """The fake repos.sh (story, next and cut, test_landing's behind them) and jira.sh."""
    behind = _executable(tmp_path / "fake-landing-repos.sh", LANDING_REPOS)
    (gh / "landing-repos-path").write_text(str(behind))
    settings.JSW_REPOS_SH = _executable(tmp_path / "fake-repos.sh", FAKE_REPOS)
    settings.JSW_JIRA_SH = _executable(tmp_path / "fake-jira.sh", FAKE_JIRA)
    settings.JSW_JIRA_ROLE, settings.JSW_REVIEW_ROLE = "executor", "assigner"
    return gh


def approved_by_machine(repos, key, n, kind="single", review=None):  # noqa: F811
    """``repos.sh next`` reads ``key`` approved, its PR ``n`` open: what an agent's merge by policy reads (JSW-92);
    ``review``, the app's reviewer run whose ``jsw/review`` approval is on the head (a merge by policy needs one)."""
    if review is not None:
        from core.tests.test_merge_policy import _record

        _record(repos, f"app:{review.pk}")
    (repos / f"next-{key}.txt").write_text(
        f"key={key}\nkind={kind}\nstory=-\nbranch=feature/{key}-x\nbase=development\nstate=approved\naction=merge\n"
        f"who=user\ncode=-\nreason=approved\nrepo\tslug\tpr\tstate\tbase\thead\treview\tci\n"
        f".\to/app\t{n}\tOPEN\tdevelopment\taaaaaaaaaaaa\tsuccess\t-\n")


def read_by_machine(project, key, kind, story=""):  # noqa: F811
    """The machine's ``next`` read ``key`` as ``kind`` (the app keeps no rule of its own for it, JSW-92)."""
    MachineAnswer.objects.update_or_create(project=project, issue_key=key,
                                           defaults={"kind": kind, "story": story, "state": "in-progress"})


@pytest.fixture
def story(project, repos):  # noqa: F811
    """DEM-10, a Jira Story; its features DEM-1 and DEM-2 (cut: they have worktrees) and DEM-11 (not cut), DEM-2
    depending on DEM-1, each read by the machine so. DEM-12 is another project's issue's sub-task, never a feature of
    it."""
    JiraIssue.objects.create(project=project, key=STORY, summary="The story", type="Story", status="In Progress")
    JiraIssue.objects.create(project=project, key=A, summary="One", type="Subtask", parent_key=STORY, blocks=[B])
    JiraIssue.objects.create(project=project, key=B, summary="Two", type="Subtask", parent_key=STORY, blocked_by=[A])
    JiraIssue.objects.create(project=project, key=C, summary="Three", type="Subtask", parent_key=STORY)
    read_by_machine(project, STORY, "story")
    for key in (A, B, C):
        read_by_machine(project, key, "feature", STORY)
    return project


def _plan(gh, text, key=STORY, code=None):  # noqa: F811
    """What ``repos.sh story <key>`` answers next."""
    (gh / f"story-{key}.txt").write_text(text)
    if code is not None:
        (gh / f"story-{key}.exit").write_text(str(code))


ROW = "{}\t{}\t{}\t{}\t{}\t-\t{}\t{}"


def story_text(state="collecting", action="-", who="-", rows=(), qa="reported", plans=(), qa_result="-",
               findings=(), round_=0, hold="-"):
    """A ``repos.sh story`` answer (contracts/repos-story.txt): ``rows`` are ``(key, state, action, who, by, reason)``;
    ``plans`` the round's ``(plan, result)`` (``-`` for none yet); ``findings`` the open ``(id, first line)``."""
    head = (f"story={STORY}\nbranch=feature/DEM-10-story\nstate={state}\naction={action}\nwho={who}\ncode=-\n"
            f"qa={qa}\nround={round_}\nrounds=3\nfindings={len(findings)}\nqa_result={qa_result}\nhold={hold}\n"
            + "".join(f"finding={i} {first}\n" for i, first in findings)
            + "".join(f"plan={p} {r}\n" for p, r in plans)
            + "key\tkind\tstate\taction\twho\tcode\tby\treason\n")
    return head + "".join(ROW.format(k, "feature", st, act, w, by, why) + "\n" for k, st, act, w, by, why in rows)


COLLECTING_ROWS = [(A, "in-review", "review", "model", "-", "o/app#11 open"),
                   (C, "ready", "cut", "script", "-", "every feature it depends on has merged"),
                   (B, "blocked", "-", "-", A, f"waits for {A}")]
COLLECTING = story_text(rows=COLLECTING_ROWS)
C_STARTED = story_text(rows=[COLLECTING_ROWS[0], (C, "in-progress", "execute", "model", "-", "no PR yet"),
                             COLLECTING_ROWS[2]])
IN_QA = story_text("qa", "qa", "model", [(k, "merged", "-", "-", "-", "merged") for k in (A, C, B)])


def _jira_calls(gh):  # noqa: F811
    log = gh / "jira-log"
    return [json.loads(ln) for ln in log.read_text().splitlines()] if log.exists() else []


def _run_queued(project):  # noqa: F811
    """Run every queued story step, in order (Dagster's part)."""
    for pk in StoryAction.objects.filter(project=project, status="queued").order_by("pk").values_list("pk", flat=True):
        stories.run_action(pk)


# --- the read model ------------------------------------------------------------------------------------------------


def test_the_jira_sync_keeps_each_issues_blocks_links_both_ways_and_no_other_kind():
    fields = {"issuelinks": [
        {"type": {"name": "Blocks"}, "outwardIssue": {"key": "X-3"}},
        {"type": {"name": "Blocks"}, "inwardIssue": {"key": "X-1"}},
        {"type": {"name": "Blocks"}, "outwardIssue": {"key": "X-2"}},
        {"type": {"name": "Relates"}, "outwardIssue": {"key": "X-9"}},
        "junk"]}
    assert blocks_links(fields) == (["X-2", "X-3"], ["X-1"])
    assert blocks_links({}) == ([], [])


def next_text(key, kind="single", story="-", state="in-progress", action="execute", who="model", code=0):
    """A ``repos.sh next`` answer (contracts/repos-next.txt), one repo."""
    return (f"key={key}\nkind={kind}\nstory={story}\nbranch=feature/{key}-x\nbase=development\nstate={state}\n"
            f"action={action}\nwho={who}\ncode=-\nfrom=-\nrefresh=at-gates\nbehind=no\nblocked_by=-\nnotice=-\n"
            f"reason=as read\nrepo\tslug\tpr\tstate\tbase\thead\treview\tci\n"
            f".\to/app\t-\tnone\t-\t-\t-\t-\nexit={code}\n")


def _next(gh, key, text, code=None):  # noqa: F811
    (gh / f"next-{key}.txt").write_text(text)
    if code is not None:
        (gh / f"next-{key}.exit").write_text(str(code))


@pytest.mark.django_db
def test_what_a_story_is_is_the_machines_never_the_read_models(project, repos):  # noqa: F811
    """JSW-92: a Jira Story with sub-tasks is no story here until the machine's ``next`` reads it ``kind=story``; a
    feature's story is the one ``next`` names. The app keeps no rule of its own (``stories_among`` reads the answers)."""
    from core import machine

    JiraIssue.objects.create(project=project, key=STORY, summary="The story", type="Story")
    JiraIssue.objects.create(project=project, key=A, summary="One", type="Subtask", parent_key=STORY)
    assert not stories.is_story(project, STORY) and stories.story_of(project, A) == ""  # not read yet
    _next(repos, STORY, next_text(STORY, kind="story", state="collecting", action="-", who="-"))
    _next(repos, A, next_text(A, kind="feature", story=STORY, state="in-review", action="review"))
    row = machine.read_next(project, STORY, by="s")
    assert (row.kind, row.story, row.state, row.error) == ("story", "", "collecting", "")
    assert f"next {STORY} --role executor" in (repos / "repos-log").read_text()
    machine.read_next(project, A)
    assert stories.is_story(project, STORY) and not stories.is_story(project, A)
    assert stories.story_of(project, A) == STORY and stories.story_of(project, STORY) == ""
    assert stories.stories_among(project) == {STORY} and stories.stories_among(project.pk, [A, STORY]) == {STORY}
    # A Task the machine reads a story (its rules, not the app's) is one here; the Jira type isn't asked.
    JiraIssue.objects.create(project=project, key="DEM-20", type="Task")
    _next(repos, "DEM-20", next_text("DEM-20", kind="story", state="planned", action="-", who="-"))
    machine.read_next(project, "DEM-20")
    assert stories.is_story(project, "DEM-20")


@pytest.mark.django_db
def test_a_next_read_is_kept_with_an_event_only_when_it_moved_and_unknown_keeps_the_kind(project, repos):  # noqa: F811
    from core import machine

    _next(repos, A, next_text(A, kind="feature", story=STORY, state="in-review", action="review"))
    machine.read_next(project, A, by="s")
    machine.read_next(project, A)
    assert Event.objects.filter(type="machine.answer").count() == 1  # the same answer again: no event
    event = Event.objects.get(type="machine.answer")
    assert event.issue_key == A and event.payload["state"] == "in-review" and event.payload["action"] == "review"
    # Unknown (exit 4): kept as read, its kind and story from before (the read couldn't say them).
    _next(repos, A, next_text(A, kind="-", story="-", state="unknown", action="retry", who="-", code=4), code=4)
    row = machine.read_next(project, A)
    assert (row.kind, row.story, row.state, row.exit_code, row.error) == ("feature", STORY, "unknown", 4, "")
    # A read that gives no answer keeps the last one and says why.
    (repos / f"next-{A}.txt").unlink()
    row = machine.read_next(project, A)
    assert "Jira can't read" in row.error and row.state == "unknown" and row.kind == "feature"


@pytest.mark.django_db
def test_an_unknown_read_is_kept_as_read_and_never_lifts_a_conflict_pause(project, repos):  # noqa: F811
    """Review run 571, finding 4: one failed read (unknown, exit 4) is kept as it was read, but the pause stays on the
    last state the machine read completely (``known``): a GitHub error never lets a reviewer start, nor reads as the
    conflict resolved. A complete read that no longer says conflict lifts it: with no resolver running, a merge pushed
    by hand, so its resolution review runs first (JSW-93: the lift is the machine's read, where it was the gate's)."""
    from core import machine

    instance = Instance.objects.get(project=project, issue_key=A)
    _next(repos, A, next_text(A, state="conflict", action="resolve", who="model"))
    machine.read_next(project, A)
    assert landings.machine_conflict(instance) == "as read"
    _next(repos, A, next_text(A, state="unknown", action="retry", who="-", code=4), code=4)
    row = machine.read_next(project, A)
    assert (row.state, row.known, row.exit_code, row.answer["state"]) == ("unknown", "conflict", 4, "unknown")
    assert landings.machine_conflict(instance).startswith("repos.sh next last read conflict")
    assert landings.paused(instance).startswith("paused by a merge conflict")
    from core import resolutions

    assert resolutions.latest(instance) is None  # the unknown read lifted nothing
    _next(repos, A, next_text(A, state="in-review", action="review"))
    row = machine.read_next(project, A)
    assert (row.state, row.known) == ("in-review", "in-review") and landings.machine_conflict(instance) == ""
    res = resolutions.latest(instance)
    assert (res.by, res.status) == ("hand", "reviewing") and res.review_run is not None
    assert landings.paused(instance).startswith("the merge conflict's resolution waits for its review")


@pytest.mark.django_db
@pytest.mark.parametrize("case", ["single-in-review", "feature-ready", "story-collecting", "unknown", "not-an-issue"])
def test_the_kept_answer_is_the_contract_cases(project, repos, case):  # noqa: F811
    """JSW-92 (gap 23): the app's reads of ``next`` run against the plugin's own contract cases, through the kept row."""
    from core import machine
    from core.tests.test_contracts import cases

    found = cases("repos-next")[case]
    parsed = machine.parse_next(found.stdout)
    key = parsed["key"] or "XX-5"
    _next(repos, key, found.stdout, code=found.code)
    row = machine.read_next(project, key)
    code = found.code
    if parsed["error"]:
        assert row.error == parsed["error"] and row.kind == "" and row.answer == {}
    else:
        assert row.answer == parsed and row.state == parsed["state"] and row.exit_code == code
        assert row.kind == ("" if parsed["kind"] == "-" else parsed["kind"])
        assert row.story == ("" if parsed["story"] == "-" else parsed["story"])


EPIC = "DEM-40"


@pytest.fixture
def epic(story):
    """DEM-40, an Epic holding a Task (DEM-41), a lone Story (DEM-42) and the story DEM-10 with its features."""
    JiraIssue.objects.create(project=story, key=EPIC, summary="The topic", type="Epic")
    JiraIssue.objects.create(project=story, key="DEM-41", type="Task", parent_key=EPIC)
    JiraIssue.objects.create(project=story, key="DEM-42", type="Story", parent_key=EPIC)
    JiraIssue.objects.filter(key=STORY).update(parent_key=EPIC)
    return story


@pytest.mark.django_db
def test_an_epic_parent_is_never_the_issues_parent_and_its_kind_is_the_machines(epic):
    """JSW-75: an Epic parent is the issue's epic, never its story (``parent_of``). Which issues are stories is the
    machine's (JSW-92): a lone Story or a Task the machine read ``single`` is no story, whatever Jira types it."""
    read_by_machine(epic, "DEM-41", "single")
    read_by_machine(epic, "DEM-42", "single")
    assert not stories.is_story(epic, EPIC) and not stories.is_story(epic, "DEM-42")
    assert stories.story_of(epic, "DEM-41") == "" and stories.story_of(epic, STORY) == ""
    assert stories.parent_of(epic, STORY) == "" and stories.parent_of(epic, "DEM-41") == ""
    assert stories.parent_of(epic, A) == STORY
    assert stories.is_story(epic, STORY) and stories.story_of(epic, A) == STORY
    assert stories.stories_among(epic) == {STORY}
    assert {f.key for f in stories.features(epic, STORY)} == {A, B, C}


@pytest.mark.django_db
def test_each_issues_kind_is_the_page_its_links_open(epic, staff):  # noqa: F811
    """JSW-96: an Epic's kind is "epic", a story's (the machine read it one, ``stories_among``) "story", anything else
    "issue": a lone Story, a Task under the Epic, a feature. The issues list carries it on every row, from one read per
    project."""
    by_key = {i.key: i for i in JiraIssue.objects.filter(project=epic)}
    kinds = stories.kinds_of(by_key.values())
    assert {key: kinds[i.pk] for key, i in by_key.items()} == {
        EPIC: "epic", STORY: "story", "DEM-41": "issue", "DEM-42": "issue", A: "issue", B: "issue", C: "issue"}
    assert stories.kind_of(epic, EPIC) == "epic" and stories.kind_of(epic, "DEM-99") == "issue"
    rows = staff.get("/api/v1/issues/", {"project": epic.slug}).json()["results"]
    assert {r["key"]: r["kind"] for r in rows}[STORY] == "story" and {r["key"]: r["kind"] for r in rows}[EPIC] == "epic"
    assert staff.get(f"/api/v1/issues/{EPIC}/").json()["kind"] == "epic"
    work = staff.get(f"/api/v1/issues/{STORY}/work/").json()
    assert (work["issue"]["kind"], work["parent_kind"]) == ("story", "epic")
    assert staff.get(f"/api/v1/issues/{A}/work/").json()["parent_kind"] == "story"
    assert staff.get(f"/api/v1/issues/{EPIC}/work/").json()["parent_kind"] == ""


@pytest.mark.django_db
def test_an_epic_parent_is_no_merge_base_and_no_request_of_its_issues(epic):
    """Merge by policy and the teams read an issue's story, never its epic (JSW-75)."""
    from core.merge_policy import _allowed_bases
    from core.models import BacklogRequest, Branch
    from core.teams import request_of

    for name in ("feature/DEM-10-story", "feature/DEM-40-the-topic"):
        Branch.objects.create(project=epic, name=name)
    assert _allowed_bases(epic, "DEM-41") == {"development"}
    assert _allowed_bases(epic, STORY) == {"development"}
    assert _allowed_bases(epic, A) == {"development", "feature/DEM-10-story"}
    # A pre-story parent (a Task's sub-task) is still the sub-task's base and its request.
    JiraIssue.objects.create(project=epic, key="DEM-45", type="Task", parent_key=EPIC)
    JiraIssue.objects.create(project=epic, key="DEM-46", type="Subtask", parent_key="DEM-45")
    Branch.objects.create(project=epic, name="feature/DEM-45-the-story")
    assert _allowed_bases(epic, "DEM-46") == {"development", "feature/DEM-45-the-story"}
    epics = BacklogRequest.objects.create(project=epic, title="R", by="s", status="planned", issue_keys=[EPIC])
    stories_request = BacklogRequest.objects.create(project=epic, title="S", by="s", status="planned",
                                                    issue_keys=[STORY])
    assert request_of(epic, "DEM-41") is None and request_of(epic, EPIC) == epics
    assert request_of(epic, A) == stories_request
    planned = BacklogRequest.objects.create(project=epic, title="M", by="s", status="planned", issue_keys=["DEM-45"])
    assert request_of(epic, "DEM-46") == planned


SOLO = "DEM-30"


@pytest.mark.django_db
def test_a_single_issue_story_is_an_ordinary_issue_never_a_story(story, repos, staff):  # noqa: F811
    """A Jira Story the machine reads ``single`` (no sub-tasks: JSW-52…65 were planned so) is single-issue work: the QA
    gate holds it as it holds a Task, nothing links it to a story page, and landing it is a plain merge."""
    from rest_framework.test import APIClient

    from core import backlog, qa
    from core.issue_work import issue_work

    JiraIssue.objects.create(project=story, key=SOLO, summary="Alone", type="Story", status="In Review")
    read_by_machine(story, SOLO, "single")
    assert not stories.is_story(story, SOLO) and stories.story_issue(story, SOLO) is None
    assert stories.stories_among(story) == {STORY}
    # No story link, no story page.
    assert [i["story"] for i in backlog.issues(story.pk, [STORY, SOLO])] == [True, False]
    assert issue_work(SOLO)["story"] is False and issue_work(STORY)["story"] is True
    assert APIClient().get(f"/api/v1/stories/{SOLO}/").status_code == 404
    # Held by QA as a Task is: its executor's plan named, no QA run yet.
    instance = _worktree(story, SOLO)
    Run.objects.create(project=story, kind="executor", status="done", issue_key=SOLO, instance=instance,
                       checkout_path=instance.worktree_path, qa={"state": "plan", "plan": f"docs/qa/{SOLO}.md"},
                       finished=timezone.now())
    heads = {".": "c" * 40}
    assert stories.story_clearance(instance, heads) is None
    held = qa.clearance(instance, heads)
    assert held != ""
    assert qa.note_for(instance).startswith(f"plan=docs/qa/{SOLO}.md")
    JiraIssue.objects.filter(key=SOLO).update(type="Task")
    assert qa.clearance(instance, heads) == held
    JiraIssue.objects.filter(key=SOLO).update(type="Story")
    # Landing it is the merge scope, not land-story's: the lead's Merge box is enough.
    review = _approve(instance)
    _prs(repos, SOLO, _pr(".", 31))
    approved_by_machine(repos, SOLO, 31, review=review)
    lead, _ = lead_for()
    away(boxes=("merge",))
    grants.set_grant(story, scope="merge", level="project", allow=True, value="approved", by="s")
    r = lead.post(f"/api/v1/issues/{SOLO}/merge/", {}, format="json")
    assert r.status_code == 201, r.json()


# --- the story read ------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_story_is_the_machines_answer_kept_with_an_event_only_when_it_moved(story, repos):
    _plan(repos, COLLECTING)
    row = stories.read_plan(story, STORY, by="s")
    assert row.plan_error == "", row.plan_error
    assert row.plan["state"] == "collecting" and row.plan_exit == 0
    assert [(n["key"], n["action"], n["who"]) for n in row.plan["features"]] == [
        (A, "review", "model"), (C, "cut", "script"), (B, "-", "-")]
    assert "story DEM-10 --role executor" in (repos / "repos-log").read_text()
    stories.read_plan(story, STORY)
    assert Event.objects.filter(type="story.read").count() == 1  # the same answer again: no event
    _plan(repos, COLLECTING.replace(f"{A}\tfeature\tin-review\treview", f"{A}\tfeature\tapproved\tmerge"))
    stories.read_plan(story, STORY)
    moved = Event.objects.filter(type="story.read").last()
    assert moved.payload["features"][A] == "approved" and moved.issue_key == STORY


@pytest.mark.django_db
def test_a_failed_read_says_why_and_keeps_the_last_answer(story, repos):
    _plan(repos, COLLECTING)
    stories.read_plan(story, STORY)
    (repos / f"story-{STORY}.txt").unlink()
    row = stories.read_plan(story, STORY)
    assert "Jira can't read" in row.plan_error and row.plan_exit == 4
    assert row.plan["state"] == "collecting"  # what was known stays shown
    assert Event.objects.filter(type="story.read").last().payload["error"].startswith("Jira can't read")


@pytest.mark.django_db
def test_an_unknown_read_is_kept_as_the_machine_says_it_exit_4_included(story, repos):
    _plan(repos, story_text("unknown", "retry", "-", [(A, "unknown", "retry", "-", "-", "o/app: gh: HTTP 502")]), code=4)
    row = stories.read_plan(story, STORY)
    assert row.plan_error == "" and row.plan_exit == 4 and row.plan["state"] == "unknown"
    assert stories.feature_state(row, A) == "unknown"


@pytest.mark.django_db
def test_the_sync_reads_next_for_every_tracked_issue_then_each_story(story, repos):
    """JSW-92: the instances' sync reads the machine for the issues the app tracks (each live worktree's, each an
    assigner run made, each story a read named), never one it last read merged; then ``story`` for each story among
    them, and what its answer asks for is queued."""
    from core import machine

    _next(repos, STORY, next_text(STORY, kind="story", state="collecting", action="-", who="-"))
    for key in (A, B):
        _next(repos, key, next_text(key, kind="feature", story=STORY))
    _next(repos, "DEM-3", next_text("DEM-3"))
    _plan(repos, COLLECTING)
    # The worktrees' issues, and STORY, the one the fixture's reads named.
    assert machine.tracked(story) == sorted([A, B, "DEM-3", STORY])
    Run.objects.create(project=story, kind="assigner", status="done", issue_keys=[C], requested_by="s")
    _next(repos, C, next_text(C, kind="feature", story=STORY, state="ready", action="cut", who="script"))
    assert machine.read_project(story) == {"read": sorted([A, B, C, "DEM-3", STORY]), "failed": [],
                                           "stories": [STORY], "landed_stops": []}
    assert "story DEM-10 --role executor" in (repos / "repos-log").read_text()
    MachineAnswer.objects.filter(issue_key=A).update(state="merged")  # a merged one isn't read again
    assert A not in machine.tracked(story)


# --- a kept kind gone stale (JSW-117: the assigner planned a bare issue into a story) -----------------------------


@pytest.mark.django_db
def test_a_story_read_refreshes_a_stale_kind_then_serves_the_story(project, repos, staff):  # noqa: F811
    """CTA-275: read as a bare issue (``kind=single``), then planned into a Story with sub-tasks. The read isn't refused
    for the kept kind: it reads ``next`` first, whose kind makes it a story, then its plan, and the page is served."""
    JiraIssue.objects.create(project=project, key=STORY, summary="The story", type="Story", status="In Progress")
    read_by_machine(project, STORY, "single")
    assert APIClient().get(f"/api/v1/stories/{STORY}/").status_code == 404
    _next(repos, STORY, next_text(STORY, kind="story", state="collecting", action="-", who="-"))
    _plan(repos, COLLECTING)
    r = staff.post(f"/api/v1/stories/{STORY}/read/")
    assert r.status_code == 201 and r.json()["kind"] == "read", r.json()
    _run_queued(project)
    step = StoryAction.objects.get(pk=r.json()["id"])
    assert (step.status, step.error) == ("done", "")
    log = (repos / "repos-log").read_text().splitlines()
    assert log.index(f"next {STORY} --role executor") < log.index(f"story {STORY} --role executor")
    assert MachineAnswer.objects.get(project=project, issue_key=STORY).kind == "story"
    body = APIClient().get(f"/api/v1/stories/{STORY}/").json()
    assert body["state"] == "collecting"


@pytest.mark.django_db
def test_a_read_of_a_key_the_fresh_read_says_isnt_a_story_is_refused_afterwards(project, repos, staff):  # noqa: F811
    JiraIssue.objects.create(project=project, key="DEM-30", summary="Alone", type="Task")
    _next(repos, "DEM-30", next_text("DEM-30"))
    r = staff.post("/api/v1/stories/DEM-30/read/")
    assert r.status_code == 201
    _run_queued(project)
    step = StoryAction.objects.get(pk=r.json()["id"])
    assert (step.status, step.error) == ("failed", stories.not_a_story("DEM-30"))
    assert "story DEM-30" not in (repos / "repos-log").read_text()  # no plan read for it
    # The same refusal, with why, when next couldn't read it at all
    r = staff.post("/api/v1/stories/DEM-31/read/")
    _run_queued(project)
    error = StoryAction.objects.get(pk=r.json()["id"]).error
    assert error.startswith(stories.not_a_story("DEM-31")) and "Jira can't read DEM-31" in error
    # A key of no project the app has: 404, nothing queued
    assert staff.post("/api/v1/stories/ZZZ-1/read/").status_code == 404


@pytest.mark.django_db
def test_an_assigner_run_reads_next_for_each_key_it_made_before_choosing_the_stories(project, repos):  # noqa: F811
    JiraIssue.objects.create(project=project, key=STORY, summary="The story", type="Story")
    read_by_machine(project, STORY, "single")  # read before the assigner planned it
    _next(repos, STORY, next_text(STORY, kind="story", state="collecting", action="-", who="-"))
    _next(repos, A, next_text(A, kind="feature", story=STORY, state="ready", action="cut", who="script"))
    run = Run.objects.create(project=project, kind="assigner", status="done", issue_keys=[STORY, A], requested_by="s")
    stories.assigner_ended(run)
    log = (repos / "repos-log").read_text()
    assert f"next {STORY} --role executor" in log and f"next {A} --role executor" in log
    assert stories.is_story(project, STORY) and stories.story_of(project, A) == STORY
    assert list(StoryAction.objects.filter(project=project).values_list("kind", "issue_key")) == [("read", STORY)]


@pytest.mark.django_db
def test_the_jira_sync_rereads_an_issue_whose_type_or_sub_tasks_changed(project, repos, monkeypatch):  # noqa: F811
    """The story page appears at the Jira sync after the assigner's plan, not at the instances' next sync: an issue
    whose type changed, and each parent a sub-task joined or left, is read again (``next``, then ``story``)."""
    from core import jira_sync

    def issue(key, kind, parent=None, status="To Do"):
        return {"key": key, "fields": {"summary": key, "issuetype": {"name": kind}, "status": {"name": status},
                                       "parent": {"key": parent} if parent else None}}

    found = []
    monkeypatch.setattr(jira_sync, "search", lambda p, jql: list(found))
    monkeypatch.setattr(jira_sync, "transitions", lambda p, key: [])
    found[:] = [issue(STORY, "Task"), issue("DEM-30", "Task"), issue("DEM-40", "Epic")]
    jira_sync.sync_project_jira(project)
    assert not (repos / "repos-log").exists()  # the first sync reads nothing: every issue is new
    read_by_machine(project, STORY, "single")
    _next(repos, STORY, next_text(STORY, kind="story", state="collecting", action="-", who="-"))
    _plan(repos, COLLECTING)
    # The assigner's plan: STORY a Story now, with two new sub-tasks; DEM-30 unchanged; a new issue under the epic
    found[:] = [issue(STORY, "Story"), issue(A, "Subtask", STORY), issue(B, "Subtask", STORY),
                issue("DEM-30", "Task"), issue("DEM-41", "Task", "DEM-40")]
    jira_sync.sync_project_jira(project)
    log = (repos / "repos-log").read_text().splitlines()
    assert log == [f"next {STORY} --role executor", f"story {STORY} --role executor"]  # never the epic, nor DEM-30
    assert stories.is_story(project, STORY)
    assert APIClient().get(f"/api/v1/stories/{STORY}/").status_code == 200
    # A sub-task moved to another parent: both parents read again; one whose type changed, though no story, read too
    (repos / "repos-log").write_text("")
    JiraIssue.objects.create(project=project, key="DEM-50", summary="Other", type="Task")
    _next(repos, "DEM-30", next_text("DEM-30"))
    found[:] = [issue(B, "Subtask", "DEM-50"), issue("DEM-30", "Bug")]
    jira_sync.sync_project_jira(project)
    assert sorted((repos / "repos-log").read_text().splitlines()) == sorted(
        ["next DEM-30 --role executor", "next DEM-50 --role executor", f"next {STORY} --role executor",
         f"story {STORY} --role executor"])
    # The sync's own answer is unchanged; a done issue isn't read again
    (repos / "repos-log").write_text("")
    found[:] = [issue("DEM-30", "Task", status="Done")]
    JiraIssue.objects.filter(key="DEM-30").update(status_category="done")
    monkeypatch.setattr(jira_sync, "_category", lambda status: "done")
    jira_sync.sync_project_jira(project)
    assert (repos / "repos-log").read_text() == ""


# --- starting a ready feature --------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_start_cuts_a_ready_feature_reads_its_instance_and_queues_its_executor(story, repos):
    _plan(repos, COLLECTING)
    stories.read_plan(story, STORY)
    action, created = stories.queue_action(story, STORY, "start", C, by="s")
    assert created and action.kind == "start" and action.target == C
    assert stories.queue_action(story, STORY, "start", C, by="s") == (action, False)  # one at a time
    _plan(repos, C_STARTED)
    stories.run_action(action.pk)
    action.refresh_from_db()
    assert action.status == "done", action.error
    assert "cut DEM-11 --role executor" in (repos / "repos-log").read_text()
    instance = Instance.objects.get(project=story, issue_key=C)
    run = Run.objects.get(pk=action.run_id)
    assert run.kind == "executor" and run.status == "queued" and run.instance_id == instance.pk
    assert [s["step"] for s in action.results["steps"]] == ["cut", "instance", "executor", "read"]
    assert [e.type for e in Event.objects.filter(subject_type="StoryAction")] == [
        "story_action.queued", "story_action.started", "story_action.finished"]
    assert Event.objects.get(type="story_action.finished").payload["run"] == run.pk


@pytest.mark.django_db
def test_a_feature_a_session_started_runs_as_that_sessions(story, repos):
    """JSW-111: the executor a session's Start queues is that session's run (its ``wait --mine`` watches it)."""
    from core.tests.test_agents import token_for

    _, session = token_for(scopes=("read", "run"), label="manager-2")
    _plan(repos, COLLECTING)
    stories.read_plan(story, STORY)
    action, _ = stories.queue_action(story, STORY, "start", C, by="manager-2 for s", agent=session)
    assert action.agent_session_id == session.pk
    _plan(repos, C_STARTED)
    stories.run_action(action.pk)
    action.refresh_from_db()
    assert action.status == "done", action.error
    assert Run.objects.get(pk=action.run_id).agent_session_id == session.pk


@pytest.mark.django_db
def test_only_a_ready_feature_of_the_story_starts_and_a_refused_cut_fails_the_step(story, repos):
    _plan(repos, COLLECTING)
    stories.read_plan(story, STORY)
    with pytest.raises(stories.StoryRefused, match="blocked as the machine last read it"):
        stories.queue_action(story, STORY, "start", B, by="s")
    with pytest.raises(stories.StoryRefused, match="isn't a feature of DEM-10"):
        stories.queue_action(story, STORY, "start", "DEM-3", by="s")
    with pytest.raises(stories.StoryRefused, match="isn't a story"):  # a read isn't refused for the kept kind (JSW-117)
        stories.queue_action(story, A, "start", C, by="s")
    (repos / f"cut-refuse-{C}").write_text(f"{C} is blocked by DEM-1 — cut it once they merge")
    action, _ = stories.queue_action(story, STORY, "start", C, by="s")
    stories.run_action(action.pk)
    action.refresh_from_db()
    assert action.status == "failed" and "is blocked by DEM-1" in action.error
    assert not Run.objects.filter(kind="executor").exists()


@pytest.mark.django_db
def test_the_start_features_grant_starts_each_ready_feature_once(story, repos):
    _plan(repos, COLLECTING)
    stories.read_plan(story, STORY)
    assert not StoryAction.objects.filter(kind="start").exists()  # the default: the Start button
    grants.set_grant(story, scope="start-features", level="issue", issue_key=STORY, allow=True, by="s")
    stories.read_plan(story, STORY)
    queued = list(StoryAction.objects.filter(kind="start"))
    assert [(a.target, a.requested_by) for a in queued] == [(C, "start-features grant (s)")]
    stories.read_plan(story, STORY)
    assert StoryAction.objects.filter(kind="start").count() == 1  # never twice


MERGED = [(k, "merged", "-", "-", "-", "merged") for k in (A, C, B)]


QA_CUT = story_text("qa", "cut", "script", MERGED)  # contracts/repos-story.txt's qa-cut: the QA worktree not cut yet


@pytest.mark.django_db
def test_the_contracts_qa_cut_answer_queues_the_machines_script_step(story, repos):
    """The plugin's own case (contracts/repos-story.txt, qa-cut) through the app's read: an advance, no cut, no QA."""
    from core.tests.test_contracts import cases

    text = cases("repos-story")["qa-cut"].stdout.replace("XX-60", STORY).replace("XX-61", A).replace("XX-62", C)
    _plan(repos, text)
    stories.read_plan(story, STORY)
    assert [(a.kind, a.args["due"]) for a in StoryAction.objects.all()] == [("advance", f"{STORY} cut")]
    assert not Run.objects.filter(kind="qa").exists()


def in_qa(plans, qa_result="-", **kw):
    """The story at its QA gate, its round's ``plans`` as the machine reads them."""
    return story_text("qa", "qa", "model", MERGED, plans=plans, qa_result=qa_result, **kw)


@pytest.mark.django_db
def test_a_sync_on_an_instance_reads_the_story_but_queues_nothing(story, repos, staff, settings,  # noqa: F811
                                                                 monkeypatch):
    """JSW-126: jira sync's reread (and the instances sync's) reads the machine and the plan into the instance's own
    database, but ``after_read`` queues no story action there: an instance never writes to the real world."""
    from types import SimpleNamespace

    from core import machine
    from core.jira_sync import reread

    # ``repos.sh next`` reads the story as one (this fake answers only ``story``): reread then reads its plan.
    monkeypatch.setattr(machine, "read_next", lambda _project, key, by="": SimpleNamespace(error="", kind="story"))
    _plan(repos, QA_CUT)
    settings.JSW_INSTANCE = "7"
    assert reread(story, [STORY]) == [STORY]
    row = Story.objects.get(project=story, issue_key=STORY)
    assert row.plan["state"] == "qa" and row.plan_error == ""  # read into its own database
    assert stories.after_read(story, row) == []
    assert not StoryAction.objects.exists()
    settings.JSW_INSTANCE = None  # the main app: the same read queues the machine's script step
    reread(story, [STORY])
    assert StoryAction.objects.filter(kind="advance").count() == 1


@pytest.mark.django_db
def test_a_story_action_is_refused_on_an_instance_even_on_its_own_story(story, repos, staff, settings):  # noqa: F811
    """JSW-126: an instance run from the story's own worktree (the story inside its checkout) still acts on nothing."""
    settings.JSW_INSTANCE, settings.JSW_STATION_NAME = "7", "pc1"
    for path, body in ((f"stories/{STORY}/read/", {}), (f"stories/{STORY}/cut/", {}),
                       (f"stories/{STORY}/features/{C}/start/", {})):
        r = staff.post(f"/api/v1/{path}", body, format="json")
        assert r.status_code == 403 and r.json()["reason"] == "instance", r.json()
        assert "instance 7 on pc1" in r.json()["error"] and r.json()["link"].endswith(f"/issues/{STORY}")
    with pytest.raises(stories.instance_guard.InstanceRefused):
        stories.queue_action(story, STORY, "start", C, by="s")
    assert stories.moved(story, A, by="run 1") is None
    assert not StoryAction.objects.exists()


@pytest.mark.django_db
def test_the_machines_script_step_on_the_story_is_run_by_the_app_never_waited_for(story, repos, staff):  # noqa: F811
    """Review run 571, finding 1: a story with no worktree reads ``qa / cut / script`` (``action=qa`` only once it
    exists), and a story behind development ``refresh / refresh / script``: the app runs the machine's script step
    (``repos.sh advance``) on the read's answer, never on a state list of its own. Once per answer: not again after one
    that ended done on it, up to ``ADVANCE_ATTEMPTS`` after failures; the user's click (the story's cut) runs it too."""
    _plan(repos, QA_CUT)
    stories.read_plan(story, STORY)
    step = StoryAction.objects.get(kind="advance")
    assert (step.target, step.requested_by, step.args["due"]) == (STORY, "machine", f"{STORY} cut")
    assert not StoryAction.objects.filter(kind="cut").exists()
    stories.run_action(step.pk)  # it cut nothing here: the read after still says the same
    step.refresh_from_db()
    assert step.status == "done", step.error
    assert f"advance {STORY} --role executor" in (repos / "repos-log").read_text()
    stories.read_plan(story, STORY)
    assert StoryAction.objects.filter(kind="advance").count() == 1  # done on this answer: the user's now
    response = staff.post(f"/api/v1/stories/{STORY}/cut/")  # the user's click: the same step, run again
    assert response.status_code == 201, response.content
    assert StoryAction.objects.filter(kind="advance").count() == 2
    StoryAction.objects.all().delete()
    (repos / "advance-refuse").write_text("refs/jsw/lock/DEM-10 is held by another writer")
    _plan(repos, story_text("refresh", "refresh", "script", MERGED))  # every feature merged, development moved
    for _ in range(stories.ADVANCE_ATTEMPTS + 1):
        stories.read_plan(story, STORY)
        for pk in StoryAction.objects.filter(kind="advance", status="queued").values_list("pk", flat=True):
            stories.run_action(pk)
    steps = list(StoryAction.objects.filter(kind="advance"))
    assert len(steps) == stories.ADVANCE_ATTEMPTS and {s.status for s in steps} == {"failed"}
    assert steps[0].args["due"] == f"{STORY} refresh" and "is held by another writer" in steps[0].error
    _plan(repos, story_text(rows=[(A, "in-progress", "refresh", "script", "-", "behind the story's branch")]))
    stories.read_plan(story, STORY)  # a feature's refresh by the script (R2): a new answer, advanced again
    assert StoryAction.objects.get(kind="advance", status="queued").args["due"] == f"{A} refresh"
    _plan(repos, story_text("collecting", rows=[(C, "ready", "cut", "script", "-", "ready")]))
    StoryAction.objects.all().delete()
    stories.read_plan(story, STORY)  # a feature's cut is its Start's (the grant, the button), never advance's
    assert not StoryAction.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("ask", ["refresh", "qa-cut"])
def test_the_machines_script_step_is_queued_again_when_the_story_asks_again_after_it_moved_on(story, repos, ask):
    """Review run 573: a script step done on an answer holds back the same ask only while no other answer was read
    since. ``development`` moving again during QA asks ``refresh / refresh / script`` again; a wiped QA worktree asks
    ``qa / cut / script`` again: each is advanced again (A, advance, B, A)."""
    asked = story_text("refresh", "refresh", "script", MERGED) if ask == "refresh" else QA_CUT
    _plan(repos, asked)
    stories.read_plan(story, STORY)
    first = StoryAction.objects.get(kind="advance")
    stories.run_action(first.pk)  # it did nothing here: the read after still says the same
    first.refresh_from_db()
    assert first.status == "done", first.error
    stories.read_plan(story, STORY)
    assert StoryAction.objects.filter(kind="advance").count() == 1  # the same answer, unmoved: not again
    _plan(repos, in_qa([(A, "-")]))  # it moved on: the story in QA
    stories.read_plan(story, STORY)
    _plan(repos, asked)  # and the machine asks the same again
    stories.read_plan(story, STORY)
    again = StoryAction.objects.filter(kind="advance").exclude(pk=first.pk).get()
    assert (again.status, again.requested_by, again.args["due"]) == ("queued", "machine", first.args["due"])
    stories.run_action(again.pk)
    stories.read_plan(story, STORY)
    assert StoryAction.objects.filter(kind="advance").count() == 2  # done on it, unmoved since: not a third


@pytest.mark.django_db
def test_a_feature_merge_already_cut_starts_its_executor_under_the_grant_or_the_button(story, repos):
    """Review run 571, finding 2: merge (and advance) cut the features a landing unblocked; the machine then reads each
    ``execute`` by the model. Its Start (the ``start-features`` grant, the user's click) queues its executor run in the
    worktree that exists, with no cut; a feature that has an executor run is past its start."""
    cut = story_text(rows=[(C, "in-progress", "execute", "model", "-", "no PR yet"),
                           (A, "in-review", "execute", "model", "-", "changes requested")])
    _plan(repos, cut)
    instance = _worktree(story, C)
    Run.objects.create(project=story, kind="executor", issue_key=A, status="done", checkout_path="/x")
    stories.read_plan(story, STORY)
    assert not StoryAction.objects.filter(kind="start").exists()  # no grant: the Start button
    grants.set_grant(story, scope="start-features", level="issue", issue_key=STORY, allow=True, by="s")
    stories.read_plan(story, STORY)
    start = StoryAction.objects.get(kind="start")
    assert (start.target, start.requested_by) == (C, "start-features grant (s)")  # A has run: never started again
    stories.run_action(start.pk)
    start.refresh_from_db()
    assert start.status == "done", start.error
    assert f"cut {C}" not in (repos / "repos-log").read_text()
    run = Run.objects.get(pk=start.run_id)
    assert run.kind == "executor" and run.instance_id == instance.pk
    assert [s["step"] for s in start.results["steps"]] == ["cut", "instance", "executor", "read"]
    with pytest.raises(stories.StoryRefused, match="no executor run yet"):
        stories.queue_action(story, STORY, "start", A, by="s")
    payload = APIClient().get(f"/api/v1/stories/{STORY}/").json()
    assert {f["key"]: f["startable"] for f in payload["features"]} == {C: False, A: False, B: False}


@pytest.mark.django_db
def test_a_failed_start_is_retried_while_the_machine_still_asks_for_the_cut(story, repos):
    """JSW-92 (scope 2): a Start that failed (a refused cut, a push that didn't go) is queued again by the next read
    that still answers ``action=cut`` for it, up to ``START_ATTEMPTS`` in all, whoever asked first; then it is the
    user's Start again."""
    _plan(repos, COLLECTING)
    stories.read_plan(story, STORY)
    (repos / f"cut-refuse-{C}").write_text("origin answered 502")
    first, _ = stories.queue_action(story, STORY, "start", C, by="s")
    stories.run_action(first.pk)
    for attempt in range(2, stories.START_ATTEMPTS + 1):
        stories.read_plan(story, STORY)  # still cut: queued again
        retry = StoryAction.objects.filter(kind="start", target=C, status="queued").get()
        assert retry.requested_by == f"retry {attempt} of {stories.START_ATTEMPTS} (s)"
        stories.run_action(retry.pk)
    stories.read_plan(story, STORY)
    assert StoryAction.objects.filter(kind="start", target=C).count() == stories.START_ATTEMPTS  # no more by itself
    assert not StoryAction.objects.filter(kind="start", status="queued").exists()
    (repos / f"cut-refuse-{C}").unlink()
    again, created = stories.queue_action(story, STORY, "start", C, by="s")  # the user's Start still works
    assert created
    stories.run_action(again.pk)
    again.refresh_from_db()
    assert again.status == "done", again.error
    _plan(repos, COLLECTING)  # a stale read still saying cut after a start that worked: never again
    stories.read_plan(story, STORY)
    assert not StoryAction.objects.filter(kind="start", status="queued").exists()


@pytest.mark.django_db
def test_the_storys_reviewer_is_queued_after_its_qa_once_per_head(story, repos, monkeypatch):
    """JSW-92 (scope 2): past its QA gate the machine asks for the story's review (``action=review``, ``who=model``):
    the read queues the reviewer in the story's worktree, never twice on the same heads, and not again after a
    reviewer run that didn't end done (that one is the user's to run again)."""
    instance = _story_worktree(story)
    heads = {".": "c" * 40}
    monkeypatch.setattr(landings, "branch_heads", lambda *a: heads)
    reviewing = story_text("in-review", "review", "model", MERGED, plans=[(A, "passed")], qa_result="passed",
                           round_=1)
    _plan(repos, reviewing)
    stories.read_plan(story, STORY)
    review = Run.objects.get(kind="reviewer")
    assert review.instance_id == instance.pk and review.requested_by == "machine" and review.issue_key == STORY
    stories.read_plan(story, STORY)
    assert Run.objects.filter(kind="reviewer").count() == 1  # live: not twice
    Run.objects.filter(pk=review.pk).update(status="done", outcome="changes_requested", heads=heads,
                                            finished=timezone.now())
    stories.read_plan(story, STORY)
    assert Run.objects.filter(kind="reviewer").count() == 1  # done on these heads
    heads["."] = "d" * 40  # the story's branch moved (a fix merged): review again
    stories.read_plan(story, STORY)
    second = Run.objects.filter(kind="reviewer").exclude(pk=review.pk).get()
    Run.objects.filter(pk=second.pk).update(status="failed", finished=timezone.now())
    heads["."] = "e" * 40
    stories.read_plan(story, STORY)
    assert Run.objects.filter(kind="reviewer").count() == 2  # after a failed one: the user's
    _plan(repos, in_qa([(A, "-")]))  # before its QA gate: no review
    Run.objects.filter(kind="reviewer").delete()
    stories.read_plan(story, STORY)
    assert not Run.objects.filter(kind="reviewer").exists()


@pytest.mark.django_db
def test_a_story_in_qa_gets_its_worktree_and_its_qa_runs_the_plans_the_machine_names_left(story, repos, monkeypatch):
    """JSW-92: the round's plans are the machine's (``plan=`` lines, never its reason): each read after a QA run ends
    queues the next plan left; the result each run records is the machine's to show."""
    QaSetting.objects.update_or_create(pk=1, defaults={"enabled": True})
    grants.set_grant(story, scope="qa", level="project", allow=True, value="reported", by="s")
    heads = {".": "c" * 40}
    monkeypatch.setattr(landings, "branch_heads", lambda *a: heads)  # the story branch's tip, as last fetched
    _plan(repos, QA_CUT)  # no worktree yet: the machine asks its script for the cut (rules/layer2.json, qa-cut)
    stories.read_plan(story, STORY)
    step = StoryAction.objects.get(kind="advance")  # the plan read made it due: repos.sh advance cuts the worktree
    assert step.target == STORY and step.requested_by == "machine" and not Run.objects.filter(kind="qa").exists()
    stories.read_plan(story, STORY)
    assert StoryAction.objects.filter(kind="advance").count() == 1  # live: not twice
    (repos / f"advance-cuts-{STORY}").write_text(STORY)
    (repos / f"advance-then-{STORY}").write_text(in_qa([(A, "-"), (C, "-")]))  # once it exists: qa by the model
    stories.run_action(step.pk)  # advance, the instances read, the story read again: it queues the first plan left
    step.refresh_from_db()
    assert step.status == "done", step.error
    instance = Instance.objects.get(project=story, issue_key=STORY)
    first = Run.objects.get(kind="qa")
    assert first.note == f"plan=docs/qa/{A}.md\nissue={A}" and first.requested_by == "machine"
    assert stories.queue_qa(instance, by="t") == (None, "a QA run is live in the story's worktree")
    Run.objects.filter(pk=first.pk).update(status="done", outcome="qa_passed", heads=heads, finished=timezone.now())
    first.refresh_from_db()
    stories.run_ended(first)  # its end reads the story again: no QA queued from a read that can't have seen it
    assert Run.objects.filter(kind="qa").count() == 1
    assert StoryAction.objects.filter(kind="read", requested_by=f"run {first.pk}").exists()
    stories.read_plan(story, STORY)  # a read that doesn't show A's record yet: A isn't run twice on these heads
    second = Run.objects.filter(kind="qa").exclude(pk=first.pk).get()
    assert second.note == f"plan=docs/qa/{C}.md\nissue={C}"
    Run.objects.filter(pk=second.pk).update(status="done", outcome="qa_failed", heads=heads, finished=timezone.now())
    # Under "QA required" the machine's jsw/qa result must be passed.
    assert stories.story_clearance(instance, heads) == f"the story's QA plans {A}, {C} have no result on its heads yet"
    _plan(repos, in_qa([(A, "passed"), (C, "-")]))
    stories.read_plan(story, STORY)
    assert Run.objects.filter(kind="qa").count() == 2  # C ran on these heads: never queued twice
    assert stories.story_clearance(instance, heads) == f"the story's QA plans {C} have no result on its heads yet"
    _plan(repos, story_text("failed", "confirm-fixes", "user", MERGED, plans=[(A, "passed"), (C, "failed")],
                            qa_result="failed", round_=1))
    stories.read_plan(story, STORY)
    assert stories.story_clearance(instance, heads) == (
        f"the story's QA round 1 failed ({C} failed): confirm a fixes feature, dismiss the findings, or Land without "
        "passing QA")
    assert stories.next_qa(instance) is None  # nothing left: the chain stops
    assert stories.next_qa(instance, again=True) == C  # Run QA by hand: the one that didn't pass
    assert qa.note_for(instance).startswith(f"plan=docs/qa/{C}.md\nissue={C}")
    _plan(repos, story_text("in-review", "review", "model", MERGED, plans=[(A, "passed"), (C, "passed")],
                            qa_result="passed", round_=1))
    stories.read_plan(story, STORY)
    assert stories.story_clearance(instance, heads) == ""
    assert stories.story_clearance(Instance.objects.get(project=story, issue_key=A), heads) is None  # not a story's
    payload = APIClient().get(f"/api/v1/stories/{STORY}/").json()
    assert payload["qa_result"] == "passed" and payload["qa_plans"] == [
        {"feature": A, "plan": f"docs/qa/{A}.md", "result": "passed"},
        {"feature": C, "plan": f"docs/qa/{C}.md", "result": "passed"}]


@pytest.mark.django_db
def test_the_rounds_findings_plan_runs_on_the_open_findings(story, repos, monkeypatch):
    QaSetting.objects.update_or_create(pk=1, defaults={"enabled": True})
    grants.set_grant(story, scope="qa", level="project", allow=True, value="reported", by="s")
    instance = _story_worktree(story)
    monkeypatch.setattr(landings, "branch_heads", lambda *a: {".": "c" * 40})
    _plan(repos, in_qa([(A, "passed"), ("findings", "-")],
                       findings=[("10231", "Finding: no hint"), ("10240", "Finding: the filter is lost")]))
    stories.read_plan(story, STORY)
    run = Run.objects.get(kind="qa")
    assert run.note == "findings=10231,10240" and stories.plan_of(run) == "findings"
    assert stories.next_qa(instance, again=True) == "findings"


@pytest.mark.django_db
def test_a_story_whose_qa_is_off_or_not_asked_for_queues_no_qa(story, repos, monkeypatch):
    QaSetting.objects.update_or_create(pk=1, defaults={"enabled": True})
    _story_worktree(story)
    monkeypatch.setattr(landings, "branch_heads", lambda *a: {".": "c" * 40})
    grants.set_grant(story, scope="qa", level="project", allow=False, by="s")
    _plan(repos, in_qa([(A, "-")]))
    stories.read_plan(story, STORY)
    assert not Run.objects.filter(kind="qa").exists()
    grants.set_grant(story, scope="qa", level="project", allow=True, value="reported", by="s")
    _plan(repos, story_text(rows=COLLECTING_ROWS, plans=[(A, "-")]))  # plans named, but the machine asks for no QA
    stories.read_plan(story, STORY)
    assert not Run.objects.filter(kind="qa").exists()


@pytest.mark.django_db
def test_a_feature_with_no_qa_plan_is_named_untested_and_why_and_owed_qa_never_clears(story, repos):
    """JSW-115: the story's QA follows the plans the machine names in its round; a feature with none (its executor
    stopped with ``QA: owed``, then it was merged by hand) is named untested with why, and under "QA required" owed QA
    holds the story: it never becomes a skipped QA."""
    _plan(repos, in_qa([(A, "passed")], qa_result="passed"))
    stories.read_plan(story, STORY)
    instance = _story_worktree(story)

    def executor(key, qa):
        return Run.objects.create(project=story, kind="executor", issue_key=key, status="done", qa=qa,
                                  finished=timezone.now(), requested_by="s")

    executor(C, {"state": "no_plan", "reason": "QA owed: out of time"})
    executor(C, {"state": "none", "reason": "nothing a browser shows"})  # its latest word wins
    owed = executor(B, {"state": "no_plan", "reason": "QA owed: out of time"})
    assert stories.qa_untested(instance) == [
        {"feature": C, "why": "QA: none, because nothing a browser shows", "owed": False},
        {"feature": B, "why": "QA owed: out of time", "owed": True}]
    assert APIClient().get(f"/api/v1/stories/{STORY}/").json()["qa_untested"] == stories.qa_untested(instance)

    heads = {".": "c" * 40}
    assert stories.story_clearance(instance, heads) == (  # item 283: the way out is the user's override
        f"{B}'s QA is owed (QA owed: out of time): nothing has tested its latest revision. Check it by hand, then Land "
        f"without passing QA (the story page, with your reason), or set the story's QA setting to reported. A new run "
        f"of {B} can't clear it: it has merged into the story")
    Run.objects.filter(pk=owed.pk).update(qa={"state": "none", "reason": "a script only"})
    assert stories.story_clearance(instance, heads) == ""  # QA: none is the executor's word: no hold
    Run.objects.filter(issue_key=B).delete()  # merged by hand, no run of the app's
    assert stories.qa_untested(instance)[-1] == {
        "feature": B, "why": "no executor run here said what its QA is", "owed": False}


def _owed_story(story, repos, plans=((A, "passed"),), qa_result="passed"):
    """A story whose feature A's plan passed in the machine's round, and B an executor run that said ``QA: owed``:
    (its worktree, the heads, B's owed run)."""
    _plan(repos, story_text("qa", "qa", "model", [(k, "merged", "-", "-", "-", "merged") for k in (A, B)],
                            plans=plans, qa_result=qa_result))
    stories.read_plan(story, STORY)
    instance = _story_worktree(story)
    heads = {".": "c" * 40}
    owed = Run.objects.create(project=story, kind="executor", issue_key=B, status="done",
                              qa={"state": "no_plan", "reason": "QA owed: out of time"}, finished=timezone.now(),
                              requested_by="s")
    return instance, heads, owed


OWED_B = f"{B}'s QA is owed (QA owed: out of time)"


def _untested(instance, key):
    return next((row for row in stories.qa_untested(instance) if row["feature"] == key), None)


@pytest.mark.django_db
@pytest.mark.parametrize("status,outcome", [("queued", ""), ("running", ""), ("failed", ""), ("cancelled", ""),
                                            ("failed", "limit_stopped")])
def test_owed_qa_outlives_a_later_executor_run_whose_qa_line_wasnt_read(story, repos, status, outcome):
    """JSW-115: only a later run whose QA line was read can clear owed QA; one queued, running, failed, cancelled or
    stopped at its limit (``Run.qa`` empty) says nothing about it, and the story stays held."""
    instance, heads, owed = _owed_story(story, repos)
    later = Run.objects.create(project=story, kind="executor", issue_key=B, status=status, outcome=outcome,
                               requested_by="s")
    assert later.qa == {} and later.created >= owed.created
    assert _untested(instance, B) == {"feature": B, "why": "QA owed: out of time", "owed": True}
    assert stories.story_clearance(instance, heads).startswith(OWED_B)


@pytest.mark.django_db
def test_owed_qa_is_cleared_only_by_qa_none_or_a_plan_the_storys_round_has(story, repos, monkeypatch):
    """JSW-115: a later run that named no plan, or a plan the story's QA round doesn't have yet, leaves owed QA
    standing; ``QA: none`` clears it, and so does a plan the machine names in the round, once the code that run ended on
    is on the story's branch (item 283: until then the round's file of that path is an earlier revision's)."""
    instance, heads, owed = _owed_story(story, repos)

    def said(qa):
        return Run.objects.create(project=story, kind="executor", issue_key=B, status="done", qa=qa,
                                  finished=timezone.now(), requested_by="s")

    said({"state": "no_plan", "reason": "the executor named no QA plan"})
    said({"state": "no_plan", "plan": f"docs/qa/{B}.md", "reason": f"the QA plan docs/qa/{B}.md isn't in the worktree"})
    assert stories.story_clearance(instance, heads).startswith(OWED_B)
    said({"state": "queued", "plan": f"docs/qa/{B}.md", "run": 1})  # its plan, not merged into the story yet
    assert stories.story_clearance(instance, heads).startswith(OWED_B)
    _plan(repos, in_qa([(A, "passed"), (B, "-")]))  # the round has the path now
    stories.read_plan(story, STORY)
    assert _untested(instance, B)["owed"]  # item 283: but not that run's code yet (its head isn't on the story's branch)
    monkeypatch.setattr(stories, "on_story_branch", lambda instance, run: True)  # merged: the round's file is its
    assert _untested(instance, B) is None
    assert stories.story_clearance(instance, heads) == f"the story's QA plans {B} have no result on its heads yet"


@pytest.mark.django_db
def test_a_newer_qa_owed_wins_over_an_earlier_rounds_plan_in_the_storys_round(story, repos, monkeypatch):
    """JSW-115: B's first round wrote its plan, which merged into the story; its revision changed the UI and stopped
    with ``QA: owed``. The plan the machine names is the earlier round's: the story's QA doesn't run it, and the round
    can't complete without it, so the story stays held."""
    QaSetting.objects.update_or_create(pk=1, defaults={"enabled": True})
    grants.set_grant(story, scope="qa", level="project", allow=True, value="reported", by="s")
    monkeypatch.setattr(landings, "branch_heads", lambda *a: {".": "c" * 40})
    instance, heads, owed = _owed_story(story, repos, plans=((A, "passed"), (B, "-")), qa_result="-")
    plan = f"docs/qa/{B}.md"
    first = Run.objects.create(project=story, kind="executor", issue_key=B, status="done",
                               qa={"state": "queued", "plan": plan, "run": 1}, requested_by="s")
    Run.objects.filter(pk=first.pk).update(created=owed.created - timedelta(hours=1))
    assert stories.next_qa(instance) is None and stories.queue_qa(instance, by="t")[0] is None  # never run stale
    assert _untested(instance, B) == {
        "feature": B, "owed": True,
        "why": "QA owed: out of time; its plan in the story's QA round is from before that"}
    assert stories.story_clearance(instance, heads).startswith(
        f"{B}'s QA is owed (QA owed: out of time; its plan in the story's QA round is from before that): ")
    # A revision that rewrote the plan clears it: the plan it named is in the round, in that revision's code (item 283:
    # the same path from a revision not on the story's branch yet would clear it against the earlier round's file).
    Run.objects.create(project=story, kind="executor", issue_key=B, status="done",
                       qa={"state": "queued", "plan": plan, "run": 2}, requested_by="s")
    assert stories.next_qa(instance) is None
    monkeypatch.setattr(stories, "on_story_branch", lambda instance, run: True)
    assert stories.next_qa(instance) == B
    assert stories.story_clearance(instance, heads) == f"the story's QA plans {B} have no result on its heads yet"


@pytest.mark.django_db
def test_a_runs_plan_is_on_the_storys_branch_only_once_its_head_is(tmp_path):
    """Item 283: ``on_story_branch`` asks git whether the head the run ended on (in its plan's repo) is on the story's
    branch as the worktree fetched it; no head recorded, or one git doesn't know, says no."""
    import subprocess as sp

    wt = tmp_path / "wt"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-C", str(wt)]
    sp.run(["git", "init", "-q", "-b", "main", str(wt)], check=True)
    sp.run([*git, "commit", "-q", "--allow-empty", "-m", "one"], check=True)
    on = sp.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    sp.run([*git, "update-ref", "refs/remotes/origin/feature/DEM-10-story", on], check=True)
    sp.run([*git, "commit", "-q", "--allow-empty", "-m", "two"], check=True)
    off = sp.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    instance = Instance(worktree_path=str(wt), branch="feature/DEM-10-story")
    run = Run(qa={"plan": f"docs/qa/{B}.md"}, heads={".": on})
    assert stories.on_story_branch(instance, run)
    run.heads = {".": off}  # pushed after what the story's branch has
    assert not stories.on_story_branch(instance, run)
    run.heads = {}
    assert not stories.on_story_branch(instance, run)
    run.heads = {".": "f" * 40}
    assert not stories.on_story_branch(instance, run)


# --- the edges -----------------------------------------------------------------------------------------------------
# The user's click is the relink command, run by the plugin through the app's confirmed entry (core/tests/test_entries.py);
# the lead's edit is written to Jira here (the user's decision "Lead can edit", JSW-92 round 5).


@pytest.mark.django_db
def test_the_leads_edge_is_written_to_jira_then_the_read_model_with_its_event_and_a_story_read(story, repos):
    _plan(repos, COLLECTING)
    stories.read_plan(story, STORY)
    done = stories.edit_edge(story, STORY, feature=C, depends_on=A, add=True, by="s")
    assert done["added"] is True
    assert _jira_calls(repos) == [["--role", "assigner", "issue", "link", "add", C, "--blocked-by", A]]
    assert JiraIssue.objects.get(key=C).blocked_by == [A] and JiraIssue.objects.get(key=A).blocks == [C, B]  # as text
    event = Event.objects.get(type="story.edge_added")
    assert event.payload == {"key": STORY, "feature": C, "depends_on": A, "by": "s"} and event.issue_key == STORY
    assert StoryAction.objects.filter(kind="read", status="queued").count() == 1

    stories.edit_edge(story, STORY, feature=C, depends_on=A, add=False, by="s")
    assert _jira_calls(repos)[-1] == ["--role", "assigner", "issue", "link", "remove", C, "--blocked-by", A]
    assert JiraIssue.objects.get(key=C).blocked_by == [] and JiraIssue.objects.get(key=A).blocks == [B]
    assert Event.objects.filter(type="story.edge_removed").count() == 1


@pytest.mark.django_db
def test_an_edge_that_closes_a_cycle_or_holds_a_started_feature_is_refused_before_jira(story, repos):
    _plan(repos, COLLECTING)
    stories.read_plan(story, STORY)
    JiraIssue.objects.filter(key=C).update(blocked_by=[B])
    with pytest.raises(stories.StoryRefused, match=r"DEM-2 can't depend on DEM-11: that closes a cycle "
                                                   r"\(DEM-2 → DEM-11 → DEM-2, each depending on the next\)"):
        stories.edit_edge(story, STORY, feature=B, depends_on=C, add=True, by="s")
    with pytest.raises(stories.StoryRefused, match="depends on DEM-1 already"):
        stories.edit_edge(story, STORY, feature=B, depends_on=A, add=True, by="s")
    with pytest.raises(stories.StoryRefused, match="can't depend on itself"):
        stories.edit_edge(story, STORY, feature=B, depends_on=B, add=True, by="s")
    with pytest.raises(stories.StoryRefused, match="isn't a feature of DEM-10"):
        stories.edit_edge(story, STORY, feature=B, depends_on="DEM-3", add=True, by="s")
    with pytest.raises(stories.StoryRefused, match="doesn't depend on DEM-11"):
        stories.edit_edge(story, STORY, feature=B, depends_on=C, add=False, by="s")
    with pytest.raises(stories.StoryRefused, match=r"DEM-1 has started \(in-review\)"):
        stories.edit_edge(story, STORY, feature=A, depends_on=C, add=True, by="s")
    assert _jira_calls(repos) == []
    (repos / "jira-refuse").write_text("jira: HTTP 404 — not found\n")
    with pytest.raises(stories.StoryRefused, match="HTTP 404"):
        stories.edit_edge(story, STORY, feature=B, depends_on=A, add=False, by="s")
    assert JiraIssue.objects.get(key=B).blocked_by == [A]  # Jira refused: the read model didn't move


@pytest.mark.django_db
def test_a_feature_the_machine_hasnt_read_takes_no_new_dependency(story, repos):
    with pytest.raises(stories.StoryRefused, match="isn't read by the story machine yet"):
        stories.edit_edge(story, STORY, feature=C, depends_on=A, add=True, by="s")
    assert _jira_calls(repos) == []


@pytest.mark.django_db
def test_editing_edges_is_the_users_click_or_the_leads_plan_never_a_managers(story, repos, staff):  # noqa: F811
    _plan(repos, COLLECTING)
    stories.read_plan(story, STORY)
    url = f"/api/v1/stories/{STORY}/edges/"
    body = {"feature": C, "depends_on": A, "op": "add"}
    token, _ = token_for(scopes=("read", "run", "merge"))  # a manager never holds plan (core.agents)
    r = client(token).post(url, body, format="json")
    assert r.status_code == 403 and "has no plan scope" in r.json()["error"]
    lead, _ = lead_for()
    r = lead.post(url, body, format="json")
    assert r.status_code == 201, r.json()
    assert Event.objects.get(type="story.edge_added").payload["by"].startswith("lead-")
    assert {"from": A, "to": C} in r.json()["story"]["edges"]
    r = lead.post(url, {**body, "op": "remove"}, format="json")
    assert r.status_code == 200 and r.json()["story"]["edges"] == [{"from": A, "to": B}]
    r = lead.post(url, {"feature": B, "depends_on": C, "op": "add"}, format="json")  # B is blocked: uncut, but…
    assert r.status_code == 201  # …no cycle (C depends on nothing now)
    r = lead.post(url, {"feature": C, "depends_on": B, "op": "add"}, format="json")
    assert r.status_code == 409 and "closes a cycle" in r.json()["error"]
    assert lead.post(url, {"feature": C}, format="json").status_code == 400
    # the user's click is the relink command, through the confirmed entry (never written here)
    jira_before = len(_jira_calls(repos))
    r = staff.post(url, {"feature": A, "depends_on": C, "op": "add"}, format="json")
    assert r.status_code == 409 and "has started" in r.json()["error"]  # the same guard as the lead's
    r = staff.post(url, {"feature": C, "depends_on": B, "op": "remove"}, format="json")
    assert r.status_code == 201 and r.json()["kind"] == "relink" and len(_jira_calls(repos)) == jira_before


# --- reading -------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_story_page_shows_the_landing_hold_as_the_machine_read_it(story, repos):  # noqa: F811
    """JSW-92: the hold and its start come from repos.sh story's hold= line, never from a reason; the Release button
    is the user's release-hold command."""
    from rest_framework.test import APIClient

    _plan(repos, story_text("qa", "qa", "model", [(k, "merged", "-", "-", "-", "merged") for k in (A, C, B)],
                            hold="held 2026-12-08T20:00:00Z"))
    stories.read_plan(story, STORY)
    assert APIClient().get(f"/api/v1/stories/{STORY}/").json()["hold"] == {"state": "held",
                                                                           "since": "2026-12-08T20:00:00Z"}
    _plan(repos, IN_QA)
    stories.read_plan(story, STORY)
    assert APIClient().get(f"/api/v1/stories/{STORY}/").json()["hold"] is None


@pytest.mark.django_db
def test_the_story_page_reads_the_kept_plan_and_never_runs_the_plugin(story, repos, staff):  # noqa: F811
    _plan(repos, COLLECTING)
    stories.read_plan(story, STORY)
    (repos / "repos-log").write_text("")
    from rest_framework.test import APIClient

    body = APIClient().get(f"/api/v1/stories/{STORY}/").json()
    assert (repos / "repos-log").read_text() == ""
    assert body["state"] == "collecting" and body["branch"] == "feature/DEM-10-story"
    assert [(f["key"], f["state"], f["depends_on"]) for f in body["features"]] == [
        (A, "in-review", []), (C, "ready", []), (B, "blocked", [A])]
    assert body["edges"] == [{"from": A, "to": B}]
    assert body["features"][0]["instance"]["id"] == Instance.objects.get(project=story, issue_key=A).pk
    assert body["start_policy"] == "button" and body["instance"] is None
    assert body["land_refusal"] == "the story has no worktree yet"
    assert APIClient().get(f"/api/v1/stories/{A}/").status_code == 404
    assert APIClient().post(f"/api/v1/stories/{STORY}/read/").status_code == 403
    r = staff.post(f"/api/v1/stories/{STORY}/read/")
    assert r.status_code == 201 and r.json()["kind"] == "read"
    r = staff.post(f"/api/v1/stories/{STORY}/features/{C}/start/")
    assert r.status_code == 201 and r.json()["target"] == C
    r = staff.post(f"/api/v1/stories/{STORY}/features/{B}/start/")
    assert r.status_code == 409 and "blocked" in r.json()["error"]
    assert staff.post(f"/api/v1/stories/{STORY}/cut/").status_code == 409
    starting = APIClient().get(f"/api/v1/stories/{STORY}/").json()["features"][1]["starting"]
    assert starting["kind"] == "start" and starting["status"] == "queued"


# --- landing -------------------------------------------------------------------------------------------------------


def _worktree(project, key):  # noqa: F811
    """``key``'s own worktree (cut by hand here) and instance."""
    from core.tests.test_instances import _git

    worktree = Path(project.repo_path).parent / "wts" / f"worktree-{key}"
    _git(Path(project.repo_path), "worktree", "add", "-q", str(worktree), "-b", f"feature/{key}-story")
    sync_project_git(project)
    sync_project_instances(project)
    return Instance.objects.get(project=project, issue_key=key)


def _story_worktree(project):  # noqa: F811
    """The story's own worktree (its cut, by hand here) and instance."""
    return _worktree(project, STORY)


@pytest.mark.django_db
def test_a_story_lands_from_its_own_worktree(story, repos):
    own = _story_worktree(story)
    _prs(repos, STORY, _pr(".", 21))
    _approve(own)
    landing = queue_landing(own, by="s")
    run_landing(landing.pk)
    landing.refresh_from_db()
    assert landing.status == "done", landing.error
    assert StoryAction.objects.filter(kind="read", requested_by=f"landing {landing.pk}").exists()  # the story moved


@pytest.mark.django_db
def test_a_story_under_an_epic_lands_from_its_own_worktree(epic, repos):
    """JSW-75: the epic parent changes nothing about the story's landing; a Task under the epic lands as any issue."""
    own = _story_worktree(epic)
    _prs(repos, STORY, _pr(".", 21))
    _approve(own)
    assert landings.refusal(own) == ""
    task = _worktree(epic, "DEM-41")
    _approve(task)
    _prs(repos, "DEM-41", _pr(".", 22))
    assert landings.refusal(task) == ""


@pytest.mark.django_db
def test_a_features_landing_into_the_story_branch_leaves_development_worktrees_not_behind(story, repos):
    import subprocess

    one = Instance.objects.get(project=story, issue_key=A)
    two = Instance.objects.get(project=story, issue_key=B)
    Landing.objects.create(project=story, instance=one, issue_key=A, worktree_path=one.worktree_path,
                           branch=one.branch, status="done", finished=timezone.now(),
                           tips=[{"repo": ".", "slug": "o/app", "base": "feature/DEM-10-story", "sha": "f" * 40}])
    assert landings.behind(two) == []  # DEM-2's worktree isn't based on the story's branch (no parentbranch)
    subprocess.run(["git", "-C", story.repo_path, "config", f"branch.{two.branch}.parentbranch",
                    "feature/DEM-10-story"], check=True)
    landings._BEHIND.clear()
    assert [t["key"] for t in landings.behind(two)] == [A]  # based on it: behind the feature that landed there


@pytest.mark.django_db
def test_landing_a_story_is_the_land_story_scope_the_leads_own_away_box(story, repos):
    own = _story_worktree(story)
    _prs(repos, STORY, _pr(".", 21))
    review = _approve(own)
    approved_by_machine(repos, STORY, 21, kind="story", review=review)
    url = f"/api/v1/issues/{STORY}/merge/"
    lead, _ = lead_for()
    away(boxes=("merge",))
    r = lead.post(url, {}, format="json")
    assert r.status_code == 403 and "Land a story" in r.json()["error"]  # the merge box doesn't cover a story
    away(boxes=("land-story",))
    r = lead.post(url, {}, format="json")
    assert r.status_code == 409 and "You merge" in r.json()["error"]  # then the project's setting, as any merge
    grants.set_grant(story, scope="merge", level="project", allow=True, value="approved", by="s")
    r = lead.post(url, {}, format="json")
    assert r.status_code == 201, r.json()
    assert Event.objects.filter(type="agent.away_used", payload__box="land-story").exists()
    token, _ = token_for(scopes=("read",), label="manager-9")
    assert client(token).post(url, {}, format="json").status_code == 403  # land-story needs the merge scope


@pytest.mark.django_db
def test_land_story_is_a_settable_away_box_now(story):
    lead_for()
    session = away(boxes=("land-story",))
    assert agents.away(session)["in_force"] == ["land-story"]
    assert agents.AWAY_LATER == {}


# --- liveness ------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_lost_step_is_finished_by_the_sweep(story, repos):
    action, _ = stories.queue_action(story, STORY, "read", by="s")
    StoryAction.objects.filter(pk=action.pk).update(created=timezone.now() - liveness.QUEUED_LOST_AFTER * 2)
    assert liveness.sweep(story)["story_actions"] == [action.pk]
    action.refresh_from_db()
    assert action.status == "failed" and action.error.startswith(liveness.NEVER_STARTED)
    assert Event.objects.get(type="story_action.finished").payload["lost"] is True


@pytest.mark.django_db
def test_the_story_page_says_what_the_machine_reads_ready_for_done(story):
    """JSW-92: a ``notice=ready-for-done`` on the kept ``repos.sh next`` answers of the story and its features is said on
    the page, in the story's order; Done stays the user's (D9)."""
    from rest_framework.test import APIClient

    MachineAnswer.objects.filter(issue_key=A).update(answer={"notice": "ready-for-done", "state": "merged"})
    MachineAnswer.objects.filter(issue_key=B).update(answer={"notice": "-", "state": "in-review"})
    assert APIClient().get(f"/api/v1/stories/{STORY}/").json()["notices"] == [A]
    MachineAnswer.objects.filter(issue_key=STORY).update(answer={"notice": "ready-for-done", "state": "merged"})
    assert stories.ready_for_done(story, [STORY, A, B]) == [STORY, A]
