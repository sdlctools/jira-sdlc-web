"""Worker profiles (JSW-20): a run's profile is the one picked for it, else its team's (JSW-61, ``test_teams``); a
revision keeps its run's; a retired profile can't be picked for a new run, nor retired while a team holds it."""

import json

import pytest
from rest_framework.test import APIClient

from core import setup_runs
from core.models import Event, Run, WorkerProfile
from core.profiles import ProfileRefused, create_profile, resolve, update_profile
from core.teams import TeamRefused, create_team
from core.setup_runs import RunRefused, queue_executor, queue_revision, queue_run, run_setup
from core.tests.test_executor_runs import instance  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures


def seeded(name: str) -> WorkerProfile:
    return WorkerProfile.objects.get(name=name)


def default_team(**roles) -> None:
    """The station's default team, holding the seeded profiles named per role."""
    create_team({"name": "main", "default": True, "roles": {r: seeded(n).pk for r, n in roles.items()}}, by="s")


def argv_of(fake_claude) -> list[str]:  # noqa: F811
    return json.loads(fake_claude.read_text())["argv"]


def flag(argv: list[str], name: str) -> str | None:
    return argv[argv.index(name) + 1] if name in argv else None


@pytest.mark.django_db
def test_the_migration_seeds_the_four_profiles():
    assert {p.name: (p.model, p.effort, p.retired) for p in WorkerProfile.objects.all()} == {
        "opus-high": ("claude-opus-5-5", "high", False), "sonnet-high": ("claude-sonnet-5-5", "high", False),
        "fable-medium": ("claude-fable-5-2", "medium", False), "fable-high": ("claude-fable-5-2", "high", False)}


@pytest.mark.django_db
def test_resolution_the_runs_choice_then_its_team(project):  # noqa: F811
    assert resolve(project, "executor") == (None, "opus", "high", "built-in")  # no team: the built-in default
    default_team(executor="opus-high", reviewer="sonnet-high")
    assert resolve(project, "executor") == (seeded("opus-high"), "claude-opus-5-5", "high", "main")
    assert resolve(project, "reviewer")[0] == seeded("sonnet-high")
    assert resolve(project, "executor", chosen=seeded("fable-medium")) == (
        seeded("fable-medium"), "claude-fable-5-2", "medium", "")
    assert resolve(project, "assigner") == (None, "opus", "high", "main")  # the team leaves it to the built-in
    assert resolve(project, "survey") == (None, "", "", "")  # a Setup step has no role: only a pick applies
    assert resolve(project, "survey", chosen=seeded("fable-high"))[0] == seeded("fable-high")


@pytest.mark.django_db
def test_a_reviewer_on_sonnet_after_an_executor_on_opus_each_run_passes_its_model_and_effort(
        project, instance, fake_claude, monkeypatch):  # noqa: F811
    monkeypatch.setattr(setup_runs, "after_run", lambda run: None)
    default_team(executor="opus-high", reviewer="sonnet-high")
    monkeypatch.setenv("FAKE_CLAUDE", "executor")
    executor = queue_executor(instance, by="s")
    run_setup(executor.pk)
    argv = argv_of(fake_claude)
    assert (flag(argv, "--model"), flag(argv, "--effort")) == ("claude-opus-5-5", "high")
    assert argv[argv.index("--allowedTools") + 1:] == setup_runs.ALLOWED_TOOLS  # still last: it is variadic
    monkeypatch.setenv("FAKE_CLAUDE", "reviewer")
    reviewer = queue_executor(instance, by="s", kind="reviewer")
    run_setup(reviewer.pk)
    argv = argv_of(fake_claude)
    assert (flag(argv, "--model"), flag(argv, "--effort")) == ("claude-sonnet-5-5", "high")
    shown = {r.kind: setup_runs.payload(r) for r in Run.objects.all()}
    assert (shown["executor"]["profile"]["name"], shown["executor"]["model"]) == ("opus-high", "claude-opus-5-5")
    assert (shown["reviewer"]["profile"]["name"], shown["reviewer"]["model"]) == ("sonnet-high", "claude-sonnet-5-5")
    queued = Event.objects.filter(type="run.queued").order_by("id")
    assert [(e.payload["profile"], e.payload["team"]) for e in queued] == [("opus-high", "main"), ("sonnet-high", "main")]
    assert {shown["executor"]["team"], shown["reviewer"]["team"]} == {"main"}


@pytest.mark.django_db
def test_without_a_profile_a_run_passes_no_model_and_shows_the_default(project, fake_claude):  # noqa: F811
    run = queue_run(project, "survey", by="s")
    run_setup(run.pk)
    argv = argv_of(fake_claude)
    assert "--model" not in argv and "--effort" not in argv
    shown = setup_runs.payload(Run.objects.get(pk=run.pk))
    assert (shown["profile"], shown["model"], shown["effort"], shown["team"]) == (None, "", "", "")


@pytest.mark.django_db
def test_an_effortless_profile_passes_only_its_model(project, fake_claude):  # noqa: F811
    bare = create_profile({"name": "haiku", "model": "claude-haiku-5-5"}, by="s")
    run = queue_run(project, "survey", by="s", profile=bare)
    run_setup(run.pk)
    argv = argv_of(fake_claude)
    assert flag(argv, "--model") == "claude-haiku-5-5" and "--effort" not in argv


@pytest.mark.django_db
def test_a_revision_keeps_its_runs_profile_even_once_the_profile_changed(project, instance, fake_claude, monkeypatch):  # noqa: F811
    monkeypatch.setattr(setup_runs, "after_run", lambda run: None)
    monkeypatch.setenv("FAKE_CLAUDE", "executor")
    first = queue_executor(instance, by="s", profile=seeded("fable-high"))
    run_setup(first.pk)
    first.refresh_from_db()
    # The profile is edited, then retired, and the station gets a default team: the revision is still its run's.
    update_profile(seeded("fable-high"), {"effort": "max"}, by="s")
    update_profile(seeded("fable-high"), {"retired": True}, by="s")
    default_team(executor="opus-high")
    revision = queue_revision(first, by="s", note="Rename the flag.")
    assert (revision.profile, revision.model, revision.effort, revision.team) == (
        seeded("fable-high"), "claude-fable-5-2", "high", "")
    run_setup(revision.pk)
    argv = argv_of(fake_claude)
    assert flag(argv, "--resume") == first.session_id
    assert (flag(argv, "--model"), flag(argv, "--effort")) == ("claude-fable-5-2", "high")
    with pytest.raises(RunRefused, match="keeps its run's profile"):
        queue_run(project, "executor", by="s", note="x", revises=Run.objects.get(pk=revision.pk), instance=instance,
                  profile=seeded("opus-high"))


@pytest.mark.django_db
def test_editing_a_profile_doesnt_rewrite_what_a_run_ran_with(project):  # noqa: F811
    run = queue_run(project, "survey", by="s", profile=seeded("opus-high"))
    update_profile(seeded("opus-high"), {"model": "claude-opus-6"}, by="s")
    shown = setup_runs.payload(Run.objects.get(pk=run.pk))
    assert (shown["model"], shown["profile"]["model"]) == ("claude-opus-5-5", "claude-opus-6")


@pytest.mark.django_db
def test_a_retired_profile_cant_be_picked_nor_put_in_a_team_and_a_profile_a_team_holds_cant_be_retired(project):  # noqa: F811
    default_team(executor="opus-high")
    create_team({"name": "beta", "roles": {"qa": seeded("opus-high").pk}}, by="s")
    with pytest.raises(ProfileRefused, match=r"opus-high is in team\(s\) beta, main: take it out of them first") as refused:
        update_profile(seeded("opus-high"), {"retired": True}, by="s")
    assert "retired" in refused.value.fields and not seeded("opus-high").retired
    assert not Event.objects.filter(type="profile.retired").exists()
    update_profile(seeded("fable-high"), {"retired": True}, by="s")  # no team holds it
    with pytest.raises(RunRefused, match="fable-high is retired"):
        queue_run(project, "survey", by="s", profile=seeded("fable-high"))
    with pytest.raises(TeamRefused, match="fable-high is retired"):
        create_team({"name": "gamma", "roles": {"reviewer": seeded("fable-high").pk}}, by="s")
    assert Run.objects.count() == 0
    update_profile(seeded("fable-high"), {"retired": False}, by="s")  # brought back: it can be picked again
    assert resolve(project, "survey", chosen=seeded("fable-high"))[0] == seeded("fable-high")


@pytest.mark.django_db
def test_profiles_are_checked(project):  # noqa: F811
    for data, field in (({"name": "Opus High", "model": "opus"}, "name"), ({"name": "x", "model": "opus 5"}, "model"),
                        ({"name": "x", "model": "opus", "effort": "huge"}, "effort"), ({"name": "opus-high", "model": "o"}, "name"),
                        ({"name": "x"}, "model"), ({"name": "x", "model": "o", "note": "n" * 501}, "note")):
        with pytest.raises(ProfileRefused) as refused:
            create_profile(data, by="s")
        assert field in refused.value.fields


@pytest.mark.django_db
def test_the_profiles_api(project, staff, instance):  # noqa: F811
    anon = APIClient()
    assert [p["name"] for p in anon.get("/api/v1/profiles/").json()["profiles"]] == [
        "fable-high", "fable-medium", "opus-high", "sonnet-high"]
    assert anon.post("/api/v1/profiles/", {"name": "x", "model": "o"}, format="json").status_code == 403
    made = staff.post("/api/v1/profiles/", {"name": "haiku-low", "model": "claude-haiku-5-5", "effort": "low",
                                            "note": "for chores"}, format="json")
    assert made.status_code == 201 and made.json()["effort"] == "low"
    bad = staff.post("/api/v1/profiles/", {"name": "haiku-low", "model": "o"}, format="json")
    assert bad.status_code == 400 and "name" in bad.json()["fields"]
    pid = made.json()["id"]
    assert anon.patch(f"/api/v1/profiles/{pid}/", {"retired": True}, format="json").status_code == 403
    retired = staff.patch(f"/api/v1/profiles/{pid}/", {"retired": True}, format="json")
    assert retired.status_code == 200 and retired.json()["retired"] is True
    assert [p["name"] for p in anon.get("/api/v1/profiles/").json()["profiles"]][-1] == "haiku-low"  # retired last
    assert Event.objects.filter(type="profile.retired").count() == 1

    # A project's role defaults are gone (JSW-61): its runs' profiles are a team's.
    assert anon.get("/api/v1/projects/app/profiles/").status_code == 404

    # A profile picked for one run, through each queue: by id; a retired one or a bad id is refused.
    runs = f"/api/v1/projects/app/instances/{instance.pk}/runs/"
    picked = staff.post(runs, {"note": "", "profile": seeded("fable-high").pk}, format="json")
    assert picked.status_code == 201 and picked.json()["profile"]["name"] == "fable-high"
    Run.objects.all().delete()
    defaulted = staff.post(runs, {"kind": "reviewer"}, format="json")
    assert defaulted.status_code == 201 and (defaulted.json()["model"], defaulted.json()["team"]) == ("sonnet", "built-in")
    Run.objects.all().delete()
    assert staff.post(runs, {"profile": pid}, format="json").status_code == 400
    assert staff.post(runs, {"profile": "opus-high"}, format="json").status_code == 400
    setup = staff.post("/api/v1/projects/app/setup/runs/", {"kind": "survey", "profile": seeded("opus-high").pk}, format="json")
    assert setup.status_code == 201 and setup.json()["effort"] == "high"
    Run.objects.all().delete()
    planned = staff.post("/api/v1/projects/app/assigner/", {"request": "Plan it.", "profile": seeded("fable-medium").pk},
                         format="json")
    assert planned.status_code == 201 and planned.json()["profile"]["name"] == "fable-medium"


@pytest.mark.django_db
def test_a_profile_a_run_used_cant_be_deleted(project):  # noqa: F811
    from django.db.models import ProtectedError

    queue_run(project, "survey", by="s", profile=seeded("opus-high"))
    with pytest.raises(ProtectedError):
        seeded("opus-high").delete()

