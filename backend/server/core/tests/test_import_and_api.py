import json

import pytest
from django.core.management import call_command
from django.db import transaction
from rest_framework.test import APIClient

from core.events import emit
from core.models import Commit, Conversation, Event, JiraIssue, Project


def _viewer(tmp_path):
    export = tmp_path / "src" / "data" / "projects"
    (export / "demo").mkdir(parents=True)
    (export / "index.json").write_text(json.dumps({"projects": [
        {"slug": "demo", "name": "Demo", "path": "/x/demo", "projectKey": "DEM", "importedAt": "2026-11-01T00:00:00Z"}
    ]}))
    (export / "demo" / "project.json").write_text(json.dumps({
        "slug": "demo", "name": "Demo", "path": "/x/demo", "importedAt": "2026-11-01T00:00:00Z",
        "git": {"remote": "git@x:demo.git", "defaultBaseBranch": "development", "productionBranch": "main",
                "currentBranch": "development", "tipSha": "b" * 40, "commitCount": 2,
                "branches": ["main", "development"],
                "worktrees": [{"path": "/x/demo", "head": "b" * 40, "branch": "development", "locked": False,
                               "prunable": False}]},
        "jira": {"projectKey": "DEM", "accountUrl": "x.atlassian.net", "statuses": ["To Do", "Done"]},
    }))
    (export / "demo" / "history.json").write_text(json.dumps([
        {"id": "b" * 40, "sha": "b" * 7, "parents": ["a" * 40], "refs": ["tag: v0.1.0", "main"],
         "author": "me", "date": "2026-11-02T10:00:00+02:00", "subject": "DEM-1 second"},
        {"id": "a" * 40, "sha": "a" * 7, "parents": [], "refs": [], "author": "me",
         "date": "2026-11-01T10:00:00+02:00", "subject": "first"},
    ]))
    (export / "demo" / "jira-tasks.json").write_text(json.dumps({"project": "DEM", "tasks": [
        {"key": "DEM-1", "summary": "Do it", "type": "Task", "status": "Done", "assignee": None,
         "priority": "Medium", "created": "2026-11-01T09:00:00.000+0200", "updated": "2026-11-02T09:00:00.000+0200",
         "parent": None, "statusHistory": [{"at": "2026-11-02T09:00:00.000+0200", "from": "To Do", "to": "Done"}]},
    ]}))
    (export / "demo" / "conversations.json").write_text(json.dumps({"project": "demo", "sessionCosts": [], "conversations": [
        {"id": "s1", "provider": "claude-code", "skill": "jira-task-executor", "issueKey": "DEM-1",
         "keyStatus": "expected", "provenance": "worktree", "sourcePath": "/h/s1.jsonl", "sourceMtime": "",
         "copyPath": "data/conversations/demo/worktree/claude-code/s1.jsonl", "models": ["m"],
         "tokensIn": 10, "tokensOut": 5, "tokensCacheRead": 100, "tokensCacheWrite": 1, "skillTurns": 3,
         "sidechainTurns": 0, "toolCalls": 4, "toolErrors": 0, "tools": [], "firstTs": "2026-11-02T08:00:00Z",
         "lastTs": "2026-11-02T08:10:00Z", "wallClockS": 600, "lastTurnTokens": 50, "clientVersion": "2.0",
         "sizeBytes": 123},
    ]}))
    (export / "demo" / "muse-conversations.json").write_text(json.dumps({"project": "demo", "museConversations": [
        {"id": "m1", "provider": "muse-code", "skill": "jira-task-assigner", "issueKey": "DEM-1", "keyStatus": "expected",
         "provenance": "main-checkout", "sourcePath": "/m/session.jsonl", "sourceMtime": "", "copyPath": "",
         "parentSessionId": None, "isSubagent": False, "models": ["muse-wonder-1.0"], "tokensIn": 1000,
         "tokensOut": 10, "tokensCacheRead": 800, "tokensCacheWrite": 0, "tokensReasoning": 3, "skillTurns": 2,
         "toolCalls": 1, "toolErrors": 0, "tools": [], "firstTs": "2026-11-02T09:00:00Z", "lastTs": "2026-11-02T09:01:00Z",
         "wallClockS": 60, "lastTurnTokens": 600, "sizeBytes": 50},
    ]}))
    transcript = tmp_path / "data" / "conversations" / "demo" / "worktree" / "claude-code" / "s1.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text("{}\n")
    return tmp_path


@pytest.mark.django_db
def test_import_is_idempotent_and_links_transcripts(tmp_path, settings):
    settings.JSW_DATA_ROOT = tmp_path / "jsw-data"
    viewer = _viewer(tmp_path)
    call_command("import_viewer", str(viewer))
    call_command("import_viewer", str(viewer))  # a rerun replaces, never duplicates
    p = Project.objects.get(slug="demo")
    assert (p.jira_key, p.default_base_branch, p.collects_conversations) == ("DEM", "development", True)
    assert Commit.objects.count() == 2 and JiraIssue.objects.count() == 1
    assert Commit.objects.filter(sha="b" * 40).exists()  # the full hash, from the export's `id`
    assert JiraIssue.objects.get().status_changes.count() == 1
    conv = Conversation.objects.get(provider="claude-code")
    assert conv.specific().sidechain_turns == 0
    muse = Conversation.objects.get(provider="muse-code").specific()
    # Muse's tokensIn includes its cached tokens: stored uncached, so the total counts the prompt once
    assert (muse.tokens_in, muse.tokens_reasoning, muse.token_total) == (200, 3, 1010)
    assert conv.copy_path == "conversations/demo/worktree/claude-code/s1.jsonl"
    assert (settings.JSW_DATA_ROOT / conv.copy_path).is_file()
    assert conv.token_total == 116
    assert Event.objects.filter(type="project.imported").count() == 2


@pytest.mark.django_db
def test_api_reads(tmp_path, settings):
    settings.JSW_DATA_ROOT = tmp_path / "jsw-data"
    call_command("import_viewer", str(_viewer(tmp_path)), transcripts="skip")
    api = APIClient()
    projects = api.get("/api/v1/projects/").json()
    assert projects[0]["slug"] == "demo" and projects[0]["counts"]["issues"] == 1
    assert api.get("/api/v1/commits/?project=demo").json()["count"] == 2
    assert api.get("/api/v1/commits/").status_code == 400
    assert api.get("/api/v1/issues/?hide_done=1").json()["count"] == 0
    claude = api.get("/api/v1/conversations/?issue=DEM-1&provider=claude-code").json()["results"][0]
    assert (claude["token_total"], claude["assistant"]) == (116, {"sidechain_turns": 0})
    muse = api.get("/api/v1/conversations/?provider=muse-code").json()["results"][0]
    assert muse["assistant"] == {"tokens_reasoning": 3, "parent_session_id": "", "is_subagent": False}
    overview = api.get("/api/v1/overview/").json()
    assert overview["totals"]["tokens"] == 116 + 1010
    assert overview["commits_by_day"]["releases"][0]["tags"][0]["tag"] == "v0.1.0"
    events = api.get("/api/v1/events/?after=0&wait=0").json()
    assert events["results"][0]["type"] == "project.imported"


@pytest.mark.django_db(transaction=True)
def test_emit_needs_a_transaction():
    p = Project.objects.create(slug="p", name="P", repo_path="/p")
    with pytest.raises(RuntimeError):
        emit("project.registered", p)
    with transaction.atomic():
        e = emit("project.registered", p, {"a": 1})
    assert (e.project_id, e.subject_type, e.payload) == (p.pk, "Project", {"a": 1})


def test_health(client):
    assert client.get("/status/health/").json() == {"status": "ok"}


def test_version_is_the_api_and_the_events_version(client):
    """``jsw``'s handshake (JSW-43): no database, no sign-in; the events number is the outbox contract's."""
    from core.events import EVENTS_VERSION
    from core.version import API_VERSION

    response = client.get("/status/version/", HTTP_AUTHORIZATION="Bearer not-a-token")
    assert response.status_code == 200
    assert response.json() == {"api": API_VERSION, "events": EVENTS_VERSION} == {"api": 1, "events": 1}


@pytest.mark.django_db
def test_login_is_staff_only():
    from django.contrib.auth.models import User

    User.objects.create_user("u", password="pw-long-enough-1")
    User.objects.create_user("s", password="pw-long-enough-1", is_staff=True)
    api = APIClient()
    assert api.post("/api/v1/auth/login/", {"username": "u", "password": "pw-long-enough-1"}, format="json").status_code == 403
    r = api.post("/api/v1/auth/login/", {"username": "s", "password": "pw-long-enough-1"}, format="json")
    assert r.status_code == 200 and r.json()["is_staff"] is True


@pytest.mark.django_db
def test_a_slug_with_a_dot_is_found(tmp_path):
    """The viewer import keeps its slugs (talking-head.dev); every project URL must still find it (JSW-9)."""
    Project.objects.create(slug="talking-head.dev", name="THS", repo_path=str(tmp_path))
    api = APIClient()
    r = api.get("/api/v1/projects/talking-head.dev/")
    assert r.status_code == 200 and r.json()["slug"] == "talking-head.dev"
    assert api.get("/api/v1/projects/talking-head.dev/worktrees/").status_code == 200
    assert api.get("/api/v1/projects/talking-head.dev/setup/check/").status_code == 200
    assert api.get("/api/v1/projects/talking-head/").status_code == 404
    assert api.get("/api/v1/projects/").status_code == 200  # the list still answers
