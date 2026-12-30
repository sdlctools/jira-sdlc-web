"""A run at its context limit stops there and says what is left (``core.context_limit``, ``core.run_watch``,
``core/context_hook.py``): told by its own heartbeat, a subagent at work, the limit changed while it runs, one that doesn't
listen; and what another round in such a session is told before it starts.

The fake CLI runs the hooks its ``--settings`` name after each of its calls, as Claude Code does, and what they add reaches
it; how much it holds after each call is the test's (``Fake.set``). Its model's window is 1,000 tokens, so a run is told at
900 and is ended at 970."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from django.utils import timezone

from core import backlog, context_hook, context_limit, jobs, playground_chat, resolutions, run_limits, setup_runs
from core.models import Event, ModelPrice, Resolution, Run, RunLimit
from core.run_limits import CONTEXT
from core.setup_runs import RunRefused, command, payload, queue_executor, queue_revision, queue_run, run_setup
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_jobs import agent, end, job_of, proposed_and_run, step
from core.tests.test_playground_chat import playground  # noqa: F401 - fixture
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

REPORT = """The parser reads both forms (3f2a1c0).

Left to do: the export's rows; its header is written, everything is committed. Next: write the rows in export.py.

CONTEXT LIMIT REACHED"""
FAKE = r'''#!PYTHON
import json, os, subprocess, sys, time
argv, stdin = sys.argv[1:], sys.stdin.read()
plan = json.load(open("PLAN"))
seen = open("PLAN.seen", "a")
seen.write(json.dumps({"argv": argv, "stdin": stdin}) + "\n"); seen.close()
def say(event):
    print(json.dumps(event), flush=True)
flag = "--resume" if "--resume" in argv else "--session-id"
session = argv[argv.index(flag) + 1]
settings = argv[argv.index("--settings") + 1]
hooks = (json.loads(settings) if settings.startswith("{") else json.load(open(settings))).get("hooks", {})
say({"type": "system", "subtype": "init", "session_id": session})
told = stdin.startswith("Context limit reached")
def end(text, **more):
    say({"type": "result", "subtype": "success", "is_error": False, "result": text, "total_cost_usd": 0.1, **more})
    sys.exit(1 if more.get("is_error") else 0)
for i, size in enumerate([] if told else plan["sizes"]):
    parent = {"parent_tool_use_id": "t0"} if size < 0 else {}
    say({"type": "assistant", **parent, "message": {"id": f"m{i}", "model": "claude-test", "usage": {"cache_read_input_tokens": abs(size)},
         "content": [{"type": "text", "text": f"Reading step {i}."},
                     {"type": "tool_use", "id": f"t{i}", "name": "Read", "input": plan["reads"][i % len(plan["reads"])]}]}})
    time.sleep(plan["pause"])
    own = size > 0 and (i + 1 == len(plan["sizes"]) or plan["sizes"][i + 1] > 0)  # else the Agent call, which ends after its subagent's
    ended = [True] if own else [False] if size < 0 and plan["sizes"][i + 1] < 0 else [False, True] if size < 0 else []
    for main in ended:
        for hook in [h for group in hooks.get("PostToolUse", []) for h in group["hooks"]]:
            call = {"hook_event_name": "PostToolUse", "tool_name": "Read", **({} if main else {"agent_id": "a1"}),
                    **({"context_window": {"context_window_size": plan["window"]}} if plan["window"] else {})}
            out = subprocess.run(hook["command"], shell=True, input=json.dumps(call), capture_output=True, text=True).stdout
            if "Context limit reached" in out:
                told = True
    if told and plan["obeys"]:
        break
if plan["too_long"]:
    end("Prompt is too long", is_error=True)
if told and plan["obeys"]:
    say({"type": "assistant", "message": {"id": "mn", "model": "claude-test", "content": [{"type": "text", "text": plan["note"]}]}})
    end(plan["note"])
say({"type": "assistant", "message": {"id": "mz", "model": "claude-test", "usage": {"cache_read_input_tokens": 50}, "content": [{"type": "text", "text": "x"}]}} if not plan["sizes"] else {"type": "system"})
end(plan["result"])
'''


class Fake:
    def __init__(self, folder: Path):
        self.path = folder / "plan.json"
        self.set()

    def set(self, sizes=(500,), *, obeys=True, note=REPORT, result="SURVEY NOT WRITTEN: a fake run", too_long=False, pause=0.3, window=0,
            reads=({"file_path": "export.py"},)):
        self.path.write_text(json.dumps({"sizes": list(sizes), "obeys": obeys, "note": note, "result": result,
                                         "too_long": too_long, "pause": pause, "window": window, "reads": list(reads)}))

    @property
    def calls(self) -> list[dict]:
        return [json.loads(line) for line in Path(f"{self.path}.seen").read_text().splitlines()]


@pytest.fixture
def fake(tmp_path, fake_claude, monkeypatch, project):  # noqa: F811
    script, found = tmp_path / "claude", Fake(tmp_path)
    script.write_text(FAKE.replace("#!PYTHON", "#!" + sys.executable).replace("PLAN", str(found.path)))
    script.chmod(0o755)
    monkeypatch.setattr(setup_runs, "HEARTBEAT_S", 0.1)
    for model in ("claude-test", "opus", "claude-opus-5-6"):  # as its stream names it, and as runs ask for one
        ModelPrice.objects.create(model=model, input=1, cache_read=1, cache_write_5m=1, cache_write_1h=1, output=1,
                                  context_window=1000)
    for name in ("export.py", "parser.py"):
        (Path(project.repo_path) / name).write_text("x = 1\n")
    return found


def _ran(run: Run) -> Run:
    if run.checkout_path:
        (Path(run.checkout_path) / "export.py").write_text("x = 1\n")
    run_setup(run.pk)
    run.refresh_from_db()
    return run


def _limit(project, tokens, kind="survey"):  # noqa: F811
    """A limit below what the settings take: these conversations are small."""
    RunLimit.objects.filter(project=project, kind=kind, what=CONTEXT).delete()
    return RunLimit.objects.create(project=project, kind=kind, what=CONTEXT, tokens=tokens, set_at=timezone.now())


def _types(run) -> list[str]:
    return [t.removeprefix("setup_") for t in Event.objects.filter(subject_type="Run", subject_id=run.pk).order_by("id")
            .values_list("type", flat=True) if not t.endswith("run.activity")]


# --- told by its own heartbeat -------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_run_at_its_limit_is_told_once_stops_and_reads_as_that(project, fake):  # noqa: F811
    fake.set([500, 905, 910, 915, 920])
    run = _ran(queue_run(project, "survey", by="s"))
    assert (run.status, run.outcome, run.exit_code) == ("failed", "context_limit", 0)
    assert run.error.startswith("reached its context limit (9") and run.error.endswith("its report says what is left to do")
    assert run.report.startswith("The parser reads both forms") and "Next: write the rows" in run.report
    assert "CONTEXT LIMIT REACHED" not in run.report
    assert (run.context_stop["limit"], run.context_stop["by"]) == (900, "run") and run.context_stop["context"] >= 905
    assert _types(run) == ["run.queued", "run.started", "run.context_high", "run.context_limit", "run.finished"]
    assert Event.objects.get(type="setup_run.context_limit").payload["limit"] == 900
    assert Event.objects.get(type="setup_run.finished").payload["outcome"] == "context_limit"
    assert payload(run)["room"]["state"] == "none" and payload(run)["context_stop"] == run.context_stop
    assert run.prs == [] and run.marker == ""  # nothing of it is delivered or read as finished work


@pytest.mark.django_db
def test_it_is_told_at_its_start_and_the_computers_own_compaction_is_off(project, fake):  # noqa: F811
    run = queue_run(project, "survey", by="s")
    Run.objects.filter(pk=run.pk).update(model="claude-test")  # one whose window is known beforehand
    run = _ran(run)
    argv = fake.calls[0]["argv"]
    said = argv[argv.index("--append-system-prompt") + 1]
    assert said == context_limit.at_start(run) and "a limit of 900 tokens" in said and "There is no time limit" in said
    assert json.loads(argv[argv.index("--settings") + 1])["autoCompactEnabled"] is False
    again = _ran(queue_revision(run, by="s", note="More."))
    argv = fake.calls[1]["argv"]
    assert "--append-system-prompt" not in argv  # it would be ignored: the session keeps the one it began with
    assert fake.calls[1]["stdin"].startswith(context_limit.at_start(again))
    brief = Run(project=project, kind="handover", session_id="s")  # it writes a nearly full conversation's brief
    assert context_limit.at_start(brief) == "" and setup_runs.run_settings(brief) == {"autoCompactEnabled": False}


@pytest.mark.django_db
def test_one_that_never_listens_is_ended_before_its_window_is_full(project, fake):  # noqa: F811
    fake.set([500, 905, 930, 975, 990, 995, 999, 999, 999], obeys=False)
    run = _ran(queue_run(project, "survey", by="s"))
    assert (run.status, run.outcome) == ("failed", "context_limit") and 970 <= run.usage["context"] < 1000
    assert "was ended before it reported" in run.error and run.context_stop["by"] == "app"
    assert run.report.startswith("Reading step ")  # the last thing it said


@pytest.mark.django_db
@pytest.mark.parametrize("why, plan, by, report", [
    ("claude refused the prompt", {"sizes": [500], "too_long": True}, "app", "Reading step 0."),
    ("it was told and ended without the line", {"sizes": [500, 905, 910, 910], "note": "I stopped reading."}, "run",
     "I stopped reading."),
])
def test_one_that_ended_there_another_way_reads_the_same(project, fake, why, plan, by, report):  # noqa: F811
    fake.set(**plan)
    run = _ran(queue_run(project, "survey", by="s"))
    assert (run.outcome, run.context_stop["by"], run.report) == ("context_limit", by, report), why


@pytest.mark.django_db
def test_one_told_at_the_very_end_that_finished_its_work_finished(project, fake):  # noqa: F811
    fake.set([500, 905, 910], obeys=False)
    run = _ran(queue_run(project, "survey", by="s"))
    assert (run.status, run.outcome, run.error) == ("done", "not_written", "") and "by" not in run.context_stop
    assert payload(run)["room"]["state"] == "none"  # and another round there has no room


@pytest.mark.django_db
def test_a_small_window_the_app_was_never_told_of_is_known_from_the_first_call(project, fake):  # noqa: F811
    ModelPrice.objects.all().delete()  # no row says it
    fake.set([500, 905, 910, 915, 920], window=1000)
    run = _ran(queue_run(project, "survey", by="s"))
    assert (run.outcome, run.context_stop["limit"], run.activity["window"]) == ("context_limit", 900, 1000)


# --- a subagent at work, and the limit changed while it runs -------------------------------------------------------------


@pytest.mark.django_db
def test_a_subagents_conversation_is_not_the_runs_and_isnt_told(project, fake):  # noqa: F811
    fake.set([500, -950, -980, -999, 520])  # negative: a subagent's own request, and its own call's hook
    run = _ran(queue_run(project, "survey", by="s"))
    assert (run.status, run.outcome, run.context_stop) == ("done", "not_written", {})
    fake.set([905, -100, -100, -100, 906, 907])  # at its limit while its subagent works: told once it goes on itself
    told = _ran(queue_run(project, "survey", by="s"))
    assert told.outcome == "context_limit"
    stream = (setup_runs.run_dir(told) / "stream.jsonl").read_text()
    assert stream.count('"parent_tool_use_id"') == 3  # the subagent finished: its calls were left alone


@pytest.mark.django_db
def test_a_limit_lowered_while_it_runs_tells_it_first_and_a_raised_one_gives_it_room(project, fake, monkeypatch):  # noqa: F811
    from core import run_watch

    real, beats = run_watch.Watch.beat, [0]

    def then(tokens, at):
        def beat(self):
            beats[0] += 1
            if beats[0] == at:
                _limit(project, tokens)
            return real(self)
        monkeypatch.setattr(run_watch.Watch, "beat", beat)

    then(300, 4)
    fake.set([700, 705, 710, 715, 720])
    run = _ran(queue_run(project, "survey", by="s"))
    assert (run.outcome, run.context_stop["limit"], run.context_stop["by"]) == ("context_limit", 300, "run")  # told, not just ended
    beats[0] = 0
    then(850, 2)
    fake.set([200, 350, 400, 450])
    run = _ran(queue_run(project, "survey", by="s"))
    assert (run.status, run.context_stop, run.context_limit) == ("done", {}, 850)


# --- the hook ------------------------------------------------------------------------------------------------------------


def test_the_hook_says_it_once_then_reminds_and_lets_no_subagent_start(tmp_path):
    def hook(event="PostToolUse", **more):
        call = {"hook_event_name": event, "tool_name": "Read", **more}
        done = subprocess.run([sys.executable, "-I", context_hook.__file__, str(tmp_path)], input=json.dumps(call),
                              capture_output=True, text=True, check=True)
        return json.loads(done.stdout)["hookSpecificOutput"] if done.stdout else None

    assert hook() is None and hook("PreToolUse", tool_name="Agent") is None  # not told yet
    (tmp_path / context_hook.ASKED).write_text("Stop — כאן")
    assert hook("PreToolUse", tool_name="Agent") is None  # it doesn't know yet
    assert hook(agent_id="a1") is None  # a subagent's call: another conversation
    assert hook() == {"hookEventName": "PostToolUse", "additionalContext": "Stop — כאן"}
    assert hook() is None
    assert hook("PreToolUse", tool_name="Agent")["permissionDecision"] == "deny"
    said = [context_hook.answer({"hook_event_name": "PostToolUse"}, tmp_path) for _ in range(context_hook.AGAIN)]
    assert [s["additionalContext"] for s in said if s] == [context_hook.REMINDER]
    for junk in ("", "[]", "null", "{"):  # whatever goes wrong, the call goes on
        done = subprocess.run([sys.executable, "-I", context_hook.__file__, str(tmp_path / "gone")], input=junk,
                              capture_output=True, text=True)
        assert (done.returncode, done.stdout) == (0, "")


def test_only_its_own_last_line_says_work_is_left():
    assert context_limit.report_of([{"result": REPORT}, {"result": "A late notice."}]).startswith("The parser")
    assert context_limit.report_of([{"result": "CONTEXT LIMIT REACHED, I think"}]) == ""


# --- another round in such a session --------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_round_with_little_room_says_so_before_it_starts_and_goes_on_only_anyway(project, instance, fake, synced):  # noqa: F811
    fake.set([820], result="PR: https://github.com/o/r/pull/9 (In Review)")  # 91% of 900
    first = _ran(queue_executor(instance, by="s"))
    assert first.status == "done" and payload(first)["room"] == {"context": 820, "limit": 900, "state": "little"}
    with pytest.raises(RunRefused, match="holds 820 of its 900 tokens, so another round has room for 80: start a fresh run"):
        queue_revision(first, by="s", note="Rename the flag.")
    assert Run.objects.count() == 1
    revision = queue_revision(first, by="s", note="Rename the flag.", anyway=True)
    assert revision.revises_id == first.pk
    revision.delete()
    assert queue_revision(first, by="s", note="Rename the flag.", little_room=True).revises_id == first.pk


@pytest.mark.django_db
def test_no_round_starts_at_the_limit_until_it_is_raised(project, staff, fake):  # noqa: F811
    fake.set([500, 905, 910, 915])
    full = _ran(queue_run(project, "survey", by="s"))
    url = f"/api/v1/projects/app/runs/{full.pk}/revise/"
    refused = staff.post(url, {"note": "Go on.", "anyway": True, "little_room": True}, format="json")
    assert refused.status_code == 400 and "is at its context limit" in refused.json()["error"]
    assert "with its report as the note, or raise the limit" in refused.json()["error"]
    _limit(project, 890)
    assert context_limit.room(full)["state"] == "none"
    ModelPrice.objects.all().delete()  # a model whose window is larger
    Run.objects.filter(pk=full.pk).update(activity={**full.activity, "window": 5000})
    _limit(project, 2000)
    full.refresh_from_db()
    assert context_limit.room(full)["state"] == "enough"
    assert staff.post(url, {"note": "Go on."}, format="json").status_code == 201


@pytest.mark.django_db
def test_a_round_stopped_before_it_measured_leaves_its_session_as_full_as_it_was(project, instance):  # noqa: F811
    first = Run.objects.create(project=project, kind="executor", status="done", session_id="s", finished=timezone.now(),
                               usage={"context": 850_000, "context_window": 1_000_000})
    lost = Run.objects.create(project=project, kind="executor", status="failed", session_id="s", finished=timezone.now(), revises=first)
    assert context_limit.room(lost) == {"context": 850_000, "limit": 900_000, "state": "little"}
    unmeasured = Run.objects.create(project=project, kind="executor", status="done", session_id="t", finished=timezone.now())
    assert context_limit.room(unmeasured)["state"] == "enough"  # nothing says otherwise


# --- what waits for the run ----------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_what_waits_for_its_work_hears_that_it_reached_its_limit(project, instance):  # noqa: F811
    def run(**fields):
        return Run.objects.create(project=project, session_id="s", finished=timezone.now(), instance=instance, status="failed",
                                  outcome="context_limit", error="reached its context limit: its report says what is left to do",
                                  **fields)

    assert backlog._outcome([run(kind="assigner", keys_kept_at=timezone.now())])[2] == "reached its context limit: its report says what is left to do"
    resolver = run(kind="executor", note=resolutions.MODE_LINE)
    res = Resolution.objects.create(project=project, instance=instance, issue_key="APP-7", status="resolving",
                                    resolver_run=resolver)
    resolutions.run_ended(resolver)
    res.refresh_from_db()
    assert res.error == f"the resolver run {resolver.pk} reached its context limit: its report says what is left to do"


@pytest.mark.django_db
@pytest.mark.parametrize("drive", ["fresh", "continue"])
def test_a_jobs_step_at_its_limit_stops_the_job_with_that_and_its_retry_is_a_fresh_session(project, fake, drive):  # noqa: F811
    job = job_of(project, drive=drive)
    fake.set([500, 905, 910, 915])
    plan = _ran(step(job, "plan"))
    job.refresh_from_db()
    assert plan.outcome == "context_limit" and job.state == "stopped"
    assert "reached its context limit" in job.stop_reason and "failed" not in job.stop_reason
    jobs.retry(job, by="s")
    again = step(job, "plan")
    assert again.pk != plan.pk and again.revises_id is None
    fake.set([500], result="Proposed.")
    again = _ran(again)
    assert again.outcome != "context_limit" and again.session_id != plan.session_id
    call = fake.calls[-1]
    assert "--resume" not in call["argv"] and "/architecture-review --since 2026-11-01" in call["stdin"]  # the skill again
    assert f"Run {plan.pk} did part of this" in call["stdin"] and "> Left to do: the export's rows" in call["stdin"]
    assert "CONTEXT LIMIT REACHED" not in call["stdin"]
    job.refresh_from_db()
    assert job.session_id == (again.session_id if drive == "continue" else "")  # its next steps go on there


@pytest.mark.django_db
def test_a_continue_jobs_retry_goes_on_in_its_conversation_once_the_limit_is_raised(project, fake):  # noqa: F811
    _limit(project, 600, kind="manager")
    job = job_of(project, drive="continue")
    fake.set([500, 605, 610, 615])
    plan = _ran(step(job, "plan"))
    assert plan.outcome == "context_limit"
    _limit(project, 900, kind="manager")
    job.refresh_from_db()
    jobs.retry(job, by="s")
    fake.set([700], result="Proposed.")
    again = _ran(step(job, "plan"))
    assert again.session_id == plan.session_id and "--resume" in fake.calls[-1]["argv"]
    assert "did part of this" not in fake.calls[-1]["stdin"]  # its own report is in that conversation


@pytest.mark.django_db
def test_an_agents_retry_after_its_limit_has_its_brief_and_what_the_last_one_left(project):  # noqa: F811
    job = proposed_and_run(project)
    node = job.plan[0]
    first = end(jobs.start_agent(job, node["id"], by="m"), "failed", outcome="context_limit", report="Left to do: the rows.",
                error="reached its context limit")
    jobs.run_ended(first)
    job.refresh_from_db()
    assert job.state == "stopped"
    jobs.retry(job, by="s")
    again = agent(job, node["id"])
    assert again.pk != first.pk and again.revises_id is None
    assert again.note.startswith(node["brief"]) and again.note.endswith("> Left to do: the rows.")


# --- a playground's chat ---------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_chat_with_little_room_says_so_and_one_at_its_limit_goes_on_in_a_new_chat(playground, staff, fake):  # noqa: F811
    fake.set([500], result="Done.")
    first = _ran(playground_chat.say(playground, "Build the export.", by="s"))
    rules = fake.calls[0]["argv"][fake.calls[0]["argv"].index("--append-system-prompt") + 1]
    assert "a limit of 900,000 tokens" in rules or context_limit.at_start(first) in rules
    fake.set([820], result="Done.")
    _ran(playground_chat.say(playground, "Sort it.", by="s"))
    assert "The jira-sdlc app runs this session" not in fake.calls[1]["stdin"]  # told once: its rules didn't change
    chat = playground_chat.read(playground)
    assert (chat["resume"]["state"], chat["resume"]["limit"], chat["chats"][0]["limit"]) == ("little", 900, 900)
    with pytest.raises(playground_chat.ChatRefused, match="start a new chat, or go on anyway"):
        playground_chat.say(playground, "Now the footer.", by="s")
    fake.set([830], result="Done.")
    _ran(playground_chat.say(playground, "Now the header.", by="s", little_room=True))
    fake.set([840, 905, 910, 915])
    full = _ran(playground_chat.say(playground, "Now the footer.", by="s", anyway=True))
    assert full.outcome == "context_limit" and "Next: write the rows" in playground_chat.turn_payload(full)["reply"]
    with pytest.raises(playground_chat.ChatRefused, match="at its context limit"):
        playground_chat.say(playground, "Go on.", by="s", anyway=True)
    assert playground_chat.say(playground, "Go on.", by="s", fresh=True).revises_id is None


@pytest.mark.django_db
def test_a_lower_limit_in_a_chat_is_told_with_its_next_message(playground, fake):  # noqa: F811
    fake.set([500], result="Done.")
    _ran(playground_chat.say(playground, "Build it.", by="s"))
    _limit(playground.project, 800, kind="playground")
    _ran(playground_chat.say(playground, "Go on.", by="s"))
    assert "a limit of 800 tokens" in fake.calls[-1]["stdin"]


# --- the settings of every run ---------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_every_kind_of_run_is_started_uncompacted_and_with_the_hook(project, instance, tmp_path):  # noqa: F811
    for kind, _ in Run.KINDS:
        run = Run(pk=5, project=project, kind=kind, session_id="s", instance=instance, model="opus", effort="high",
                  context_limit=run_limits.tokens_for(project, kind))
        found = setup_runs.run_settings(run)
        if kind in ("survey", "executor", "playground"):  # a job of version 2's are a file: test_job_runs
            argv = command(run, tmp_path / "mcp.json")
            assert json.loads(argv[argv.index("--settings") + 1]) == found
        assert found["autoCompactEnabled"] is False, kind
        assert ("hooks" in found) == (kind != "handover"), kind
