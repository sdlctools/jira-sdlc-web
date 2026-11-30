"""JSW-56: how a lead starts and hands over — the standing instructions (versioned, the user's), the start line (quoted
byte for byte through a real shell), the handover brief (the live lead's own), the late handover run (a fork of the
lead's conversation), the recap (scripted, every filter, JSON and Markdown), and a fork's transcript counted once."""

import json
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core import agents, conversation_profile, lead_start, recap
from core.models import (AgentSession, Conversation, Event, JiraIssue, JiraStatusChange, LeadHandover, LeadInstructions,
                         ModelPrice, Run)
from core.setup_runs import run_setup
from core.tests.test_agents import admin, client, lead_for, token_for
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

LEAD = "/api/v1/agent/lead/"
INSTRUCTIONS = "/api/v1/agent/lead/instructions/"
HANDOVER = "/api/v1/agent/lead/handover/"
RECAP = "/api/v1/recap/"
ME = "/api/v1/agent/me/"
NASTY = "it's \"quoted\", $HOME and `date` stay literal;\n- a second line\twith a tab \\ and a backslash\n\n- after a blank"


def stub_claude_args(line: str) -> list[str]:
    """The arguments a real shell hands ``claude`` when it runs ``line``: a stand-in prints each, NUL-separated."""
    out = subprocess.run(["bash", "-c", "claude() { printf '%s\\0' \"$@\"; }; " + line],
                         capture_output=True, check=True).stdout
    return [part.decode("utf-8") for part in out.split(b"\0")[:-1]]


def transcript(folder: Path, session_id: str, turns: list[tuple[str, str]], *, cwd: str = "/work",
               model: str = "claude-opus-5-5", extra: list[dict] | None = None, prefix: str = "") -> Path:
    """A Claude Code transcript file: ``turns`` as (role, text), each assistant turn with its usage and message id."""
    rows = list(extra or [])
    for i, (role, text) in enumerate(turns):
        at = f"2026-11-29T10:{i:02d}:00.000Z"
        if role == "user":
            rows.append({"type": "user", "uuid": f"{prefix}u{i}", "sessionId": session_id, "timestamp": at, "cwd": cwd,
                         "message": {"role": "user", "content": text}})
        else:
            rows.append({"type": "assistant", "uuid": f"{prefix}a{i}", "sessionId": session_id, "timestamp": at, "cwd": cwd,
                         "message": {"id": f"{prefix}msg{i}", "model": model, "role": "assistant",
                                     "content": [{"type": "text", "text": text}],
                                     "usage": {"input_tokens": 10, "output_tokens": 100, "cache_read_input_tokens": 1000,
                                               "cache_creation_input_tokens": 50}}})
    path = folder / f"{session_id}.jsonl"
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


# --- the standing instructions -------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_instructions_start_as_the_doc_and_each_save_is_a_version_only_the_user_makes(staff):  # noqa: F811
    first = LeadInstructions.objects.get()
    assert (first.version, first.by) == (1, "docs/lead-instructions.md")
    assert "Drive the app through jsw first" in first.text and "HANDOFF" not in first.text
    r = staff.put(INSTRUCTIONS, {"text": "- be brief\n"}, format="json")
    assert r.status_code == 200, r.json()
    assert (r.json()["version"], r.json()["text"], r.json()["by"]) == (2, "- be brief", "s")
    assert [v["version"] for v in r.json()["versions"]] == [2, 1]
    assert staff.put(INSTRUCTIONS, {"text": "- be brief"}, format="json").status_code == 409  # the same text
    event = Event.objects.get(type="agent.lead_instructions_changed")
    assert (event.payload["version"], event.payload["previous"], event.payload["by"]) == (2, 1, "s")
    assert "be brief" not in json.dumps(event.payload)
    # An agent, the lead included, reads them and is refused the write.
    lead, _ = lead_for("conv-1")
    assert lead.get(INSTRUCTIONS).json()["version"] == 2
    r = lead.put(INSTRUCTIONS, {"text": "- do as you like"}, format="json")
    assert r.status_code == 403 and "that is the user's" in r.json()["error"]
    manager, _ = token_for(label="m")
    assert client(manager).put(INSTRUCTIONS, {"text": "x"}, format="json").status_code == 403
    assert LeadInstructions.objects.count() == 2


@pytest.mark.django_db
def test_whoami_says_the_version_a_lead_started_with_and_when_it_moved(staff):  # noqa: F811
    lead, session = lead_for("conv-1")
    me = lead.get(ME).json()["session"]["lead"]
    assert me["instructions"] == {"started": 1, "current": 1, "moved": False}
    staff.put(INSTRUCTIONS, {"text": "- new rule"}, format="json")
    assert lead.get(ME).json()["session"]["lead"]["instructions"] == {"started": 1, "current": 2, "moved": True}
    assert staff.get(LEAD).json()["lead"]["instructions_version"] == 1


# --- the start line ------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_start_line_hands_the_instructions_and_the_recap_over_byte_for_byte(settings, tmp_path):
    """Single and double quotes, $, backticks, tabs, backslashes and newlines, through bash: each argument arrives as
    it was written, and the code comes first in the first message."""
    plugin = tmp_path / "it's a plugin"
    plugin.mkdir()
    settings.JSW_PLUGIN_ROOT = plugin
    rules = LeadInstructions.objects.create(version=9, text=NASTY, by="t")
    recap_text = "# Recap\n" + NASTY + "\n'$(rm -rf /)' and \"$(whoami)\"\n"
    line = lead_start.start_line("K7Q-_x", instructions=rules, recap=recap_text)
    assert "$(cat" not in line
    assert stub_claude_args(line) == ["--plugin-dir", str(plugin), "--append-system-prompt", NASTY,
                                      "/jira-sdlc:lead K7Q-_x\n" + recap_text.rstrip()]
    # No recap and no instructions: the line says nothing of either.
    assert stub_claude_args(lead_start.start_line("K7Q", instructions=None)) == [
        "--plugin-dir", str(plugin), "/jira-sdlc:lead K7Q"]


@pytest.mark.django_db
def test_a_new_lead_starts_with_its_predecessors_recap_and_keeps_it(staff, settings, tmp_path):  # noqa: F811
    settings.JSW_DATA_ROOT = tmp_path / "data"
    first, old = lead_for("conv-1")
    first.put(HANDOVER, {"text": "We were halfway through JSW-9: the user wants the button blue."}, format="json")
    r = staff.post(LEAD, {}, format="json")
    assert r.status_code == 201, r.json()
    new = AgentSession.objects.get(pk=r.json()["session"]["id"])
    assert (new.recap_of_id, new.instructions.version) == (old.pk, 1)
    assert "## Handover" in new.start_recap and "the button blue" in new.start_recap
    args = stub_claude_args(r.json()["command"])
    assert args[-1].startswith(f"/jira-sdlc:lead {r.json()['code']}\n# Recap: lead-1 for s")
    assert args[args.index("--append-system-prompt") + 1] == LeadInstructions.objects.get().text
    created = Event.objects.filter(type="agent.session_created").order_by("-id").first()
    assert (created.payload["instructions"], created.payload["recap_of"]) == (1, "lead-1")
    # The predecessor is the live lead when the code is made, else the latest that started.
    agents.revoke(old, by="s")
    assert lead_start.predecessor().pk == old.pk
    detail = staff.get(f"{LEAD}{new.pk}/").json()
    assert detail["start_recap_text"] == new.start_recap and detail["start_recap"]["of"]["label"] == "lead-1"


# --- the handover brief --------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_only_the_live_lead_writes_its_handover_and_each_write_is_a_version(staff):  # noqa: F811
    lead, session = lead_for("conv-1")
    r = lead.put(HANDOVER, {"text": "  first brief  \n"}, format="json")
    assert r.status_code == 200, r.json()
    assert (r.json()["handover"]["version"], r.json()["handover"]["text"], r.json()["handover"]["how"]) == (
        1, "first brief", "lead")
    assert lead.put(HANDOVER, {"text": "second brief"}, format="json").json()["handover"]["version"] == 2
    assert [h.text for h in session.handovers.order_by("version")] == ["first brief", "second brief"]
    assert lead.get(ME).json()["session"]["lead"]["handover"]["version"] == 2
    events = Event.objects.filter(type="agent.handover_written").order_by("id")
    assert [(e.payload["version"], e.payload["how"], e.payload["by"]) for e in events] == [
        (1, "lead", "lead-1 for s"), (2, "lead", "lead-1 for s")]
    # The user's session, a manager and nobody are refused; so is an empty brief.
    assert staff.put(HANDOVER, {"text": "x"}, format="json").status_code == 403
    manager, _ = token_for(label="m")
    r = client(manager).put(HANDOVER, {"text": "x"}, format="json")
    assert r.status_code == 403 and "the lead conversation's" in r.json()["error"]
    assert APIClient().put(HANDOVER, {"text": "x"}, format="json").status_code == 403
    assert lead.put(HANDOVER, {"text": "   "}, format="json").status_code == 400
    # Handed over: its token is no longer the lead's.
    agents.exchange(agents.create_lead({}, user=admin())[1], "conv-2")
    assert lead.put(HANDOVER, {"text": "late"}, format="json").status_code == 401
    assert LeadHandover.objects.count() == 2


# --- the recap -----------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_recap_gathers_a_leads_window_from_the_apps_records(project, staff, settings, tmp_path, monkeypatch):  # noqa: F811
    settings.JSW_DATA_ROOT = tmp_path / "data"
    monkeypatch.setenv("JSW_CLAUDE_PROJECTS_DIR", str(tmp_path / "claude-projects"))
    lead, session = lead_for("conv-1")
    transcript(tmp_path / "claude-projects" / "-work", "conv-1", [("user", "make the button blue"), ("assistant", "On it."),
                                                         ("user", "and the header too")],
               extra=[{"type": "user", "isCompactSummary": True, "timestamp": "2026-11-29T09:00:00Z",
                       "message": {"role": "user", "content": "Summary: we planned JSW-9."}}])
    # Its writes are recorded as its own: a backlog item, a run, a Jira move.
    lead.post("/api/v1/projects/app/backlog/items/", {"title": "Blue button"}, format="json")
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-9", requested_by="lead-1 for s",
                             status="done", finished=timezone.now(), report="Implemented it.\nhttps://github.com/o/r/pull/5",
                             prs=[{"url": "https://github.com/o/r/pull/5", "slug": "o/r", "number": 5}])
    issue = JiraIssue.objects.create(project=project, key="APP-9", summary="Blue button")
    JiraStatusChange.objects.create(issue=issue, at=timezone.now().isoformat(), from_status="To Do",
                                    to_status="In Progress")
    r = lead.get(RECAP, {"session": "lead-1"})
    assert r.status_code == 200, r.json()
    got = r.json()
    assert got["window"]["session"]["label"] == "lead-1" and got["window"]["conversation"] == "conv-1"
    assert got["handover"] == {"state": "missing", "reason": "lead-1 is live and hasn't written a handover yet"}
    mine = [e for e in got["events"] if e["mine"]]
    assert any(e["type"] == "backlog_item.added" for e in mine) and got["by"]["lead-1 for s"] >= 1
    assert [x["id"] for x in got["runs"]] == [run.pk] and got["prs"]["listed"][0]["url"].endswith("/pull/5")
    assert [(j["key"], j["to"]) for j in got["jira"]] == [("APP-9", "In Progress")]
    assert [t["text"] for t in got["transcript"]["turns"]] == ["make the button blue", "On it.", "and the header too"]
    assert got["transcript"]["compaction"]["text"] == "Summary: we planned JSW-9."
    assert any("app" in gap for gap in got["gaps"])  # the project's checkout isn't a git repo: said, never zero
    md = lead.get(RECAP, {"session": "lead-1", "as": "markdown"}).json()["markdown"]
    assert md.startswith("# Recap: lead-1 for s (lead, live)")
    assert "**Missing**: lead-1 is live and hasn't written a handover yet" in md
    assert md.index("## Handover") < md.index("## Runs") < md.index("## The conversation's last turns")
    # With a brief: present, and what came after it marked.
    lead.put(HANDOVER, {"text": "The user wants blue."}, format="json")
    later = Run.objects.create(project=project, kind="reviewer", issue_key="APP-9", requested_by="s")
    Run.objects.filter(pk=later.pk).update(created=timezone.now() + timedelta(seconds=5))  # past the brief's slack
    got = lead.get(RECAP, {"session": str(session.pk)}).json()
    assert got["handover"]["state"] == "present" and got["handover"]["text"] == "The user wants blue."
    assert got["after_handover"]["runs"] == 1 and got["runs"][-1]["after_handover"] is True
    # Ended without one: the reason says how.
    agents.exchange(agents.create_lead({}, user=admin())[1], "conv-2")
    LeadHandover.objects.all().delete()
    got = staff.get(RECAP, {"session": "lead-1"}).json()
    assert got["handover"]["reason"] == "lead-1 ended without a handover (handed over to lead-2)"


@pytest.mark.django_db
def test_the_recap_answers_each_filter_and_refuses_what_it_cant_read(project, staff, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("JSW_CLAUDE_PROJECTS_DIR", str(tmp_path / "claude-projects"))
    old = Run.objects.create(project=project, kind="executor", issue_key="APP-1", requested_by="s", status="done")
    Run.objects.filter(pk=old.pk).update(created=timezone.now() - timedelta(days=3),
                                         finished=timezone.now() - timedelta(days=3))
    fresh = Run.objects.create(project=project, kind="reviewer", issue_key="APP-2", requested_by="s", status="done",
                               finished=timezone.now())
    live = Run.objects.create(project=project, kind="executor", issue_key="APP-3", requested_by="s", status="running")
    Run.objects.filter(pk=live.pk).update(created=timezone.now() - timedelta(days=5))
    ids = lambda r: [x["id"] for x in r.json()["runs"]]  # noqa: E731
    r = staff.get(RECAP)  # no window: the last 24 hours, and what is live now
    assert r.json()["window"]["default"] is True and ids(r) == [live.pk, fresh.pk] and r.json()["live"] == [live.pk]
    since = (timezone.now() - timedelta(days=4)).isoformat()
    assert ids(staff.get(RECAP, {"since": since})) == [live.pk, old.pk, fresh.pk]
    assert ids(staff.get(RECAP, {"issue": "APP-1"})) == [old.pk]  # an issue: all its time
    assert ids(staff.get(RECAP, {"project": "app", "since": since})) == [live.pk, old.pk, fresh.pk]
    transcript(tmp_path / "claude-projects" / "-work", "conv-z", [("user", "hello")])
    r = staff.get(RECAP, {"conversation": "conv-z"})
    assert r.status_code == 200 and r.json()["transcript"]["turns"][0]["text"] == "hello"
    for params, status in (({"session": "nobody"}, 404), ({"conversation": "conv-none"}, 404),
                           ({"project": "nope"}, 404), ({"since": "yesterday"}, 400), ({"as": "xml"}, 400)):
        r = staff.get(RECAP, params)
        assert r.status_code == status, (params, r.json())
    # Read scope: anyone the front door lets in (here, loopback with no session).
    assert APIClient().get(RECAP).status_code == 200


@pytest.mark.django_db
def test_the_lines_recap_is_capped_cutting_turns_first_and_never_the_handover(project, staff, settings, tmp_path,  # noqa: F811
                                                                              monkeypatch):
    settings.JSW_DATA_ROOT = tmp_path / "data"
    monkeypatch.setenv("JSW_CLAUDE_PROJECTS_DIR", str(tmp_path / "claude-projects"))
    lead, session = lead_for("conv-1")
    transcript(tmp_path / "claude-projects" / "-work", "conv-1", [("user", "x" * 1900)] * 12)
    brief = "THE BRIEF " + "b" * 3000
    lead.put(HANDOVER, {"text": brief}, format="json")
    text, cut = recap.for_line(session, limit=8_000)
    assert len(text.encode()) <= 8_000 and brief in text and cut
    assert f"jsw recap --session {session.pk}" in text
    whole, none = recap.for_line(session)
    assert none == "" and whole.count("x" * 1900) == 12
    # A brief bigger than the whole limit is clipped, and the line says so.
    text, cut = recap.for_line(session, limit=1_500)
    assert len(text.encode()) <= 1_500 and "handover clipped" in cut


# --- the late handover ---------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_late_handover_forks_the_leads_conversation_and_stores_its_final_message(project, staff, fake_claude,  # noqa: F811
                                                                                   settings, tmp_path, monkeypatch):
    monkeypatch.setenv("JSW_CLAUDE_PROJECTS_DIR", str(tmp_path / "claude-projects"))
    monkeypatch.setenv("FAKE_RESULT", "The brief: the user wants blue; next, the header.")
    _, old = lead_for("conv-1")
    cwd = Path(project.repo_path)
    file = transcript(tmp_path / "claude-projects" / "-app", "conv-1", [("user", "go"), ("assistant", "ok")], cwd=str(cwd))
    before = file.read_bytes()
    Conversation.objects.create(project=project, provider="claude-code", session_id="conv-1", source_path=str(file),
                                models_used=["claude-opus-5-5"], last_turn_tokens=200_000, first_ts="2026-11-29T10:00")
    ModelPrice.objects.update_or_create(model="claude-opus-5-5", defaults={
        "input": 5, "cache_read": 0.5, "cache_write_5m": 6.25, "cache_write_1h": 10, "output": 25})
    agents.exchange(agents.create_lead({}, user=admin())[1], "conv-2")  # it ended without a handover
    view = staff.get(LEAD).json()
    assert (view["predecessor"]["label"], view["predecessor"]["handover"]) == ("lead-2", False)
    estimate = staff.get(f"{LEAD}{old.pk}/handover-run/").json()
    assert (estimate["available"], estimate["model"], estimate["context"], estimate["cwd"]) == (
        True, "claude-opus-5-5", 200_000, str(cwd))
    assert estimate["cost_usd"] == pytest.approx(200_000 * 10 / 1e6 + 3_000 * 25 / 1e6)
    lead2 = client(agents.exchange(agents.create({"role": "manager", "label": "mm"}, user=admin())[1])[1])
    assert lead2.post(f"{LEAD}{old.pk}/handover-run/", format="json").status_code == 403  # the user's
    r = staff.post(f"{LEAD}{old.pk}/handover-run/", format="json")
    assert r.status_code == 201, r.json()
    run = Run.objects.get(pk=r.json()["run"]["id"])
    assert (run.kind, run.lead_id, run.checkout_path, run.model) == ("handover", old.pk, str(cwd), "claude-opus-5-5")
    assert staff.post(f"{LEAD}{old.pk}/handover-run/", format="json").status_code == 409  # one under way
    assert run_setup(run.pk)["status"] == "done"
    called = json.loads(fake_claude.read_text())
    argv = called["argv"]
    run.refresh_from_db()
    assert argv[argv.index("--resume") + 1] == "conv-1" and "--fork-session" in argv
    assert argv[argv.index("--session-id") + 1] == run.session_id != "conv-1"
    assert called["stdin"] == "/jira-sdlc:handover mode=late\n" and called["cwd"] == str(cwd)
    assert "Bash" in argv[argv.index("--disallowedTools"):argv.index("--mcp-config")]
    assert argv[argv.index("--allowedTools") + 1:] == ["Read", "Grep", "Glob"]
    brief = old.handovers.get()
    assert (brief.how, brief.run_id, brief.by) == ("late", run.pk, f"run {run.pk}, asked by s")
    assert brief.text.endswith("The brief: the user wants blue; next, the header.")
    assert run.outcome == "written" and file.read_bytes() == before  # the old conversation is as it was
    row = next(p for p in staff.get(LEAD).json()["past"] if p["id"] == old.pk)
    assert row["handover"]["how"] == "late" and row["handover_run"]["status"] == "done"
    assert staff.post(f"{LEAD}{old.pk}/handover-run/", format="json").status_code == 409  # it has one now
    written = Event.objects.get(type="agent.handover_written")
    assert (written.payload["how"], written.payload["run"]) == ("late", run.pk)


@pytest.mark.django_db
def test_a_late_handover_of_a_conversation_that_used_several_models_takes_its_last_turns_and_runs_once(  # noqa: F811
        project, staff, tmp_path, monkeypatch):  # noqa: F811
    """Review of run 232: a conversation with more than one model still gets an estimate and a model (its last turn's,
    said in the estimate), and a second run for the same lead is refused under the lead's lock while one is queued."""
    from core.setup_runs import RunRefused, queue_run

    monkeypatch.setenv("JSW_CLAUDE_PROJECTS_DIR", str(tmp_path / "claude-projects"))
    _, old = lead_for("conv-1")
    file = transcript(tmp_path / "claude-projects" / "-app", "conv-1", [("user", "go"), ("assistant", "ok")],
                      cwd=project.repo_path, model="claude-opus-5-5")
    with open(file, "a") as f:  # a later turn on another model: the last one counts
        f.write(json.dumps({"type": "assistant", "uuid": "z", "sessionId": "conv-1", "timestamp": "2026-11-29T11:00:00Z",
                            "message": {"id": "msgz", "model": "claude-fable-5-2", "role": "assistant",
                                        "content": [{"type": "text", "text": "later"}], "usage": {}}}) + "\n")
    Conversation.objects.create(project=project, provider="claude-code", session_id="conv-1", source_path=str(file),
                                models_used=["claude-opus-5-5", "claude-fable-5-2"], last_turn_tokens=100_000,
                                first_ts="2026-11-29T10:00")
    ModelPrice.objects.update_or_create(model="claude-fable-5-2", defaults={
        "input": 15, "cache_read": 1.5, "cache_write_5m": 18.75, "cache_write_1h": 30, "output": 75})
    agents.exchange(agents.create_lead({}, user=admin())[1], "conv-2")
    estimate = staff.get(f"{LEAD}{old.pk}/handover-run/").json()
    assert estimate["model"] == "claude-fable-5-2"
    assert estimate["model_from"] == "the model of its last turn: it used 2 (claude-fable-5-2, claude-opus-5-5)"
    assert estimate["cost_usd"] == pytest.approx(100_000 * 30 / 1e6 + 3_000 * 75 / 1e6)
    r = staff.post(f"{LEAD}{old.pk}/handover-run/", format="json")
    assert r.status_code == 201 and Run.objects.get(pk=r.json()["run"]["id"]).model == "claude-fable-5-2"
    # The second click, past lead_start's own check (as a concurrent one would be): refused under the lead's lock.
    with pytest.raises(RunRefused, match=f"a handover run for {old.label} is queued already"):
        queue_run(project, "handover", by="s", lead=old, checkout=project.repo_path, model="claude-fable-5-2")
    assert Run.objects.filter(kind="handover", lead=old).count() == 1


@pytest.mark.django_db
def test_a_late_handover_is_offered_only_where_the_transcript_is(project, staff, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("JSW_CLAUDE_PROJECTS_DIR", str(tmp_path / "claude-projects"))
    _, old = lead_for("conv-far")
    estimate = staff.get(f"{LEAD}{old.pk}/handover-run/").json()
    assert estimate["available"] is False and "isn't synced on this station" in estimate["reason"]
    r = staff.post(f"{LEAD}{old.pk}/handover-run/", format="json")
    assert r.status_code == 409 and "a hub can't start a run on a station yet" in r.json()["error"]


# --- a fork's transcript --------------------------------------------------------------------------------------------


def test_a_forked_transcript_counts_only_its_own_turns(tmp_path):
    folder = tmp_path / "-work"
    transcript(folder, "parent", [("user", "a"), ("assistant", "b"), ("user", "c"), ("assistant", "d")])
    parent_rows = [json.loads(line) for line in (folder / "parent.jsonl").read_text().splitlines()]
    # The fork: the parent's turns copied (same message ids and uuids, rewritten to the fork's id), then its own.
    copied = [{**r, "sessionId": "fork"} for r in parent_rows]
    own = transcript(tmp_path / "scratch", "own", [("user", "/jira-sdlc:handover"), ("assistant", "the brief")],
                     prefix="f")
    own_rows = [{**json.loads(line), "sessionId": "fork", "timestamp": "2026-11-29T11:00:00.000Z"}
                for line in own.read_text().splitlines()]
    derived = {"type": "derived-from", "v": 1, "sessionId": "fork",
               "sessions": [{"type": "claude_code_session", "id": "parent", "via": "fork"}]}
    queued = {"type": "queue-operation", "operation": "enqueue", "timestamp": "2026-11-29T10:59:00.000Z"}
    fork = folder / "fork.jsonl"
    fork.write_text("".join(json.dumps(r) + "\n" for r in [derived, queued, *copied, *own_rows]))
    records, _ = conversation_profile.profile(fork, project_key="APP")
    assert (records[0]["skill_turns"], records[0]["tokens_out"]) == (1, 100)
    parent, _ = conversation_profile.profile(folder / "parent.jsonl", project_key="APP")
    assert (parent[0]["skill_turns"], parent[0]["tokens_out"]) == (2, 200)  # a transcript that isn't a fork: as before
    # The parent's file gone: the copies are what came before the fork's first queued prompt.
    (folder / "parent.jsonl").unlink()
    records, _ = conversation_profile.profile(fork, project_key="APP")
    assert (records[0]["skill_turns"], records[0]["tokens_out"]) == (1, 100)
