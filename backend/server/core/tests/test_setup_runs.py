"""Setup runs (docs/onboarding.md §6.1): the stack plugin's /stack:survey and /stack:build run headless (JSW-132), and
the branch their marker names delivered by jira-sdlc (``repos.sh deliver``, faked here: ``delivered``).

A fake ``claude`` (a script on ``JSW_CLAUDE_BIN``) stands in for the CLI: it records its argv and
stdin, prints a stream-json transcript and ends as told (``FAKE_CLAUDE`` = ``ok`` / ``hang`` /
``fail`` / ``not_written``; ``FAKE_RESULT``: its final message's last lines, whatever the mode; ``FAKE_SLEEP``: seconds
it works before its result; ``FAKE_NOTICE``: a background task's notice after the result, and this reply to it
as a second result, JSW-116).
"""

import json
import os
import sys
import threading
import time

import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient

from core import landing, setup_runs
from core.models import Event, Project, Run
from core.setup_runs import (
    REVISION_ENDING, STACK_REVISION_PROMPT,
    RunRefused,
    cancel_run,
    entries_of,
    latest_runs,
    marker_of,
    parse_deliver,
    payload,
    queue_revision,
    queue_run,
    read_stream,
    run_setup,
    stack_options,
    trial_step,
)
from core.tests.stack_doc import record_branches
from core.context_limit import at_start

FAKE = r'''#!PYTHON
import json, os, sys, time
mode = os.environ.get("FAKE_CLAUDE", "ok")
open(os.environ["FAKE_ARGS"], "w").write(json.dumps({"argv": sys.argv[1:], "stdin": sys.stdin.read(), "cwd": os.getcwd(),
                                                   "claudecode": os.environ.get("CLAUDECODE"), "env": sorted(os.environ),
                                                   "run_env": {k: v for k, v in os.environ.items() if k.startswith("JSW_RUN")}}))
def say(event):
    print(json.dumps(event), flush=True)
flag = "--resume" if "--resume" in sys.argv else "--session-id"
say({"type": "system", "subtype": "init", "session_id": sys.argv[sys.argv.index(flag) + 1], "model": "fake"})
say({"type": "assistant", "message": {"content": [{"type": "text", "text": "Reading the repo."},
     {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "git status"}}]}})
say({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "clean"}]}})
if mode == "reviewer":
    # As the real reviewer does: the report goes to a file through a Bash heredoc, then gets posted; the
    # chat only paraphrases it (a live run on CTA-273 showed this).
    report = "CHANGES REQUESTED — the header still claims parity\n\n## Review Status: Single-step PR changes requested — see findings\n- APP-7 PR #12: ❌ changes requested https://github.com/o/r/pull/12"
    say({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t9", "name": "Bash",
         "input": {"command": "cat > /tmp/APP-7-report.md <<'EOF'\n" + report + "\nEOF"}}]}})
    say({"type": "assistant", "message": {"content": [{"type": "text", "text": 'Posted a "CHANGES REQUESTED —" comment on PR #12.'}]}})
if mode == "hang":
    time.sleep(120)
if mode == "fail":
    print("boom", file=sys.stderr); sys.exit(3)
time.sleep(float(os.environ.get("FAKE_SLEEP") or 0))  # a run that works a while: its worker beats meanwhile
if os.environ.get("FAKE_COMMIT"):  # as the stack plugin does: commits on its branch, in a worktree of its own, never pushed
    import subprocess
    branch, wt = os.environ["FAKE_COMMIT"], os.environ["FAKE_WORKTREE"]
    git = ["git", "-c", "user.name=T", "-c", "user.email=t@x"]
    subprocess.run(git + ["worktree", "add", "-q", "-b", branch, wt, "development"], check=True)
    os.makedirs(os.path.join(wt, "stack.d"), exist_ok=True)
    open(os.path.join(wt, "stack.d", "STACK.md"), "w").write("# Stack\n")
    open(os.path.join(wt, "stack.d", "stack.conf"), "w").write(  # its values (stack contract 4, JSW-151)
        "MEMBERS=none\nBASE_BRANCH=development\nPRODUCTION_BRANCH=main\nRELEASE_BUMP=minor\nRELEASE_MEMBERS=none\n")
    subprocess.run(git + ["-C", wt, "add", "stack.d"], check=True)
    subprocess.run(git + ["-C", wt, "commit", "-q", "-m", "stack survey: stack.d/STACK.md"], check=True)
last = os.environ.get("FAKE_RESULT") or ("SURVEY NOT WRITTEN: Windows: run it in WSL" if mode == "not_written"
        else "Builds on https://github.com/o/r/pull/3.\nPR: https://github.com/o/r/pull/9 (In Review)" if mode == "executor"
        else "Nothing to move to Done: the PR was rejected." if mode == "reviewer"
        else "Assignment report\n\nCreated APP-12 (https://x/browse/APP-12) with sub-tasks APP-13 and APP-14; APP-12 again." if mode == "assigner"
        else "Which board should the new filter go on, the analysis board or the repertoire player?" if mode == "assigner_asks"
        else "SURVEY WRITTEN stack/survey")
say({"type": "result", "subtype": "success", "is_error": False, "result": "Done.\n\n" + last, "total_cost_usd": 0.42, "num_turns": 9})
if os.environ.get("FAKE_NOTICE"):  # a background task's notice after the report: a new turn, its own result (run 258)
    say({"type": "user", "message": {"content": [{"type": "text", "text": "<task-notification><status>failed</status>"
         "<summary>Background command \"watch CI\" timed out</summary></task-notification>"}]}})
    say({"type": "assistant", "message": {"content": [{"type": "text", "text": os.environ["FAKE_NOTICE"]}]}})
    say({"type": "result", "subtype": "success", "is_error": False, "result": os.environ["FAKE_NOTICE"],
         "total_cost_usd": 0.47, "num_turns": 10})
'''


@pytest.fixture
def fake_claude(tmp_path, settings, monkeypatch):
    script = tmp_path / "claude"
    script.write_text(FAKE.replace("#!PYTHON", "#!" + sys.executable))
    script.chmod(0o755)
    settings.JSW_CLAUDE_BIN = str(script)
    settings.JSW_DATA_ROOT = tmp_path / "data"
    args = tmp_path / "args.json"
    monkeypatch.setenv("FAKE_ARGS", str(args))
    monkeypatch.setenv("CLAUDECODE", "1")  # a stack started from a Claude Code session
    return args


REAL_DELIVER = setup_runs.deliver  # conftest's world stubs it; the tests here run it over a faked repos.sh
REAL_LANDING_RUN = landing._run  # the real runner, for the tests that deliver for real
DELIVERED = ("branch=stack/survey\nbase=development\nrepo\tslug\tpr\taction\turl\n"
             "app\to/app\t4\tcreated\thttps://github.com/o/app/pull/4\n.\to/r\t7\tcreated\thttps://github.com/o/r/pull/7\n")


@pytest.fixture(autouse=True)
def delivered(monkeypatch):
    """``repos.sh deliver``, faked for every test here but the real ones (contract: repos-deliver): records each call's
    argv, cwd and body; answers ``answer["out"]`` with ``answer["code"]``. It runs as the landing's pushes do
    (``landing._run``), the seam faked here."""
    calls, answer = [], {"code": 0, "out": DELIVERED, "err": ""}

    def run(argv, cwd, timeout, extra_env=None):
        if "deliver" in argv:
            body = argv[argv.index("--body-file") + 1]
            calls.append({"argv": argv, "cwd": cwd, "body": open(body, encoding="utf-8").read()})
            return answer["code"], answer["out"], answer["err"]
        return 127, "", "unexpected"

    monkeypatch.setattr(landing, "_run", run)
    monkeypatch.setattr(setup_runs, "deliver", REAL_DELIVER)
    return calls, answer


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "app"
    repo.mkdir()
    record_branches(repo)  # a delivery goes into its base: stack.d/stack.conf's (JSW-148)
    return Project.objects.create(slug="app", name="App", repo_path=str(repo), jira_key="APP")


@pytest.fixture
def staff():
    User.objects.create_user("s", password="pw-long-enough-1", is_staff=True)
    api = APIClient()
    api.login(username="s", password="pw-long-enough-1")
    return api


@pytest.mark.django_db
def test_a_survey_run_launches_the_skill_headless_and_delivers_its_branch(project, fake_claude, settings, delivered):
    run = queue_run(project, "survey", by="s", note="the API moved to services/api")
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    assert (run.status, run.outcome, run.pr_url, run.cost_usd, run.error) == (
        "done", "written", "https://github.com/o/r/pull/7", 0.42, "")
    assert run.marker == "SURVEY WRITTEN stack/survey"
    # Its PRs are the delivery's, members first, the root's last (JSW-132)
    assert run.prs == [{"url": "https://github.com/o/app/pull/4", "slug": "o/app", "number": 4},
                       {"url": "https://github.com/o/r/pull/7", "slug": "o/r", "number": 7}]
    called = json.loads(fake_claude.read_text())
    argv = called["argv"]
    assert argv[:4] == ["-p", "--output-format", "stream-json", "--verbose"]
    dirs = [argv[i + 1] for i, a in enumerate(argv) if a == "--plugin-dir"]
    assert dirs == [str(settings.JSW_PLUGIN_ROOT), str(settings.JSW_STACK_PLUGIN_ROOT)]  # jira-sdlc, then stack
    assert argv[argv.index("--session-id") + 1] == run.session_id
    assert argv[argv.index("--allowedTools") + 1:] == ["Bash", "Read", "Grep", "Glob", "Write", "Edit"]
    assert called["stdin"] == "/stack:survey the API moved to services/api\n"
    assert called["cwd"] == project.repo_path  # the main checkout: the skill makes its own worktree
    assert called["claudecode"] is None  # never looks nested
    calls, _ = delivered
    assert len(calls) == 1 and calls[0]["cwd"] == project.repo_path
    argv = calls[0]["argv"]
    assert argv[1:6] == [str(settings.JSW_REPOS_SH), "deliver", "--branch", "stack/survey", "--title"]
    assert argv[6] == "stack survey: stack.d/STACK.md" and "--draft" not in argv
    assert "`/stack:survey` committed this on `stack/survey`" in calls[0]["body"]
    assert "Merging this PR confirms the document" in calls[0]["body"] and "SURVEY WRITTEN" not in calls[0]["body"]
    types = list(Event.objects.values_list("type", flat=True))
    assert types == ["setup_run.queued", "setup_run.started", "setup_run.finished"]


@pytest.mark.django_db
def test_a_stack_run_is_told_the_projects_settings_as_the_stack_plugins_options(project, fake_claude, delivered, tmp_path,
                                                                                 settings):
    from core.models import StatusCheck

    (tmp_path / "app" / ".jst").mkdir()
    (tmp_path / "app" / ".jst" / "jira-sdlc-tools.env").write_text("JST_MEMBERS=retired\n")  # never read (JSW-151)
    record_branches(tmp_path / "app", "trunk", "main", "web api")  # STACK_BASE and STACK_MEMBERS: stack.d/stack.conf's
    StatusCheck.objects.create(project=project, requested_by="s", status="done", finished=timezone.now(), results={
        "assigner": {"rows": [{"name": "worktrees_dir", "status": "INFO", "detail": "/w/app-worktrees (present)"}]}})
    other = tmp_path / "other" / "stack.d"
    other.mkdir(parents=True)
    (other / "resources.conf").write_text("NAME_PREFIX=other\n")
    Project.objects.create(slug="other", name="Other", repo_path=str(tmp_path / "other"))
    settings.JSW_STACK_CONFS_EXTRA = ""
    assert stack_options(project) == {"STACK_BASE": "trunk", "STACK_WORKTREES_DIR": "/w/app-worktrees",
                                      "STACK_MEMBERS": "web api", "STACK_CONFS": str(other / "resources.conf")}
    run = queue_run(project, "stack", by="s")
    run_setup(run.pk)
    env = json.loads(fake_claude.read_text())["env"]
    assert {"STACK_BASE", "STACK_WORKTREES_DIR", "STACK_MEMBERS", "STACK_CONFS"} <= set(env)
    assert json.loads(fake_claude.read_text())["stdin"] == "/stack:build\n"


@pytest.mark.django_db
def test_a_release_run_is_the_stack_plugins_release_skill_delivered_from_its_branch(project, fake_claude, delivered,
                                                                                    monkeypatch, settings):
    """JSW-143: the Stack tab's Release runs /stack:release beside the stack plugin's other two, its outcome read from
    its marker, and the app delivers stack/release and no other branch."""
    monkeypatch.setenv("FAKE_RESULT", "Wrote the release workflows.\nRELEASE WRITTEN stack/release")
    _, answer = delivered
    answer["out"] = DELIVERED.replace("stack/survey", "stack/release")
    run = queue_run(project, "release", by="s")
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    assert (run.status, run.outcome, run.marker, run.error) == ("done", "written", "RELEASE WRITTEN stack/release", "")
    called = json.loads(fake_claude.read_text())
    assert called["stdin"] == "/stack:release\n"
    dirs = [called["argv"][i + 1] for i, a in enumerate(called["argv"]) if a == "--plugin-dir"]
    assert dirs == [str(settings.JSW_PLUGIN_ROOT), str(settings.JSW_STACK_PLUGIN_ROOT)]
    calls, _ = delivered
    argv = calls[0]["argv"]
    assert argv[3:7] == ["--branch", "stack/release", "--title", "stack release: the release workflows"]
    assert "Actions → Cut" in calls[0]["body"] and "RELEASE WRITTEN" not in calls[0]["body"]
    assert payload(run)["branch"] == "stack/release"
    assert set(latest_runs(project)) >= {"survey", "stack", "release"}


@pytest.mark.django_db
def test_a_release_run_with_nothing_to_change_delivers_nothing(project, fake_claude, delivered, monkeypatch):
    monkeypatch.setenv("FAKE_RESULT", "RELEASE NOT WRITTEN: nothing to change")
    run = queue_run(project, "release", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.outcome, run.pr_url) == ("done", "not_written", "")
    calls, _ = delivered
    assert calls == []


@pytest.mark.django_db
def test_a_failed_trial_is_a_failed_run_whose_branch_stays_undelivered(project, fake_claude, delivered, monkeypatch):
    monkeypatch.setenv("FAKE_RESULT", "Two fix rounds, still failing.\nSTACK WRITTEN, TRIAL FAILED: start stack/build")
    run = queue_run(project, "stack", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.outcome, run.pr_url, run.prs) == ("failed", "trial_failed", "", [])
    assert run.error == ("the trial failed at start: the stack is on stack/build, with its commits and the trial's "
                         "logs, not delivered")
    assert delivered[0] == []  # never delivered
    shown = setup_runs.payload(run)
    assert (shown["branch"], shown["trial_step"], shown["revisable"]) == ("stack/build", "start", True)


@pytest.mark.django_db
def test_an_untried_stack_is_delivered_as_a_draft_and_a_failed_delivery_is_said(project, fake_claude, delivered,
                                                                               monkeypatch):
    monkeypatch.setenv("FAKE_RESULT", "STACK WRITTEN, TRIAL NOT RUN: postgres isn't running stack/build")
    calls, answer = delivered
    answer.update(code=1, out="branch=stack/build\nbase=development\nrepo\tslug\tpr\taction\turl\n"
                              "app\to/app\t4\tcreated\thttps://github.com/o/app/pull/4\n"
                              "error=.: push failed: remote rejected\n")
    run = queue_run(project, "stack", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert "--draft" in calls[0]["argv"] and "draft" in calls[0]["body"]
    assert (run.status, run.outcome, run.pr_url) == ("done", "untried", "https://github.com/o/app/pull/4")
    assert run.error == "stack/build wasn't delivered: .: push failed: remote rejected"


@pytest.mark.django_db
def test_a_delivery_into_no_recorded_base_is_not_tried(project, fake_claude, delivered, monkeypatch):
    """JSW-148: the delivery's base is stack.d/stack.conf's, here or on the delivered branch; with neither, repos.sh
    deliver isn't run and the run says why, naming /stack:survey (never a default base)."""
    os.unlink(os.path.join(project.repo_path, "stack.d", "stack.conf"))
    monkeypatch.setenv("FAKE_RESULT", "STACK WRITTEN stack/build")
    calls, _ = delivered
    run = queue_run(project, "stack", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert calls == [] and run.pr_url == ""
    assert run.error == ("stack/build wasn't delivered: no stack.d/stack.conf: it records the repo's members, branches and release (stack contract 4); run /stack:survey")


@pytest.mark.django_db
@pytest.mark.parametrize("kind,marker,named", [
    ("stack", "STACK WRITTEN main", "main"),                   # a base: a delivery may replace origin's copy
    ("stack", "STACK SKIPPED stack/survey", "stack/survey"),   # the other step's branch
    ("survey", "SURVEY WRITTEN stack/build", "stack/build"),
    ("survey", "SURVEY WRITTEN", "no branch"),
])
def test_a_marker_naming_another_branch_is_the_runs_error_and_nothing_is_delivered(project, fake_claude, delivered,
                                                                                   monkeypatch, kind, marker, named):
    monkeypatch.setenv("FAKE_RESULT", marker)
    run = queue_run(project, kind, by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    own = {"survey": "stack/survey", "stack": "stack/build"}[kind]
    assert (run.status, run.pr_url, run.prs) == ("done", "", [])
    assert run.error == f"the marker names {named}, not {own}: nothing was delivered"
    assert delivered[0] == []  # repos.sh deliver never ran


FAKE_GH = r'''#!/usr/bin/env bash
# gh for the real delivery: no PR yet; a created one is recorded, with the agent socket it was run with.
[ "${GH_TOKEN:-}" = fake-token ] || { echo "fake gh: GH_TOKEN is not the project's PAT" >&2; exit 1; }
LOG="$(dirname "$0")/gh.log"  # beside it: the delivery's environment is the landing's allow-list, nothing of the test's
case "$1 $2" in
  "pr list") exit 0 ;;
  "pr create") printf '%s\n' "$*" >> "$LOG"; printf 'SSH_AUTH_SOCK=%s\n' "${SSH_AUTH_SOCK:-}" >> "$LOG"
               echo "https://github.com/o/r/pull/31"; exit 0 ;;
esac
echo "fake gh: unexpected: $*" >&2; exit 1
'''


@pytest.mark.django_db
@pytest.mark.parametrize("kind,branch", [("survey", "stack/survey"), ("stack", "stack/build")])
def test_a_stack_tab_run_delivers_its_branch_for_real_over_the_agents_socket(project, fake_claude, settings, tmp_path,
                                                                            monkeypatch, kind, branch):
    """Criterion 2 on real git (JSW-132 round 2): the skill commits on its branch (stack/survey, stack/build), the plugin's own repos.sh deliver
    pushes it to the project's origin (a bare repo behind a github.com URL) and opens its PR (a fake gh). The app's
    SSH_AUTH_SOCK reaches that process, as the landing's pushes get it: an SSH origin needs the agent."""
    import subprocess

    monkeypatch.setattr(landing, "_run", REAL_LANDING_RUN)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))  # nothing of the machine's git or credential profiles
    monkeypatch.setenv("SSH_AUTH_SOCK", str(tmp_path / "agent.sock"))
    repo, origin = tmp_path / "app", tmp_path / "origin.git"

    def git(*args, cwd=repo):
        subprocess.run(["git", "-C", str(cwd), "-c", "user.name=T", "-c", "user.email=t@x", *args], check=True,
                       capture_output=True)

    git("init", "-q", "--bare", str(origin), cwd=tmp_path)
    (repo / "stack.d" / "stack.conf").unlink()
    git("init", "-q", "-b", "development")
    (repo / ".jst").mkdir()
    # No stack.d/stack.conf on development (a first survey, JSW-148, JSW-151): the delivery's base is the delivered
    # branch's record.
    (repo / ".jst" / "jira-sdlc-tools.env").write_text("PROJECT-KEY=APP\n")
    (repo / ".jst" / ".gitignore").write_text("jira-sdlc-tools.local.env\n")
    (repo / ".jst" / "jira-sdlc-tools.local.env").write_text(  # fake values only: the delivery's gh.sh reads its PAT
        "JIRA_ACCOUNT_URL=example.atlassian.net\nGITHUB_PAT_TOKEN=fake-token\n" + "".join(
            f"JIRA_{r}_EMAIL={r.lower()}@example.invalid\nJIRA_{r}_TOKEN=fake\n" for r in ("ASSIGNER", "EXECUTOR", "REVIEWER")))
    git("add", ".jst/jira-sdlc-tools.env", ".jst/.gitignore")
    git("commit", "-q", "-m", "first")
    git("remote", "add", "origin", "git@github.com:o/r.git")
    git("config", f"url.{origin}.insteadOf", "git@github.com:o/r.git")  # the github.com URL, served from the bare repo
    git("push", "-q", "-u", "origin", "development")

    bin_dir = tmp_path / "bin"
    log = bin_dir / "gh.log"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(FAKE_GH)
    (bin_dir / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_COMMIT", branch)
    monkeypatch.setenv("FAKE_RESULT", f"{'SURVEY' if kind == 'survey' else 'STACK'} WRITTEN {branch}")
    monkeypatch.setenv("FAKE_WORKTREE", str(tmp_path / "wt"))
    settings.JSW_RUN_ENV_PASS += ",FAKE_COMMIT,FAKE_WORKTREE"

    run = queue_run(project, kind, by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.error, run.pr_url) == ("done", "", "https://github.com/o/r/pull/31")
    assert run.prs == [{"url": "https://github.com/o/r/pull/31", "slug": "o/r", "number": 31}]
    pushed = subprocess.run(["git", "-C", str(origin), "rev-parse", branch], capture_output=True, text=True)
    local = subprocess.run(["git", "-C", str(repo), "rev-parse", branch], capture_output=True, text=True)
    assert pushed.returncode == 0 and pushed.stdout == local.stdout  # on origin, the skill's commit
    created = log.read_text()
    assert f"--base development --head {branch}" in created and "--draft" not in created
    assert f"SSH_AUTH_SOCK={tmp_path / 'agent.sock'}" in created  # the agent's socket reached the delivery


@pytest.mark.django_db
def test_the_stream_reads_as_entries_from_an_offset(project, fake_claude):
    run = queue_run(project, "stack", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    first = read_stream(run, 0)
    kinds = [e["kind"] for e in first["entries"]]
    assert kinds == ["system", "text", "tool", "tool_result", "result"]
    tool = first["entries"][2]
    assert (tool["name"], tool["summary"]) == ("Bash", "git status")
    assert read_stream(run, first["offset"])["entries"] == []  # nothing new past the end
    # A half-written last line waits for the next read.
    path = setup_runs.run_dir(run) / "stream.jsonl"
    with open(path, "a") as f:
        f.write('{"type": "assistant", "message": {"content": [{"type": "text", "text": "mor')
    assert read_stream(run, first["offset"]) == {"entries": [], "offset": first["offset"], "lines": 0, "status": "done"}


@pytest.mark.django_db
def test_a_not_written_marker_is_a_finished_run_with_that_outcome(project, fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE", "not_written")
    run = queue_run(project, "survey", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.outcome, run.pr_url, run.error) == ("done", "not_written", "", "")


@pytest.mark.django_db
def test_an_exit_code_fails_the_run_with_its_stderr(project, fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE", "fail")
    run = queue_run(project, "survey", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.exit_code) == ("failed", 3)
    assert "boom" in run.error


@pytest.mark.django_db(transaction=True)
def test_cancel_kills_a_running_run(project, fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE", "hang")
    monkeypatch.setattr(setup_runs, "HEARTBEAT_S", 0.2)
    run = queue_run(project, "survey", by="s")
    worker = threading.Thread(target=run_setup, args=(run.pk,))
    worker.start()
    deadline = time.monotonic() + 10
    while Run.objects.get(pk=run.pk).pid is None and time.monotonic() < deadline:
        time.sleep(0.1)
    cancel_run(Run.objects.get(pk=run.pk), by="s")
    worker.join(timeout=30)
    assert not worker.is_alive()
    run.refresh_from_db()
    assert (run.status, run.error) == ("cancelled", "cancelled by s")
    assert run.finished is not None


@pytest.mark.django_db
def test_one_run_at_a_time_per_project_and_a_lost_one_expires(project, fake_claude):
    first = queue_run(project, "survey", by="s")
    with pytest.raises(RunRefused, match="run is queued"):
        queue_run(project, "stack", by="s")
    Run.objects.filter(pk=first.pk).update(status="running", heartbeat_at=timezone.now() - timezone.timedelta(minutes=6))
    second = queue_run(project, "stack", by="s")  # the lost one no longer blocks
    first.refresh_from_db()
    assert first.status == "failed" and "no heartbeat" in first.error
    assert second.status == "queued"
    with pytest.raises(RunRefused, match="kind must be"):
        queue_run(project, "deploy", by="s")


@pytest.mark.django_db
def test_a_queued_run_dagster_holds_waits_and_one_it_never_received_expires(project, fake_claude):
    ago = lambda minutes: timezone.now() - timezone.timedelta(minutes=minutes)  # noqa: E731
    waiting = queue_run(project, "survey", by="s")
    Run.objects.filter(pk=waiting.pk).update(created=ago(30))  # queued behind others for half an hour
    assert setup_runs.note_held([waiting.pk]) == 1  # the sensor found its Dagster run queued
    with pytest.raises(RunRefused, match="run is queued"):
        queue_run(project, "stack", by="s")  # not expired: it still holds the project
    waiting.refresh_from_db()
    assert waiting.status == "queued" and waiting.dagster_seen_at is not None
    # Dagster stopped holding it (its run ended before it started, or Dagster stopped): it expires.
    Run.objects.filter(pk=waiting.pk).update(dagster_seen_at=ago(11))
    queue_run(project, "stack", by="s").delete()
    waiting.refresh_from_db()
    assert waiting.status == "failed" and "Dagster hasn't held it for 10 min" in waiting.error
    # Never received by Dagster: expires 10 min after it was queued, as before.
    lost = queue_run(project, "survey", by="s")
    Run.objects.filter(pk=lost.pk).update(created=ago(11))
    queue_run(project, "stack", by="s")
    lost.refresh_from_db()
    assert lost.status == "failed" and "never started within 10 min" in lost.error
    assert setup_runs.note_held([lost.pk]) == 0 and setup_runs.note_held([]) == 0  # only queued rows


def test_marker_of_reads_only_the_last_line():
    assert marker_of("x\nSTACK WRITTEN stack/build\n") == ("STACK WRITTEN stack/build", "written", "stack/build")
    assert marker_of("SURVEY WRITTEN stack/survey") == ("SURVEY WRITTEN stack/survey", "written", "stack/survey")
    assert marker_of("STACK SKIPPED stack/build")[1:] == ("skipped", "stack/build")
    untried = "STACK WRITTEN, TRIAL NOT RUN: nothing listens on port 29392 stack/build"
    assert marker_of(f"done.\n`{untried}`") == (untried, "untried", "stack/build")
    failed = "STACK WRITTEN, TRIAL FAILED: clone (scratch main checkout) stack/build"
    assert marker_of(failed) == (failed, "trial_failed", "stack/build")
    assert trial_step(failed) == "clone (scratch main checkout)" and trial_step(untried) == ""
    assert marker_of("`STACK NOT WRITTEN: no stack.d/STACK.md on development`") == (
        "STACK NOT WRITTEN: no stack.d/STACK.md on development", "not_written", "")
    assert marker_of("SURVEY NOT WRITTEN: no worktrees folder")[1:] == ("not_written", "")
    assert marker_of("STACK WRITTEN x\nthen some more prose") == ("", "", "")
    assert marker_of("STACK DOC WRITTEN https://github.com/o/r/pull/7") == ("", "", "")  # the old survey skill's marker, gone
    assert entries_of({"type": "rate_limit_event"}) == []


def test_parse_deliver_reads_its_rows_and_error():
    found = parse_deliver(DELIVERED + "error=x\n")
    assert (found["branch"], found["base"], found["error"]) == ("stack/survey", "development", "x")
    assert [r["repo"] for r in found["rows"]] == ["app", "."] and found["rows"][1]["pr"] == 7


@pytest.mark.django_db
def test_the_api_queues_streams_and_cancels(project, fake_claude, staff):
    assert APIClient().post("/api/v1/projects/app/setup/runs/", {"kind": "survey"}, format="json").status_code in (401, 403)
    made = staff.post("/api/v1/projects/app/setup/runs/", {"kind": "survey", "note": "hi"}, format="json")
    assert made.status_code == 201 and made.json()["status"] == "queued"
    run_id = made.json()["id"]
    refused = staff.post("/api/v1/projects/app/setup/runs/", {"kind": "stack"}, format="json")
    assert refused.status_code == 400 and "is queued" in refused.json()["error"]
    latest = APIClient().get("/api/v1/projects/app/setup/runs/").json()
    assert latest["survey"]["id"] == run_id and latest["stack"] is None and len(latest["history"]) == 1
    assert APIClient().get("/api/v1/projects/app/setup/").json()["runs"]["survey"]["id"] == run_id
    cancelled = staff.post(f"/api/v1/projects/app/setup/runs/{run_id}/cancel/")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    again = staff.post(f"/api/v1/projects/app/setup/runs/{run_id}/cancel/")
    assert again.status_code == 400
    stream = APIClient().get(f"/api/v1/projects/app/setup/runs/{run_id}/stream/?offset=0").json()
    assert stream["entries"] == [] and stream["run"]["status"] == "cancelled"
    assert APIClient().get("/api/v1/projects/app/setup/runs/999/stream/").status_code == 404


@pytest.mark.django_db
def test_ask_for_changes_resumes_the_same_session_with_the_note(project, fake_claude):
    first = queue_run(project, "survey", by="s")
    run_setup(first.pk)
    first.refresh_from_db()
    with pytest.raises(RunRefused, match="say what to change"):
        queue_revision(first, by="s", note="  ")
    revision = queue_revision(first, by="ada", note="Hard-link media/ too.")
    with pytest.raises(RunRefused, match="is queued"):
        queue_revision(first, by="s", note="again")  # one run at a time
    assert run_setup(revision.pk)["status"] == "done"
    revision.refresh_from_db()
    assert (revision.revises_id, revision.session_id, revision.kind) == (first.pk, first.session_id, "survey")
    called = json.loads(fake_claude.read_text())
    argv = called["argv"]
    assert argv[argv.index("--resume") + 1] == first.session_id and "--session-id" not in argv
    assert called["stdin"] == f"{at_start(revision)}\n\n" + STACK_REVISION_PROMPT.format(note="Hard-link media/ too.", ending=REVISION_ENDING["survey"])
    assert "Hard-link media/ too." in called["stdin"] and "Never push" in called["stdin"]
    with pytest.raises(RunRefused, match=f"run {revision.pk} came after run {first.pk}: go on from that one"):
        queue_revision(first, by="s", note="the old one")  # the revision is the step's latest now
    assert setup_runs.payload(revision)["revises"] == first.pk and setup_runs.payload(revision)["revisable"]


@pytest.mark.django_db
def test_a_run_that_didnt_end_or_has_no_session_cant_be_revised(project, fake_claude, staff):
    queued = queue_run(project, "stack", by="s")
    assert not setup_runs.payload(queued)["revisable"]
    with pytest.raises(RunRefused, match="is queued"):
        queue_revision(queued, by="s", note="x")
    cancel_run(queued, by="s")
    assert APIClient().post(f"/api/v1/projects/app/setup/runs/{queued.pk}/revise/", {"note": "x"},
                            format="json").status_code in (401, 403)
    refused = staff.post(f"/api/v1/projects/app/setup/runs/{queued.pk}/revise/", {"note": "x"}, format="json")
    assert refused.status_code == 400 and "ended before it had a conversation" in refused.json()["error"]
    done = queue_run(project, "stack", by="s")
    run_setup(done.pk)
    made = staff.post(f"/api/v1/projects/app/setup/runs/{done.pk}/revise/", {"note": "Add SHARED_PORTS."}, format="json")
    assert made.status_code == 201 and made.json()["revises"] == done.pk and made.json()["status"] == "queued"
