"""Worker profiles (JSW-20): a run's profile is the one picked for it, else the project's default for its role, else
none (the CLI's default model); a revision keeps its run's; a retired profile can't be picked for a new run."""

import json

import pytest
from rest_framework.test import APIClient

from core import setup_runs
from core.models import Event, ProjectProfile, Run, WorkerProfile
from core.profiles import ProfileRefused, create_profile, resolve, set_project_defaults, update_profile
from core.setup_runs import RunRefused, queue_executor, queue_revision, queue_run, run_setup
from core.tests.test_executor_runs import instance  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures


def seeded(name: str) -> WorkerProfile:
    return WorkerProfile.objects.get(name=name)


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
def test_resolution_the_runs_choice_then_the_projects_default_for_its_role_then_the_cli_default(project):  # noqa: F811
    assert resolve(project, "executor") == (None, "", "")  # no default: the CLI's
    set_project_defaults(project, {"executor": seeded("opus-high").pk, "reviewer": seeded("sonnet-high").pk}, by="s")
    assert resolve(project, "executor") == (seeded("opus-high"), "claude-opus-5-5", "high")
    assert resolve(project, "reviewer")[0] == seeded("sonnet-high")
    assert resolve(project, "executor", chosen=seeded("fable-medium")) == (
        seeded("fable-medium"), "claude-fable-5-2", "medium")
    assert resolve(project, "assigner") == (None, "", "")  # its role has no default
    assert resolve(project, "survey") == (None, "", "")  # a Setup step has no role: only a pick applies
    assert resolve(project, "survey", chosen=seeded("fable-high"))[0] == seeded("fable-high")


@pytest.mark.django_db
def test_a_reviewer_on_sonnet_after_an_executor_on_opus_each_run_passes_its_model_and_effort(
        project, instance, fake_claude, monkeypatch):  # noqa: F811
    monkeypatch.setattr(setup_runs, "after_run", lambda run: None)
    set_project_defaults(project, {"executor": seeded("opus-high").pk, "reviewer": seeded("sonnet-high").pk}, by="s")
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
    assert [e.payload["profile"] for e in queued] == ["opus-high", "sonnet-high"]


@pytest.mark.django_db
def test_without_a_profile_a_run_passes_no_model_and_shows_the_default(project, fake_claude):  # noqa: F811
    run = queue_run(project, "survey", by="s")
    run_setup(run.pk)
    argv = argv_of(fake_claude)
    assert "--model" not in argv and "--effort" not in argv
    shown = setup_runs.payload(Run.objects.get(pk=run.pk))
    assert (shown["profile"], shown["model"], shown["effort"]) == (None, "", "")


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
    # The profile is edited, then retired, and the project gets another default: the revision is still its run's.
    update_profile(seeded("fable-high"), {"effort": "max"}, by="s")
    update_profile(seeded("fable-high"), {"retired": True}, by="s")
    set_project_defaults(project, {"executor": seeded("opus-high").pk}, by="s")
    revision = queue_revision(first, by="s", note="Rename the flag.")
    assert (revision.profile, revision.model, revision.effort) == (seeded("fable-high"), "claude-fable-5-2", "high")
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
def test_a_retired_profile_cant_be_picked_nor_set_as_a_default_and_a_retired_default_is_passed_over(project):  # noqa: F811
    set_project_defaults(project, {"executor": seeded("opus-high").pk}, by="s")
    update_profile(seeded("opus-high"), {"retired": True}, by="s")
    with pytest.raises(RunRefused, match="opus-high is retired"):
        queue_run(project, "survey", by="s", profile=seeded("opus-high"))
    with pytest.raises(ProfileRefused, match="retired"):
        set_project_defaults(project, {"reviewer": seeded("opus-high").pk}, by="s")
    assert resolve(project, "executor") == (None, "", "")  # retired: the CLI's default, until another is set
    assert Run.objects.count() == 0
    update_profile(seeded("opus-high"), {"retired": False}, by="s")  # brought back: it applies again
    assert resolve(project, "executor")[0] == seeded("opus-high")


@pytest.mark.django_db
def test_profiles_are_checked(project):  # noqa: F811
    for data, field in (({"name": "Opus High", "model": "opus"}, "name"), ({"name": "x", "model": "opus 5"}, "model"),
                        ({"name": "x", "model": "opus", "effort": "huge"}, "effort"), ({"name": "opus-high", "model": "o"}, "name"),
                        ({"name": "x"}, "model"), ({"name": "x", "model": "o", "note": "n" * 501}, "note")):
        with pytest.raises(ProfileRefused) as refused:
            create_profile(data, by="s")
        assert field in refused.value.fields
    with pytest.raises(ProfileRefused, match="not a role"):
        set_project_defaults(project, {"deployer": seeded("opus-high").pk}, by="s")


@pytest.mark.django_db
def test_landing_and_manager_defaults_are_stored_and_cleared(project):  # noqa: F811
    shown = set_project_defaults(project, {"landing": seeded("sonnet-high").pk, "manager": seeded("fable-high").pk}, by="s")
    assert (shown["landing"]["name"], shown["manager"]["name"], shown["executor"]) == ("sonnet-high", "fable-high", None)
    shown = set_project_defaults(project, {"landing": None}, by="s")
    assert shown["landing"] is None and ProjectProfile.objects.filter(project=project).count() == 1
    assert [e.payload["changed"] for e in Event.objects.filter(type="project.profiles_set")] == [
        {"landing": "sonnet-high", "manager": "fable-high"}, {"landing": None}]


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

    # A project's defaults.
    url = "/api/v1/projects/app/profiles/"
    assert anon.put(url, {"executor": seeded("opus-high").pk}, format="json").status_code == 403
    put = staff.put(url, {"executor": seeded("opus-high").pk, "reviewer": seeded("sonnet-high").pk}, format="json")
    assert put.status_code == 200 and put.json()["defaults"]["executor"]["name"] == "opus-high"
    assert staff.put(url, {"executor": pid}, format="json").status_code == 400  # retired
    assert set(anon.get(url).json()["defaults"]) == {"assigner", "executor", "reviewer", "landing", "manager", "qa"}

    # A profile picked for one run, through each queue: by id; a retired one or a bad id is refused.
    runs = f"/api/v1/projects/app/instances/{instance.pk}/runs/"
    picked = staff.post(runs, {"note": "", "profile": seeded("fable-high").pk}, format="json")
    assert picked.status_code == 201 and picked.json()["profile"]["name"] == "fable-high"
    Run.objects.all().delete()
    defaulted = staff.post(runs, {"kind": "reviewer"}, format="json")
    assert defaulted.status_code == 201 and defaulted.json()["model"] == "claude-sonnet-5-5"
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

