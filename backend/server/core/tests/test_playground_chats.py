"""A playground's chats (backlog 930 and 934, ``core.playground_chat``): a message goes to the chat it names, however old;
an older chat is told that others worked in its worktree; a chat's model is its own, and changes with a message."""

import json
from datetime import timedelta

import pytest
from django.utils import timezone

from core import go_on, playground_chat
from core.models import Instance, Run, RunAsk, WorkerProfile
from core.playground_chat import say
from core.setup_runs import RunRefused, queue_resume, run_dir, run_setup
from core.tests.test_playground_chat import playground  # noqa: F401 - fixture
from core.tests.test_playground_chat_images import _image
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

TOLD = "other chats worked in this worktree"


def _url(row):
    return f"/api/v1/playgrounds/{row.pk}/chat/"


def _post(api, row, message, **more):
    return api.post(_url(row), {"message": message, **more}, format="json")


def _ran(row, message, **more) -> Run:
    """A turn sent and run to its end."""
    run = say(row, message, by="s", **more)
    run_setup(run.pk)
    run.refresh_from_db()
    return run


def _never_answered(row, message, settings, **more) -> Run:
    """A turn that failed before claude answered: it made no session."""
    real, settings.JSW_CLAUDE_BIN = settings.JSW_CLAUDE_BIN, "/no/such/claude"
    run = _ran(row, message, **more)
    settings.JSW_CLAUDE_BIN = real
    assert run.status == "failed" and not go_on.session_made(run)
    return run


def _called(fake) -> dict:
    return json.loads(fake.read_text())


@pytest.fixture
def two(playground, fake_claude):  # noqa: F811
    """Two chats: the first's one turn, then the second's."""
    return _ran(playground, "Move the tabs."), _ran(playground, "Something else.", fresh=True)


@pytest.mark.django_db
def test_a_message_goes_to_the_chat_it_names(playground, staff, fake_claude, two):  # noqa: F811
    first, second = two
    r = _post(staff, playground, "Now make them blue.", chat=first.pk)
    assert r.status_code == 201 and (r.json()["revises"], r.json()["chat"]) == (first.pk, first.pk)
    run_setup(r.json()["id"])
    argv = _called(fake_claude)["argv"]
    assert argv[argv.index("--resume") + 1] == first.session_id != second.session_id
    # Naming none, it still goes to the chat claude answered in last: now the first.
    assert _post(staff, playground, "Go on.").json()["chat"] == first.pk


@pytest.mark.django_db
def test_an_older_chat_is_told_that_others_worked_here(playground, staff, fake_claude, two):  # noqa: F811
    first, second = two
    back = _ran(playground, "Back to the tabs.", chat=first.pk)
    prompt = _called(fake_claude)["stdin"]
    assert TOLD in prompt and prompt.endswith("\n\nBack to the tabs.\n")
    assert first.finished.strftime("%Y-%m-%d %H:%M UTC") in prompt
    assert back.note == "Back to the tabs."  # the message shows as it was written
    # It was told: with no other chat's turn since, the next message is itself again.
    _ran(playground, "Bluer.", chat=first.pk)
    assert _called(fake_claude)["stdin"] == "Bluer.\n"
    _ran(playground, "And here?", chat=second.pk)
    assert TOLD in _called(fake_claude)["stdin"]


@pytest.mark.django_db
def test_a_chat_is_not_told_of_turns_that_did_nothing(playground, staff, fake_claude, settings):  # noqa: F811
    first = _ran(playground, "Start.")
    _never_answered(playground, "Lost.", settings, fresh=True)
    _ran(playground, "Go on.", chat=first.pk)
    assert _called(fake_claude)["stdin"] == "Go on.\n"
    _ran(playground, "A new one.", fresh=True)  # it has nothing to be told
    assert _called(fake_claude)["stdin"] == "A new one.\n"


@pytest.mark.django_db
def test_the_note_comes_before_the_pictures_too(playground, staff, fake_claude, two):  # noqa: F811
    first, _ = two
    form = {"message": "Like this.", "chat": str(first.pk), "images": [_image()]}
    r = staff.post(_url(playground), form, format="multipart")
    assert r.status_code == 201 and r.json()["chat"] == first.pk, r.json()
    prompt = playground_chat.prompt(Run.objects.get(pk=r.json()["id"]))
    assert prompt.index(TOLD) < prompt.index("Like this.") < prompt.index("The person sent a picture")


@pytest.mark.django_db
def test_refusals(playground, staff, fake_claude, two, tmp_path):  # noqa: F811
    first, second = two
    other = Instance.objects.create(project=playground.project, kind="playground", branch="playground/other",
                                    worktree_path=str(tmp_path), state="running", checked_at=timezone.now())
    theirs = _ran(other, "Elsewhere.")
    retired = WorkerProfile.objects.create(name="old", model="claude-haiku-4-5", retired=True)
    before = playground_chat.turns(playground).count()

    def refused(**more):
        r = _post(staff, playground, "Hi.", **more)
        assert r.status_code == 409, r.json()
        return r.json()["error"]

    assert refused(chat=theirs.pk) == f"this playground has no chat {theirs.pk}"
    assert "not both" in refused(chat=first.pk, fresh=True)
    assert "chat is the id" in refused(chat="one") and "chat is the id" in refused(chat=True)
    assert "retired" in refused(profile=retired.pk) and "retired" in refused(chat=first.pk, profile=retired.pk)
    assert "no profile" in refused(profile=9999) and "a profile's id" in refused(profile="opus")
    third = _ran(playground, "Go on.", chat=first.pk)
    # A turn is no chat of its own, unless it is its chat's first.
    assert refused(chat=third.pk) == f"this playground has no chat {third.pk}"
    # One turn at a time in the worktree, whichever chat it is in.
    live = say(playground, "Working.", by="s", chat=second.pk)
    assert f"turn {live.pk} is queued" in refused(chat=first.pk)
    assert playground_chat.turns(playground).count() == before + 2


@pytest.mark.django_db
def test_a_chats_model_is_its_own_until_a_message_changes_it(playground, staff, fake_claude):  # noqa: F811
    sonnet = WorkerProfile.objects.create(name="sonnet-x", model="claude-sonnet-5-5", effort="medium")
    first = _ran(playground, "Start.")
    assert (first.profile, first.model, first.team) == (None, "opus", "built-in")  # the default's
    changed = _ran(playground, "Cheaper.", chat=first.pk, profile=sonnet)
    argv = _called(fake_claude)["argv"]
    assert argv[argv.index("--resume") + 1] == first.session_id  # the session kept
    assert (argv[argv.index("--model") + 1], argv[argv.index("--effort") + 1]) == ("claude-sonnet-5-5", "medium")
    assert (changed.profile, changed.model, changed.effort, changed.team) == (sonnet, "claude-sonnet-5-5", "medium", "")
    # Kept from there, even once its profile is retired; the other chats aren't touched.
    WorkerProfile.objects.filter(pk=sonnet.pk).update(retired=True)
    kept = _ran(playground, "Go on.", chat=first.pk)
    assert (kept.profile, kept.model, kept.effort) == (sonnet, "claude-sonnet-5-5", "medium")
    assert _ran(playground, "New.", fresh=True).model == "opus"


@pytest.mark.django_db
def test_a_new_chat_starts_on_the_profile_picked_for_it(playground, staff, fake_claude, settings):  # noqa: F811
    sonnet = WorkerProfile.objects.create(name="sonnet-x", model="claude-sonnet-5-5", effort="medium")
    r = staff.post(_url(playground), {"message": "Hi.", "fresh": "true", "profile": str(sonnet.pk), "images": [_image()]},
                   format="multipart")
    assert r.status_code == 201 and (r.json()["profile"]["id"], r.json()["team"]) == (sonnet.pk, ""), r.json()
    run_setup(r.json()["id"])
    # One claude never answered in: the message to it starts a new chat, on the profile picked for it.
    lost = _never_answered(playground, "Lost.", settings, fresh=True, profile=sonnet)
    r = _post(staff, playground, "Again.", chat=lost.pk)
    assert (r.json()["revises"], r.json()["chat"]) == (None, r.json()["id"])
    assert r.json()["profile"]["id"] == sonnet.pk


@pytest.mark.django_db
def test_the_chats_are_listed_by_their_latest_turn(playground, staff, fake_claude, settings):  # noqa: F811
    empty = staff.get(f"{_url(playground)}?chat=latest").json()
    assert (empty["chat"], empty["chats"], empty["turns"], empty["count"], empty["resume"]) == (None, [], [], 0, None)
    assert empty["default_profile"] == {"profile": None, "model": "opus", "effort": "high"}

    lost = _never_answered(playground, "## This **one**\n\nfailed. " + "word " * 60, settings)
    first = _ran(playground, "Move the tabs.")
    Run.objects.filter(pk=first.pk).update(activity={"context": 64500, "window": 1000000, "turns": 4})
    again = _never_answered(playground, "More.", settings, chat=first.pk)
    r = staff.post(_url(playground), {"message": "", "fresh": "true", "images": [_image(), _image()]}, format="multipart")
    queued = Run.objects.get(pk=r.json()["id"])

    newest, tabs, failed = staff.get(_url(playground)).json()["chats"]
    assert (newest["id"], newest["session_id"], newest["resumable"], newest["turns"]) == (queued.pk, None, False, 1)
    assert (newest["live"], newest["state"], newest["first_message"], newest["files"]) == (queued.pk, "working", "", 2)
    assert (newest["cost_usd"], newest["context"], newest["window"]) == (None, None, None)  # unmeasured, never 0
    assert (tabs["id"], tabs["session_id"], tabs["resumable"], tabs["turns"]) == (first.pk, first.session_id, True, 2)
    assert (tabs["cost_usd"], tabs["context"], tabs["window"]) == (0.42, 64500, 1000000)  # as last measured
    assert (tabs["model"], tabs["effort"], tabs["live"], tabs["files"]) == ("opus", "high", None, 0)
    again.refresh_from_db()
    assert tabs["last"] == again.finished.isoformat().replace("+00:00", "Z") > tabs["started"]
    assert (failed["id"], failed["session_id"], failed["resumable"]) == (lost.pk, None, False)
    assert failed["first_message"].startswith("This one failed. word") and failed["first_message"].endswith("…")
    assert len(failed["first_message"]) <= playground_chat.FIRST_WORDS_MAX


@pytest.mark.django_db
def test_one_chat_is_read_alone_and_every_chat_as_before(playground, staff, fake_claude, two, monkeypatch):  # noqa: F811
    first, second = two
    third = _ran(playground, "Back.", chat=first.pk)

    every = staff.get(_url(playground)).json()
    assert [(t["id"], t["chat"]) for t in every["turns"]] == [(first.pk, first.pk), (second.pk, second.pk), (third.pk, first.pk)]
    assert (every["chat"], every["count"], every["session_id"], every["resume"]["turns"]) == (None, 3, first.session_id, 2)

    old = staff.get(f"{_url(playground)}?chat={second.pk}").json()
    assert ([t["id"] for t in old["turns"]], old["chat"], old["count"]) == ([second.pk], second.pk, 1)
    assert (old["session_id"], old["resume"]["turn"]) == (second.session_id, second.pk)
    assert old["chats"] == every["chats"] and [c["id"] for c in old["chats"]] == [first.pk, second.pk]
    latest = staff.get(f"{_url(playground)}?chat=latest").json()
    assert (latest["chat"], [t["id"] for t in latest["turns"]]) == (first.pk, [first.pk, third.pk])
    for unknown in (third.pk, 999999, "nonsense"):
        assert staff.get(f"{_url(playground)}?chat={unknown}").status_code == 404

    # Past what one answer carries, an old chat's turns are still there when it is asked for.
    monkeypatch.setattr(playground_chat, "TURNS_MAX", 1)
    assert [t["id"] for t in staff.get(_url(playground)).json()["turns"]] == [third.pk]
    assert [t["id"] for t in staff.get(f"{_url(playground)}?chat={second.pk}").json()["turns"]] == [second.pk]
    # The turn under way is the playground's, in whichever chat it is.
    live = say(playground, "Working.", by="s", chat=second.pk)
    assert staff.get(f"{_url(playground)}?chat={first.pk}").json()["live"] == live.pk


@pytest.mark.django_db
def test_a_turn_stopped_on_the_limit_resumes_in_an_older_chat(playground, staff, fake_claude, two):  # noqa: F811
    first, second = two
    stop = {"status": "failed", "outcome": "limit_stopped", "limit_window": "five_hour",
            "limit_resets_at": timezone.now() - timedelta(minutes=1)}
    Run.objects.filter(pk=first.pk).update(**stop)
    first.refresh_from_db()
    resume = queue_resume(first, by="s")
    assert (resume.revises_id, playground_chat.chat_of(resume)) == (first.pk, first.pk)
    run_setup(resume.pk)
    called = _called(fake_claude)
    assert called["argv"][called["argv"].index("--resume") + 1] == first.session_id
    assert TOLD in called["stdin"] and "continue where you stopped" in called["stdin"]
    # Not once its chat has gone on after it.
    with pytest.raises(RunRefused, match="came after run"):
        queue_resume(first, by="s")


@pytest.mark.django_db
def test_a_chat_says_how_it_stands(playground, staff, fake_claude, two):  # noqa: F811
    first, second = two

    def states():
        return {c["id"]: (c["state"], c["live"]) for c in staff.get(_url(playground)).json()["chats"]}

    assert states() == {first.pk: ("", None), second.pk: ("", None)}
    live = say(playground, "Go on.", by="s", chat=first.pk)
    Run.objects.filter(pk=live.pk).update(status="running")
    assert states()[first.pk] == ("working", live.pk)
    ask = RunAsk.objects.create(setup_run=live, kind="question", expires_at=timezone.now() + timedelta(hours=1))
    assert states() == {first.pk: ("waiting", live.pk), second.pk: ("", None)}
    RunAsk.objects.filter(pk=ask.pk).update(status="answered")
    assert states()[first.pk] == ("working", live.pk)
    # Stopped on the usage limit; then its resume, which waits for the reset, isn't work either.
    Run.objects.filter(pk=live.pk).update(status="failed", outcome="limit_stopped")
    assert states()[first.pk] == ("limit", None)
    held = Run.objects.create(project=playground.project, kind="playground", instance=playground, revises=live, limit_resume=True,
                              checkout_path=playground.worktree_path, not_before=timezone.now() + timedelta(hours=2))
    assert states()[first.pk] == ("limit", held.pk)
    Run.objects.filter(pk=held.pk).update(not_before=timezone.now() - timedelta(minutes=1))
    assert states()[first.pk] == ("working", held.pk)


@pytest.mark.django_db
def test_a_model_picked_with_a_message_claude_never_answered_is_kept(playground, staff, fake_claude, settings):  # noqa: F811
    sonnet = WorkerProfile.objects.create(name="sonnet-x", model="claude-sonnet-5-5", effort="medium")
    first = _ran(playground, "Start.")
    lost = _never_answered(playground, "Cheaper.", settings, chat=first.pk, profile=sonnet)
    WorkerProfile.objects.filter(pk=sonnet.pk).update(retired=True)
    again = _ran(playground, "Again.", chat=first.pk)
    assert (lost.model, again.model, again.effort, again.profile) == ("claude-sonnet-5-5", "claude-sonnet-5-5", "medium", sonnet)
    argv = _called(fake_claude)["argv"]
    assert argv[argv.index("--resume") + 1] == first.session_id  # still the session claude made
    assert staff.get(_url(playground)).json()["chats"][0]["model"] == "claude-sonnet-5-5"


@pytest.mark.django_db
def test_a_resumed_chat_is_told_what_changed_of_its_rules_once(playground, fake_claude, settings, monkeypatch):  # noqa: F811
    def told(message, **more):
        _ran(Instance.objects.get(pk=playground.pk), message, **more)
        return _called(fake_claude)["stdin"].removesuffix(f"{message}\n")

    def urls(**found):
        Instance.objects.filter(pk=playground.pk).update(urls=found)

    urls(app="http://127.0.0.1:2001/")
    assert told("Start.") == "" == told("Go on.")
    urls(app="http://127.0.0.1:2009/")
    note = told("Look again.")
    assert note.startswith("(From the app, not from the person: your rules changed") and "app http://127.0.0.1:2009/" in note
    assert "No longer:\n- The playground's running instance: app http://127.0.0.1:2001/" in note
    assert "Never push" not in note  # only what changed
    assert told("And now.") == ""
    # One that failed before claude answered told its session nothing: the next one does.
    urls(app="http://127.0.0.1:2010/")
    _never_answered(Instance.objects.get(pk=playground.pk), "Lost.", settings)
    assert "2010" in told("Again.") and told("Again.") == ""
    # A rule of the app's own that changed, and a session from before its rules were kept: told them all.
    monkeypatch.setattr(playground_chat, "RULES", playground_chat.RULES + "\n- Say hello.")
    assert "From now on:\n- Say hello.\n)" in told("Hi.").replace(")\n", "\n)", 1)
    from core.setup_runs import run_dir

    (run_dir(playground_chat.turns(playground).last()) / playground_chat.RULES_FILE).unlink()
    assert "Never push" in told("Hi again.") and told("Bye.") == ""


@pytest.mark.django_db
def test_a_long_chat_is_read_once_not_once_for_each_turn(playground, staff, fake_claude, monkeypatch):  # noqa: F811
    """How the chat goes on is the same for all its turns (JSW-177): 200 of them took 4 seconds, for 0.4."""
    first = _ran(playground, "Go.")
    for i in range(12):
        turn = Run.objects.create(project=first.project, kind="playground", instance=playground, note=f"Turn {i}", session_id=first.session_id,
                                  checkout_path=first.checkout_path, status="done", revises=first, finished=timezone.now())
        run_dir(turn).mkdir(parents=True, exist_ok=True)
        (run_dir(turn) / "stream.jsonl").write_text('{"type": "assistant"}\n')
    read, asked = go_on.session_made, []
    monkeypatch.setattr(go_on, "session_made", lambda run: asked.append(run.pk) or read(run))
    assert len(staff.get(_url(playground)).json()["turns"]) == 13
    assert len(asked) <= 3, asked
