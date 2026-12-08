"""The app's confirmed entry to the user's commands (JSW-92, the user's decision "Same app-confirmed entry"; D16):
``core.entries``, ``GET entries/<id>/confirm/``, and the story page's commands that run through it."""

import json
from pathlib import Path

import pytest

from core import entries, liveness, stories  # noqa: F401 - liveness before stories: the order core's modules import in
from core.models import Event, Landing, StoryAction, UserEntry
from core.tests.test_agents import client as agent_client
from core.tests.test_agents import lead_for, token_for
from core.tests.test_instances import home, staff  # noqa: F401 - fixtures
from core.tests.test_landing import gh, project  # noqa: F401 - fixtures
from core.tests.test_stories import STORY, A, B, C, repos, story  # noqa: F401 - fixtures

COMMANDS = UserEntry.COMMANDS


def _owner(project, command, key, status="running"):  # noqa: F811
    """The row a decision made for ``command``: a landing for merge and land, a story step for the rest."""
    if command in ("merge", "land"):
        return {"landing": Landing.objects.create(project=project, issue_key=key, worktree_path="/w", branch="b",
                                                  status=status, requested_by="admin")}
    return {"story_action": StoryAction.objects.create(project=project, issue_key=STORY, kind=command, target=key,
                                                       status=status, requested_by="admin")}


def _ask(api, entry_id, key, command, secret, **headers):
    return api.get(f"/api/v1/entries/{entry_id}/confirm/?key={key}&command={command}",
                   HTTP_X_JSW_ENTRY_SECRET=secret, **headers)


@pytest.mark.django_db
@pytest.mark.parametrize("command", COMMANDS)
def test_each_user_command_is_confirmed_once_and_only_to_its_own_job(project, command):  # noqa: F811
    """The sweep, per command: confirmed (and used), then unknown, used, another key's, another command's, a wrong
    secret, an agent's session, a run's token, a conversation, its step or landing no longer running: each refused."""
    from rest_framework.test import APIClient

    api = APIClient()
    entry = entries.mint(project, "DEM-5", command, by="admin", **_owner(project, command, "DEM-5"))
    assert _ask(api, entry.pk + 99, "DEM-5", command, entry.secret).status_code == 404
    refusals = {
        "another key's": (_ask(api, entry.pk, "DEM-6", command, entry.secret), "DEM-5's, not DEM-6's"),
        "another command's": (_ask(api, entry.pk, "DEM-5", "dismiss" if command != "dismiss" else "override",
                                   entry.secret), f"is {command}, not"),
        "a wrong secret": (_ask(api, entry.pk, "DEM-5", command, "guessed"), "secret doesn't match"),
        "a conversation": (_ask(api, entry.pk, "DEM-5", command, entry.secret, HTTP_X_JSW_CONVERSATION="conv-1"),
                           "only its own job can"),
    }
    token, _session = token_for("manager", scopes=("read", "run", "merge"))
    refusals["an agent's session"] = (_ask(agent_client(token), entry.pk, "DEM-5", command, entry.secret),
                                      "only its own job can")
    lead, _ = lead_for()
    refusals["the lead"] = (_ask(lead, entry.pk, "DEM-5", command, entry.secret), "only its own job can")
    for what, (answer, why) in refusals.items():
        assert answer.status_code == 409 and why in answer.json()["error"], what
    entry.refresh_from_db()
    assert entry.used is None  # nothing refused used it
    got = _ask(api, entry.pk, "DEM-5", command, entry.secret)
    assert got.status_code == 200 and got.json() == {"confirmed": True, "entry": entry.pk, "key": "DEM-5",
                                                     "command": command, "started": "user", "by": "admin"}
    used = _ask(api, entry.pk, "DEM-5", command, entry.secret)
    assert used.status_code == 409 and "was used" in used.json()["error"]
    ended = entries.mint(project, "DEM-5", command, by="admin", **_owner(project, command, "DEM-5", status="done"))
    gone = _ask(api, ended.pk, "DEM-5", command, ended.secret)
    assert gone.status_code == 409 and "is done, not running" in gone.json()["error"]


@pytest.mark.django_db
def test_a_merge_by_policy_is_confirmed_only_while_the_setting_allows_it(project, monkeypatch):  # noqa: F811
    from core import merge_policy

    landing = Landing.objects.create(project=project, issue_key="DEM-5", worktree_path="/w", branch="b",
                                     status="running", requested_by="admin", policy={"by": "manager-2"})
    entry = entries.mint(project, "DEM-5", "merge", by="manager-2", started="policy", landing=landing)
    with pytest.raises(entries.NotConfirmed, match="You merge"):
        entries.confirm(entry.pk, "DEM-5", "merge", secret=entry.secret)
    monkeypatch.setattr(merge_policy.grants, "merge_policy", lambda project, key: ("approved", None))
    assert entries.confirm(entry.pk, "DEM-5", "merge", secret=entry.secret)["started"] == "policy"


def test_mint_names_only_the_users_commands():
    with pytest.raises(ValueError):
        entries.mint(None, "DEM-5", "cut", by="admin")


def _commands(repos):  # noqa: F811
    log = repos / "command-log"
    return [json.loads(line) for line in (log.read_text() if log.exists() else "").splitlines()]


@pytest.mark.django_db
@pytest.mark.parametrize(("command", "body", "argv"), [
    ("dismiss", {"finding": "10231", "reason": "not this story's"},
     ["dismiss", STORY, "--finding", "10231", "--reason", "not this story's"]),
    ("override", {"reason": "a staging account is missing"},
     ["record", "qa", "override", STORY, "--reason", "a staging account is missing"]),
    ("release-hold", {"reason": "stopped"}, ["release-hold", STORY, "--reason", "stopped"]),
    ("confirm-fixes", {"findings": ["10231"], "leave_out": ["10240"]},
     ["fixes", STORY, "--findings", "10231", "--leave-out", "10240"]),
    ("confirm-fixes", {}, ["fixes", STORY]),
    ("relink", {"feature": B, "depends_on": A, "op": "drop"}, ["relink", B, "--drop", A]),
])
def test_the_story_page_runs_the_users_command_through_a_new_entry(story, repos, staff, command, body,  # noqa: F811
                                                                   argv):
    """The user's click queues a step; its job makes an entry and runs the plugin's verb with it (never user.sh, never
    a run's environment); the command's lines are the step's result, and the story is read again."""
    from core.tests.test_stories import COLLECTING, _plan

    _plan(repos, COLLECTING)
    r = staff.post(f"/api/v1/stories/{STORY}/commands/", {"command": command, **body}, format="json")
    assert r.status_code == 201, r.json()
    action = StoryAction.objects.get(pk=r.json()["id"])
    assert (action.kind, action.status, action.requested_by) == (command, "queued", "s")
    again = staff.post(f"/api/v1/stories/{STORY}/commands/", {"command": command, **body}, format="json")
    assert again.status_code == 200 and again.json()["id"] == action.pk  # the same click, still queued: that one
    done = stories.run_action(action.pk)
    assert done["status"] == "done", done
    [call] = _commands(repos)
    assert call["argv"] == [*argv, "--role", "executor"]
    entry = UserEntry.objects.get(story_action=action)
    assert (entry.command, entry.issue_key, entry.requested_by, entry.started) == (
        command, B if command == "relink" else STORY, "s", "user")
    assert (call["entry"], call["secret"]) == (str(entry.pk), entry.secret) and call["url"].startswith("http")
    assert (call["run"], call["user_sh"]) == (None, None)
    action.refresh_from_db()
    assert [s["step"] for s in action.results["steps"]] == [command, "read"]
    assert "done=yes" in action.results["steps"][0]["detail"]
    assert Event.objects.filter(type="story_action.finished", payload__kind=command).count() == 1


@pytest.mark.django_db
def test_a_refused_command_fails_its_step_with_the_plugins_reason(story, repos, staff):  # noqa: F811
    from core.tests.test_stories import COLLECTING, _plan

    _plan(repos, COLLECTING)
    (repos / "command-out.txt").write_text("error=the app doesn't confirm entry 4 for override DEM-10 (jsw: x)\n")
    action, _ = stories.queue_command(story, STORY, "override", {"reason": "r"}, by="admin")
    done = stories.run_action(action.pk)
    assert done["status"] == "failed" and done["error"] == "override: the app doesn't confirm entry 4 for override DEM-10 (jsw: x)"


@pytest.mark.django_db
def test_the_users_commands_are_the_users_click_never_an_agents(story, repos, staff):  # noqa: F811
    """D16: an agent's session (a manager, the lead) or a run never queues one; the shape is checked (a reason)."""
    from core.tests.test_stories import COLLECTING, _plan

    _plan(repos, COLLECTING)
    stories.read_plan(story, STORY)  # a relink's new dependency needs its feature read by the machine (uncut)
    url = f"/api/v1/stories/{STORY}/commands/"
    token, _ = token_for(scopes=("read", "run", "merge"))
    r = agent_client(token).post(url, {"command": "override", "reason": "r"}, format="json")
    assert r.status_code == 403 and "the user's click" in r.json()["error"]
    lead, _ = lead_for()
    assert lead.post(url, {"command": "override", "reason": "r"}, format="json").status_code == 403
    # the lead's edge is its planning, written by the app (test_stories), never a relink command
    lead.post(f"/api/v1/stories/{STORY}/edges/", {"feature": C, "depends_on": A}, format="json")
    assert not StoryAction.objects.filter(kind="relink").exists()
    assert staff.post(url, {"command": "override"}, format="json").json()["error"].startswith("a reason is required")
    assert staff.post(url, {"command": "dismiss", "reason": "r"}, format="json").status_code == 400
    assert staff.post(url, {"command": "cut"}, format="json").status_code == 400
    assert staff.post(url, {"command": "relink", "feature": C, "depends_on": "DEM-3"}, format="json").status_code == 404
    edge = staff.post(f"/api/v1/stories/{STORY}/edges/", {"feature": C, "depends_on": A, "op": "add"}, format="json")
    assert edge.status_code == 201 and edge.json()["kind"] == "relink" and edge.json()["args"] == {
        "depends_on": A, "op": "add"}
    assert not StoryAction.objects.filter(kind__in=["dismiss", "override"]).exists()


# --- the rest of the story page (JSW-92 scope 3): its QA runs, every round, and the project's story QA settings ---------


@pytest.mark.django_db
def test_the_story_page_lists_every_qa_run_of_the_story_newest_first(story, repos, staff):  # noqa: F811
    from core.models import Run
    from core.tests.test_stories import COLLECTING, _plan

    _plan(repos, COLLECTING)
    stories.read_plan(story, STORY)
    one = Run.objects.create(project=story, kind="qa", issue_key=STORY, status="done", outcome="failed",
                             marker="QA FAILED 1/3: the total is wrong", note=f"issue={A}\n", requested_by="s")
    two = Run.objects.create(project=story, kind="qa", issue_key=STORY, status="running", note="findings=10231\n",
                             requested_by="s")
    Run.objects.create(project=story, kind="qa", issue_key=A, status="done", requested_by="s")  # a feature's own
    body = staff.get(f"/api/v1/stories/{STORY}/").json()
    assert [(r["id"], r["plan"], r["outcome"], r["marker"]) for r in body["qa_runs"]] == [
        (two.pk, "findings", "", ""), (one.pk, A, "failed", "QA FAILED 1/3: the total is wrong")]


@pytest.mark.django_db
def test_the_projects_story_qa_settings_are_the_team_files_keys(project, staff):  # noqa: F811
    """The .jst/ keys the story machine reads (step 3d), edited in the project's settings: the shape checked, an
    empty value removing the key (the plugin's default); an agent never writes them."""
    url = f"/api/v1/projects/{project.slug}/setup/story-qa/"
    got = staff.get(url).json()
    assert got["values"]["JST_QA"] == "" and got["defaults"]["JST_QA"] == "reported"
    assert got["choices"]["JST_STORY_QA_ON_REFRESH"] == ["keep-if-clean", "hold", "ask"]
    r = staff.put(url, {"JST_QA": "required", "JST_STORY_QA_ROUNDS": "2"}, format="json")
    assert r.status_code == 200 and r.json()["values"]["JST_QA"] == "required"

    text = (Path(project.repo_path) / ".jst" / "jira-sdlc-tools.env").read_text()
    assert "JST_QA=required" in text and "JST_STORY_QA_ROUNDS=2" in text
    bad = staff.put(url, {"JST_QA": "sometimes", "JST_STORY_QA_ROUNDS": "0"}, format="json")
    assert bad.status_code == 400 and set(bad.json()["fields"]) == {"JST_QA", "JST_STORY_QA_ROUNDS"}
    assert staff.put(url, {"JST_QA": ""}, format="json").json()["values"]["JST_QA"] == ""
    token, _ = token_for(scopes=("read", "run", "merge"))
    assert agent_client(token).put(url, {"JST_QA": "off"}, format="json").status_code == 403
