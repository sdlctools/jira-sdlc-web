"""The model a playground's chat fixes for its subagents (``core.profiles.subagents_of``, ``core.setup_runs``'s
``subagents_env`` and ``run_settings``): the same as the chat until a message picks a profile, kept from then on."""

import json
import shlex
import subprocess
from datetime import timedelta

import pytest
from django.utils import timezone

from core import playground_chat
from core.models import Run, WorkerProfile
from core.setup_runs import _env, command, payload, prompt, queue_executor, queue_resume, run_dir, run_setup
from core.tests.test_playground_chat import playground  # noqa: F401 - fixture
from core.tests.test_playground_chat_images import _image
from core.tests.test_playground_chats import _called, _never_answered, _post, _ran, _url
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

SAME_RULE = "They run on your own model: name another only when the person asked for it."


@pytest.fixture
def haiku(db):
    return WorkerProfile.objects.create(name="haiku-x", model="claude-haiku-5-5", effort="medium")


@pytest.fixture
def opus(db):
    return WorkerProfile.objects.create(name="opus-x", model="claude-opus-5-6", effort="xhigh")


def _fixed(run) -> tuple:
    run.refresh_from_db()
    return run.subagents_profile, run.subagents_model, run.subagents_effort


def _subagent_env(run) -> dict:
    return {k: v for k, v in _env(run).items() if "SUBAGENT" in k}


def _effort_hooks(argv) -> list:
    """Of the hooks on the Agent tool that a run's settings name, those that write the effort."""
    hooks = json.loads(argv[argv.index("--settings") + 1])["hooks"]["PreToolUse"]
    return [h for h in hooks if "agent_effort.py" in h["hooks"][0]["command"]]


def _rules(argv) -> str:
    return argv[argv.index("--append-system-prompt") + 1]


@pytest.mark.django_db
def test_by_default_they_run_as_the_chat_does(playground, staff, fake_claude):  # noqa: F811
    run = _ran(playground, "Start.")  # as a chat from before the select: nothing recorded
    argv = _called(fake_claude)["argv"]
    assert _fixed(run) == (None, "", "") and _subagent_env(run) == {} and _effort_hooks(argv) == []
    assert SAME_RULE in _rules(argv) and "fixed it" not in _rules(argv)
    chat = staff.get(_url(playground)).json()
    assert (chat["chats"][0]["subagents"], chat["turns"][0]["subagents"]) == (None, None)
    r = _post(staff, playground, "Go on.", subagents="same")
    assert r.status_code == 201 and r.json()["subagents"] is None


@pytest.mark.django_db
def test_fixed_to_a_profile_nothing_else_can_be_chosen(playground, staff, fake_claude, haiku):  # noqa: F811
    r = _post(staff, playground, "Start.", subagents=haiku.pk)
    assert r.status_code == 201, r.json()
    assert (r.json()["model"], r.json()["subagents"]["model"], r.json()["subagents"]["profile"]["name"]) == (
        "opus", "claude-haiku-5-5", "haiku-x")
    run = Run.objects.get(pk=r.json()["id"])
    assert _subagent_env(run) == {
        "CLAUDE_CODE_SUBAGENT_MODEL": "claude-haiku-5-5", "CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1",
        "CLAUDE_CODE_SUBAGENT_EFFORT": "medium", "CLAUDE_CODE_FORK_SUBAGENT": "0"}
    run_setup(run.pk)
    argv = _called(fake_claude)["argv"]
    assert argv[argv.index("--model") + 1] == "opus"  # the chat's own is its own
    assert SAME_RULE not in _rules(argv)
    assert "They run on claude-haiku-5-5 at medium effort: the person fixed it for this chat" in _rules(argv)
    # The effort: the hook its settings name, run as Claude Code runs it.
    hooks = _effort_hooks(argv)
    assert [h["matcher"] for h in hooks] == ["Agent"]
    call = json.dumps({"tool_name": "Agent", "tool_input": {"prompt": "Go.", "description": "d", "effort": "max"}})
    done = subprocess.run(hooks[0]["hooks"][0]["command"], shell=True, input=call, capture_output=True, text=True, check=True)
    assert json.loads(done.stdout)["hookSpecificOutput"] == {
        "hookEventName": "PreToolUse", "updatedInput": {"prompt": "Go.", "description": "d", "effort": "medium"}}


@pytest.mark.django_db
def test_a_profile_with_no_effort_leaves_the_clis_own(playground, fake_claude, tmp_path):  # noqa: F811
    plain = WorkerProfile.objects.create(name="plain", model="opus")
    run = playground_chat.say(playground, "Start.", by="s", subagents=plain)
    assert "CLAUDE_CODE_SUBAGENT_EFFORT" not in _env(run)
    assert "They run on opus: the person fixed it" in playground_chat.rules(run)
    argv = command(run, tmp_path / "mcp.json")
    hook = shlex.split(json.loads(argv[argv.index("--settings") + 1])["hooks"]["PreToolUse"][0]["hooks"][0]["command"])
    say = lambda text: subprocess.run(hook, input=text, capture_output=True, text=True, check=True).stdout  # noqa: E731
    assert json.loads(say('{"tool_input": {"prompt": "Go.", "effort": "max"}}'))["hookSpecificOutput"]["updatedInput"] == {
        "prompt": "Go."}
    assert say("not json") == say("[]") == say('{"tool_input": "odd"}') == ""  # the call goes on as it is


@pytest.mark.django_db
def test_it_is_the_chats_own_until_a_message_changes_it(playground, staff, fake_claude, haiku, opus):  # noqa: F811
    first = _ran(playground, "Start.")
    changed = _ran(playground, "Cheaper hands.", chat=first.pk, subagents=haiku)
    assert _fixed(changed) == (haiku, "claude-haiku-5-5", "medium") and changed.revises_id == first.pk
    # Kept from there, as it was then, even once its profile is edited and retired; another chat has its own.
    WorkerProfile.objects.filter(pk=haiku.pk).update(retired=True, model="claude-haiku-6")
    kept = _ran(playground, "Go on.", chat=first.pk)
    assert _fixed(kept) == (haiku, "claude-haiku-5-5", "medium")
    assert _ran(playground, "Go on.").subagents_model == "claude-haiku-5-5"  # naming no chat: the last one
    other = _ran(playground, "New.", fresh=True)
    assert _fixed(other) == (None, "", "")
    # The chat's model and its subagents' change apart.
    assert _ran(playground, "Go on.", chat=first.pk, profile=opus).subagents_model == "claude-haiku-5-5"
    again = _ran(playground, "Better hands.", chat=first.pk, subagents=opus)
    assert (again.model, again.subagents_model, again.subagents_effort) == ("claude-opus-5-6", "claude-opus-5-6", "xhigh")
    # And back to the chat's.
    r = _post(staff, playground, "As you are.", chat=first.pk, subagents="same")
    assert r.json()["subagents"] is None
    run_setup(r.json()["id"])
    assert SAME_RULE in _rules(_called(fake_claude)["argv"])
    chats = {c["id"]: c for c in staff.get(_url(playground)).json()["chats"]}
    assert (chats[first.pk]["subagents"], chats[other.pk]["subagents"]) == (None, None)


@pytest.mark.django_db
def test_a_session_whose_rules_say_otherwise_is_told_with_its_message(playground, fake_claude, haiku, opus):  # noqa: F811
    """A resumed session keeps the rules it started with until it is compacted (Claude Code's own doing)."""
    def told(message, **more):
        run = _ran(playground, message, **more)
        prompt = _called(fake_claude)["stdin"]
        assert prompt.endswith(f"{message}\n") and run.note == message  # shown as it was written
        return prompt.removesuffix(f"{message}\n")

    fixed = "They run on claude-haiku-5-5 at medium effort: the person fixed it"
    assert told("Start.") == ""
    assert fixed in told("Cheaper hands.", subagents=haiku) and fixed in told("Go on.")  # its rules still say the first
    assert "They run on claude-opus-5-6 at xhigh effort" in told("Better hands.", subagents=opus)
    assert SAME_RULE in told("As you are.", subagents="same") and told("Go on.") == ""
    assert told("New.", fresh=True, subagents=haiku) == "" == told("Go on.")  # this one's rules say it


@pytest.mark.django_db
def test_a_chat_told_all_its_rules_is_told_the_model_fixed_for_them(playground, fake_claude, haiku):  # noqa: F811
    first = _ran(playground, "Start.", subagents=haiku)
    (run_dir(first) / playground_chat.RULES_FILE).unlink()  # a turn from before its rules were kept
    _ran(playground, "Go on.")
    note = _called(fake_claude)["stdin"]
    assert "Never push" in note and SAME_RULE not in note
    assert note.count("They run on claude-haiku-5-5 at medium effort: the person fixed it") == 1
    _ran(playground, "And now.")
    assert _called(fake_claude)["stdin"] == "And now.\n"  # told once


@pytest.mark.django_db
def test_a_turn_claude_never_answered_keeps_what_was_picked(playground, staff, fake_claude, haiku, settings):  # noqa: F811
    lost = _never_answered(playground, "Lost.", settings, subagents=haiku)
    WorkerProfile.objects.filter(pk=haiku.pk).update(retired=True)
    r = _post(staff, playground, "Again.", chat=lost.pk)  # a new chat, as its select says
    assert (r.json()["revises"], r.json()["subagents"]["model"]) == (None, "claude-haiku-5-5")
    run_setup(r.json()["id"])
    _never_answered(playground, "Lost again.", settings, chat=r.json()["id"], subagents="same")
    assert _post(staff, playground, "Again.").json()["subagents"] is None


@pytest.mark.django_db
def test_a_resume_after_the_limit_keeps_the_turns(playground, staff, fake_claude, haiku):  # noqa: F811
    _ran(playground, "Start.")
    run = _ran(playground, "Go on.", subagents=haiku)
    Run.objects.filter(pk=run.pk).update(status="failed", outcome="limit_stopped", limit_window="five_hour",
                                         limit_resets_at=timezone.now() - timedelta(minutes=1))
    WorkerProfile.objects.filter(pk=haiku.pk).update(retired=True)
    run.refresh_from_db()
    resume = queue_resume(run, by="s")
    assert _fixed(resume) == (haiku, "claude-haiku-5-5", "medium") and _subagent_env(resume) == _subagent_env(run) != {}
    assert "They run on claude-haiku-5-5" in prompt(resume)  # as its session's first turn didn't


@pytest.mark.django_db
def test_what_it_refuses(playground, staff, fake_claude, haiku):  # noqa: F811
    first = _ran(playground, "Start.")
    WorkerProfile.objects.filter(pk=haiku.pk).update(retired=True)

    def refused(**more):
        r = _post(staff, playground, "Hi.", **more)
        assert r.status_code == 409, r.json()
        return r.json()["error"]

    assert "haiku-x is retired" in refused(subagents=haiku.pk) and "retired" in refused(chat=first.pk, subagents=haiku.pk)
    assert "no profile" in refused(subagents=9999) and '"same"' in refused(subagents="haiku-x")
    assert '"same"' in refused(subagents=True) and '"same"' in refused(subagents=[haiku.pk])
    assert playground_chat.turns(playground).count() == 1


@pytest.mark.django_db
def test_with_pictures_it_is_text(playground, staff, fake_claude, haiku):  # noqa: F811
    def sent(said, **more):
        r = staff.post(_url(playground), {"message": "Hi.", "subagents": said, "images": [_image()], **more}, format="multipart")
        assert r.status_code == 201, r.json()
        run_setup(r.json()["id"])
        return r.json()["subagents"]

    assert sent(str(haiku.pk))["model"] == "claude-haiku-5-5"
    assert sent("")["model"] == "claude-haiku-5-5"  # nothing picked: the chat's own
    assert sent("same") is None


@pytest.mark.django_db
def test_no_other_kind_of_run_is_touched(playground, staff, fake_claude, haiku, monkeypatch):  # noqa: F811
    _ran(playground, "Start.", subagents=haiku)
    playground.kind, playground.issue_key = "issue", "CTA-7"
    playground.save()
    run = queue_executor(playground, by="s", profile=haiku)
    assert _fixed(run) == (None, "", "") and _subagent_env(run) == {} and payload(run)["subagents"] is None
    run_setup(run.pk)
    assert _effort_hooks(_called(fake_claude)["argv"]) == []
