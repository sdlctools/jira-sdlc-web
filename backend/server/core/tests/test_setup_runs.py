"""Setup runs (docs/onboarding.md §6.1): the plugin's jst-survey / jst-stack run headless.

A fake ``claude`` (a script on ``JSW_CLAUDE_BIN``) stands in for the CLI: it records its argv and
stdin, prints a stream-json transcript and ends as told (``FAKE_CLAUDE`` = ``ok`` / ``hang`` /
``fail`` / ``not_written``; ``FAKE_RESULT``: its final message's last lines, whatever the mode; ``FAKE_SLEEP``: seconds
it works before its result; ``FAKE_NOTICE``: a background task's notice after the result, and this reply to it
as a second result, JSW-116).
"""

import json
import sys
import threading
import time

import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient

from core import setup_runs
from core.models import Event, Project, Run
from core.setup_runs import (
    REVISION_ENDING, REVISION_PROMPT,
    RunRefused,
    cancel_run,
    entries_of,
    marker_of,
    queue_revision,
    queue_run,
    read_stream,
    run_setup,
)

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
last = os.environ.get("FAKE_RESULT") or ("STACK DOC NOT WRITTEN: no confirmed .jst/STACK.md" if mode == "not_written"
        else "Builds on https://github.com/o/r/pull/3.\nPR: https://github.com/o/r/pull/9 (In Review)" if mode == "executor"
        else "Nothing to move to Done: the PR was rejected." if mode == "reviewer"
        else "Assignment report\n\nCreated APP-12 (https://x/browse/APP-12) with sub-tasks APP-13 and APP-14; APP-12 again." if mode == "assigner"
        else "Which board should the new filter go on, the analysis board or the repertoire player?" if mode == "assigner_asks"
        else "STACK DOC WRITTEN https://github.com/o/r/pull/7")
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


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "app"
    repo.mkdir()
    return Project.objects.create(slug="app", name="App", repo_path=str(repo), jira_key="APP")


@pytest.fixture
def staff():
    User.objects.create_user("s", password="pw-long-enough-1", is_staff=True)
    api = APIClient()
    api.login(username="s", password="pw-long-enough-1")
    return api


@pytest.mark.django_db
def test_a_survey_run_launches_the_skill_headless_and_reads_its_marker(project, fake_claude, settings):
    run = queue_run(project, "survey", by="s", note="the API moved to services/api")
    assert run_setup(run.pk)["status"] == "done"
    run.refresh_from_db()
    assert (run.status, run.outcome, run.pr_url, run.cost_usd) == ("done", "written", "https://github.com/o/r/pull/7", 0.42)
    assert run.marker == "STACK DOC WRITTEN https://github.com/o/r/pull/7"
    called = json.loads(fake_claude.read_text())
    argv = called["argv"]
    assert argv[:4] == ["-p", "--output-format", "stream-json", "--verbose"]
    assert argv[argv.index("--plugin-dir") + 1] == str(settings.JSW_PLUGIN_ROOT)
    assert argv[argv.index("--session-id") + 1] == run.session_id
    assert argv[argv.index("--allowedTools") + 1:] == ["Bash", "Read", "Grep", "Glob", "Write", "Edit"]
    assert called["stdin"] == "/jira-sdlc:jst-survey the API moved to services/api\n"
    assert called["cwd"] == project.repo_path  # the main checkout: the skill makes its own worktree
    assert called["claudecode"] is None  # never looks nested
    types = list(Event.objects.values_list("type", flat=True))
    assert types == ["setup_run.queued", "setup_run.started", "setup_run.finished"]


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
    run = queue_run(project, "stack", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    assert (run.status, run.outcome, run.pr_url) == ("done", "not_written", "")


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
    assert marker_of("x\nSTACK WRITTEN https://github.com/o/r/pull/3\n") == (
        "STACK WRITTEN https://github.com/o/r/pull/3", "written", "https://github.com/o/r/pull/3")
    assert marker_of("STACK SKIPPED https://github.com/o/r/pull/4")[1] == "skipped"
    untried = "STACK WRITTEN, TRIAL NOT RUN: nothing listens on port 29392 https://github.com/o/r/pull/7"
    assert marker_of(f"done.\n`{untried}`") == (untried, "untried", "https://github.com/o/r/pull/7")
    assert marker_of("`STACK NOT WRITTEN: Windows is not supported yet`")[1] == "not_written"
    assert marker_of("STACK WRITTEN x\nthen some more prose") == ("", "", "")
    assert entries_of({"type": "rate_limit_event"}) == []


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
    assert called["stdin"] == REVISION_PROMPT.format(note="Hard-link media/ too.", ending=REVISION_ENDING["survey"])
    assert "Hard-link media/ too." in called["stdin"] and "same pull request" in called["stdin"]
    with pytest.raises(RunRefused, match="only the latest"):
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
    assert refused.status_code == 400 and "only a run that ended with a session" in refused.json()["error"]
    done = queue_run(project, "stack", by="s")
    run_setup(done.pk)
    made = staff.post(f"/api/v1/projects/app/setup/runs/{done.pk}/revise/", {"note": "Add SHARED_PORTS."}, format="json")
    assert made.status_code == 201 and made.json()["revises"] == done.pk and made.json()["status"] == "queued"
