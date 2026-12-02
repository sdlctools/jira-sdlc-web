"""A job's environment and its runs' tools (JSW-101, D1; R-4, R-11, R-17): the main checkout (notes-only), a dedicated
worktree or instance made at the start, held for the job's runs, released at its end, wiped by the user; the tools each
run is given per environment and kind; jsw allowed by its absolute path; the slot tags per kind."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from dagster import DagsterInstance, build_sensor_context
from django.utils import timezone

from core import asks, jobs, setup_runs, tool_rules
from core.instance_ops import run_op
from core.models import Event, Instance, Job, Run, RunAsk
from core.tests.test_instance_ops import _branches, project  # noqa: F401 - fixtures
from core.tests.test_instances import home, staff  # noqa: F401 - fixtures

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))  # the repository root, where pipeline/ is

from pipeline.setup import SETUP_RUN_KEY, setup_queue, setup_run_request  # noqa: E402

PLAN = [{"id": "a", "title": "A", "brief": "Probe the login."}, {"id": "b", "title": "B", "brief": "Probe the API."}]


@pytest.fixture
def envs(settings, tmp_path, project):  # noqa: F811
    settings.JSW_JOB_ENVS_ROOT = tmp_path / "job-envs"
    settings.JSW_DATA_ROOT = tmp_path / "data"
    project.default_base_branch = "development"
    project.save()
    return tmp_path / "job-envs"


def start(project, environment="main", tools=None, **more):  # noqa: F811
    body = {"prompt": "Probe the app.", "environment": environment, **more}
    if tools is not None:
        body["tools"] = tools
    return jobs.start_job(project, body, by="s")


def made(job: Job) -> Job:
    """Its environment's make, run as Dagster would: the job moves on at its end."""
    op = job.env.ops.get(action="make", status="queued")
    run_op(op.pk)
    job.refresh_from_db()
    return job


def to_running(job: Job) -> Job:
    """Plan proposed and run, the start step ended: the job's run step, before any agent starts."""
    jobs.propose(job, PLAN, by="m")
    jobs.run_plan(job, [], by="s")
    job.refresh_from_db()
    return job


def manager_of(job: Job, node: str) -> Run:
    return job.runs.get(kind="manager", job_node=node)


def rules(entries) -> list[str]:
    return [e["rule"] for e in entries]


# --- the tools, per environment and kind ------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_tools_a_run_is_given_per_environment_and_kind(project, envs):  # noqa: F811
    main = start(project)
    allowed, disallowed = jobs.run_tools(main, "manager", project)
    assert (rules(allowed), disallowed) == (["Read", "Grep", "Glob"], ["Write", "Edit", "NotebookEdit", "Agent", "Task"])
    allowed, disallowed = jobs.run_tools(main, "agent", project)
    assert (rules(allowed), disallowed) == (["Read", "Grep", "Glob"],
                                            ["Write", "Edit", "NotebookEdit", "Agent", "Task", "Bash"])
    # A dedicated environment, no box ticked: the same as the main checkout's.
    bare = start(project, "worktree")
    assert jobs.run_tools(bare, "agent", project) == jobs.run_tools(main, "agent", project)
    shell = start(project, "worktree", ["shell"])
    allowed, disallowed = jobs.run_tools(shell, "agent", project)
    assert (rules(allowed), disallowed) == (["Read", "Grep", "Glob"], ["Write", "Edit", "NotebookEdit", "Agent", "Task"])
    every = start(project, "instance", ["web", "write", "shell"])
    assert every.tools == ["shell", "web", "write"]  # kept in the boxes' order
    allowed, disallowed = jobs.run_tools(every, "agent", project)
    assert rules(allowed) == ["Read", "Grep", "Glob", "WebFetch", "WebSearch", "Write", "Edit", "Bash"]
    assert disallowed == ["NotebookEdit", "Agent", "Task"]
    # The manager is fixed, whatever the boxes and the project's rules.
    tool_rules.set_rule(project, rule="WebSearch", level="project", by="s")
    allowed, disallowed = jobs.run_tools(every, "manager", project)
    assert (rules(allowed), disallowed) == (["Read", "Grep", "Glob"], ["Write", "Edit", "NotebookEdit", "Agent", "Task"])
    assert "WebSearch" in rules(jobs.run_tools(main, "agent", project)[0])  # an agent keeps the project's read rules


@pytest.mark.django_db
def test_a_start_refuses_boxes_out_of_a_dedicated_environment(project, envs, tmp_path):  # noqa: F811
    for body, why in (({"environment": "main", "tools": ["write"]}, "go with a dedicated environment"),
                      ({"environment": "worktree", "tools": ["sudo"]}, "unknown box(es) sudo"),
                      ({"environment": "worktree", "tools": "write"}, "a list of the extended boxes"),
                      ({"environment": "laptop"}, "environment must be one of main, worktree, instance")):
        with pytest.raises(jobs.JobRefused, match=r"" + why.replace("(", r"\(").replace(")", r"\)")):
            jobs.start_job(project, {"prompt": "x", **body}, by="s")
    os.remove(Path(project.repo_path) / "stack")
    with pytest.raises(jobs.JobRefused, match="has no ./stack: an instance needs one"):
        start(project, "instance")
    assert not Job.objects.exists() and not Instance.objects.filter(kind="job").exists()


@pytest.mark.django_db
def test_a_kinds_environment_is_the_default_and_new_job_overrides_it(project, envs, monkeypatch, tmp_path):  # noqa: F811
    from core import job_kinds

    monkeypatch.setenv("JSW_CLAUDE_DIR", str(tmp_path / "claude"))
    skill = tmp_path / "claude" / "skills" / "pentest"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: pentest\ndescription: Probes it.\n---\n")
    kind = job_kinds.create_kind({"skill": "pentest", "environment": "instance"}, by="s")
    assert job_kinds.payload(kind, checked=False)["defaults"]["environment"] == "instance"
    assert jobs.start_job(project, {"kind": "pentest"}, by="s").environment == "instance"
    assert jobs.start_job(project, {"kind": "pentest", "environment": "main"}, by="s").environment == "main"


# --- the main checkout: notes-only -------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_main_checkout_job_starts_at_once_notes_only_and_its_agents_have_no_shell(project, envs):  # noqa: F811
    job = start(project)
    assert job.env is None and job.environment == "main"
    plan = manager_of(job, "plan")
    assert (plan.checkout_path, rules(plan.allowed_tools)) == ("", ["Read", "Grep", "Glob"])
    assert plan.disallowed_tools == ["Write", "Edit", "NotebookEdit", "Agent", "Task"]
    argv = setup_runs.command(plan, Path("/tmp/mcp.json"))
    assert argv[argv.index("--disallowedTools") + 1:argv.index("--mcp-config")] == plan.disallowed_tools
    assert "--propose - <<'EOF'" in plan.note and "You have no Write or Edit tool" in plan.note
    assert jobs.detail(job)["environment"] == {"kind": "main", "tools": [], "path": None, "branch": None,
                                               "state": "main", "instance": None, "op": None, "error": "",
                                               "can_wipe": False}
    job = to_running(job)
    run = jobs.start_agent(job, "a", by="m")
    assert "Bash" in run.disallowed_tools and run.checkout_path == ""
    assert "the project's main checkout, which no job run writes in" in setup_runs.prompt(run)
    assert "you have no shell and no writing tool" in setup_runs.prompt(run)


@pytest.mark.django_db
def test_jsw_is_allowed_to_the_manager_by_its_path_and_any_other_command_refused_without_a_card(project, envs):  # noqa: F811
    job = start(project)
    run = manager_of(job, "plan")
    run.status, run.started = "running", timezone.now()
    run.save()
    path = tool_rules.jsw_path()
    call = asks.file_ask(run, {"tool_name": "Bash", "input": {"command": f"bash {path} job show {job.pk}"}})
    assert (call.status, call.decided_by, call.rule, call.tool_rule_id) == ("allowed", "rule:own:jsw", "jsw", None)
    report = f"bash {path} job report {job.pk} - <<'EOF'\n# Report\nIt's done.\nEOF"
    assert asks.file_ask(run, {"tool_name": "Bash", "input": {"command": report}}).status == "allowed"
    for command in ("rm -rf backlog", f"bash {path} job show 1; rm -rf ~", "git commit -am x"):
        refused = asks.file_ask(run, {"tool_name": "Bash", "input": {"command": command}})
        assert (refused.status, refused.decided_by) == ("denied", "environment"), command
        assert f"no shell command but jsw, as a plain command: bash {path}" in refused.message
        assert asks.ask_for_permit(refused)["status"] == "denied"
    write = asks.file_ask(run, {"tool_name": "Write", "input": {"file_path": "/x", "content": "y"}})
    assert write.status == "denied" and "a job's manager is notes-only" in write.message
    # A question still reaches the human; another tool still asks.
    question = asks.file_ask(run, {"tool_name": "AskUserQuestion", "input": {"questions": [
        {"question": "Which?", "header": "H", "options": [{"label": "a"}, {"label": "b"}], "multiSelect": False}]}})
    assert question.status == "pending"
    assert asks.file_ask(run, {"tool_name": "WebSearch", "input": {"query": "x"}}).status == "pending"
    assert Event.objects.filter(type="ask.answered", payload__by="environment").count() == 4
    # Another run's jsw call is no job manager's: a card, as before.
    executor = Run.objects.create(project=project, kind="survey", status="running")
    assert asks.file_ask(executor, {"tool_name": "Bash", "input": {"command": f"bash {path} status"}}).status == "pending"


@pytest.mark.django_db
def test_the_report_is_handed_as_text_and_kept_by_the_app(project, envs):  # noqa: F811
    job = to_running(start(project))
    for node in ("a", "b"):
        run = jobs.start_agent(job, node, by="m")
        run.status, run.finished = "done", timezone.now()
        run.save()
        jobs.run_ended(run)
    job.refresh_from_db()
    assert job.state == "reporting"
    job = jobs.hand_report(job, None, "# Findings\n\nNone.", by="m")
    assert job.report_path == ""
    assert jobs.report_text(job) == "# Findings\n\nNone." and jobs.payload(job)["report"] == f"jobs/{job.pk}/report.md"
    assert Event.objects.get(type="job.report").payload["path"] is None


# --- a dedicated environment: made, held, released, wiped ---------------------------------------------------------------


@pytest.mark.django_db
def test_an_instance_environment_is_made_held_released_and_wiped(project, envs, home):  # noqa: F811
    job = start(project, "instance", ["write"])
    env = job.env
    wt = str(envs / "demo" / f"job-{job.pk}")
    assert (env.kind, env.worktree_path, env.branch, env.state) == ("job", wt, f"job/{job.pk}", "absent")
    assert not job.runs.exists()  # nothing runs before it is made
    assert jobs.detail(job)["environment"]["state"] == "making"
    jobs.advance(job)
    assert not job.runs.exists()

    job = made(job)
    env.refresh_from_db()
    assert os.path.isdir(wt) and _branches(project.repo_path).count(f"job/{job.pk}") == 1
    assert subprocess.run(["git", "-C", wt, "branch", "--show-current"], capture_output=True,
                          text=True).stdout.strip() == f"job/{job.pk}"
    assert (env.state, env.owner) == ("running", wt)  # its own N, claimed through instance.sh
    assert env.urls == {"web": f"http://127.0.0.1:2000{env.n}/"}
    shown = jobs.detail(job)["environment"]
    assert (shown["state"], shown["path"], shown["instance"]["n"], shown["can_wipe"]) == ("ready", wt, env.n, False)
    # Held for its runs: the manager works there, notes-only; an agent with the write box writes there.
    plan = manager_of(job, "plan")
    assert plan.checkout_path == wt and rules(plan.allowed_tools) == ["Read", "Grep", "Glob"]
    assert "the job's dedicated worktree, with its own instance of the stack, " + wt in plan.note
    job = to_running(job)
    agent = jobs.start_agent(job, "a", by="m")
    assert agent.checkout_path == wt and jobs.writes(agent.allowed_tools)
    assert "You may read, write, edit and run commands here" in setup_runs.prompt(agent)
    # Wiped only once the job has ended.
    with pytest.raises(jobs.JobRefused, match="wiped once the job has ended"):
        jobs.wipe_environment(job, by="s")

    # Released at its end: the instance stopped, the worktree kept.
    jobs.cancel(job, by="s")
    job.refresh_from_db()
    stop = env.ops.get(action="stop")
    run_op(stop.pk)
    env.refresh_from_db()
    assert env.state == "stopped" and os.path.isdir(wt)
    shown = jobs.detail(job)["environment"]
    assert (shown["state"], shown["can_wipe"]) == ("released", True)
    jobs.release_environment(job)
    assert env.ops.filter(action="stop").count() == 1  # idempotent: nothing runs

    # The user's Wipe: torn down, the worktree and its branch removed, the row kept, wiped.
    op = jobs.wipe_environment(job, by="s")
    assert run_op(op.pk)["status"] == "done"
    env.refresh_from_db()
    assert env.state == "wiped" and not os.path.exists(wt) and f"job/{job.pk}" not in _branches(project.repo_path)
    job = Job.objects.get(pk=job.pk)
    assert jobs.detail(job)["environment"]["state"] == "wiped"
    with pytest.raises(jobs.JobRefused):
        jobs.wipe_environment(job, by="s")


@pytest.mark.django_db
def test_a_worktree_environment_has_no_instance_and_its_wipe_is_an_api_call(project, envs, staff):  # noqa: F811
    job = made(start(project, "worktree"))
    env = job.env
    assert os.path.isdir(env.worktree_path) and env.n is None and env.urls == {}
    assert jobs.detail(job)["environment"]["instance"] is None
    assert staff.post(f"/api/v1/jobs/{job.pk}/environment/wipe/", {}, format="json").status_code == 409
    jobs.cancel(job, by="s")
    assert not env.ops.filter(action="stop").exists()  # no instance to stop
    wiped = staff.post(f"/api/v1/jobs/{job.pk}/environment/wipe/", {}, format="json")
    assert wiped.status_code == 200 and wiped.json()["environment"]["op"]["action"] == "wipe"
    # The Instances tab never makes one, nor offers to.
    made_by_hand = staff.post(f"/api/v1/projects/demo/instances/{env.pk}/ops/", {"action": "make"}, format="json")
    assert made_by_hand.status_code == 400 and "made by its job" in made_by_hand.json()["error"]


@pytest.mark.django_db
def test_a_make_that_fails_stops_the_job_and_retry_makes_it_again(project, envs):  # noqa: F811
    project.default_base_branch = "release"  # no such branch, here or on origin
    project.save()
    job = made(start(project, "worktree"))
    assert job.state == "stopped" and job.stop_reason.startswith("its environment couldn't be made: git worktree add")
    assert jobs.detail(job)["environment"]["state"] == "failed" and not job.runs.exists()
    subprocess.run(["git", "-C", project.repo_path, "branch", "release", "development"], check=True)
    job = jobs.retry(job, by="s")
    assert job.state == "planning" and not job.runs.exists()
    assert job.env.ops.filter(action="make").count() == 2
    job = made(job)
    assert job.state == "planning" and manager_of(job, "plan").checkout_path == job.env.worktree_path


@pytest.mark.django_db
def test_a_make_again_keeps_a_worktree_already_there_and_refuses_another(project, envs):  # noqa: F811
    job = made(start(project, "worktree"))
    jobs.cancel(job, by="s")
    from core.instance_ops import queue_op

    op = queue_op(job.env, "make", by="s")
    run_op(op.pk)
    op.refresh_from_db()
    assert op.status == "done" and "is made already: kept" in open(op.log_path).read()
    subprocess.run(["git", "-C", job.env.worktree_path, "switch", "-q", "-c", "elsewhere"], check=True)
    op = queue_op(job.env, "make", by="s")
    run_op(op.pk)
    op.refresh_from_db()
    assert op.status == "failed" and "is on elsewhere, not job/" in op.error


# --- the slots ------------------------------------------------------------------------------------------------------


def test_the_slot_tags_per_kind():
    write = [{"rule": "Read", "source": "fixed", "id": None}, {"rule": "Write", "source": "fixed", "id": None}]
    read = [{"rule": "Read", "source": "fixed", "id": None}]
    tags = lambda kind, allowed=None: setup_run_request(1, "/w/job-3", kind, allowed).tags  # noqa: E731
    assert tags("executor") == {"jsw/checkout": "/w/job-3"}
    assert tags("qa") == {"jsw/checkout": "/w/job-3", "jsw/browser": "chrome"}
    assert tags("handover") == {}  # R-17: it reads a fork, it holds no checkout
    assert tags("manager", read) == tags("agent", read) == {}  # side by side, in the skill runs' slots
    assert tags("agent", write) == {"jsw/checkout": "/w/job-3"}  # a writer takes its environment's slot


@pytest.fixture
def keep_connection(monkeypatch):
    monkeypatch.setattr("django.db.close_old_connections", lambda: None)


@pytest.mark.django_db
def test_the_sensor_gives_a_writing_job_run_its_environments_slot_and_a_handover_none(project, envs, keep_connection):  # noqa: F811
    job = to_running(made(start(project, "worktree", ["write"])))
    writer = jobs.start_agent(job, "a", by="m")
    manager = manager_of(job, "plan")
    lead_run = Run.objects.create(project=project, kind="handover", checkout_path="/home/u/lead")
    made_requests = {r.run_key: r.tags for r in setup_queue(build_sensor_context(instance=DagsterInstance.ephemeral()))
                     if r.run_key.startswith(SETUP_RUN_KEY)}
    assert made_requests[f"{SETUP_RUN_KEY}{writer.pk}"] == {"jsw/checkout": job.env.worktree_path}
    assert made_requests[f"{SETUP_RUN_KEY}{lead_run.pk}"] == {}
    assert f"{SETUP_RUN_KEY}{manager.pk}" not in made_requests or made_requests[f"{SETUP_RUN_KEY}{manager.pk}"] == {}


@pytest.mark.django_db
def test_an_agent_with_the_shell_box_asks_and_one_without_is_refused(project, envs):  # noqa: F811
    shell = to_running(made(start(project, "worktree", ["shell"])))
    run = jobs.start_agent(shell, "a", by="m")
    run.status = "running"
    run.save()
    assert asks.file_ask(run, {"tool_name": "Bash", "input": {"command": "pytest -q"}}).status == "pending"
    assert asks.file_ask(run, {"tool_name": "Edit", "input": {"file_path": "/x"}}).status == "denied"
    assert RunAsk.objects.filter(status="denied", decided_by="environment").count() == 1
