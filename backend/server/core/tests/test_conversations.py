import json

import pytest

from core.conversation_profile import profile
from core.conversation_sync import encode, sync_project_conversations
from core.models import Conversation, Event, Project, SessionCost, Worktree

SKILL = "jira-task-executor"


def _assistant(mid, ts, *, content=(), usage=None, sidechain=False, skill=f"jira-sdlc:{SKILL}", model="claude-opus-5-5"):
    return {"type": "assistant", "timestamp": ts, "isSidechain": sidechain, "attributionSkill": skill, "uuid": mid + ts,
            "message": {"id": mid, "model": model, "content": list(content),
                        "usage": usage or {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100,
                                           "cache_creation_input_tokens": 1}}}


def _transcript(path, *, extra=(), partial_tail=True):
    lines = [
        {"type": "user", "version": "2.1.0", "message": {"content": f"<command-name>/jira-sdlc:{SKILL}</command-name> DEM-7"}},
        _assistant("m1", "2026-11-20T10:00:00.000Z", content=[{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "statuscheck"}}]),
        # the same message again (one line per content block): counted once
        _assistant("m1", "2026-11-20T10:00:01.000Z", content=[{"type": "tool_use", "id": "t2", "name": "Read", "input": {}}]),
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "| issue_key | DEM-7 |\n| branch | feature/DEM-7-x |"},
            {"type": "tool_result", "tool_use_id": "t2", "is_error": True, "content": "no such file"}]}},
        _assistant("m2", "2026-11-20T10:10:00.000Z"),
        _assistant("s1", "2026-11-20T10:05:00.000Z", sidechain=True),
        {"type": "cost-state", "sessionId": path.stem, "totalCostUSD": 1.25, "totalDuration": 600000,
         "modelUsage": {"claude-opus-5-5": {"inputTokens": 20, "costUSD": 1.25}}},
        *extra,
    ]
    text = "\n".join(json.dumps(line) for line in lines) + "\n"
    if partial_tail:
        text += '{"type": "assistant", "trunc'  # a session still being written
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_profile_counts_like_the_viewer(tmp_path):
    records, cost = profile(_transcript(tmp_path / "abc.jsonl"), project_key="DEM")
    [r] = records
    assert (r["skill"], r["issue_key"], r["key_status"]) == (SKILL, "DEM-7", "expected")
    assert (r["skill_turns"], r["sidechain_turns"]) == (2, 1)
    assert (r["tokens_in"], r["tokens_cache_read"]) == (20, 200)  # m1 once + m2
    assert (r["tool_calls"], r["tool_errors"]) == (2, 1)
    assert r["tools"] == [{"name": "Bash", "calls": 1, "errors": 0}, {"name": "Read", "calls": 1, "errors": 1}]
    assert (r["first_ts"], r["wall_clock_s"], r["client_version"]) == ("2026-11-20T10:00:00.000Z", 600, "2.1.0")
    assert cost["total_cost_usd"] == 1.25 and cost["model_usage"][0]["model"] == "claude-opus-5-5"


def test_profile_stub_and_no_skill(tmp_path):
    stub = tmp_path / "stub.jsonl"
    stub.write_text(json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n")
    [r], cost = profile(stub, project_key="DEM", known_key="DEM-1")
    assert (r["key_status"], r["skill_turns"], r["issue_key"], cost) == ("stub", None, "DEM-1", None)
    plain = tmp_path / "plain.jsonl"
    plain.write_text(json.dumps(_assistant("m", "2026-11-20T10:00:00Z", skill="")) + "\n")
    [r], _ = profile(plain, project_key="DEM")
    assert (r["key_status"], r["skill"], r["skill_turns"]) == ("no-skill", "", 1)


@pytest.mark.django_db
def test_sync_finds_main_and_worktree_sessions_and_skips_unchanged(tmp_path, settings, monkeypatch):
    claude = tmp_path / "claude-projects"
    monkeypatch.setenv("JSW_CLAUDE_PROJECTS_DIR", str(claude))
    settings.JSW_DATA_ROOT = tmp_path / "data"
    repo = "/home/u/src/demo.app"
    p = Project.objects.create(slug="demo", name="Demo", repo_path=repo, jira_key="DEM")
    Worktree.objects.create(project=p, path=repo, branch="development")
    Worktree.objects.create(project=p, path="/home/u/src/demo-worktrees/worktree-DEM-9", branch="feature/DEM-9-x")
    _transcript(claude / encode(repo) / "s-main.jsonl")
    _transcript(claude / (encode("/home/u/src/demo-worktrees") + "-worktree-DEM-9-extra") / "s-wt.jsonl")
    _transcript(claude / "-home-u-src-other" / "s-other.jsonl")  # someone else's

    assert sync_project_conversations(p) == {"files": 2, "changed": 2, "unchanged": 0}
    wt = Conversation.objects.get(session_id="s-wt")
    assert (wt.provenance, wt.issue_key, wt.key_status) == ("worktree", "DEM-9", "given")
    assert (settings.JSW_DATA_ROOT / wt.copy_path).is_file()
    assert SessionCost.objects.filter(project=p).count() == 2
    assert sync_project_conversations(p) == {"files": 2, "changed": 0, "unchanged": 2}

    # a session that grew is profiled again, its rows replaced
    _transcript(claude / encode(repo) / "s-main.jsonl", extra=[_assistant("m3", "2026-11-20T11:00:00.000Z")])
    assert sync_project_conversations(p)["changed"] == 1
    assert Conversation.objects.get(session_id="s-main").skill_turns == 3
    assert Conversation.objects.filter(project=p).count() == 2
    p.refresh_from_db()
    assert p.collects_conversations and Event.objects.filter(type="project.conversations_synced").count() == 3
