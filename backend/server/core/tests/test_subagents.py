"""What a subagent's files say (``core.subagents``): its figures, its end, its state, its conversation; and nothing made up
where a file is missing, half written or of another shape."""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from core import subagents
from core.subagents import conversation, of_session, session_folders, state_of
from core.tests import claude_files as cf

CWD, S = "/work/lead", "lead-session"
PROJECT = SimpleNamespace(slug="app")


@pytest.fixture(autouse=True)
def scratch(settings, tmp_path):
    settings.JSW_DATA_ROOT = tmp_path / "data"


def _agent(one="a1"):
    return of_session(PROJECT, S, session_folders([S]).get(S))[one]


def _script(minutes_ago=10):
    return cf.Script(timezone.now() - timedelta(minutes=minutes_ago))


def test_its_figures_once_per_message_and_what_it_ran_on():
    s = _script().user("Sketch the page.").says(call=("c1", "Read", {"file_path": "/work/lead/main.ts"}), output=2)
    s.says(call=("c2", "Read", {"file_path": "/x"}), output=5, message=s.records[-1]["message"]["id"])  # the same request's next line, fuller
    s.result("c1").says("Done.", output=3, model="claude-haiku-5-5")
    s.add({"type": "assistant", "message": {"id": "x", "model": "<synthetic>", "content": [], "usage": cf.usage(9)}})
    cf.subagent(CWD, S, "a1", s, meta={"model": "inherit"})
    read = _agent().read
    assert {m: t["output"] for m, t in read.totals.items()} == {cf.MODEL: 5, "claude-haiku-5-5": 3}
    assert (read.model, read.effort) == ("claude-haiku-5-5", "high")  # its own requests', never the meta file's
    assert read.started < read.last and read.idle_s == 0


def test_what_was_said_before_it_started_is_no_part_of_its_time():
    s = _script()
    began = s.at
    s.records.append({"type": "attachment", "timestamp": cf.iso(began - timedelta(hours=9)), "attachment": {"type": "queued_command"}})
    cf.subagent(CWD, S, "a1", s.user("Go.").says("Done."), meta={})
    assert (_agent().read.started - began).total_seconds() < 2


def test_the_time_it_slept_until_a_message_woke_it_is_set_apart():
    s = _script(60).user("Go.").says("Done.").user("One more thing.", after=600).says("Done again.")
    cf.subagent(CWD, S, "a1", s, meta={})
    assert _agent().read.idle_s == pytest.approx(600)


def test_a_fork_starts_after_its_callers_conversation():
    """A fork's file begins with a copy of its caller's: those requests are the caller's, counted there."""
    s = _script(30).user("The caller's.").says(call=("e1", "Edit", {"file_path": "/work/wt/a.py"}), output=100).result("e1")
    s.says(call=("t-a1", "Agent", {"prompt": "x"}), output=100).result("t-a1", "Fork started: that fork is you.").says("Done.", output=7)
    cf.subagent(CWD, S, "a1", s, meta={"isFork": True})
    agent = _agent()
    assert agent.read.totals[cf.MODEL]["output"] == 7 and agent.read.edited == frozenset()
    assert [e["kind"] for e in conversation(agent)["entries"]] == ["tool_result", "text"]


@pytest.mark.parametrize("finish,finished,alive,state", [
    (lambda s: s.says("Done."), True, True, "finished"),
    (lambda s: s.says("Done."), True, False, "finished"),
    # Its words are an end, but Claude Code hasn't called it one: it may wait on subagents of its own.
    (lambda s: s.says("Waiting for the two."), False, True, "working"),
    (lambda s: s.says("Done."), False, False, "finished"),
    (lambda s: s.says(call=("h", "SubagentHandback", {"message": "It works."})).result("h"), True, None, "finished"),
    (lambda s: s.says(call=("c", "Bash", {"command": "make"})), False, True, "working"),
    (lambda s: s.says(call=("c", "Bash", {"command": "make"})), False, None, "working"),
    (lambda s: s.says(call=("c", "Bash", {"command": "make"})), False, False, "lost"),
    (lambda s: s.says("API Error: You've hit your 5-hour limit", isApiErrorMessage=True), True, True, "failed"),
    (lambda s: s.says(call=("c", "Bash", {})).result("c", "stopped").user("[Request interrupted by user for tool use]"), False, True, "stopped"),
])
def test_its_state(finish, finished, alive, state):
    cf.subagent(CWD, S, "a1", finish(_script(10).user("Go.")), meta={}, finished=finished)
    assert state_of(_agent(), alive) == state


def test_a_silent_one_is_lost_even_when_its_session_seems_to_live():
    cf.subagent(CWD, S, "a1", _script(90).user("Go.").says(call=("c", "Bash", {})), meta={}, finished=False)
    assert state_of(_agent(), True) == "lost"
    cf.subagent(CWD, S, "a1", _script(40).user("Go.").says(call=("c", "Bash", {})), meta={}, finished=False)
    assert (state_of(_agent(), True), state_of(_agent(), None)) == ("working", "lost")


def test_the_sessions_running_now():
    assert subagents.live_sessions() is None  # no such list: it can't be told
    cf.sessions(S)
    assert subagents.live_sessions() == {S}


def test_missing_and_half_written_files_are_unknown_never_zero():
    path = cf.subagent(CWD, S, "a1", _script(1).user("Go.").says(call=("c", "Bash", {}), output=4), meta=None,
                       tail='{"type":"assistant","message":{"id":"half')
    row = subagents.payload(_agent(), state_of(_agent(), True), {})
    assert (row["state"], row["description"], row["type"], row["cost_usd"]) == ("working", "", "", None)
    (path.parent / "agent-a2.meta.json").write_text('{"description": "Only a meta file", "finished": true}')
    (path.parent / "agent-a3.meta.json").write_text('{"descri')
    (path.parent / "agent-a3.jsonl").write_text('[1]\nnot json\n{"type":"assistant","message":"odd"}\n{"type":"user","message":{}}\n')
    gone = subagents.payload(_agent("a2"), state_of(_agent("a2"), None), {cf.MODEL: cf.PRICES})
    assert (gone["description"], gone["state"], gone["started"], gone["cost_usd"], gone["model"], gone["transcript"]) == (
        "Only a meta file", "finished", None, None, "", False)
    odd = subagents.payload(_agent("a3"), state_of(_agent("a3"), None), {})
    assert (odd["description"], odd["cost_usd"], odd["started"]) == ("", None, None)


def test_what_it_is_doing_now():
    s = _script(1).user("Go.").says(call=("c1", "Edit", {"file_path": "/work/wt/src/JobPage.tsx", "old_string": "a"}))
    cf.subagent(CWD, S, "a1", s, meta={}, finished=False)
    assert subagents.payload(_agent(), "working", {})["doing"] == {"tool": "Edit", "what": "JobPage.tsx"}
    cf.subagent(CWD, S, "a1", s.says(call=("c2", "Bash", {"command": "yarn  test", "description": "Run the tests"})), meta={}, finished=False)
    assert subagents.payload(_agent(), "working", {})["doing"] == {"tool": "Bash", "what": "Run the tests"}
    assert subagents.payload(_agent(), "finished", {})["doing"] is None


def test_its_conversation_goes_on_from_where_it_was_read():
    s = _script(1).user("Go.").says(call=("c1", "Read", {"file_path": "/x"}))
    path = cf.subagent(CWD, S, "a1", s, meta={}, finished=False)
    first = conversation(_agent())
    assert [(e["kind"], "sidechain" in e) for e in first["entries"]] == [("user", False), ("tool", False)]
    with open(path, "a") as f:
        f.write('{"type":"assistant","mess')  # a line being written
    assert conversation(_agent(), first["offset"]) == {"entries": [], "offset": first["offset"]}
    s.result("c1").says(call=("h", "SubagentHandback", {"message": "All **done**."})).result("h", '{"success":true,"message":"Report delivered to your caller."}')
    cf.subagent(CWD, S, "a1", s, meta={})
    more = conversation(_agent(), first["offset"])["entries"]
    assert [(e["kind"], e.get("text")) for e in more] == [("tool_result", "ok"), ("text", "All **done**.")]  # its report, as its words


def test_the_message_that_led_to_it():
    s = _script(30).user("<command-name>/jira-sdlc:lead</command-name>\n<command-args>go on\nplease</command-args>")
    s.says(call=("t0", "Agent", {})).result("t0").user("draw the pages  as a sketch\n<system-reminder>x</system-reminder>", uuid="ask")
    s.user("<task-notification>done</task-notification>", origin={"kind": "task-notification"}).user("meta", isMeta=True)
    s.says(call=("t1", "Agent", {}))
    s.add({"type": "attachment", "uuid": "queued", "attachment": {"type": "queued_command", "prompt": "and the form", "origin": {"kind": "human"}}})
    s.says(call=("t2", "Agent", {}))
    folder = cf.folder(CWD, S)
    cf.write(folder.with_name(f"{S}.jsonl"), s.records, tail='{"type":"us')
    asked = [subagents.asked_for(folder, t) for t in ("t0", "t1", "t2", "t9")]
    assert [a and a["text"] for a in asked] == ["/jira-sdlc:lead go on please", "draw the pages as a sketch", "and the form", None]
    assert [a["id"] for a in asked[1:3]] == ["ask", "queued"]
    assert subagents.asked_for(cf.folder(CWD, "none"), "t1") is None


def test_an_id_never_leaves_its_folder():
    for bad in ("../x", "a/b", "", ".", "a" * 81, None, 5):
        assert not subagents.valid(bad)
    assert of_session(PROJECT, "../..", None) == {} and session_folders(["../.."]) == {}


def test_kept_copies_answer_once_claude_deleted_its_own():
    path = cf.subagent(CWD, S, "a1", _script().user("Go.").says("Done.", output=6), meta={"extra": 1})
    folder = session_folders([S])[S]
    assert subagents.keep(PROJECT, S, folder) == 2 and subagents.keep(PROJECT, S, folder) == 2
    for file in path.parent.iterdir():
        file.unlink()
    agent = _agent()
    assert agent.read.totals[cf.MODEL]["output"] == 6 and agent.text("description") == "Do a1"
    assert json.loads((subagents.kept_folder(PROJECT, S) / "agent-a1.meta.json").read_text())["extra"] == 1


@pytest.mark.parametrize("written, said", [
    ("Build the **Subagents** tab", "Build the Subagents tab"),
    ("## Title\n> quoted *so* and __so__ and _so_, ~~gone~~", "Title\nquoted so and so and so, gone"),
    ("See [the docs](https://x.y/a_b) and ![a shot](s.png)", "See the docs and a shot"),
    ("Run `git log **` and ``a `b` c``", "Run git log ** and a `b` c"),
    ("```py\nx = a * b * c\n```", "\nx = a * b * c\n"),
    ("**`core/x.py`** holds snake_case_names, 2 * 3 * 4, C# and *args", "core/x.py holds snake_case_names, 2 * 3 * 4, C# and *args"),
    ("- one\n- two", "- one\n- two"), ("", ""),
])
def test_markdown_as_the_words_it_says(written, said):
    assert subagents.plain(written) == said
