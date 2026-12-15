"""Job kinds (JSW-63, ``core.job_kinds``): a skill added on purpose and its card, checked by its reference; a job
started from a kind (its defaults) or a prompt; the kind's seats; removing a kind leaves its jobs readable."""

import json
import os
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from core import job_kinds, jobs
from core.models import Event, Job, JobKind, Project
from core.teams import create_team
from core.tests.test_jobs import PLAN, end, kind_of, skill_at, step, user_skill
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures


def claude_home() -> Path:
    return Path(os.environ["JSW_CLAUDE_DIR"])


# --- the frontmatter and the check -----------------------------------------------------------------------------------


def test_the_frontmatter_reads_scalars_blocks_and_the_metadata_map():
    text = """---
name: "architecture-review"
description: >
  Runs a review
  of recent work.
license: MIT
metadata:
  jsw-job: "1"
  author: someone
---

# Body
"""
    assert job_kinds.frontmatter(text) == {
        "name": "architecture-review", "description": "Runs a review of recent work.", "license": "MIT",
        "metadata": {"jsw-job": "1", "author": "someone"}}
    assert job_kinds.frontmatter("# no frontmatter\n") is None
    assert job_kinds.frontmatter("---\nname: x\n") is None  # never closed


@pytest.mark.django_db
def test_a_bare_name_is_the_projects_skill_first_then_the_users(project):  # noqa: F811
    user_skill("review")
    found = job_kinds.check("review", project)
    assert (found["found"], found["where"], found["invoke"], found["contract"]) == (True, "user", "/review", True)
    assert found["description"] == "Runs a read-only review." and found["problems"] == []
    skill_at(Path(project.repo_path) / ".claude" / "skills" / "review", "review", contract=False)
    found = job_kinds.check("review", project)
    assert (found["where"], found["contract"]) == ("project app", False)
    # With no project (adding a kind), any registered project's folder is looked in.
    assert job_kinds.check("review")["where"] == "project app"
    missing = job_kinds.check("/nope")
    assert missing["found"] is False and missing["problems"][0].startswith("no SKILL.md at")
    with pytest.raises(job_kinds.KindRefused):
        job_kinds.check("a b")


@pytest.mark.django_db
def test_a_plugin_skill_is_the_apps_plugin_or_an_installed_ones(settings, tmp_path):
    root = tmp_path / "plugin"
    skill_at(root / "skills" / "lead", "lead")
    settings.JSW_PLUGIN_ROOT = str(root)
    found = job_kinds.check("jira-sdlc:lead")
    assert (found["found"], found["where"], found["invoke"]) == (True, "plugin jira-sdlc", "/jira-sdlc:lead")
    other = tmp_path / "cache" / "other"
    skill_at(other / "skills" / "audit", "audit", contract=False)
    plugins = claude_home() / "plugins"
    plugins.mkdir(parents=True)
    (plugins / "installed_plugins.json").write_text(json.dumps(
        {"version": 2, "plugins": {"other@market": [{"scope": "user", "installPath": str(other)}]}}))
    found = job_kinds.check("other:audit")
    assert (found["where"], found["invoke"], found["contract"]) == ("plugin other", "/other:audit", False)
    assert job_kinds.check("other:nope")["found"] is False


@pytest.mark.django_db
def test_a_path_is_invoked_by_name_only_when_that_name_finds_the_same_folder(tmp_path):
    folder = skill_at(tmp_path / "skills" / "architecture-review")
    found = job_kinds.check(str(folder / "SKILL.md"))
    assert (found["found"], found["where"], found["path"], found["invoke"]) == (True, "path", str(folder), "")
    (claude_home() / "skills").mkdir(parents=True)
    (claude_home() / "skills" / "architecture-review").symlink_to(folder)  # the user's skills folder links it
    assert job_kinds.check(str(folder))["invoke"] == "/architecture-review"


# --- the API ---------------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_kind_is_added_by_its_reference_its_card_defaulting_to_the_frontmatter(staff):  # noqa: F811
    user_skill()
    made = staff.post("/api/v1/jobs/kinds/", {"skill": "architecture-review", "args": "--since 2026-11-01"},
                      format="json")
    assert made.status_code == 201, made.json()
    body = made.json()
    assert (body["name"], body["title"], body["purpose"]) == ("architecture-review", "architecture-review",
                                                              "Runs a read-only review.")
    assert (body["manager_seat"], body["agent_role"]) == ("manager", "reviewer")
    assert body["defaults"] == {"team": None, "drive": "fresh", "args": "--since 2026-11-01", "environment": "main"}
    assert body["check"]["contract"] is True and body["jobs"] == 0
    for data, why in (({"skill": "nope"}, "no SKILL.md"), ({"skill": "architecture-review"}, "another kind"),
                      ({"skill": "architecture-review", "name": "x2", "bogus": 1}, "unknown field"),
                      ({"skill": "architecture-review", "name": "Bad Name"}, "name:"),
                      ({"skill": "architecture-review", "name": "x3", "drive": "terminal"}, "drive must be"),
                      ({"skill": "architecture-review", "name": "x4", "agent_role": "manager"}, "agent_role"),
                      ({"skill": "architecture-review", "name": "x5", "environment": "laptop"}, "environment must be")):
        refused = staff.post("/api/v1/jobs/kinds/", data, format="json")
        assert refused.status_code == 400 and why in refused.json()["error"], data
    assert APIClient().post("/api/v1/jobs/kinds/", {"skill": "x"}, format="json").status_code in (401, 403)
    listed = APIClient().get("/api/v1/jobs/kinds/").json()
    assert [k["name"] for k in listed["kinds"]] == ["architecture-review"]
    assert listed["contract"] == {"key": "jsw-job", "version": "1"} and "manager" in listed["seats"]
    assert (listed["environments"], listed["tools"]) == (["main", "worktree", "instance"], ["shell", "web", "write"])
    checked = staff.post("/api/v1/jobs/kinds/check/", {"skill": "architecture-review"}, format="json").json()
    assert checked["found"] is True and JobKind.objects.count() == 1  # a check writes nothing
    assert [e.type for e in Event.objects.order_by("id")] == ["job_kind.created"]
    # JSW-100 (J-9): the check reads any path it is given (an absolute one, ~): settings, the user's, as adding a kind.
    from core.tests.test_agents import client, lead_for, token_for

    token, _ = token_for(scopes=("read", "run", "sync"), label="mgr")
    lead, _ = lead_for()
    for api, who in ((client(token), "mgr"), (lead, "lead-1")):
        refused = api.post("/api/v1/jobs/kinds/check/", {"skill": "~/.ssh"}, format="json")
        assert (refused.status_code, refused.json()) == (403, {"error": f"{who} can't change settings: that is the user's"})
    assert APIClient().post("/api/v1/jobs/kinds/check/", {"skill": "x"}, format="json").status_code == 403


@pytest.mark.django_db
def test_a_kind_is_edited_and_removed_its_jobs_staying_readable(project, staff):  # noqa: F811
    kind = kind_of()
    team = create_team({"name": "t"}, by="s")
    edited = staff.patch(f"/api/v1/jobs/kinds/{kind.pk}/", {"title": "Architecture review", "team": team.pk,
                                                            "drive": "continue", "agent_role": "executor"},
                         format="json")
    assert edited.status_code == 200, edited.json()
    assert (edited.json()["title"], edited.json()["defaults"]["team"]["name"]) == ("Architecture review", "t")
    job = jobs.start_job(project, {"kind": "architecture-review"}, by="s")
    assert (job.title, job.drive, job.team_id, job.agent_role) == ("Architecture review", "continue", team.pk, "executor")
    assert staff.delete(f"/api/v1/jobs/kinds/{kind.pk}/").status_code == 204
    job.refresh_from_db()
    assert (job.kind_id, job.skill) == (None, "architecture-review")  # it keeps what it ran
    shown = APIClient().get(f"/api/v1/jobs/{job.pk}/").json()
    assert (shown["kind"], shown["skill"], shown["type"]) == (None, "architecture-review", "skill")
    assert Event.objects.filter(type="job_kind.removed").get().payload["jobs"] == 1


# --- jobs of a kind, or a prompt ---------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_kinds_defaults_fill_what_the_start_leaves_out_and_the_caller_overrides_them(project):  # noqa: F811
    team = create_team({"name": "t"}, by="s")
    kind_of(args="--since 2026-11-01", team=team.pk, title="Review")
    job = jobs.start_job(project, {"kind": "architecture-review"}, by="s")
    assert (job.args, job.team_id, job.title, job.kind.name) == ("--since 2026-11-01", team.pk, "Review",
                                                                 "architecture-review")
    assert step(job, "plan").note.startswith("/architecture-review --since 2026-11-01\n\n")
    other = jobs.start_job(project, {"kind": JobKind.objects.get().pk, "args": "", "team": None, "title": "Mine"}, by="s")
    assert (other.args, other.team_id, other.title) == ("", None, "Mine")
    assert jobs.payload(other)["kind"] == {"id": other.kind_id, "name": "architecture-review", "title": "Review"}


@pytest.mark.django_db
def test_a_kinds_seats_are_its_jobs_manager_and_its_agents_default_role(project, fake_claude):  # noqa: F811,F401
    kind_of(manager_seat="reviewer", agent_role="executor")
    job = jobs.start_job(project, {"kind": "architecture-review"}, by="s")
    plan = step(job, "plan")
    assert (plan.role, plan.model) == ("reviewer", "sonnet")  # the built-in reviewer seat
    assert "(executor by default)" in plan.note
    jobs.propose(job, [{"id": "a", "title": "A", "brief": "b"}], by="m")
    assert job.__class__.objects.get(pk=job.pk).plan_proposed[0]["role"] == "executor"
    end(plan)
    job = jobs.run_plan(job, [{"op": "add", "title": "B", "brief": "b"}], by="s")
    assert [n["role"] for n in job.plan] == ["executor", "executor"]


@pytest.mark.django_db
def test_a_prompt_job_runs_the_same_steps_with_its_instruction_in_the_skills_place(project, staff):  # noqa: F811
    made = staff.post("/api/v1/projects/app/jobs/", {"prompt": "Find why the station sync stalls on PC2.\nLook at logs."},
                      format="json")
    assert made.status_code == 201, made.json()
    body = made.json()
    assert (body["type"], body["kind"], body["skill"], body["title"]) == (
        "prompt", None, "", "Find why the station sync stalls on PC2.")
    assert body["prompt"].endswith("Look at logs.")
    note = step(Job.objects.get(), "plan").note
    assert note.startswith("Your instruction for this job, written by s when it started")
    assert "Find why the station sync stalls on PC2." in note and "job plan" in note
    assert Event.objects.get(type="job.created").payload.items() >= {"kind": None, "prompt": True, "skill": ""}.items()


@pytest.mark.django_db
def test_a_kind_added_by_a_path_its_run_cant_invoke_is_followed_from_its_file(project, tmp_path):  # noqa: F811
    folder = skill_at(tmp_path / "elsewhere" / "audit", "audit", contract=False)
    job_kinds.create_kind({"skill": str(folder)}, by="s")
    job = jobs.start_job(project, {"kind": "audit", "args": "deps"}, by="s")
    assert job.skill == str(folder)
    assert step(job, "plan").note.startswith(f"This job runs the skill at {folder}: read its SKILL.md first and "
                                             "follow it (as if invoked with: deps)")


@pytest.mark.django_db
def test_a_kind_whose_skill_isnt_found_for_the_project_is_refused_at_its_start(project, tmp_path):  # noqa: F811
    other = Project.objects.create(slug="other", name="Other", repo_path=str(tmp_path / "other"), jira_key="OTH")
    skill_at(Path(other.repo_path) / ".claude" / "skills" / "local", "local")
    job_kinds.create_kind({"skill": "local"}, by="s")  # found in another project's folder
    with pytest.raises(jobs.JobRefused) as refused:
        jobs.start_job(project, {"kind": "local"}, by="s")
    assert refused.value.status == 409 and "isn't found for project app" in str(refused.value)


@pytest.mark.django_db
def test_a_jobs_row_counts_its_agents_running_and_done(project, fake_claude):  # noqa: F811,F401
    kind_of()
    job = jobs.start_job(project, {"kind": "architecture-review"}, by="s")
    jobs.propose(job, PLAN, by="m")
    end(step(job, "plan"))
    job = jobs.run_plan(job, [], by="s")
    jobs.start_agent(job, "backend", by="s")
    jobs.start_agent(job, "frontend", by="s")
    end(job.runs.get(kind="agent", job_node="backend"))
    assert jobs.payload(Job.objects.get(pk=job.pk))["agents"] == {"total": 3, "live": 1, "done": 1}


@pytest.mark.django_db
def test_every_projects_jobs_are_listed_with_their_project_and_kind(project):  # noqa: F811
    kind_of()
    jobs.start_job(project, {"kind": "architecture-review"}, by="s")
    jobs.start_job(project, {"prompt": "Audit it."}, by="s")
    User.objects.create_user("viewer")
    rows = APIClient().get("/api/v1/jobs/").json()["jobs"]
    assert [(r["type"], r["project_name"]) for r in rows] == [("prompt", "App"), ("skill", "App")]
    assert rows[1]["kind"]["name"] == "architecture-review"
