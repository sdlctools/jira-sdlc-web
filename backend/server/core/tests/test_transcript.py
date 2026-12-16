"""Slice 4c's viewer (JSW-5): one transcript format for setup runs and the synced conversations, and
the survey's document."""

import json
import os
import subprocess

import pytest
from rest_framework.test import APIClient

from core import transcript
from core.models import Conversation, Project
from core.setup_runs import survey_document
from core.tests.stack_doc import record_branches

CLAUDE_SESSION = [
    {"type": "file-history-snapshot", "snapshot": {}},
    {"type": "user", "timestamp": "2026-11-25T09:00:00Z", "message": {"role": "user", "content": "/stack:survey"}},
    {"type": "user", "isMeta": True, "message": {"content": "<local-command-caveat>…"}},
    {"type": "assistant", "timestamp": "2026-11-25T09:00:05Z", "message": {"content": [
        {"type": "thinking", "thinking": "Read the repo first."},
        {"type": "text", "text": "Reading the **repo**."},
        {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "git status\nmore", "description": "status"}}]}},
    {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True,
                                              "content": [{"type": "text", "text": "fatal: nope"}]}]}},
    {"type": "assistant", "isSidechain": True, "message": {"content": [{"type": "text", "text": "a subagent"}]}},
    {"type": "summary", "summary": "x"},
]


def _write(path, records):
    path.write_text("".join(json.dumps(r) + "\n" for r in records) + "not json\n")
    return path


def test_a_claude_session_becomes_entries_and_skips_what_isnt_the_conversation(tmp_path):
    found = transcript.file_transcript(_write(tmp_path / "s.jsonl", CLAUDE_SESSION), "claude-code")
    kinds = [e["kind"] for e in found["entries"]]
    assert kinds == ["user", "thinking", "text", "tool", "tool_result", "text"] and found["total"] == 6
    user, _, text, tool, result, side = found["entries"]
    assert user == {"at": "2026-11-25T09:00:00Z", "kind": "user", "text": "/stack:survey"}
    assert text["text"] == "Reading the **repo**."
    assert (tool["id"], tool["name"], tool["summary"]) == ("t1", "Bash", "git status")
    assert json.loads(tool["input"]) == {"command": "git status\nmore", "description": "status"}
    assert (result["id"], result["is_error"], result["text"]) == ("t1", True, "fatal: nope")
    assert side.get("sidechain") is True and "sidechain" not in text
    assert transcript.file_transcript(tmp_path / "gone.jsonl", "claude-code") is None


def test_a_long_session_is_cut_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(transcript, "ENTRY_LIMIT", 2)
    found = transcript.file_transcript(_write(tmp_path / "s.jsonl", CLAUDE_SESSION), "claude-code")
    assert len(found["entries"]) == 2 and found["total"] == 6 and found["truncated"]
    assert transcript.clip("x" * 30, 10) == "x" * 10 + "… (20 more characters)"


def _muse(seq, us, event):
    return {"sequence": seq, "recorded_at": us, "payload": {"event": event}}


def test_a_muse_session_becomes_the_same_entries(tmp_path):
    records = [
        _muse(3, 1_793_472_080_000_000, {"kind": "assistant_tool_calls_committed", "message_id": "m1", "tool_calls": [
            {"call_id": "c1", "name": "bash", "args": json.dumps({"command": "ls", "description": "list"})}]}),
        # framed: a record wrapped as JSON strings, unwrapped first
        {"retained_frame": 1, "children": [{"record_json": json.dumps(_muse(4, 1_793_472_081_000_000, {
            "kind": "tool_result_batch_committed", "batch_id": "m1",
            "results": [{"text": json.dumps({"terminal_status": "failed", "output": "boom"})}]}))}]},
        _muse(0, 1_793_472_078_000_000, {"kind": "started", "prompt": "/jira-sdlc:jira-task-reviewer"}),
        _muse(0, 1_793_472_078_000_001, {"kind": "started", "task_id": "t"}),
        _muse(1, 1_793_472_079_000_000, {"kind": "model_user_messages", "messages": [
            "<system-reminder>skill body</system-reminder>", "Plan THS-40"]}),
        _muse(2, 1_793_472_079_500_000, {"kind": "assistant_message_committed", "text": "Running the healthcheck."}),
        _muse(5, 1_793_472_082_000_000, {"kind": "user_input_prompt_requested", "questions": [{"question": "Move to Done?"}]}),
        _muse(6, 1_793_472_083_000_000, {"kind": "user_input_prompt_settled", "answers": [{"selected_label": "Leave it"}]}),
        _muse(7, 1_793_472_084_000_000, {"kind": "reasoning_committed", "encrypted_content": "Q-Pa"}),
    ]
    found = transcript.file_transcript(_write(tmp_path / "session.jsonl", records), "muse-code")
    assert [(e["kind"], e.get("text", e.get("summary"))) for e in found["entries"]] == [
        ("user", "/jira-sdlc:jira-task-reviewer"), ("user", "Plan THS-40"), ("text", "Running the healthcheck."), ("tool", "ls"),
        ("tool_result", json.dumps({"terminal_status": "failed", "output": "boom"})),
        ("note", "Asked the human: Move to Done?"), ("note", "The human answered: Leave it")]
    call, result = found["entries"][3], found["entries"][4]
    assert call["id"] == result["id"] == "c1" and result["is_error"] is True
    assert found["entries"][1]["at"] == "2026-10-31T18:41:19Z"


@pytest.mark.django_db
def test_the_api_reads_a_conversations_own_copy_only(tmp_path, settings):
    settings.JSW_DATA_ROOT = tmp_path / "data"
    rel = "conversations/app/main-checkout/claude-code/s1.jsonl"
    (settings.JSW_DATA_ROOT / rel).parent.mkdir(parents=True)
    _write(settings.JSW_DATA_ROOT / rel, CLAUDE_SESSION)
    outside = _write(tmp_path / "secret.jsonl", CLAUDE_SESSION)
    project = Project.objects.create(slug="app", name="App", repo_path=str(tmp_path))
    ok = Conversation.objects.create(project=project, provider="claude-code", session_id="s1", skill="survey", copy_path=rel)
    escape = Conversation.objects.create(project=project, provider="claude-code", session_id="s2", skill="survey",
                                         copy_path="../secret.jsonl")
    gone = Conversation.objects.create(project=project, provider="claude-code", session_id="s3", skill="survey",
                                       copy_path="conversations/app/x.jsonl")
    body = APIClient().get(f"/api/v1/conversations/{ok.pk}/transcript/").json()
    assert body["total"] == 6 and body["provider"] == "claude-code" and body["session_id"] == "s1"
    assert outside.exists() and APIClient().get(f"/api/v1/conversations/{escape.pk}/transcript/").status_code == 404
    assert APIClient().get(f"/api/v1/conversations/{gone.pk}/transcript/").status_code == 404


def _git(repo, *args, at=None):
    """git in ``repo``; ``at``: the commit's date, in seconds (a merge made after the branch's tip, as in life)."""
    env = {**os.environ, "GIT_COMMITTER_DATE": f"@{at} +0000", "GIT_AUTHOR_DATE": f"@{at} +0000"} if at else None
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@x", *args], check=True,
                   capture_output=True, env=env)


@pytest.mark.django_db
def test_the_surveys_document_comes_from_its_worktree_else_its_branch_else_the_fetched_one_else_the_base(tmp_path):
    repo = tmp_path / "app"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "development")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "first")
    project = Project.objects.create(slug="app", name="App", repo_path=str(repo))
    assert survey_document(project) == {"text": None, "source": ""}

    # The survey records the branches beside its document (stack.d/stack.conf, JSW-148, JSW-151): the base they are
    # compared with is theirs, the survey's own until the checkout has one.
    branches = "\n(the branches: stack.d/stack.conf)\n"
    wt = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "stack/survey", str(wt))
    (wt / "stack.d").mkdir()
    (wt / "stack.d" / "STACK.md").write_text("# Stack\n\n```mermaid\nflowchart LR\n  a --> b\n```\n" + branches)
    record_branches(wt)
    found = survey_document(project)
    assert found["text"].startswith("# Stack") and "worktree" in found["source"]

    _git(wt, "add", "stack.d")
    _git(wt, "commit", "-q", "-m", "survey", at=1_000)
    found = survey_document(project)  # committed, still in its worktree
    assert "worktree" in found["source"]
    _git(repo, "worktree", "remove", "--force", str(wt))
    found = survey_document(project)  # the stack plugin's branch, committed and never pushed (JSW-132)
    assert found["source"] == "stack/survey" and "flowchart" in found["text"]

    _git(repo, "update-ref", "refs/remotes/origin/stack/survey", "stack/survey")
    _git(repo, "branch", "-q", "-D", "stack/survey")
    found = survey_document(project)
    assert found["source"] == "origin/stack/survey, as last fetched" and "flowchart" in found["text"]

    # Its PR merged: the branch stays, here and as last fetched, but the base has it now.
    _git(repo, "merge", "-q", "--ff-only", "origin/stack/survey")
    _git(repo, "branch", "-q", "stack/survey", "origin/stack/survey")
    assert survey_document(project)["source"] == "development"
    assert APIClient().get("/api/v1/projects/app/setup/document/").json()["source"] == "development"

    # A re-survey, then its PR squashed: the base's change comes after the branch's tip, so the base's document shows.
    _git(repo, "worktree", "add", "-q", str(wt), "stack/survey")
    (wt / "stack.d" / "STACK.md").write_text("# Stack, surveyed again\n" + branches)
    assert survey_document(project)["text"] == "# Stack, surveyed again\n" + branches  # being written, in its worktree
    _git(wt, "commit", "-q", "-am", "survey again", at=2_000)
    _git(repo, "worktree", "remove", "--force", str(wt))
    assert survey_document(project)["source"] == "stack/survey"
    (repo / "stack.d" / "STACK.md").write_text("# Stack, surveyed again\n\n(squashed)\n" + branches)
    _git(repo, "commit", "-q", "-am", "stack survey (#2)", at=3_000)
    found = survey_document(project)
    assert found["source"] == "development" and "(squashed)" in found["text"]

    # Origin's base, as last fetched, before the local one (a merge the main checkout hasn't pulled yet).
    _git(repo, "update-ref", "refs/remotes/origin/development", "development")
    _git(repo, "reset", "-q", "--hard", "HEAD~1")
    found = survey_document(project)
    assert found["source"] == "origin/development, as last fetched" and "(squashed)" in found["text"]
