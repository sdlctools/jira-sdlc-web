"""A playground's subagents (``core.playground_agents``): grouped by who started them and by the message that led to them;
their cost counted once; a lead's linked by its id; a message, Convert and Discard waiting for a linked one at work."""

import json
from datetime import timedelta

import pytest
from django.utils import timezone

from core import playground_agents, subagents
from core.conversation_sync import sync_project_conversations
from core.models import Event, Instance, InstanceOp, PlaygroundAgent, Run
from core.playground_chat import RULES, SUBAGENTS_SAME
from core.setup_runs import RunRefused, queue_revision
from core.tests import claude_files as cf
from core.tests.test_agents import client, lead_for, token_for
from core.tests.test_playground_chat import playground  # noqa: F401 - fixture
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

LEAD_CWD = "/work/main"


@pytest.fixture(autouse=True)
def scratch(settings, tmp_path, db):
    settings.JSW_DATA_ROOT = tmp_path / "data"
    cf.price()


def _ago(minutes):
    return timezone.now() - timedelta(minutes=minutes)


def _turn(row, session, message, *, start=60, minutes=10, cost=None, status="done", revises=None) -> Run:
    run = Run.objects.create(project=row.project, kind="playground", instance=row, note=message, session_id=session,
                             checkout_path=row.worktree_path, status=status, cost_usd=cost, revises=revises,
                             started=_ago(start), finished=None if status == "running" else _ago(start - minutes))
    Run.objects.filter(pk=run.pk).update(created=_ago(start))
    return Run.objects.get(pk=run.pk)


def _done(minutes_ago, output=0, edits="", **more) -> cf.Script:
    s = cf.Script(_ago(minutes_ago)).user("Go.")
    if edits:
        s.says(call=("e", "Edit", {"file_path": edits})).result("e")
    return s.says("Done.", output=output, **more)


def _working(minutes_ago=1, edits="") -> cf.Script:
    s = cf.Script(_ago(minutes_ago)).user("Go.")
    if edits:
        s.says(call=("e", "Edit", {"file_path": edits})).result("e")
    return s.says(call=("c", "Bash", {"command": "yarn test", "description": "Run the tests"}), output=1)


def _lead_agent(agent, script, *, session="conv-1", **more):
    return cf.subagent(LEAD_CWD, session, agent, script, **{"meta": {}, **more})


def _asked(*groups, session="conv-1"):
    """The lead's own transcript: ``(message, [agent ids])``."""
    s = cf.Script(_ago(200))
    for text, agents in groups:
        s.user(text)
        for one in agents:
            s.says(call=(f"t-{one}", "Agent", {"description": one})).result(f"t-{one}")
    cf.write(cf.folder(LEAD_CWD, session).with_name(f"{session}.jsonl"), s.records)


def _read(api, row):
    r = api.get(f"/api/v1/playgrounds/{row.pk}/agents/")
    assert r.status_code == 200, r.content
    return r.json()


def _link(api, row, agent, **more):
    return api.post(f"/api/v1/playgrounds/{row.pk}/agents/", {"agent": agent, **more}, format="json")


def _shape(caller):
    return [(b["text"], [a["id"] for a in b["agents"]]) for b in caller["batches"]]


# --- the view ----------------------------------------------------------------------------------------------------------


def test_a_chats_are_grouped_by_the_message_that_led_to_them_and_are_a_part_of_its_cost(playground, staff):  # noqa: F811
    first = _turn(playground, "s1", "Write the tests.\nUse subagents.", start=100, cost=5.0)
    second = _turn(playground, "s1", "And the docs.", start=50, cost=7.6, revises=first)
    _turn(playground, "s2", "Something else.", start=30, cost=1.0)
    wt = playground.worktree_path
    cf.subagent(wt, "s1", "a2", _done(98, output=1), meta={})
    cf.subagent(wt, "s1", "a1", _done(99, output=2), meta={"description": "Write the crash tests"})
    cf.subagent(wt, "s1", "a3", _done(49).says("API Error: overloaded", isApiErrorMessage=True), meta={})
    got = _read(staff, playground)
    assert [c["kind"] for c in got["callers"]] == ["chat"]  # the second chat started none
    chat = got["callers"][0]
    assert (chat["id"], chat["number"], chat["agents"], chat["cost_usd"], chat["chat_cost_usd"]) == (str(first.pk), 1, 3, 3.0, 7.6)
    assert _shape(chat) == [("And the docs.", ["a3"]), ("Write the tests. Use subagents.", ["a1", "a2"])]
    assert [b["run"] for b in chat["batches"]] == [second.pk, first.pk]
    row = chat["batches"][1]["agents"][0]
    assert (row["description"], row["model"], row["effort"], row["state"], row["cost_usd"]) == (
        "Write the crash tests", cf.MODEL, "high", "finished", 2.0)
    assert chat["batches"][0]["agents"][0]["state"] == "failed" and "overloaded" in chat["batches"][0]["agents"][0]["error"]
    # The playground's cost is its chats': their subagents are in it already.
    assert got["cost"] == {"cost_usd": 8.6, "unknown": 0} and (got["agents"], got["chats"]) == (3, 2)


def test_the_message_is_quoted_as_plain_words(playground, staff):  # noqa: F811
    lead_for("conv-1", "lead-56")
    _turn(playground, "s1", "# Task\n\nBuild the **Subagents** tab, see `a_b.py`.", start=100)
    cf.subagent(playground.worktree_path, "s1", "a1", _done(99), meta={})
    _asked(("Build the **Subagents model** select", ["b1"]))
    _lead_agent("b1", _done(90))
    assert _link(staff, playground, "b1", session="conv-1").status_code == 201
    assert {b["text"] for c in _read(staff, playground)["callers"] for b in c["batches"]} == {
        "Task Build the Subagents tab, see a_b.py.", "Build the Subagents model select"}


def test_a_leads_are_added_to_the_total_and_grouped_by_the_leads_messages(playground):  # noqa: F811
    lead, session = lead_for("conv-1", "lead-56")
    _turn(playground, "s1", "Go.", cost=7.6)
    cf.subagent(playground.worktree_path, "s1", "c1", _done(59, output=2), meta={})
    _asked(("look at version 1", ["a1"]), ("draw the pages", ["a2", "a3"]))
    for n, one in enumerate(("a1", "a2", "a3")):
        _lead_agent(one, _done(40 - n, output=n + 1))
    _lead_agent("a4", _done(35, output=10), meta={"parentAgentId": "a3", "description": "Its own helper"})
    for one in ("a1", "a2", "a3"):
        assert _link(lead, playground, one).status_code == 201
    got = _read(lead, playground)
    mine = next(c for c in got["callers"] if c["kind"] == "lead")
    assert (mine["id"], mine["label"], mine["agents"], mine["cost_usd"], mine["chat_cost_usd"]) == ("conv-1", "lead-56", 4, 16.0, None)
    # What a3 started came with it, in its batch.
    assert _shape(mine) == [("draw the pages", ["a2", "a3", "a4"]), ("look at version 1", ["a1"])]
    assert got["cost"] == {"cost_usd": 23.6, "unknown": 0}  # 7.6, not 7.6 + 2, and the lead's 16
    assert got["agents"] == 5 and got["unlinked"] == []


def test_a_callers_context_is_its_own_and_its_tokens_its_subagents(playground, staff):  # noqa: F811
    from core.models import ModelPrice

    ModelPrice.objects.filter(model=cf.MODEL).update(context_window=1_000_000)
    lead, _ = lead_for("conv-1", "lead-56")
    first = _turn(playground, "s1", "Go.", start=100, cost=1.0)
    second = _turn(playground, "s1", "Again.", start=50, cost=2.0, revises=first)
    Run.objects.filter(pk=first.pk).update(activity={"context": 64_500, "window": 1_000_000})
    cf.subagent(playground.worktree_path, "s1", "c1", _done(99, used=cf.usage(5, read=9_000)), meta={})
    s = cf.Script(_ago(200)).user("draw the pages").says(call=("t-a1", "Agent", {}), used=cf.usage(read=1_000)).result("t-a1")
    s.says("They draw.", used=cf.usage(8, read=395_000))
    transcript = cf.write(cf.folder(LEAD_CWD, "conv-1").with_name("conv-1.jsonl"), s.records)
    _lead_agent("a1", _done(40, used=cf.usage(10, read=70_000, w5=0, w1=500)))
    _lead_agent("a2", _done(39, used=cf.usage(20, read=30_000), model="claude-unpriced"))
    _link(lead, playground, "a1"), _link(lead, playground, "a2")

    def read():
        return {c["kind"]: c for c in _read(staff, playground)["callers"]}

    got = read()
    rows = {a["id"]: a for b in got["lead"]["batches"] for a in b["agents"]}
    assert (rows["a1"]["context"], rows["a1"]["window"]) == (70_501, 1_000_000)
    assert (rows["a2"]["context"], rows["a2"]["window"]) == (30_004, None)
    # The lead's own, never its subagents' added up; their tokens are.
    assert (got["lead"]["context"], got["lead"]["window"]) == (395_004, 1_000_000)
    assert got["lead"]["tokens"] == {"input": 2, "cache_read": 100_000, "cache_write": 503, "output": 30, "total": 100_535}
    assert got["lead"]["tokens_unknown"] == 0
    # A chat's is its header's: its last turn that measured it.
    header = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()["chats"][0]
    assert (got["chat"]["context"], got["chat"]["window"]) == (header["context"], header["window"]) == (64_500, 1_000_000)
    assert got["chat"]["tokens"]["total"] == 9_009
    # The callers' transcripts gone: the lead's is unknown, what its subagents used isn't.
    transcript.unlink()
    Run.objects.filter(pk__in=(first.pk, second.pk)).update(activity={})
    gone = read()
    for kind in ("lead", "chat"):
        assert (gone[kind]["context"], gone[kind]["window"]) == (None, None)
        assert gone[kind]["tokens"] == got[kind]["tokens"]


def test_a_leads_context_from_the_apps_copy_and_tokens_of_those_known(playground, staff):  # noqa: F811
    import shutil

    from core.models import Conversation

    lead, _ = lead_for()
    _lead_agent("a1", _done(9, output=4))
    path = _lead_agent("a2", _done(9))
    _link(lead, playground, "a1"), _link(lead, playground, "a2")
    copy = cf.Script(_ago(20)).user("Go.").says("Yes.", used=cf.usage(read=50_000))
    kept = cf.write(subagents.kept_folder(playground.project, "x").parent / "conv-1.jsonl", copy.records)
    Conversation.objects.create(project=playground.project, session_id="conv-1", source_path="/gone.jsonl", copy_path=str(kept))
    path.unlink(), shutil.rmtree(subagents.kept_folder(playground.project, "conv-1"))
    caller = _read(staff, playground)["callers"][0]
    assert caller["context"] == 50_004
    assert (caller["tokens"]["total"], caller["tokens_unknown"]) == (10, 1)


def test_what_is_not_known_is_not_zero(playground, staff):  # noqa: F811
    assert _read(staff, playground)["cost"] == {"cost_usd": None, "unknown": 0}  # nothing yet
    lead, _ = lead_for()
    _turn(playground, "s1", "Go.", status="running", start=5)  # its first turn hasn't ended: no cost yet
    _lead_agent("a1", _done(9, output=2))
    _lead_agent("a2", _done(9, output=2, model="claude-unpriced"))
    _link(lead, playground, "a1"), _link(lead, playground, "a2")
    got = _read(staff, playground)
    assert got["cost"] == {"cost_usd": 2.0, "unknown": 2}
    assert (got["callers"][0]["cost_usd"], got["callers"][0]["unknown"]) == (2.0, 1)


def test_a_chats_at_work_and_one_its_turn_left_behind(playground, staff):  # noqa: F811
    first = _turn(playground, "s1", "Go.", start=30, minutes=10)
    turn = _turn(playground, "s1", "Again.", start=5, status="running", revises=first)
    cf.subagent(playground.worktree_path, "s1", "old", _working(28), meta={}, finished=False)
    cf.subagent(playground.worktree_path, "s1", "new", _working(1), meta={}, finished=False)
    got = _read(staff, playground)
    rows = {a["id"]: a for b in got["callers"][0]["batches"] for a in b["agents"]}
    assert (rows["old"]["state"], rows["new"]["state"]) == ("lost", "working")
    assert rows["new"]["ended"] is None and rows["new"]["doing"] == {"tool": "Bash", "what": "Run the tests"}
    # A chat's own holds nothing: the turn does.
    assert (got["working"], got["holding"], got["refusal"], got["live"]) == (1, [], "", turn.pk)
    Run.objects.filter(pk=turn.pk).update(status="done", finished=timezone.now())
    got = _read(staff, playground)
    assert (got["working"], got["live"]) == (0, None)


# --- linking -----------------------------------------------------------------------------------------------------------


def test_a_lead_links_its_own_once(playground):  # noqa: F811
    lead, session = lead_for("conv-1", "lead-56")
    _asked(("draw the pages", ["a1"]))
    _lead_agent("a1", _working(), finished=False)
    r = _link(lead, playground, "a1")
    assert r.status_code == 201 and (r.json()["linked"], r.json()["playground"], r.json()["agent"]["id"]) == (True, playground.pk, "a1")
    again = _link(lead, playground, "a1")
    assert again.status_code == 200 and again.json()["linked"] is False
    row = PlaygroundAgent.objects.get()
    assert (row.instance, row.agent_session, row.session_id, row.agent_id, row.description, row.asked, row.linked_by) == (
        playground, session, "conv-1", "a1", "Do a1", "draw the pages", "lead-56 for s")
    event = Event.objects.get(type="instance.agent_linked")
    assert (event.payload["playground"], event.payload["agent"], event.payload["lead"], event.payload["by"]) == (
        "tab-layout", "a1", "lead-56", "lead-56 for s")
    # Another playground's: one subagent is counted in one.
    other = Instance.objects.create(project=playground.project, kind="playground", branch="playground/other", state="running",
                                    worktree_path=playground.worktree_path + "-2", checked_at=timezone.now())
    refused = _link(lead, other, "a1")
    assert refused.status_code == 409 and "linked to tab-layout" in refused.json()["error"]


def test_only_a_transcript_of_the_calling_lead_unless_its_session_is_named(playground, staff):  # noqa: F811
    old, _ = lead_for("conv-old", "lead-55")
    lead, _ = lead_for("conv-1", "lead-56")
    _lead_agent("b1", _done(9), session="conv-old")
    _lead_agent("x1", _done(9), session="a-persons-own")
    theirs = _link(lead, playground, "b1")
    assert theirs.status_code == 409 and "in lead-56's conversation" in theirs.json()["error"]
    assert _link(lead, playground, "b1", session="conv-old").status_code == 201
    assert PlaygroundAgent.objects.get().lead == "lead-55"
    # Not a lead's, not an id, no session to take for one's own, no scope, nobody.
    assert "no lead conversation" in _link(lead, playground, "x1", session="a-persons-own").json()["error"]
    for bad in ("../../x", "", None, 5):
        assert _link(lead, playground, bad).status_code == 409
    assert _link(lead, playground, "b1", session="../conv-old").status_code == 409
    assert "name the lead" in _link(staff, playground, "b1").json()["error"]
    token, _ = token_for(scopes=("read", "run"), label="m1")
    assert "name the lead" in _link(client(token), playground, "b1").json()["error"]
    token, _ = token_for(scopes=("read",), label="m2")
    assert _link(client(token), playground, "b1").status_code == 403
    from rest_framework.test import APIClient

    assert _link(APIClient(), playground, "b1").status_code == 403
    assert PlaygroundAgent.objects.count() == 1


def test_a_leads_that_edited_here_is_offered_and_never_counted_before_it_is_linked(playground, staff):  # noqa: F811
    Instance.objects.filter(pk=playground.pk).update(created=_ago(60))
    lead_for("conv-1", "lead-55")
    inside, beside = f"{playground.worktree_path}/src/a.ts", f"{playground.worktree_path}-other/a.ts"
    _lead_agent("a1", _done(20, output=4, edits=inside))
    _lead_agent("a2", _done(20, edits=beside))  # another worktree whose path starts the same
    _lead_agent("a3", _done(20))  # it only read
    _lead_agent("a4", _done(90, edits=inside))  # before this playground was made
    _lead_agent("a5", _done(20))  # it started the one that edited: the lead started this one
    _lead_agent("a6", _done(19, edits=inside), meta={"parentAgentId": "a5"})
    cf.subagent(LEAD_CWD, "a-persons-own", "x1", _done(20, edits=inside), meta={})
    got = _read(staff, playground)
    assert {a["id"]: a["lead"] for a in got["unlinked"]} == {
        "a1": {"label": "lead-55", "session": "conv-1"}, "a5": {"label": "lead-55", "session": "conv-1"}}
    assert (got["agents"], got["callers"], got["cost"]) == (0, [], {"cost_usd": None, "unknown": 0})
    # Link it, as the page does.
    r = _link(staff, playground, "a1", session="conv-1")
    assert r.status_code == 201 and PlaygroundAgent.objects.get().linked_by == "s"
    got = _read(staff, playground)
    assert [a["id"] for a in got["unlinked"]] == ["a5"] and got["cost"]["cost_usd"] == 4.0
    assert _link(staff, playground, "a5", session="conv-1").status_code == 201
    assert _read(staff, playground)["unlinked"] == [] and _read(staff, playground)["agents"] == 3


def test_one_that_another_playground_counts_is_offered_with_its_name(playground, staff):  # noqa: F811
    """It edited here, but came with a linked one above it: another playground's until it is linked itself."""
    Instance.objects.filter(pk=playground.pk).update(created=_ago(60))
    lead, _ = lead_for("conv-1", "lead-55")
    other = Instance.objects.create(project=playground.project, kind="playground", branch="playground/other",
                                    worktree_path=f"{playground.worktree_path}-other", state="running", checked_at=timezone.now())
    inside = f"{playground.worktree_path}/src/a.ts"
    _lead_agent("a1", _done(30))  # started b1, which started b2, which edited here
    _lead_agent("b1", _done(25), meta={"parentAgentId": "a1"})
    _lead_agent("b2", _done(20, edits=inside), meta={"parentAgentId": "b1"})
    assert _link(lead, other, "b1").status_code == 201
    offered = _read(staff, playground)["unlinked"]
    theirs = {"id": other.pk, "name": "other", "project": playground.project.slug}
    assert [(a["id"], a["playground"]) for a in offered] == [("b2", theirs)]
    assert _read(staff, other)["agents"] == 2
    assert _link(staff, playground, "b2", session="conv-1").status_code == 201  # and linking it moves it
    assert (_read(staff, other)["agents"], _read(staff, playground)["agents"], _read(staff, playground)["unlinked"]) == (1, 1, [])


# --- one's conversation ------------------------------------------------------------------------------------------------


def test_one_is_opened_and_followed(playground, staff):  # noqa: F811
    lead, _ = lead_for()
    _lead_agent("a1", _done(9))
    _lead_agent("a2", _done(9))
    _link(lead, playground, "a1")
    url = f"/api/v1/playgrounds/{playground.pk}/agents"
    r = staff.get(f"{url}/a1/", {"session": "conv-1"}).json()
    assert r["agent"]["description"] == "Do a1" and [e["kind"] for e in r["entries"]] == ["user", "text"]
    more = staff.get(f"{url}/a1/", {"after": r["offset"]}).json()
    assert more["entries"] == [] and more["offset"] == r["offset"]
    assert staff.get(f"{url}/a2/").status_code == 404  # not this playground's to show
    assert staff.get(f"{url}/a1/", {"session": "other"}).status_code == 404
    assert staff.get(f"{url}/a1/", {"after": "x"}).status_code == 400


# --- the wait ----------------------------------------------------------------------------------------------------------


@pytest.fixture
def busy(playground, staff):  # noqa: F811
    """A lead's linked subagent at work in the playground; the lead's client."""
    lead, _ = lead_for("conv-1", "lead-56")
    cf.sessions("conv-1")
    _lead_agent("a1", _working(), finished=False, meta={"description": "Sketch the job page"})
    assert _link(lead, playground, "a1").status_code == 201
    return lead


def _calls(row):
    at = f"/api/v1/projects/{row.project.slug}/instances/{row.pk}"
    return {"chat": (f"/api/v1/playgrounds/{row.pk}/chat/", {"message": "Go on."}),
            "convert": (f"{at}/convert/", {}),
            "discard": (f"{at}/ops/", {"action": "wipe", "confirm": True})}


@pytest.mark.parametrize("what", ["chat", "convert", "discard"])
def test_it_is_waited_for_or_passed_by_whoever_asks(playground, busy, staff, what):  # noqa: F811
    path, body = _calls(playground)[what]
    r = staff.post(path, body, format="json")
    assert r.status_code in (400, 409), r.json()
    assert "a subagent is working in this worktree (Sketch the job page, started by lead-56)" in r.json()["error"]
    assert not Run.objects.exists() and not InstanceOp.objects.exists()
    # What the page sends by itself in a chat with little room left is no word on a subagent at work.
    assert staff.post(path, {**body, "little_room": True}, format="json").status_code in (400, 409)
    r = staff.post(path, {**body, "anyway": True}, format="json")
    assert r.status_code == 201, r.json()


@pytest.mark.parametrize("press", ["resume", "subagents/resume"])
def test_a_turns_own_buttons_wait_for_it_as_a_message_does_and_name_what_can_be_done(playground, busy, staff, press):  # noqa: F811
    """Resume, and Ask to resume its subagents (JSW-177): neither has a "go on anyway" on the page, and a message has."""
    turn = _turn(playground, "s1", "Go.")
    cf.conversation(playground.worktree_path, "s1")
    if press == "resume":
        Run.objects.filter(pk=turn.pk).update(status="failed", outcome="limit_stopped")
    cf.subagent(playground.worktree_path, "s1", "own", _done(55).limit(), meta={"description": "Reader"})
    r = staff.post(f"/api/v1/projects/{playground.project.slug}/runs/{turn.pk}/{press}/", {}, format="json")
    assert r.status_code == 400, r.json()
    assert r.json()["error"] == ("a subagent is working in this worktree (Sketch the job page, started by lead-56): wait for it to "
                                 "end, or send the chat a message anyway")
    if press == "resume":  # jsw run resume --anyway
        r = staff.post(f"/api/v1/projects/{playground.project.slug}/runs/{turn.pk}/{press}/", {"anyway": True}, format="json")
        assert r.status_code == 201, r.json()


@pytest.mark.parametrize("what", ["chat", "convert", "discard"])
@pytest.mark.parametrize("how", ["finished", "died", "silent"])
def test_one_that_ended_or_whose_session_died_blocks_nothing(playground, busy, staff, what, how):  # noqa: F811
    if how == "finished":
        _lead_agent("a1", _working().says("Done."))
    elif how == "died":
        cf.sessions()
        _lead_agent("a1", _working(5), finished=False)
    else:  # its session still seems to run
        _lead_agent("a1", _working(90), finished=False)
    got = _read(staff, playground)
    assert (got["working"], got["refusal"]) == (0, "")
    path, body = _calls(playground)[what]
    assert staff.post(path, body, format="json").status_code == 201


def test_one_between_two_linked_ones_is_the_nearests_playgrounds_alone(playground, staff, tmp_path):  # noqa: F811
    lead, _ = lead_for("conv-1", "lead-56")
    cf.sessions("conv-1")
    other = Instance.objects.create(project=playground.project, kind="playground", branch="playground/other", n=8,
                                    worktree_path=str(tmp_path / "wts" / "other"), state="running",
                                    checked_at=timezone.now())
    # top started mid and side, mid started leaf, leaf started tip: top is linked here, mid to the other playground.
    _lead_agent("top", _done(20, output=1))
    _lead_agent("side", _done(19, output=2), meta={"parentAgentId": "top"})
    _lead_agent("mid", _done(18, output=4), meta={"parentAgentId": "top"})
    _lead_agent("leaf", _working(), finished=False, meta={"parentAgentId": "mid", "description": "The leaf"})
    _lead_agent("tip", _done(1, output=8), meta={"parentAgentId": "leaf"})
    assert _link(lead, playground, "top").status_code == 201
    assert _link(lead, other, "mid").status_code == 201
    here, there = _read(staff, playground), _read(staff, other)
    ids = [{a["id"] for c in got["callers"] for b in c["batches"] for a in b["agents"]} for got in (here, there)]
    assert ids == [{"top", "side"}, {"mid", "leaf", "tip"}]
    assert [got["cost"] for got in (here, there)] == [{"cost_usd": 3.0, "unknown": 0}, {"cost_usd": 13.0, "unknown": 0}]
    # The leaf at work holds the other's worktree, not this one's.
    assert (here["working"], here["holding"], here["refusal"]) == (0, [], "")
    assert [a["id"] for a in there["holding"]] == ["leaf"] and "The leaf" in there["refusal"]
    assert playground_agents.refusal(playground) == "" and "The leaf" in playground_agents.refusal(other)
    assert staff.get(f"/api/v1/playgrounds/{playground.pk}/agents/leaf/").status_code == 404


def test_the_chat_and_the_page_say_so(playground, busy, staff):  # noqa: F811
    chat = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()
    assert "a subagent is working" in chat["refusal"] and chat["can_go_on"] is True
    got = _read(staff, playground)
    assert got["holding"] == [{"id": "a1", "description": "Sketch the job page", "lead": "lead-56"}]
    assert got["working"] == 1 and got["refusal"] == chat["refusal"]
    # A turn under way is said first, and nobody goes on beside it.
    _turn(playground, "s1", "Go.", status="running", start=1)
    chat = staff.get(f"/api/v1/playgrounds/{playground.pk}/chat/").json()
    assert chat["refusal"].startswith("turn ") and chat["can_go_on"] is False
    r = staff.post(f"/api/v1/playgrounds/{playground.pk}/chat/", {"message": "x", "anyway": True}, format="json")
    assert r.status_code == 409 and r.json()["error"].startswith("turn ")


def test_a_message_with_pictures_goes_on_too_and_anyway_is_a_yes_or_a_no(playground, busy, staff):  # noqa: F811
    from core.tests.test_playground_chat_images import _image

    url = f"/api/v1/playgrounds/{playground.pk}/chat/"
    assert staff.post(url, {"message": "x", "anyway": "perhaps"}, format="json").status_code == 409
    assert staff.post(url, {"message": "x", "anyway": True, "little_room": "perhaps"}, format="json").status_code == 409
    form = {"message": "Like this.", "images": [_image()]}
    assert staff.post(url, form, format="multipart").status_code == 409
    little = staff.post(url, {"message": "Like this.", "images": [_image()], "little_room": "true"}, format="multipart")
    assert little.status_code == 409 and "a subagent is working" in little.json()["error"]
    assert staff.post(url, {"message": "Like this.", "images": [_image()], "anyway": "true"}, format="multipart").status_code == 201


def test_a_conversions_continue_waits_too(playground, busy):  # noqa: F811
    run = Run.objects.create(project=playground.project, kind="convert", instance=playground, status="done", session_id="s9",
                             checkout_path=playground.worktree_path, finished=timezone.now())
    cf.conversation(playground.worktree_path, "s9")
    with pytest.raises(RunRefused, match="a subagent is working"):
        queue_revision(run, by="s", note="Go on.")
    with pytest.raises(RunRefused, match="a subagent is working"):
        queue_revision(run, by="s", note="Go on.", little_room=True)
    assert queue_revision(run, by="s", note="Go on.", anyway=True).revises_id == run.pk


# --- after Convert, and their copies -----------------------------------------------------------------------------------


def test_after_convert_they_stay_with_the_row_read_only(playground, staff):  # noqa: F811
    lead, _ = lead_for()
    _lead_agent("a1", _done(9, output=3, edits=f"{playground.worktree_path}/a"))
    _lead_agent("a2", _done(9, edits=f"{playground.worktree_path}/b"))
    _link(lead, playground, "a1")
    Instance.objects.filter(pk=playground.pk).update(kind="issue", issue_key="APP-9", branch="feature/APP-9-x")
    got = _read(staff, playground)
    assert got["agents"] == 1 and got["cost"]["cost_usd"] == 3.0
    assert got["unlinked"] == []  # nothing more is offered
    refused = _link(lead, playground, "a2")
    assert refused.status_code == 409 and "converted to an issue" in refused.json()["error"]
    listed = staff.get(f"/api/v1/projects/{playground.project.slug}/instances/").json()
    assert next(i for i in listed["instances"] if i["id"] == playground.pk)["linked_agents"] == 1
    # An issue's row that never was one has none to read.
    plain = Instance.objects.create(project=playground.project, kind="issue", issue_key="APP-1", branch="feature/APP-1-x",
                                    worktree_path="/nowhere", state="absent", checked_at=timezone.now())
    assert staff.get(f"/api/v1/playgrounds/{plain.pk}/agents/").status_code == 404


def test_the_sync_keeps_their_files_and_a_linked_one_outlives_even_those(playground, staff):  # noqa: F811
    import shutil

    lead, _ = lead_for()
    _turn(playground, "s1", "Go.", cost=1.0)
    chats = cf.subagent(playground.worktree_path, "s1", "c1", _done(59, output=2), meta={})
    _lead_agent("a1", _done(9, output=3))
    others = _lead_agent("a2", _done(9))
    _link(lead, playground, "a1")
    sync_project_conversations(playground.project)
    kept = subagents.kept_folder(playground.project, "conv-1")
    assert sorted(p.name for p in kept.iterdir()) == ["agent-a1.jsonl", "agent-a1.meta.json"]  # the linked one's alone
    before = _read(staff, playground)
    shutil.rmtree(chats.parents[1]), shutil.rmtree(others.parents[1])
    assert _read(staff, playground) == before
    shutil.rmtree(kept)
    row = next(c for c in _read(staff, playground)["callers"] if c["kind"] == "lead")["batches"][0]["agents"][0]
    assert (row["description"], row["cost_usd"], row["transcript"], row["state"]) == ("Do a1", None, False, "lost")


def test_the_chats_rule():
    """The user's words (the subagents' rule), as the chat is given them."""
    said = " ".join(RULES.format(project="p", worktree="/w", branch="b", urls="u", subagents=SUBAGENTS_SAME).split())
    for words in ("You decide whether to do the work yourself or with subagents (the Agent tool); don't ask.",
                  "They run on your own model: name another only when the person asked for it.",
                  "never let two edit the same files at once.", "Check their work yourself before you reply.",
                  "Start your reply by saying which way you chose, and why, in one line.",
                  "If the person says how to do it, do it that way."):
        assert words in said


def test_the_page_reads_as_json(playground, staff):  # noqa: F811
    """What the page is given: these keys (the frontend's types name them)."""
    got = _read(staff, playground)
    assert set(got) == {"callers", "unlinked", "agents", "chats", "runs", "live", "working", "holding", "refusal", "cost", "context_levels"}
    assert got["context_levels"] == {"warn": 90, "high": 97}
    json.dumps(got)
    assert playground_agents.refusal(playground) == ""
