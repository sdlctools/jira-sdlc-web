"""Jobs (JSW-62, ``core.jobs``): a project's job, its manager's steps and its agents as runs, the plan card's edits,
the run token, the step mover's resumes and stops, a terminal job and its take-over, the report."""

import json
import os
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient

from core import agents, job_kinds, jobs, liveness, setup_runs, usage_limit
from core.models import Event, Job, JobKind, Project, Run, Team, WindowWord, WorkerProfile
from core.teams import create_team
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

GONE = 4_194_304  # a process that ran and is gone: past the highest number the kernel gives (pid_max)
PLAN = [{"id": "backend", "title": "Backend", "size": 1200, "brief": "Review core/.", "role": "reviewer"},
        {"id": "frontend", "title": "Frontend", "size": 800, "brief": "Review frontend/src/."},
        {"id": "plugin", "title": "Plugin", "size": "small", "brief": "Review the jsw script."}]


def skill_at(folder: Path, name: str = "architecture-review", *, contract: bool = True,
             description: str = "Runs a read-only review.") -> Path:
    """A skill's folder with its SKILL.md: the frontmatter as the Agent Skills format writes it."""
    folder.mkdir(parents=True, exist_ok=True)
    meta = 'metadata:\n  jsw-job: "1"\n' if contract else ""
    (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {description}\n{meta}---\n\n# {name}\n")
    return folder


def user_skill(name: str = "architecture-review", **more) -> Path:
    return skill_at(Path(os.environ["JSW_CLAUDE_DIR"]) / "skills" / name, name, **more)


def kind_of(name: str = "architecture-review", **more) -> JobKind:
    """The kind ``name``: a user skill of that name, added (once)."""
    found = JobKind.objects.filter(name=name).first()
    if found is not None:
        return found
    user_skill(name)
    return job_kinds.create_kind({"skill": name, **more}, by="s")


def job_of(project, drive="fresh", **more):  # noqa: F811
    kind_of()
    return jobs.start_job(project, {"kind": "architecture-review", "args": "--since 2026-11-01", "drive": drive,
                                    **more}, by="s")


def running_token(run: Run, session: str = "sess-1") -> str:
    """A manager run as its claim leaves it: running on its session, with its job token."""
    token = jobs.new_token(run)
    run.status, run.session_id, run.started, run.heartbeat_at = "running", session, timezone.now(), timezone.now()
    run.save()
    return token


def as_run(token: str, session: str = "sess-1") -> APIClient:
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}", HTTP_X_JSW_CONVERSATION=session)
    return api


def end(run: Run, status: str = "done", **fields) -> Run:
    for key, value in {"status": status, "finished": timezone.now(), **fields}.items():
        setattr(run, key, value)
    run.save()
    jobs.run_ended(run)
    return run


def step(job: Job, node: str) -> Run:
    return job.runs.filter(kind="manager", job_node=node).order_by("-pk").first()


def agent(job: Job, node: str) -> Run:
    return job.runs.filter(kind="agent", job_node=node).order_by("-pk").first()


def proposed_and_run(project, edits=None):  # noqa: F811
    job = job_of(project)
    jobs.propose(job, PLAN, by="m")
    end(step(job, "plan"))
    return jobs.run_plan(job, edits or [], by="s")


# --- starting, the plan step ----------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_web_job_starts_its_plan_step_as_a_manager_run_on_the_manager_seat(project):  # noqa: F811
    job = job_of(project, title="Review 02")
    assert (job.state, job.drive, job.title) == ("planning", "fresh", "Review 02")
    plan = step(job, "plan")
    assert (plan.kind, plan.status, plan.checkout_path, plan.role) == ("manager", "queued", "", "manager")
    assert (plan.model, plan.effort, plan.team) == ("opus", "high", "built-in")  # the built-in manager seat
    assert plan.note.startswith("/architecture-review --since 2026-11-01\n\n")
    assert f"job show {job.pk}" in plan.note and f"job plan {job.pk} --propose - <<'EOF'" in plan.note
    assert "notes-only" in plan.note and "the project's main checkout" in plan.note  # JSW-101
    assert [e.type for e in Event.objects.order_by("id")] == ["job_kind.created", "job.created", "run.queued"]
    assert Event.objects.get(type="run.queued").payload.items() >= {"job": job.pk, "node": "plan", "kind": "manager"}.items()
    # The job's team's manager seat, when the job names one.
    team = create_team({"name": "t", "roles": {"manager": WorkerProfile.objects.get(name="fable-high").pk}}, by="s")
    other = job_of(project, team=team.pk)
    assert (step(other, "plan").model, step(other, "plan").team) == ("claude-fable-5-2", "t")


@pytest.mark.django_db
def test_a_job_is_refused_a_bad_kind_drive_or_a_terminal_start_from_the_app(project, staff):  # noqa: F811
    kind_of()
    for body, why in (({}, "a kind (its name or id) or a prompt"), ({"kind": "nope"}, "no job kind nope"),
                      ({"kind": "architecture-review", "prompt": "x"}, "name one of the two"),
                      ({"skill": "architecture-review"}, "add the skill as a kind"),
                      ({"prompt": "x", "args": "y"}, "args are a skill's"),
                      ({"kind": "architecture-review", "drive": "nope"}, "drive must be"),
                      ({"prompt": "x", "drive": "terminal"}, "driven by the conversation")):
        answer = staff.post("/api/v1/projects/app/jobs/", body, format="json")
        assert answer.status_code == 400 and why in answer.json()["error"], body
    assert APIClient().post("/api/v1/projects/app/jobs/", {"prompt": "x"}, format="json").status_code in (401, 403)
    made = staff.post("/api/v1/projects/app/jobs/", {"kind": "architecture-review"}, format="json")
    assert made.status_code == 201 and made.json()["state"] == "planning"
    assert APIClient().get("/api/v1/projects/app/jobs/").json()["jobs"][0]["skill"] == "architecture-review"
    jobs.propose(Job.objects.get(), PLAN, by="m")
    waiting = APIClient().get("/api/v1/jobs/?state=plan_ready").json()["jobs"]
    assert [(j["state"], j["project_name"]) for j in waiting] == [("plan_ready", "App")]
    assert APIClient().get("/api/v1/jobs/?state=nope").status_code == 400


@pytest.mark.django_db
def test_the_manager_run_gets_its_token_its_prompt_and_no_checkout_lock(project, fake_claude, monkeypatch):  # noqa: F811
    setup_runs.queue_run(project, "survey", by="s")  # the project's main checkout is taken: a job runs beside it
    job = job_of(project)
    plan = step(job, "plan")
    assert setup_runs.run_setup(plan.pk)["status"] == "done"
    called = json.loads(fake_claude.read_text())
    argv = called["argv"]
    assert argv[argv.index("--session-id") + 1] == Run.objects.get(pk=plan.pk).session_id
    # JSW-101 (D1): notes-only, whatever the project's rules: Read, Grep, Glob; never a writing tool or a sub-agent.
    assert argv[argv.index("--disallowedTools") + 1:argv.index("--mcp-config")] == [
        "Write", "Edit", "NotebookEdit", "Agent", "Task", "Monitor"]
    assert argv[argv.index("--allowedTools") + 1:] == ["Read", "Grep", "Glob"]
    assert argv[argv.index("--tools") + 1:argv.index("--append-system-prompt")] == [
        "Read", "Grep", "Glob", "Bash", "AskUserQuestion"]
    assert {"JSW_TOKEN", "JSW_URL", "JSW_JOB", "JSW_PROJECT"} <= set(called["env"])
    assert called["stdin"].startswith("/architecture-review --since 2026-11-01")
    assert called["cwd"] == project.repo_path
    # It ended without proposing a plan: the job stops, and says why.
    job.refresh_from_db()
    assert job.state == "stopped" and "without proposing a plan" in job.stop_reason
    assert job.stop_run_id == plan.pk and job.stopped_from == "planning"


# --- the run's token ------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_job_token_is_bound_to_its_session_its_job_its_step_and_its_run(project):  # noqa: F811
    job = job_of(project)
    token = running_token(step(job, "plan"))
    other = job_of(project)
    nodes = {"nodes": PLAN}
    # Another session, no session: 401 with the reason.
    for session in ("sess-2", ""):
        refused = as_run(token, session).post(f"/api/v1/jobs/{job.pk}/plan/", nodes, format="json")
        assert refused.status_code == 401 and "bound to its own session" in refused.json()["error"]
    # Another job, another step's verb, any other scope: 403.
    assert as_run(token).post(f"/api/v1/jobs/{other.pk}/plan/", nodes, format="json").status_code == 403
    wrong_step = as_run(token).post(f"/api/v1/jobs/{job.pk}/agents/", {"node": "backend"}, format="json")
    assert wrong_step.status_code == 403 and "the start step's" in wrong_step.json()["error"]
    assert as_run(token).post(f"/api/v1/jobs/{job.pk}/plan/run/", {}, format="json").status_code == 403
    other_scope = as_run(token).post("/api/v1/projects/app/instances/", {}, format="json")
    assert other_scope.status_code == 403 and "good only for its own job's verbs" in other_scope.json()["error"]
    # Its own: the plan, proposed as the run.
    made = as_run(token).post(f"/api/v1/jobs/{job.pk}/plan/", nodes, format="json")
    assert made.status_code == 200 and made.json()["state"] == "plan_ready"
    assert Event.objects.filter(type="job.plan_proposed").get().payload["by"] == f"job-{job.pk} plan (run {step(job, 'plan').pk})"
    # The reads work with it; once the run ends, it is gone.
    assert as_run(token).get(f"/api/v1/jobs/{job.pk}/").status_code == 200
    end(step(job, "plan"))
    gone = as_run(token).get(f"/api/v1/jobs/{job.pk}/")
    assert gone.status_code == 401 and "ended with it" in gone.json()["error"]


@pytest.mark.django_db
def test_a_manager_runs_token_adds_items_to_its_own_projects_backlog_recorded_as_the_run(project, staff, tmp_path):  # noqa: F811
    """JSW-100 (D5): a job's manager run's own token holds ``backlog`` on its job's project: its item records the run
    (its job, node and conversation), from the token; another project's backlog and an item's edit are refused, a 403
    with the reason, never a 500 (JSW-62 review: ``backlog.add`` was handed the ``RunUser`` as its user row)."""
    from core.models import BacklogItem

    job = job_of(project)
    run = step(job, "plan")
    token = running_token(run)
    added = as_run(token).post(f"/api/v1/projects/{project.slug}/backlog/items/", {"title": "A finding"}, format="json")
    assert added.status_code == 201, added.json()
    body = added.json()
    assert (body["by"], body["source"], body["added_by_user"]) == (f"job-{job.pk} plan (run {run.pk})", "run", "")
    assert body["added_by"] == {"kind": "run", "session": None, "run": {
        "id": run.pk, "kind": "manager", "job": job.pk, "node": "plan", "issue": None, "conversation": "sess-1"}}
    row = BacklogItem.objects.get()
    assert (row.added_kind, row.added_run_id, row.user_id) == ("run", run.pk, None)
    other = Project.objects.create(slug="other", name="Other", repo_path=str(tmp_path), jira_key="OTH")
    refused = as_run(token).post(f"/api/v1/projects/{other.slug}/backlog/items/", {"title": "x"}, format="json")
    assert refused.status_code == 403 and "its project's backlog" in refused.json()["error"]
    edited = as_run(token).patch(f"/api/v1/projects/{project.slug}/backlog/items/{row.pk}/", {"title": "x"},
                                 format="json")
    assert edited.status_code == 403 and "editing one is staff's or the lead's" in edited.json()["error"]
    assert BacklogItem.objects.get().title == "A finding"


# --- the plan card ---------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_nothing_runs_before_run_and_the_plan_as_run_records_its_edits(project, staff):  # noqa: F811
    job = job_of(project)
    jobs.propose(job, PLAN, by="m")
    end(step(job, "plan"))
    job.refresh_from_db()
    assert job.state == "plan_ready" and job.runs.count() == 1  # the card waits: no start step, no agent
    edits = [{"op": "merge", "nodes": ["frontend", "plugin"], "title": "Clients"},
             {"op": "add", "title": "Docs", "brief": "Read docs/.", "role": "reviewer"},
             {"op": "drop", "node": "backend"},
             {"op": "edit", "node": "a1", "size": 40}]
    ran = staff.post(f"/api/v1/jobs/{job.pk}/plan/run/", {"edits": edits}, format="json")
    assert ran.status_code == 200, ran.json()
    job.refresh_from_db()
    assert [(n["id"], n["title"], n["size"]) for n in job.plan] == [("frontend", "Clients", "800 + small"), ("a1", "Docs", 40)]
    assert job.plan[0]["merged"] == ["frontend", "plugin"] and "## Frontend" in job.plan[0]["brief"]
    assert [e["op"] for e in job.plan_edits] == ["merge", "add", "drop", "edit"] and job.plan_edits[0]["by"] == "s"
    assert job.plan_proposed == jobs._nodes(PLAN)  # the plan as proposed is kept
    assert (job.state, job.plan_run_by) == ("running", "s")
    assert step(job, "start").status == "queued"  # now the start step
    # Twice is refused; so is a bad edit.
    assert staff.post(f"/api/v1/jobs/{job.pk}/plan/run/", {}, format="json").status_code == 409
    with pytest.raises(jobs.JobRefused, match="no node nope"):
        jobs.apply_edits(jobs._nodes(PLAN), [{"op": "drop", "node": "nope"}])
    with pytest.raises(jobs.JobRefused, match="one node at least"):
        jobs.apply_edits(jobs._nodes(PLAN), [{"op": "drop", "node": n["id"]} for n in PLAN])


@pytest.mark.django_db
def test_revise_with_a_note_queues_the_plan_step_again_with_the_note(project, staff):  # noqa: F811
    job = job_of(project)
    jobs.propose(job, PLAN, by="m")
    end(step(job, "plan"))
    answer = staff.post(f"/api/v1/jobs/{job.pk}/plan/revise/", {"note": "three reviewers: backend, frontend, plugin"},
                        format="json")
    assert answer.status_code == 200 and answer.json()["state"] == "planning"
    again = step(job, "plan")
    assert again.status == "queued" and "three reviewers" in again.note and "revise the plan" in again.note
    assert staff.post(f"/api/v1/jobs/{job.pk}/plan/revise/", {"note": ""}, format="json").status_code == 400


@pytest.mark.django_db
def test_the_plan_card_is_the_users_or_the_leads_never_a_managers(project, staff):  # noqa: F811
    job = job_of(project)
    jobs.propose(job, PLAN, by="m")
    user = User.objects.get(username="s")
    session, code = agents.create({"role": "manager", "scopes": ["read", "run"]}, user=user)
    _, token = agents.exchange(code)
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    refused = api.post(f"/api/v1/jobs/{job.pk}/plan/run/", {}, format="json")
    assert refused.status_code == 403 and "has no plan scope" in refused.json()["error"]
    proposed = api.post(f"/api/v1/jobs/{job.pk}/plan/", {"nodes": PLAN}, format="json")
    assert proposed.status_code == 403 and "its manager run's" in proposed.json()["error"]


# --- agents ----------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_agents_start_in_the_run_step_read_only_on_their_roles_seat(project, fake_claude):  # noqa: F811
    job = job_of(project)
    with pytest.raises(jobs.JobRefused, match="agents start in its run step"):
        jobs.start_agent(job, "backend", by="m")
    job = proposed_and_run(project)
    token = running_token(step(job, "start"), "sess-9")
    started = as_run(token, "sess-9").post(f"/api/v1/jobs/{job.pk}/agents/", {"node": "backend"}, format="json")
    assert started.status_code == 201, started.json()
    run = agent(job, "backend")
    assert (run.kind, run.role, run.model, run.effort, run.checkout_path) == ("agent", "reviewer", "sonnet", "high", "")
    assert [e["rule"] for e in run.allowed_tools] == ["Read", "Grep", "Glob"]
    refused = as_run(token, "sess-9").post(f"/api/v1/jobs/{job.pk}/agents/", {"node": "nope"}, format="json")
    assert refused.status_code == 409 and "holds no node nope" in refused.json()["error"]
    twice = as_run(token, "sess-9").post(f"/api/v1/jobs/{job.pk}/agents/", {"node": "backend"}, format="json")
    assert twice.status_code == 409 and "queued already" in twice.json()["error"]
    # Several of a job's agents run side by side in the project's main checkout, read-only, their brief their prompt.
    jobs.start_agent(job, "frontend", by="m", brief="Review frontend/src/views only.")
    assert agent(job, "frontend").status == "queued"
    assert setup_runs.run_setup(run.pk)["status"] == "done"
    called = json.loads(fake_claude.read_text())
    argv = called["argv"]
    # JSW-65: a node is one agent, never sub-agents of its own (the plan is the fan-out); JSW-101: in the main
    # checkout, no shell either.
    assert argv[argv.index("--disallowedTools") + 1:argv.index("--mcp-config")] == [
        "Write", "Edit", "NotebookEdit", "Agent", "Task", "Monitor", "Bash"]
    assert argv[argv.index("--allowedTools") + 1:] == ["Read", "Grep", "Glob"]
    assert "JSW_TOKEN" not in called["env"] and called["cwd"] == project.repo_path
    assert "node backend, Backend" in called["stdin"] and called["stdin"].rstrip().endswith("Review core/.")
    job.refresh_from_db()
    assert next(n for n in job.plan if n["id"] == "frontend")["brief"] == "Review frontend/src/views only."


@pytest.mark.django_db
def test_every_agent_ended_starts_the_report_step_and_its_report_ends_the_job(project, tmp_path):  # noqa: F811
    job = proposed_and_run(project, [{"op": "drop", "node": "plugin"}])
    for node in ("backend", "frontend"):
        jobs.start_agent(job, node, by="m")
    end(step(job, "start"))
    end(agent(job, "backend"), report="backend findings")
    job.refresh_from_db()
    assert job.state == "running"
    end(agent(job, "frontend"), report="frontend findings")
    job.refresh_from_db()
    assert job.state == "reporting" and step(job, "report").status == "queued"
    report = step(job, "report")
    token = running_token(report, "sess-r")
    outside = tmp_path / "elsewhere.md"
    outside.write_text("x")
    refused = as_run(token, "sess-r").post(f"/api/v1/jobs/{job.pk}/report/", {"path": str(outside), "text": "x"},
                                           format="json")
    assert refused.status_code == 400 and "notes folder" in refused.json()["error"]
    notes = tmp_path / "app" / "backlog"
    notes.mkdir()
    (notes / "review-02.md").write_text("# Review 02\n")
    handed = as_run(token, "sess-r").post(f"/api/v1/jobs/{job.pk}/report/",
                                          {"path": str(notes / "review-02.md"), "text": "# Review 02\n"}, format="json")
    assert handed.status_code == 200, handed.json()
    assert handed.json()["report_path"] == "backlog/review-02.md" and handed.json()["report_text"] == "# Review 02\n"
    assert handed.json()["state"] == "reporting"  # done once its run ends
    end(report)
    job.refresh_from_db()
    assert job.state == "done" and job.finished is not None
    detail = jobs.detail(job)
    assert [(n["id"], n["status"]) for n in detail["node_runs"]] == [("backend", "done"), ("frontend", "done")]
    assert [s["step"] for s in detail["steps"]] == ["plan", "start", "report"]


@pytest.mark.django_db
def test_a_start_step_that_left_a_node_without_its_agent_stops_the_job(project):  # noqa: F811
    job = proposed_and_run(project)
    jobs.start_agent(job, "backend", by="m")
    end(step(job, "start"))
    job.refresh_from_db()
    assert job.state == "stopped" and "frontend, plugin" in job.stop_reason


# --- resumable by itself ----------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_an_agent_stopped_on_the_usage_limit_resumes_its_session_at_the_reset(project):  # noqa: F811
    job = proposed_and_run(project, [{"op": "drop", "node": "plugin"}])
    jobs.start_agent(job, "backend", by="m")
    resets = timezone.now() + timedelta(hours=2)
    end(agent(job, "backend"), status="failed", outcome="limit_stopped", session_id="sess-a", limit_window="five_hour",
        limit_resets_at=resets)
    resumed = agent(job, "backend")
    assert (resumed.status, resumed.revises_id is not None, resumed.limit_resume, resumed.not_before) == (
        "queued", True, True, resets)
    job.refresh_from_db()
    assert job.state == "running"
    assert jobs.payload(job)["paused"] == {"window": "five_hour", "resumes_at": resets}
    # A node not started yet waits for the reset too, instead of starting into the limit.
    jobs.start_agent(job, "frontend", by="m")
    assert agent(job, "frontend").not_before == resets
    assert setup_runs.prompt(resumed).startswith("You stopped on the usage limit")


def ran(project, ago: timedelta, took: timedelta, resets=None, kind="executor", usage=None,  # noqa: F811
        **fields):
    """A run of the station that started ``ago`` and ended ``took`` later: on the usage limit when ``resets``. It made
    requests (``usage`` with turns) unless ``usage`` says otherwise."""
    started = timezone.now() - ago
    row = {"status": "failed" if resets else "done", "outcome": "limit_stopped" if resets else "written", **fields}
    return Run.objects.create(project=project, kind=kind, issue_key="APP-1", started=started, finished=started + took,
                              limit_window="five_hour" if resets else "", limit_resets_at=resets,
                              usage={"model": "claude-test", "turns": 2} if usage is None else usage, **row)


@pytest.mark.django_db
def test_a_limit_stop_holds_only_until_a_later_run_ends_without_one(project):  # noqa: F811
    """JSW-64: the hold means "the window is closed now", decided from the records at the moment of queueing."""
    resets = timezone.now() + timedelta(hours=2)
    minute = timedelta(minutes=1)
    # A normal run that ended before the stop, and one that started before it and ended after: no newer evidence.
    ran(project, timedelta(hours=6), minute)
    stop = ran(project, timedelta(hours=4), minute, resets=resets)
    ran(project, timedelta(hours=4, minutes=5), timedelta(minutes=30))
    assert usage_limit.limit_hold() == (resets, "five_hour")
    assert step(job_of(project), "plan").not_before == resets  # queued now: it waits for the reset
    # A run still running after the stop proves nothing yet.
    Run.objects.create(project=project, kind="reviewer", status="running", started=stop.finished + minute)
    assert usage_limit.limit_hold() == (resets, "five_hour")
    # A run of the station (any project's) that started after the stop and ended without one: the window reopened.
    other = Project.objects.create(slug="other", name="Other", repo_path=str(Path(project.repo_path).parent / "o"))
    ran(other, timedelta(hours=3), minute)
    assert usage_limit.limit_hold() is None
    assert step(job_of(project), "plan").not_before is None
    # A later stop is newer evidence, judged the same way.
    later = timezone.now() + timedelta(minutes=50)
    ran(project, timedelta(hours=1), minute, resets=later)
    assert usage_limit.limit_hold() == (later, "five_hour")
    ran(project, timedelta(minutes=30), minute)
    assert usage_limit.limit_hold() is None


@pytest.mark.django_db
def test_runs_queued_under_a_hold_are_released_once_a_later_run_proves_the_window_reopened(project):  # noqa: F811
    """JSW-64: a limit resume's own wait and a run queued under the hold go on the next sweep, not at the reset."""
    job = proposed_and_run(project, [{"op": "drop", "node": "plugin"}])
    jobs.start_agent(job, "backend", by="m")
    resets = timezone.now() + timedelta(hours=3)
    stopped = end(agent(job, "backend"), status="failed", outcome="limit_stopped", session_id="sess-a",
                  limit_window="five_hour", limit_resets_at=resets)
    Run.objects.filter(pk=stopped.pk).update(finished=timezone.now() - timedelta(hours=2))
    resumed = agent(job, "backend")
    jobs.start_agent(job, "frontend", by="m")
    held = agent(job, "frontend")
    assert (resumed.limit_resume, resumed.not_before, held.not_before) == (True, resets, resets)
    assert liveness.sweep(project) == {}  # nothing newer yet: they wait
    job.refresh_from_db()
    assert jobs.payload(job)["paused"]["resumes_at"] == resets
    ran(project, timedelta(hours=1), timedelta(minutes=1))
    found = liveness.sweep(project)
    assert found == {"released": sorted([resumed.pk, held.pk])}
    for run in (resumed, held):
        run.refresh_from_db()
        assert run.status == "queued" and run.not_before <= timezone.now()
    events = {e.subject_id: e.payload for e in Event.objects.filter(type="run.released")}
    assert set(events) == {resumed.pk, held.pk}
    released = next(p for p in events.values() if p["resume"])
    assert (released["job"], released["was"]) == (job.pk, resets.isoformat())
    job.refresh_from_db()
    assert jobs.payload(job)["paused"] is None
    assert liveness.sweep(project) == {}  # once; and liveness counts their queued time from the release


@pytest.mark.django_db
def test_only_a_later_run_that_made_a_request_proves_the_window_reopened(project):  # noqa: F811
    """JSW-69: a run's claim stamps ``started``, so a run that never reached the API ended after the stop too; only
    one whose usage has turns is evidence, else the sweep releases every wait straight into a 429."""
    resets = timezone.now() + timedelta(hours=2)
    minute = timedelta(minutes=1)
    ran(project, timedelta(hours=4), minute, resets=resets)
    waiting = Run.objects.create(project=project, kind="executor", issue_key="APP-2", status="queued",
                                 not_before=resets)
    # Cancelled before any request (its stream held none), failed at its claim, found lost by liveness (no usage).
    ran(project, timedelta(hours=3), minute, usage={"unread": "no request in the stream"}, status="cancelled",
        outcome="")
    ran(project, timedelta(hours=2), timedelta(seconds=1), usage={}, outcome="", error="the claim failed")
    ran(project, timedelta(hours=1), minute, usage={}, status="failed", outcome="", error="lost: no heartbeat")
    ran(project, timedelta(minutes=50), minute, usage={"model": "claude-test", "turns": 0})
    ran(project, timedelta(minutes=40), minute, usage={"turns": None})
    assert usage_limit.limit_hold() == (resets, "five_hour")
    assert usage_limit.release_window_waits(project) == []
    waiting.refresh_from_db()
    assert waiting.not_before == resets and not Event.objects.filter(type="run.released").exists()
    # A later run that made a request and didn't stop on the limit: the window reopened, the wait goes.
    ran(project, timedelta(minutes=30), minute, usage={"model": "claude-test", "turns": 1})
    assert usage_limit.limit_hold() is None
    assert usage_limit.release_window_waits(project) == [waiting.pk]


@pytest.mark.django_db
def test_a_wait_for_a_later_reset_moves_up_to_the_one_that_holds(project):  # noqa: F811
    """Backlog 113 (JSW-177): an older stop's reset, or the week's, is later than the limit that holds now."""
    minute, now = timedelta(minutes=1), timezone.now()
    late, soon = now + timedelta(hours=5), now + timedelta(hours=1)
    waits = [Run.objects.create(project=project, kind="executor", issue_key=f"APP-{n}", status="queued", not_before=at)
             for n, at in enumerate((late, soon, now + timedelta(minutes=30), None))]
    ran(project, timedelta(hours=6), minute, resets=late)
    ran(project, timedelta(hours=5), minute)  # it opened after that one …
    ran(project, timedelta(hours=1), minute, resets=soon)  # … and closed again, until sooner
    assert usage_limit.limit_hold() == (soon, "five_hour")
    assert usage_limit.release_window_waits(project) == [waits[0].pk]
    assert [Run.objects.get(pk=r.pk).not_before for r in waits] == [soon, soon, waits[2].not_before, None]
    [moved] = Event.objects.filter(type="run.released")
    assert (moved.subject_id, moved.payload["was"], moved.payload["not_before"]) == (waits[0].pk, late.isoformat(), soon.isoformat())
    assert "opens before that" in moved.payload["why"]
    assert usage_limit.release_window_waits(project) == []  # once
    ran(project, timedelta(minutes=30), minute)  # and when it opens, all go
    assert sorted(usage_limit.release_window_waits(project)) == [r.pk for r in waits[:3]]


# --- Resume now (JSW-65) ----------------------------------------------------------------------------------------------


def stopped_on_limit(job: Job, node: str, resets) -> Run:
    """``node``'s agent, ended on the usage limit, before the step mover queued its resume."""
    run = agent(job, node)
    Run.objects.filter(pk=run.pk).update(status="failed", outcome="limit_stopped", session_id=f"sess-{node}",
                                         limit_window="five_hour", limit_resets_at=resets, started=timezone.now(),
                                         finished=timezone.now())
    run.refresh_from_db()
    return run


@pytest.mark.django_db
def test_agents_never_get_the_sub_agent_tools_back_from_a_project_rule(project):  # noqa: F811
    from core import tool_rules

    for rule in ("Agent", "Task", "WebFetch(domain:example.com)"):
        tool_rules.set_rule(project, rule=rule, level="project", by="s")
    assert {"Agent", "Task"} <= set(jobs.AGENT_DISALLOWED)
    job = job_of(project)
    allowed, disallowed = jobs.run_tools(job, "agent", project)
    kept = [e["rule"] for e in allowed]
    assert "WebFetch(domain:example.com)" in kept and not {"Agent", "Task"} & set(kept)
    assert {"Agent", "Task"} <= set(disallowed)
    assert "Start no sub-agents" in jobs.AGENT_PROMPT


@pytest.mark.django_db
def test_resume_now_on_a_limit_stopped_job_run_resumes_its_session_at_once(project):  # noqa: F811
    job = proposed_and_run(project, [{"op": "drop", "node": "plugin"}])
    jobs.start_agent(job, "backend", by="m")
    resets = timezone.now() + timedelta(hours=2)
    stopped = stopped_on_limit(job, "backend", resets)
    assert usage_limit.limit_hold() == (resets, "five_hour")
    resumed = setup_runs.queue_resume(stopped, by="lead-3 for admin", resume_now=True)
    assert (resumed.status, resumed.revises_id, resumed.limit_resume, resumed.not_before, resumed.job_id) == (
        "queued", stopped.pk, True, None, job.pk)
    assert setup_runs.prompt(resumed).startswith("You stopped on the usage limit")
    queued = Event.objects.get(type="run.queued", subject_id=resumed.pk).payload
    assert (queued["by"], queued["now"], queued["resume"], queued["revises"]) == ("lead-3 for admin", True, True,
                                                                               stopped.pk)
    word = Event.objects.get(type="limit.window_open").payload
    assert (word["by"], word["run"], word["job"]) == ("lead-3 for admin", stopped.pk, job.pk)
    assert WindowWord.objects.get().by == "lead-3 for admin" and usage_limit.limit_hold() is None
    # It is queued: a second press resumes nothing more, and without --now says so.
    with pytest.raises(setup_runs.RunRefused, match="already queued"):
        setup_runs.queue_resume(stopped, by="s")
    assert setup_runs.queue_resume(stopped, by="s", resume_now=True).pk == resumed.pk
    assert job.runs.filter(revises=stopped).count() == 1


@pytest.mark.django_db
def test_resume_now_releases_the_held_resume_and_nodes_and_a_later_stop_brings_the_hold_back(project):  # noqa: F811
    job = proposed_and_run(project, [{"op": "drop", "node": "plugin"}])
    jobs.start_agent(job, "backend", by="m")
    resets = timezone.now() + timedelta(hours=2)
    stopped = end(agent(job, "backend"), status="failed", outcome="limit_stopped", session_id="sess-a",
                  limit_window="five_hour", limit_resets_at=resets)
    held_resume = agent(job, "backend")
    jobs.start_agent(job, "frontend", by="m")
    held = agent(job, "frontend")  # not started yet: queued behind the hold
    assert (held_resume.not_before, held.not_before) == (resets, resets)
    # Without --now a job's run is resumed after the reset, as any run; its resume is queued already.
    with pytest.raises(setup_runs.RunRefused, match="already queued for the reset: Resume now"):
        setup_runs.queue_resume(stopped, by="s")
    assert setup_runs.queue_resume(stopped, by="admin", resume_now=True).pk == held_resume.pk  # released, not a second
    for run in (held_resume, held):
        run.refresh_from_db()
        assert run.status == "queued" and run.not_before <= timezone.now()
    released = {e.subject_id: e.payload for e in Event.objects.filter(type="run.released")}
    assert set(released) == {held_resume.pk, held.pk}
    assert all(p["by"] == "admin" and p["now"] is True and "Resume now" in p["why"] for p in released.values())
    assert usage_limit.limit_hold() is None and jobs.payload(job)["paused"] is None
    # The window was still closed: a run stops on the limit after the word, and the hold is back by itself.
    later = timezone.now() + timedelta(hours=1)
    ran(project, timedelta(0), timedelta(seconds=5), resets=later)
    assert usage_limit.limit_hold() == (later, "five_hour")
    assert step(job_of(project), "plan").not_before == later  # a new job's run waits again


@pytest.mark.django_db
def test_resume_now_on_a_paused_job_resumes_every_held_node(project, staff):  # noqa: F811
    job = proposed_and_run(project, [{"op": "drop", "node": "plugin"}])
    jobs.start_agent(job, "backend", by="m")
    assert staff.post(f"/api/v1/jobs/{job.pk}/resume/", {}, format="json").status_code == 409  # not paused
    resets = timezone.now() + timedelta(hours=2)
    end(agent(job, "backend"), status="failed", outcome="limit_stopped", session_id="sess-a",
        limit_window="five_hour", limit_resets_at=resets)
    jobs.start_agent(job, "frontend", by="m")
    job.refresh_from_db()
    assert jobs.payload(job)["paused"]["resumes_at"] == resets
    answer = staff.post(f"/api/v1/jobs/{job.pk}/resume/", {}, format="json")
    assert answer.status_code == 200, answer.json()
    assert answer.json()["paused"] is None
    assert all(r.not_before is None or r.not_before <= timezone.now() for r in job.runs.filter(status="queued"))
    assert {r.job_node for r in job.runs.filter(status="queued", kind="agent")} == {"backend", "frontend"}
    resumed = Event.objects.get(type="job.resumed").payload
    assert (resumed["by"], resumed["now"]) == ("s", True)
    assert Event.objects.get(type="limit.window_open").payload["job"] == job.pk
    assert staff.post(f"/api/v1/jobs/{job.pk}/resume/", {"now": False}, format="json").status_code == 400


@pytest.mark.django_db
def test_the_lead_with_run_scope_may_resume_now_a_session_without_it_is_refused(project, staff):  # noqa: F811
    from core.tests.test_agents import lead_for, token_for, client

    job = proposed_and_run(project, [{"op": "drop", "node": "plugin"}])
    jobs.start_agent(job, "backend", by="m")
    stopped = stopped_on_limit(job, "backend", timezone.now() + timedelta(hours=2))
    url = f"/api/v1/projects/app/runs/{stopped.pk}/resume/"
    token, _ = token_for(scopes=("read", "answer"), label="no-run")
    refused = client(token).post(url, {"now": True}, format="json")
    assert refused.status_code == 403 and "run" in refused.json()["error"]
    assert client(token).post(f"/api/v1/jobs/{job.pk}/resume/", {}, format="json").status_code == 403
    assert staff.post(url, {"now": "yes"}, format="json").status_code == 400
    lead, session = lead_for()
    answer = lead.post(url, {"now": True}, format="json")
    assert answer.status_code == 201, answer.json()
    assert answer.json()["not_before"] is None and answer.json()["revises"] == stopped.pk
    by = Event.objects.get(type="run.queued", subject_id=answer.json()["id"]).payload["by"]
    assert by.startswith(session.label) and WindowWord.objects.get().by == by
    # Staff always may (a second press releases nothing new: the resume is queued).
    assert staff.post(url, {"now": True}, format="json").status_code == 201


@pytest.mark.django_db
def test_a_lost_run_resumes_once_then_stops_and_retry_carries_it_on(project, staff):  # noqa: F811
    job = proposed_and_run(project, [{"op": "drop", "node": "plugin"}])
    jobs.start_agent(job, "backend", by="m")
    first = agent(job, "backend")
    lost = liveness.LOST_RUNNING + "no heartbeat for 45 s"
    end(first, status="failed", session_id="sess-a", pid=GONE, error=lost)
    again = agent(job, "backend")
    assert (again.pk != first.pk, again.lost_resume, again.revises_id) == (True, True, first.pk)
    assert setup_runs.prompt(again).startswith("Your run stopped when the app lost it")
    end(again, status="failed", session_id="sess-a", pid=GONE, error=lost)
    job.refresh_from_db()
    assert job.state == "stopped" and "lost again" in job.stop_reason and job.stop_run_id == again.pk
    retried = staff.post(f"/api/v1/jobs/{job.pk}/retry/", {}, format="json")
    assert retried.status_code == 200 and retried.json()["state"] == "running"
    fresh = agent(job, "backend")
    assert (fresh.status, fresh.revises_id, fresh.lost_resume, fresh.note) == ("queued", None, False, first.note)


@pytest.mark.django_db
def test_the_works_own_failure_stops_the_job_and_wakes_whoever_drives(project):  # noqa: F811
    job = proposed_and_run(project)
    jobs.start_agent(job, "backend", by="m")
    end(agent(job, "backend"), status="failed", error="exit 1: the reviewer gave up")
    job.refresh_from_db()
    assert job.state == "stopped" and "gave up" in job.stop_reason
    stopped = Event.objects.get(type="job.stopped")
    assert stopped.payload["from"] == "running" and stopped.payload["run"] == agent(job, "backend").pk


@pytest.mark.django_db
def test_the_liveness_sweep_resumes_a_lost_job_run_after_a_restart(project):  # noqa: F811
    job = job_of(project)
    plan = step(job, "plan")
    Run.objects.filter(pk=plan.pk).update(status="running", session_id="sess-p", pid=GONE, started=timezone.now() - timedelta(hours=1),
                                          heartbeat_at=timezone.now() - timedelta(minutes=5))
    found = liveness.sweep(project)
    assert found["runs"] == [plan.pk] and found["jobs"] == [job.pk]
    resumed = step(job, "plan")
    assert (resumed.revises_id, resumed.lost_resume) == (plan.pk, True)


@pytest.mark.django_db
def test_a_continue_job_resumes_one_manager_conversation_step_by_step(project, fake_claude):  # noqa: F811
    job = job_of(project, drive="continue")
    first = step(job, "plan")
    setup_runs.run_setup(first.pk)  # it ends without a plan: stopped, but its session is the job's now
    job.refresh_from_db()
    first.refresh_from_db()
    assert job.session_id == first.session_id
    Job.objects.filter(pk=job.pk).update(state="planning", stop_reason="", stop_run=None)
    jobs.propose(job, PLAN, by="m")
    jobs.run_plan(job, [], by="s")
    start = step(job, "start")
    assert not start.note.startswith("/architecture-review")  # the conversation was given the skill already
    setup_runs.run_setup(start.pk)
    argv = json.loads(fake_claude.read_text())["argv"]
    assert argv[argv.index("--resume") + 1] == job.session_id


# --- a terminal job ---------------------------------------------------------------------------------------------------


def terminal_driver(conversation="conv-1"):
    """The lead, bound to ``conversation``: since JSW-100 (D4) starting a job is ``plan``, so a terminal job's driver is
    the lead conversation."""
    from core.tests.test_agents import lead_for

    api, session = lead_for(conversation)
    return agents.AgentSession.objects.get(pk=session.pk), api


@pytest.mark.django_db
def test_a_terminal_job_is_the_same_job_driven_by_its_conversation(project, staff, tmp_path):  # noqa: F811
    from core.tests.test_agents import client, token_for

    session, api = terminal_driver()
    kind_of()
    made = api.post("/api/v1/projects/app/jobs/", {"kind": "architecture-review", "drive": "terminal",
                                                    "cwd": str(tmp_path / "app")}, format="json")
    assert made.status_code == 201, made.json()
    job = Job.objects.get(pk=made.json()["id"])
    assert (job.driver_id, job.session_id, job.runs.count()) == (session.pk, "conv-1", 0)  # no manager run: it drives
    assert api.post(f"/api/v1/jobs/{job.pk}/plan/", {"nodes": PLAN[:2]}, format="json").status_code == 200
    token, _ = token_for(scopes=("read", "run"), label="other")
    refused = client(token).post(f"/api/v1/jobs/{job.pk}/plan/run/", {}, format="json")
    assert (refused.status_code, refused.json()) == (403, {"error": "other has no plan scope"})
    refused = client(token).post(f"/api/v1/jobs/{job.pk}/plan/", {"nodes": PLAN[:2]}, format="json")
    assert refused.status_code == 403 and "is driven by" in refused.json()["error"]
    # JSW-100 (D6): the conversation that proposed the plan doesn't approve it, nor revise it: the user does.
    for verb, body in (("run", {}), ("revise", {"note": "smaller"})):
        refused = api.post(f"/api/v1/jobs/{job.pk}/plan/{verb}/", body, format="json")
        assert refused.status_code == 403 and "proposed its plan" in refused.json()["error"], verb
    assert staff.post(f"/api/v1/jobs/{job.pk}/plan/run/", {}, format="json").status_code == 200
    assert api.post(f"/api/v1/jobs/{job.pk}/agents/", {"node": "backend"}, format="json").status_code == 201
    # The app can't take over while the conversation is still calling it; once it has gone quiet, it can.
    assert api.post(f"/api/v1/jobs/{job.pk}/take-over/", {}, format="json").status_code == 403  # the user's
    refused = staff.post(f"/api/v1/jobs/{job.pk}/take-over/", {}, format="json")
    assert refused.status_code == 409 and "take over once it has ended" in refused.json()["error"]
    agents.AgentSession.objects.filter(pk=session.pk).update(last_call_at=timezone.now() - timedelta(minutes=10))
    taken = staff.post(f"/api/v1/jobs/{job.pk}/take-over/", {}, format="json")
    assert taken.status_code == 200 and taken.json()["drive"] == "continue"
    start = step(job, "start")  # the step due, resuming the terminal conversation where it ran
    assert (start.checkout_path, start.status) == (str(tmp_path / "app"), "queued")
    assert jobs.claim_session(Run.objects.get(pk=start.pk)) == ("conv-1", True)


@pytest.mark.django_db
def test_job_start_cancel_retry_and_resume_are_plan_and_a_lane_refuses_an_issueless_run(project, staff):  # noqa: F811
    """JSW-100 (D4): a job's start, cancel, retry and resume need ``plan`` (staff and the live lead), so a manager is
    refused each, whatever its lane; and an issue-less ``run`` is refused to a session with a lane."""
    from core.actors import Actor, refusal
    from core.tests.test_agents import client, lead_for, token_for

    kind_of()
    body = {"kind": "architecture-review", "drive": "fresh"}
    laned, laned_session = token_for(scopes=("read", "run"), lane=["APP-1"], label="laned")
    anyissue, _ = token_for(scopes=("read", "run"), label="anyissue")
    for token, label in ((laned, "laned"), (anyissue, "anyissue")):
        refused = client(token).post("/api/v1/projects/app/jobs/", body, format="json")
        assert (refused.status_code, refused.json()) == (403, {"error": f"{label} has no plan scope"})
    job = job_of(project)
    end(step(job, "plan"), status="failed", error="x")
    job.refresh_from_db()
    assert job.state == "stopped"
    for verb in ("cancel", "retry", "resume"):
        for token, label in ((laned, "laned"), (anyissue, "anyissue")):
            refused = client(token).post(f"/api/v1/jobs/{job.pk}/{verb}/", {}, format="json")
            assert (refused.status_code, refused.json()) == (403, {"error": f"{label} has no plan scope"}), verb
    lead, _ = lead_for()
    assert lead.post(f"/api/v1/jobs/{job.pk}/retry/", {}, format="json").status_code == 200
    assert lead.post(f"/api/v1/jobs/{job.pk}/cancel/", {}, format="json").status_code == 200
    made = lead.post("/api/v1/projects/app/jobs/", body, format="json")
    assert made.status_code == 201, made.json()
    assert Job.objects.get(pk=made.json()["id"]).by.startswith("lead-")
    # The lane: an issue run outside it, and a run on no issue at all, are refused.
    agent = Actor("agent", None, laned_session)
    assert refusal(agent, "run", "APP-1") == ""
    assert refusal(agent, "run", "APP-2") == "APP-2 isn't in laned's lane (APP-1)"
    assert refusal(agent, "run") == "laned has a lane (APP-1): a run on no issue isn't in it"
    assert refusal(Actor("agent", None, _session_of(anyissue)), "run") == ""


def _session_of(token: str):
    from core.models import AgentSession

    return AgentSession.objects.get(token_hash=agents._hash(token))


@pytest.mark.django_db
def test_a_terminal_jobs_report_ends_it(project, tmp_path):  # noqa: F811
    session, api = terminal_driver()
    job = jobs.start_job(project, {"prompt": "Review it.", "drive": "terminal"}, by="s",
                         actor=type("A", (), {"session": session})())
    jobs.propose(job, PLAN[:1], by="t")
    jobs.run_plan(job, [], by="t")
    jobs.start_agent(job, "backend", by="t")
    end(agent(job, "backend"))
    job.refresh_from_db()
    assert job.state == "reporting" and not job.runs.filter(kind="manager").exists()
    notes = tmp_path / "app" / "backlog"
    notes.mkdir()
    (notes / "r.md").write_text("r")
    answer = api.post(f"/api/v1/jobs/{job.pk}/report/", {"path": str(notes / "r.md"), "text": "r"}, format="json")
    assert answer.status_code == 200 and answer.json()["state"] == "done"


@pytest.mark.django_db
def test_cancel_cancels_the_job_and_its_live_runs(project, staff):  # noqa: F811
    job = job_of(project)
    answer = staff.post(f"/api/v1/jobs/{job.pk}/cancel/", {}, format="json")
    assert answer.status_code == 200 and answer.json()["state"] == "cancelled"
    assert step(job, "plan").status == "cancelled"
    assert staff.post(f"/api/v1/jobs/{job.pk}/cancel/", {}, format="json").status_code == 409


@pytest.mark.django_db
def test_a_jobs_run_is_not_revised_or_resumed_by_hand(project):  # noqa: F811
    job = job_of(project)
    run = end(step(job, "plan"), status="failed", error="x", session_id="s1")
    with pytest.raises(setup_runs.RunRefused, match=f"run {run.pk} is job {job.pk}'s, which goes on as one: its page has Retry and Resume"):
        setup_runs.queue_revision(run, by="s", note="again")
    with pytest.raises(setup_runs.RunRefused, match="queued by its job"):
        setup_runs.queue_run(project, "agent", by="s")


@pytest.mark.django_db
def test_a_team_takes_a_manager_seat():
    team = create_team({"name": "jobs", "roles": {"manager": WorkerProfile.objects.get(name="opus-high").pk}}, by="s")
    assert Team.objects.get(pk=team.pk).manager.name == "opus-high"


@pytest.mark.django_db
def test_the_conversation_that_proposed_a_plan_never_runs_it_after_a_take_over_or_a_new_lead_code(project, staff, tmp_path):  # noqa: F811
    """JSW-100 (D6, review): the proposer is the job's conversation, whatever the drive and whatever its session row:
    after the user's Take over (drive ``continue``), and after a new lead code redeemed in the same conversation."""
    from core.tests.test_agents import lead_for

    session, api = terminal_driver()
    kind_of()
    made = api.post("/api/v1/projects/app/jobs/", {"kind": "architecture-review", "drive": "terminal",
                                                    "cwd": str(tmp_path / "app")}, format="json")
    job = Job.objects.get(pk=made.json()["id"])
    assert api.post(f"/api/v1/jobs/{job.pk}/plan/", {"nodes": PLAN[:2]}, format="json").status_code == 200
    # (a) the user takes it over: the app drives it on, the conversation is still the proposer.
    agents.AgentSession.objects.filter(pk=session.pk).update(last_call_at=timezone.now() - timedelta(minutes=10))
    assert staff.post(f"/api/v1/jobs/{job.pk}/take-over/", {}, format="json").json()["drive"] == "continue"
    for verb, body in (("run", {}), ("revise", {"note": "smaller"})):
        refused = api.post(f"/api/v1/jobs/{job.pk}/plan/{verb}/", body, format="json")
        assert refused.status_code == 403 and "proposed its plan" in refused.json()["error"], verb
    # (b) a new lead code in the same conversation: another session row, the same conversation.
    again, new_session = lead_for("conv-1", label="lead-again")
    assert new_session.pk != session.pk
    for verb, body in (("run", {}), ("revise", {"note": "smaller"})):
        refused = again.post(f"/api/v1/jobs/{job.pk}/plan/{verb}/", body, format="json")
        assert refused.status_code == 403 and "proposed its plan" in refused.json()["error"], verb
    # A lead in another conversation may, as staff may.
    other, _ = lead_for("conv-2", label="lead-other")
    assert other.post(f"/api/v1/jobs/{job.pk}/plan/run/", {}, format="json").status_code == 200


@pytest.mark.django_db
def test_cancelling_a_jobs_run_follows_the_jobs_cancel_rule(project, staff):  # noqa: F811
    """JSW-100 (D4, review): a job's run, its manager run included, is cancelled under the job's cancel rule (``plan``),
    as its resume is: a manager with ``run`` and no lane is refused; the lead may."""
    from core.tests.test_agents import client, lead_for, token_for

    job = job_of(project)
    run = step(job, "plan")
    token, _ = token_for(scopes=("read", "run"), label="mgr")
    url = f"/api/v1/projects/app/runs/{run.pk}/cancel/"
    refused = client(token).post(url, {}, format="json")
    assert (refused.status_code, refused.json()) == (403, {"error": "mgr has no plan scope"})
    run.refresh_from_db()
    assert run.status == "queued"
    lead, _ = lead_for()
    assert lead.post(url, {}, format="json").status_code == 200
    assert Run.objects.get(pk=run.pk).status == "cancelled"


@pytest.mark.django_db
def test_a_runs_backlog_right_needs_its_project_named(project):  # noqa: F811
    """JSW-100 (review): a job's run adds to its own project's backlog only; a check that names no project refuses."""
    from core.actors import Actor, refusal

    run = step(job_of(project), "plan")
    actor = Actor("run", RunUserFor(run), run=run)
    assert refusal(actor, "backlog", project=project) == ""
    assert "its project's backlog" in refusal(actor, "backlog")


def RunUserFor(run):  # noqa: N802
    from core.actors import RunUser

    return RunUser(run)
