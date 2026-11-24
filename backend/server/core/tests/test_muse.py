import json

import pytest

from core.models import Conversation, Event, MuseConversation, MuseSessionFile, Project, Worktree
from core.muse_profile import profile
from core.muse_sync import sync_muse_conversations

US = 1_793_131_428_000_000  # microseconds


def _ev(seq, kind=None, *, at=0, payload_type="runtime.session", **event):
    payload = {"event": {"kind": kind, **event}} if kind else {}
    return {"sequence": seq, "recorded_at": US + at * 1_000_000, "payload_type": payload_type, "payload": payload}


def _model(seq, at, *, input_tokens=1000, cached=800, output=50, reasoning=7):
    return _ev(seq, "model_completed", at=at, model="muse-wonder-1.0",
               usage={"input_tokens": input_tokens, "cached_tokens": cached, "cache_read_tokens": cached,
                      "cache_write_tokens": 0, "output_tokens": output, "reasoning_tokens": reasoning})


def _session(path, workspace, *, skill="jira-task-executor", branch="", extra=()):
    head = {"sequence": 0, "payload_type": "runtime.session.metadata", "payload": {"record": {"workspace_root": workspace}}}
    events = [
        _ev(1, "skill_read_observed", skill_id=f"jira-sdlc:{skill}"),
        _model(2, 0),
        _ev(3, "assistant_tool_calls_committed", tool_calls=[{"call_id": "c1", "name": "bash", "args": "statuscheck"},
                                                             {"call_id": "c2", "name": "read_file", "args": "x"}]),
        _ev(4, "tool_result_batch_committed", results=[{"tool_call_id": "c1", "text": "| issue_key | DEM-7 |"}]),
        {"sequence": 5, "payload_type": "tool_batch.effect.terminal", "payload": {"record": {"call_id": "c2", "outcome": {"kind": "failed"}}}},
        _model(6, 90, input_tokens=3000, cached=2500),
        *extra,
    ]
    if branch:
        events.append({"sequence": 9, "payload_type": "session.workspace_branch.observed",
                       "payload": {"record": {"reference": {"name": branch}}}})
    # the first two events travel in a frame, as the store writes some of them
    frame = {"retained_frame": "x", "children": [{"record_json": json.dumps(e)} for e in events[:2]]}
    lines = [head, frame, *events[2:]]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n{half a line")
    return path


def test_profile_counts_input_uncached_and_scopes_by_skill(tmp_path):
    [r] = profile(_session(tmp_path / "s" / "session.jsonl", "/w"), project_key="DEM")
    assert (r["skill"], r["issue_key"], r["key_status"]) == ("jira-task-executor", "DEM-7", "expected")
    # input 1000 + 3000 holds cached 800 + 2500: uncached 700, so the total counts the prompt once
    assert (r["tokens_in"], r["tokens_cache_read"], r["tokens_out"], r["tokens_reasoning"]) == (700, 3300, 100, 14)
    assert (r["skill_turns"], r["tool_calls"], r["tool_errors"]) == (2, 2, 1)
    assert r["tools"] == [{"name": "bash", "calls": 1, "errors": 0}, {"name": "read_file", "calls": 1, "errors": 1}]
    assert (r["wall_clock_s"], r["last_turn_tokens"]) == (90, 3050)


def test_profile_stub(tmp_path):
    p = tmp_path / "s" / "session.jsonl"
    p.parent.mkdir()
    p.write_text(json.dumps({"sequence": 0, "payload": {"record": {"workspace_root": "/w"}}}) + "\n")
    [r] = profile(p, project_key="DEM", known_key="DEM-2")
    assert (r["key_status"], r["issue_key"], r["skill_turns"]) == ("stub", "DEM-2", None)


@pytest.mark.django_db
def test_sync_matches_workspaces_and_remembers_files(tmp_path, settings, monkeypatch):
    store = tmp_path / "muse"
    monkeypatch.setenv("JSW_MUSE_SESSIONS_DIR", str(store))
    settings.JSW_DATA_ROOT = tmp_path / "data"
    p = Project.objects.create(slug="demo", name="Demo", repo_path="/src/demo", jira_key="DEM")
    Worktree.objects.create(project=p, path="/src/demo-worktrees/worktree-DEM-1", branch="feature/DEM-1-a")
    day = store / "2026" / "11" / "20"
    _session(day / "main1" / "session.jsonl", "/src/demo", skill="jira-task-assigner", branch="feature/DEM-5-x")
    _session(day / "wt1" / "session.jsonl", "/src/demo-worktrees/worktree-DEM-9")  # a worktree git has removed
    _session(day / "wt1" / "subagent" / "sub1" / "session.jsonl", "/src/demo-worktrees/worktree-DEM-9")
    _session(day / "other" / "session.jsonl", "/src/someone-else")

    result = sync_muse_conversations()
    assert result["projects"] == {"demo": {"files": 3, "changed": 3, "unchanged": 0}}
    main = MuseConversation.objects.get(session_id="main1")
    assert (main.provenance, main.issue_key, main.key_status) == ("main-checkout", "DEM-5", "given")
    wt = MuseConversation.objects.get(session_id="wt1")
    assert (wt.provenance, wt.issue_key, wt.is_subagent) == ("worktree", "DEM-9", False)
    sub = MuseConversation.objects.get(session_id="sub1")
    assert (sub.is_subagent, sub.parent_session_id) == (True, "wt1")
    assert (settings.JSW_DATA_ROOT / wt.copy_path).is_file()
    assert MuseSessionFile.objects.get(path__endswith="other/session.jsonl").project is None
    assert Conversation.objects.get(session_id="wt1").specific().tokens_reasoning == 14

    again = sync_muse_conversations()
    assert again["projects"]["demo"] == {"files": 3, "changed": 0, "unchanged": 3}
    assert Event.objects.filter(type="project.muse_synced").count() == 2
