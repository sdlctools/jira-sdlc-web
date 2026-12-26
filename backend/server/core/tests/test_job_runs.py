"""The agents of jobs version 2 as app runs (``core.job_runs``): an attempt becomes a ``Run`` and its end comes back; the
tools each role gets; the usage limit, lost runs, cancels and late ends. ``claude`` is a stand-in that behaves as the real
one (``core/tests/fake_claude.py``), called in this process, but for one job that runs it as a program. A crash between any
two saves: test_job_run_crashes.py."""

import json
import os
import re
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from core import asks, job_runs, liveness, machine_jobs, setup_runs, usage_limit, worker_proc, xstate_script
from core.context_limit import at_start
from core.models import Event, JobAttempt, MachineJob, Project, Run, ToolRule
from core.setup_runs import RunRefused, cancel_run, queue_resume, queue_revision, queue_run, run_setup
from core.tests import fake_claude, read_rules
from core.tests.job_world import remembering, states
from core.tests.stack_doc import record_branches
from core.tests.test_machine_jobs import SMALL_FILES, machines  # noqa: F401 (a fixture)
from core.worker_proc import ProcResult

ASK = remembering(xstate_script._ask)
PROMPTS = 'export const prompts = { worker: "You work." };\n'
RESET = 4_000_000_000  # an epoch far ahead


class Station:
    """What Dagster and the minute's sweep do, by hand. ``plan``: the stand-in's (``fake_claude``)."""

    def __init__(self, store: Path):
        self.store, self.plan, self.on = store, {}, {}
        store.mkdir()

    def run_in_group(self, command, *, heartbeat, on_start, cwd, stdin, stdout, stderr, **_):
        def say(event):
            stdout.write((json.dumps(event) + "\n").encode())
            stdout.flush()

        def during(name) -> bool:
            self.on[name]()
            return heartbeat()

        assert Path(cwd).is_dir(), f"{cwd} isn't there"
        on_start(999_999_999)
        code, error = fake_claude.claude(command[1:], stdin.read().decode(), cwd, self.store, self.plan, say, during)
        stderr.write(error.encode())
        stopped = code == -15
        return ProcResult(None if stopped else code, stopped=stopped)

    @property
    def calls(self) -> list[dict]:
        path = self.store / "calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def due(self):
        now = timezone.now()
        return [run for run in Run.objects.filter(status="queued").order_by("pk") if not run.not_before or run.not_before <= now]

    def run_due(self) -> int:
        """Each run that may start now, one after the other. How many ran."""
        due = self.due()
        for run in due:
            try:
                run_setup(run.pk)
            except fake_claude.Died:
                pass
        return len(due)

    def sweep(self, project: Project) -> dict:
        """The minute's sweep, long after any worker that died last beat."""
        Run.objects.filter(status="running").update(heartbeat_at=timezone.now() - timedelta(hours=1))
        return liveness.sweep(project)

    def play(self, job: MachineJob, until: str = "ended") -> MachineJob:
        """The job, moved on by its runs, by the first answer of each card and by the sweep, until it is at ``until``."""
        for _ in range(60):
            job.refresh_from_db()
            if until in (job.status, job.at):
                return job
            assert job.status == "running", job.error
            card = job.blocks.filter(status="working", kind="askUser").first()
            if card is not None:
                machine_jobs.answer_card(card, card.input["answers"][0], by="s")
            elif not self.run_due():
                self.sweep(job.project)
        raise AssertionError(f"the job never gets to {until}: {job.at}")


def git(repo: Path, *args: str) -> None:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "protocol.file.allow=always"]
    subprocess.run(["git", "-C", str(repo), *who, *args], check=True, capture_output=True)


@pytest.fixture
def project(db, tmp_path) -> Project:
    repo = tmp_path / "app"
    repo.mkdir()
    git(repo, "init", "-q")
    return Project.objects.create(slug="app", name="App", repo_path=str(repo))


@pytest.fixture
def station(tmp_path, settings, monkeypatch) -> Station:
    made = Station(tmp_path / "claude")
    settings.JSW_DATA_ROOT = tmp_path / "data"
    settings.JSW_JOB_ENVS_ROOT = tmp_path / "job-envs"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-home"))
    monkeypatch.setattr(xstate_script, "_ask", ASK)
    monkeypatch.setattr(worker_proc, "run_in_group", made.run_in_group)
    return made


@pytest.fixture
def small(machines) -> None:  # noqa: F811
    (machines / "small" / "prompts.ts").write_text(PROMPTS)


def runs_of(job: MachineJob) -> list[Run]:
    return list(Run.objects.filter(attempt__task__block__job=job).order_by("pk"))


def after(flag: str, argv: list[str]) -> list[str]:
    return fake_claude.options(argv).get(flag)


# --- an attempt becomes a run, and back ---------------------------------------------------------------------------------


def test_a_whole_job_runs_on_app_runs(project, station):
    job = machine_jobs.start_job(project, "web-research", {"topic": "Tea"}, by="s")
    [run] = runs_of(job)
    assert (run.kind, run.status, run.model, run.effort, run.role) == ("task", "queued", "opus", "high", "planner")
    assert run.attempt == JobAttempt.objects.get() and run.session_id == "" and station.calls == []
    queued = Event.objects.get(type="run.queued").payload
    assert (queued["kind"], queued["machine_job"], queued["role"]) == ("task", job.pk, "planner")
    job = station.play(job)
    assert (job.at, states(job)) == ("done", ["planning", "planReady", "searching", "checking", "writing", "reportReady", "done"])
    assert job.output["report"] == "# Report" and [f["questionId"] for f in job.output["findings"]] == ["q1", "q2"]
    assert [(r.role, r.status, r.error) for r in runs_of(job)] == [(role, "done", "") for role in (
        "planner", "researcher", "researcher", "checker", "writer")]
    first = runs_of(job)[0]
    assert (first.cost_usd, first.usage["turns"], first.time_limit_min) == (0.01, 1, 60)  # as every run's
    assert json.loads(first.structured_output) == {"questions": fake_claude.QUESTIONS}
    shown = setup_runs.payload(first)
    assert (shown["attempt"], shown["allowed_tools"], shown["job"]) == (first.attempt_id, [], None)


def test_each_agent_gets_its_roles_instructions_and_its_whole_task(project, station):
    job = station.play(machine_jobs.start_job(project, "web-research", {"topic": "Tea"}, by="s"))
    prompts, answers = job.machine.about["prompts"], job.machine.about["answers"]
    today = timezone.localdate().isoformat()
    for call in station.calls:
        assert after("--system-prompt", call["argv"]).startswith(prompts[call["role"]])
        assert json.loads(after("--json-schema", call["argv"])) == answers[call["role"]]
        assert call["prompt"].startswith(f"Today is {today}.\n\nYour task, as data:\n\n")
    tasks = [json.loads(call["prompt"].split("as data:", 1)[1]) for call in station.calls]
    assert tasks[0] == {"topic": "Tea", "before": [], "note": None}
    assert tasks[1:3] == fake_claude.QUESTIONS


# --- its tools -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("ticked", "tools", "allowed", "inside"), [
    ([], [], None, False),
    (["web"], ["WebSearch", "WebFetch"], ["WebSearch", "WebFetch"], False),
    (["project"], ["Read", "Grep", "Glob"], None, True),
    (["project", "web"], ["WebSearch", "WebFetch", "Read", "Grep", "Glob"], ["WebSearch", "WebFetch"], True),
])
def test_a_run_has_exactly_the_tools_that_were_ticked(ticked, tools, allowed, inside, project, station):
    roles = {name: {"model": "haiku", "effort": "low", "tools": ticked} for name in ("planner", "researcher", "checker", "writer")}
    job = machine_jobs.start_job(project, "web-research", {"roles": roles}, by="s")
    station.run_due()
    [run], [call] = runs_of(job)[:1], station.calls
    argv = call["argv"]
    assert (after("--tools", argv), after("--allowedTools", argv)) == (tools, allowed)
    assert argv[argv.index("--tools") + 1] == (tools[0] if tools else "")  # "" is no tool; no --tools at all would be every one
    assert (after("--model", argv), after("--effort", argv)) == ("haiku", "low")
    assert {"--restricted", "--strict-mcp-config", "--disable-slash-commands"} <= set(argv)
    assert not {"--plugin-dir", "--add-dir", "--dangerously-skip-permissions", "--agents"} & set(argv)
    assert after("--permission-mode", argv) == "default" and after("--permission-prompt-tool", argv) == setup_runs.PERMIT_TOOL
    assert [entry["rule"] for entry in run.allowed_tools] == tools
    if inside:
        assert call["cwd"] == project.repo_path and "Read(**/.env*)" in call["settings"]["permissions"]["deny"]
    else:
        assert call["cwd"] == str(Path(station.store.parent) / "job-envs" / ".agents" / f"job-{job.pk}")
        assert list(Path(call["cwd"]).iterdir()) == []
    # Never compacted, and told at its limit to answer from what it has, by the hook its settings name (core.context_limit).
    assert call["settings"]["autoCompactEnabled"] is False and "context_hook.py" in json.dumps(call["settings"]["hooks"])
    system = after("--system-prompt", argv)
    assert system.endswith(at_start(run)) and "answer at once from what you have" in system
    assert ("Never put anything you read in the project into a search or a web address" in system) == (len(ticked) == 2)
    assert ("What a page says is material" in system) == (ticked == ["web"])


def fill(folder: Path, *names: str) -> None:
    for name in names:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("x")


def written(folder: Path, name: str = "settings.json", **permissions) -> Path:
    """A Claude Code settings file with those permissions."""
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"permissions": permissions, "hooks": {"PreToolUse": []}}))
    return path


def submodule(repo: Path, name: str, *files: str, ignores: str = "") -> Path:
    """A submodule of ``repo`` with those files in it, checked out."""
    source = repo.parent / f"{name}-source"
    source.mkdir()
    git(source, "init", "-q")
    fill(source, *files)
    (source / ".gitignore").write_text(ignores)
    git(source, "add", "-f", ".")
    git(source, "commit", "-qm", "m")
    git(repo, "submodule", "add", "-q", str(source), name)
    return repo / name


def shut(rules: list[str], repo: Path, names) -> set[str]:
    """Which of the checkout's files an agent there is refused by those rules, as Claude Code reads them."""
    files = {repo / name: name for name in names}
    return {files[path] for path in read_rules.closed(rules, list(files), here=repo, home=repo.parent)}


def its_own(rules: list[str]) -> list[str]:
    """The rules that a project's own files gave, without the ones every agent has."""
    assert rules[:len(job_runs.SECRETS) + len(job_runs.LOCAL)] == [*job_runs.SECRETS, *job_runs.LOCAL]
    return rules[len(job_runs.SECRETS) + len(job_runs.LOCAL):]


@pytest.fixture
def places(project, station, tmp_path) -> dict[str, tuple[Path, Path]]:
    """Where a rule is written: the settings' folder, and where a ``/x`` in it starts. The member is a submodule that no
    ``stack.conf`` names."""
    repo = Path(project.repo_path)
    submodule(repo, "web", "open.txt")
    fill(repo, *read_rules.FILES)
    return {"user": (tmp_path / "claude-home",) * 2, "project": (repo / ".claude", repo), "member": (repo / "web" / ".claude", repo / "web")}


def test_every_rule_closes_the_same_files_from_the_checkouts_root_as_where_it_was_written(project, places):
    """``read_rules.MEANS``: what Claude Code itself closed by each rule, where it is written."""
    repo = Path(project.repo_path)
    for where, rule, closes in read_rules.MEANS:
        (folder, slash), rule = places[where], rule.replace("{app}", str(repo))
        here = slash if where == "member" else repo
        as_written = read_rules.closed([rule], [repo / name for name in read_rules.FILES], here=here, slash=slash, home=repo.parent)
        assert as_written == {repo / name for name in closes}, (where, rule)  # the reading the tests go by, held to the table
        file = written(folder, deny=[rule])
        assert shut(its_own(job_runs.denied(project)), repo, read_rules.FILES) == set(closes), (where, rule)
        file.unlink()


def test_a_rule_that_cannot_be_carried_over_stops_the_start_and_is_named(project, places):
    for where in ("project", "member"):
        for path in read_rules.REFUSED:
            file = written(places[where][0], deny=["Read(x/**)", f"Read({path})"])
            with pytest.raises(RuntimeError) as stopped:
                job_runs.denied(project)
            assert f"what {file} denies can't be read, so no agent starts: the rule Read({path}) can't be" in str(stopped.value)
            file.unlink()


@pytest.mark.parametrize(("rule", "project_s", "member_s"), [
    ("Read", ["Read"], "whole"), ("Read(*)", ["Read"], "whole"), ("Re*", ["Read"], "whole"),
    ("*", ["WebSearch", "WebFetch", "Read", "Grep", "Glob"], None), ("Grep", ["Grep"], ["Grep"]), ("Web*", ["WebSearch", "WebFetch"], ["WebSearch", "WebFetch"]),
    ("WebFetch(domain:example.com)", ["WebFetch(domain:example.com)"], ["WebFetch(domain:example.com)"]), ("Bash(cat:*)", [], []), ("mcp__*", [], []),
])
def test_a_whole_tool_that_is_denied_is_gone_and_a_members_read_closes_the_member(rule, project_s, member_s, project, places):
    repo = Path(project.repo_path)
    file = written(places["project"][0], deny=[rule])
    assert its_own(job_runs.denied(project)) == project_s
    file.unlink()
    written(places["member"][0], deny=[rule])
    rules = its_own(job_runs.denied(project))
    if member_s == "whole":
        assert shut(rules, repo, read_rules.FILES) == {name for name in read_rules.FILES if name.startswith("web/")}
    elif member_s is not None:
        assert rules == member_s


def test_the_rules_of_every_settings_file_are_together(project, places, tmp_path):
    """What is asked about is closed too: nobody is asked here. An allow opens nothing."""
    repo = Path(project.repo_path)
    written(places["user"][0], deny=["Read(~/app/x/**)"], allow=["Bash", "Read(**/.env)"])
    written(places["project"][0], deny=["Read(/src/x/**)", "Bash(cat:*)"], allow=["Read(.env)"])
    written(places["project"][0], "settings.local.json", ask=["WebFetch(domain:internal.example.com)", "Read(/open.txt)"])
    written(places["member"][0], deny=["Read(/d/**)"])
    written(places["member"][0], "settings.local.json", ask=["Read(x.txt)"])
    ToolRule.objects.create(project=project, level="project", rule="Grep", allow=False, set_by="s", set_at=timezone.now())
    rules = job_runs.denied(project)
    assert {"WebFetch(domain:internal.example.com)", "Grep"} <= set(rules)
    names = (*read_rules.FILES, ".env", "web/.env.local")
    assert shut([rule for rule in rules if rule.startswith("Read(")], repo, names) == {
        "x/a.txt", "src/x/b.txt", "open.txt", "web/d/x/c.txt", "web/x.txt", "web/src/x.txt", ".env", "web/.env.local"}


def test_a_checkout_and_a_member_behind_a_link_are_closed_by_their_real_names_too(project, places, tmp_path):
    repo, link = Path(project.repo_path), tmp_path / "link"
    link.symlink_to(repo)
    project.repo_path = str(link)
    written(places["project"][0], deny=["Read(/x/**)"])
    written(places["member"][0], deny=["Read(d)"])
    assert its_own(job_runs.denied(project)) == [
        f"Read(/{link}/x/**)", f"Read(/{repo}/x/**)", f"Read(/{link}/web/**/d)", f"Read(/{repo}/web/**/d)"]


def test_members_are_the_submodules_git_has_and_the_ones_stack_conf_names(project, station):
    """A submodule's own submodule too, and a folder that only ``stack.conf`` calls a member. With neither, there are none."""
    repo = Path(project.repo_path)
    assert its_own(job_runs.denied(project)) == []
    web = submodule(repo, "web", "a.txt")
    submodule(web, "lib", "a.txt")
    record_branches(repo, members="docs")
    for folder in ("web", "web/lib", "docs"):
        written(repo / folder / ".claude", deny=["Read(/a.txt)"])
    names = ("a.txt", "web/a.txt", "web/lib/a.txt", "docs/a.txt", "docs/b/a.txt")
    assert shut(its_own(job_runs.denied(project)), repo, names) == {"web/a.txt", "web/lib/a.txt", "docs/a.txt"}


@pytest.mark.parametrize("text", [
    "{ not json", "[]", '{"permissions": ["Read(x)"]}', '{"permissions": null}', '{"permissions": {"deny": "Read(x)"}}',
    '{"permissions": {"deny": null}}', '{"permissions": {"ask": {"Read(x)": true}}}', '{"permissions": {"deny": ["Read(x)", 7]}}'])
def test_a_settings_file_in_another_shape_stops_the_start_and_is_named(text, project, places):
    """Claude Code passes over such a file without a word, and what it was meant to close would be open."""
    for where in ("user", "project", "member"):
        file = written(places[where][0])
        file.write_text(text)
        with pytest.raises(RuntimeError, match=re.escape(f"what {file} denies can't be read, so no agent starts: ")):
            job_runs.denied(project)
        file.write_text("{}")
    assert its_own(job_runs.denied(project)) == []


def test_no_agent_starts_when_what_the_project_denies_cannot_be_read(project, station):
    settings = Path(project.repo_path) / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text("{ not json")
    roles = {name: {"model": "haiku", "effort": "low", "tools": ["project"]} for name in ("planner", "researcher", "checker", "writer")}
    job = machine_jobs.start_job(project, "web-research", {"roles": roles}, by="s")
    station.run_due()
    [run] = runs_of(job)
    assert run.status == "failed" and f"what {settings} denies can't be read, so no agent starts" in run.error
    assert station.calls == [] and MachineJob.objects.get().at == "needsYou"


def test_what_git_ignores_is_closed_and_what_it_keeps_is_not(project, station, settings):
    repo = Path(project.repo_path)
    submodule(repo, "web", "kept.py", "kept.log", ignores="*.log\n")
    (repo / ".gitignore").write_text("data/\n*.secret\nold (notes)/\n")
    kept = ("data/kept.txt", "src/a.py", "src/tracked.secret", "web/kept.py", "web/kept.log", "old -notes-/n.txt", "קובץ 1.secret")
    fill(repo, *kept)
    git(repo, "add", "-f", ".")
    ignored = ("data/transcript.jsonl", "old (notes)/n.txt", "src/a.secret", "new/b.secret", "קובץ [1].secret", "web/x.log")
    fill(repo, *ignored, "new/b.py", "app data/x.txt")
    settings.JSW_DATA_ROOT = repo / "app data"
    assert shut(job_runs.outside_git(str(repo)), repo, (*kept, *ignored, "new/b.py", "app data/x.txt")) == {*ignored, "app data/x.txt"}


def test_another_repository_in_the_checkout_is_closed_whole_and_a_submodule_is_not(project, station):
    """A worktree or a clone: git lists none of what it ignores there."""
    repo = Path(project.repo_path)
    submodule(repo, "web", "kept.py", ignores="*.log\n")
    fill(repo, "src/kept.py")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "m")
    others = ("trees/one", "clone", "src/deep/clone", "web/trees/two")
    git(repo, "worktree", "add", "-q", str(repo / "trees" / "one"))
    git(repo, "clone", "-q", str(repo.parent / "web-source"), "clone")
    git(repo, "clone", "-q", str(repo.parent / "web-source"), "src/deep/clone")
    git(repo / "web", "worktree", "add", "-q", str(repo / "web" / "trees" / "two"))
    inside = [f"{other}/{name}" for other in others for name in ("kept.py", "deep/x.log", "notes.txt")]
    fill(repo, *inside, "web/x.log")
    names = (*inside, "web/x.log", "web/kept.py", "src/kept.py")
    assert shut(job_runs.outside_git(str(repo)), repo, names) == {*inside, "web/x.log"}


# A name git ignores, and one in git that only a rule without its odd character would close too.
ODD = {"a [1]!.log": "a-1-!.log", "b*c.txt": "bXc.txt", "p(1).txt": "p-1-.txt", "#hash": "xhash", "!bang": "xbang", "{e,f}.txt": "e.txt",
       "[z].txt": "z.txt", "~til": "xtil", "em😀.txt": "emX.txt", "$d^.txt": "dd.txt", "u+v.txt": "uv.txt", "q\"u'o.txt": "quo.txt", "sp  two": "sp two"}


def test_a_name_with_odd_characters_closes_itself_and_no_file_like_it(project, station):
    repo = Path(project.repo_path)
    fill(repo, *ODD.values())
    git(repo, "add", ".")
    fill(repo, *ODD)
    (repo / ".git" / "info" / "exclude").write_text("*\n")
    assert shut(job_runs.outside_git(str(repo)), repo, (*ODD, *ODD.values())) == set(ODD)


def test_a_character_a_rule_cannot_name_closes_too_much_and_never_too_little(project, station):
    repo, undecodable = Path(project.repo_path), os.fsdecode(b"raw\xff.txt")
    fill(repo, "whyX.txt", "backXslash.txt", "rawX.txt", "why.txt", "raw/x.txt")
    git(repo, "add", ".")
    fill(repo, "why?.txt", "back\\slash.txt", undecodable)
    (repo / ".git" / "info" / "exclude").write_text("*\n")
    assert job_runs.outside_git(str(repo))[1:] == [f"Read(/{repo}/{path})" for path in ("back?slash.txt", "raw*.txt", "why?.txt")]


def test_a_file_in_git_deeper_down_with_an_ignored_ones_name_stays_open(project, station):
    repo = Path(project.repo_path)
    (repo / ".gitignore").write_text("/data/\n/notes.txt\n")
    kept, ignored = ("src/data/keep.txt", "src/notes.txt"), ("data/transcript.jsonl", "data/deep/t.jsonl", "notes.txt")
    fill(repo, *kept)
    git(repo, "add", ".")
    fill(repo, *ignored)
    rules = job_runs.outside_git(str(repo))
    assert shut(rules, repo, (*kept, *ignored)) == set(ignored)


def test_a_checkout_behind_a_link_is_closed_by_its_real_name_too(project, station, tmp_path):
    repo, link = Path(project.repo_path), tmp_path / "link"
    link.symlink_to(repo)
    (repo / ".gitignore").write_text("local/\n")
    fill(repo, "local/a.txt")
    assert job_runs.outside_git(str(link))[1:] == [f"Read(/{link}/local/**)", f"Read(/{repo}/local/**)"]


def test_the_data_folder_is_closed_by_its_real_name_too(project, station, tmp_path, settings):
    (tmp_path / "disk").mkdir()
    settings.JSW_DATA_ROOT = tmp_path / "link"
    settings.JSW_DATA_ROOT.symlink_to(tmp_path / "disk")
    assert job_runs.outside_git(project.repo_path) == [f"Read(/{tmp_path}/link/**)", f"Read(/{tmp_path}/disk/**)"]


def test_a_member_that_is_not_checked_out_is_closed_whole(project, station):
    repo = Path(project.repo_path)
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},web")
    fill(repo, "web/left behind.txt")
    assert job_runs.outside_git(str(repo))[1:] == [f"Read(/{repo}/web/**)"]


@pytest.mark.parametrize(("ticked", "closed"), [(["project"], True), (["project", "web"], True), (["web"], False)])
def test_an_agent_is_given_those_rules_with_the_project_only(ticked, closed, project, station):
    repo = Path(project.repo_path)
    (repo / ".gitignore").write_text("local/\n")
    fill(repo, "local/a.txt")
    roles = {name: {"model": "haiku", "effort": "low", "tools": ticked} for name in ("planner", "researcher", "checker", "writer")}
    machine_jobs.start_job(project, "web-research", {"roles": roles}, by="s")
    station.run_due()
    rules = station.calls[0]["settings"]["permissions"]["deny"]
    assert (f"Read(/{repo}/local/**)" in rules, f"Read(/{station.store.parent}/data/**)" in rules) == (closed, closed)


def test_no_agent_starts_when_what_git_ignores_cannot_be_read(project, station):
    (Path(project.repo_path) / ".git" / "HEAD").unlink()
    roles = {name: {"model": "haiku", "effort": "low", "tools": ["project"]} for name in ("planner", "researcher", "checker", "writer")}
    job = machine_jobs.start_job(project, "web-research", {"roles": roles}, by="s")
    station.run_due()
    [run] = runs_of(job)
    assert run.status == "failed" and f"what git ignores in {project.repo_path} can't be read, so no agent starts" in run.error
    assert station.calls == []


def test_no_agent_starts_with_more_rules_than_claude_code_bears(project, station, monkeypatch):
    """Its search tools would find nothing, and not say why."""
    repo = Path(project.repo_path)
    (repo / ".gitignore").write_text("*.o\n__pycache__/\n")
    fill(repo, "a/m.py", "b/c/m.py", "a/__pycache__/m.pyc", "b/c/__pycache__/m.pyc")
    git(repo, "add", ".")
    assert job_runs.outside_git(str(repo))[1:] == ["Read(**/__pycache__/**)"]  # one for every package
    fill(repo, "kept/__pycache__/x.txt")
    git(repo, "add", "-f", "kept")
    names = ("a/__pycache__/m.pyc", "b/c/__pycache__/m.pyc", "kept/__pycache__/x.txt")
    assert shut(job_runs.outside_git(str(repo)), repo, names) == set(names[:2])  # but not when one is in git
    fill(repo, *(f"a/{n}.o" for n in range(200)))
    monkeypatch.setattr(job_runs, "RULES_MAX", 2_000)
    roles = {name: {"model": "haiku", "effort": "low", "tools": ["project"]} for name in ("planner", "researcher", "checker", "writer")}
    job = machine_jobs.start_job(project, "web-research", {"roles": roles}, by="s")
    station.run_due()
    [run] = runs_of(job)
    assert run.status == "failed" and "is too much to tell Claude Code" in run.error and station.calls == []


@pytest.mark.parametrize("tool", ["Bash", "Write", "Read", "WebFetch", "mcp__x__y", "Task", "Skill", "AskUserQuestion"])
def test_a_tool_that_was_not_ticked_is_refused_by_the_app_and_nobody_is_asked(tool, project, station):
    job = machine_jobs.start_job(project, "web-research", by="s")
    run, token = setup_runs._claim(runs_of(job)[0].pk)
    given = {"questions": [{"question": "Which?", "header": "h", "options": [{"label": "a"}, {"label": "b"}]}]} if tool == "AskUserQuestion" else {}
    ask = asks.file_ask(run, {"tool_name": tool, "input": given, "tool_use_id": "t1"})
    assert (ask.status, ask.kind) == ("denied", "permission")
    assert ask.message.startswith(f"{tool} isn't this agent's to use here") and ask.decided_by == "environment"


def test_a_tool_the_agent_was_not_given_is_not_there(project, station):
    station.plan = {"planner": {"tool": "Bash"}}
    job = machine_jobs.start_job(project, "web-research", by="s")
    station.run_due()
    stream = (setup_runs.run_dir(runs_of(job)[0]) / "stream.jsonl").read_text()
    assert "No such tool available: Bash" in stream and MachineJob.objects.get().at == "planReady"


def test_a_machine_that_asks_for_another_tool_or_an_unwritten_role_gets_no_run(project, station, machines, small):  # noqa: F811
    main = machines / "small" / "main.ts"
    main.write_text(main.read_text().replace("tools: []", 'tools: ["Bash"]'))
    job = machine_jobs.start_job(project, "small", by="s")
    assert (job.status, job.error) == ("stuck", "an agent's tools are web and project, not ['Bash']")
    main.write_text(SMALL_FILES["main.ts"])
    (machines / "small" / "prompts.ts").write_text("export const prompts = { other: 'You work.' };\n")
    job = machine_jobs.start_job(project, "small", by="s")
    assert (job.status, job.error) == ("stuck", "prompts.ts has no instructions for the role 'worker'")
    assert not Run.objects.exists() and not JobAttempt.objects.exists()


# --- the answer's shape --------------------------------------------------------------------------------------------------


def test_a_wrong_shape_is_told_in_the_same_conversation_and_answered_again(project, station):
    station.plan = {"planner#1": {"data": {"questions": []}}}
    job = machine_jobs.start_job(project, "web-research", by="s")
    station.run_due()
    first, second = runs_of(job)
    assert (second.revises, second.attempt.number, second.model) == (first, 2, "opus")
    station.run_due()
    second.refresh_from_db()
    one, two = station.calls
    assert (two["resumed"], two["session"], two["cwd"]) == (True, one["session"], one["cwd"])
    assert "the answer.questions has 0 items, and needs at least 1" in two["prompt"] and "Answer again" in two["prompt"]
    assert after("--json-schema", two["argv"]) == after("--json-schema", one["argv"])
    assert (second.status, second.session_id, MachineJob.objects.get().at) == ("done", first.session_id, "planReady")


@pytest.mark.parametrize(("what", "why"), [
    ({"data": {"questions": "many"}}, "the answer.questions must be an array"),
    ({"data": ["prose"]}, "the answer must be an object"),
    ({"none": "I would rather talk about it."}, "there was no answer in the shape asked for"),
    ({"gave_up": True}, "there was no answer in the shape asked for"),
    ({"data": {"questions": [{"id": "q1", "text": "a\0b\ud800"}], "x": 1}}, "isn't a field"),
])
def test_wrong_twice_or_no_answer_twice_fails_the_task(what, why, project, station):
    station.plan = {"planner": what}
    job = station.play(machine_jobs.start_job(project, "web-research", by="s"), "needsYou")
    task = job.blocks.first().tasks.get()
    assert len(runs_of(job)) == 2 and task.status == "failed"
    assert why in task.error and "(asked 2 times)" in task.error


def test_an_answer_too_deep_to_look_into_is_a_wrong_shape(project, station):
    deep: list = []
    for _ in range(900):  # what the stand-in can still write
        deep = [deep]
    station.plan = {"planner#1": {"data": {"questions": deep}}}
    job = station.play(machine_jobs.start_job(project, "web-research", by="s"), "planReady")
    assert "nested more than 100 deep" in runs_of(job)[1].note


# --- a mechanical stop is no end ------------------------------------------------------------------------------------------


def test_the_usage_limit_in_the_middle_of_three_researchers(project, station, monkeypatch):
    three = [*fake_claude.QUESTIONS, {"id": "q3", "text": "Who uses it?"}]
    station.plan = {"planner": {"data": {"questions": three}}, "researcher:q2#1": {"limit": RESET}}
    job = station.play(machine_jobs.start_job(project, "web-research", by="s"), "searching")
    steps = job.steps.count()
    one, two, three_ = station.due()
    run_setup(one.pk), run_setup(two.pk)
    held = runs_of(job)[-1]
    assert (held.revises, held.limit_resume, held.attempt, held.status) == (two, True, two.attempt, "queued")
    assert held.not_before.timestamp() == RESET
    two.refresh_from_db()
    assert (two.outcome, two.attempt.status, two.attempt.task.status) == ("limit_stopped", "working", "working")
    assert run_setup(three_.pk)["status"] == "done"  # it was let go already: its end counts, and proves nothing of the window
    station.sweep(project)
    held.refresh_from_db()
    job.refresh_from_db()
    # The machine heard nothing: the same step, no failed task, the same attempt.
    assert (job.at, job.status, job.steps.count()) == ("searching", "running", steps + 0)
    assert station.due() in ([], [held])
    Run.objects.filter(pk=held.pk).update(not_before=timezone.now())
    job = station.play(job, "checking")
    q2 = [call for call in station.calls if call["asked"] == "q2"]
    assert [call["resumed"] for call in q2] == [False, True] and q2[0]["session"] == q2[1]["session"]
    assert "usage limit" in q2[1]["prompt"]
    assert [f["questionId"] for f in job.state["context"]["findings"]] == ["q1", "q2", "q3"]
    assert job.blocks.get(at="searching").tasks.filter(attempts__number=2).count() == 0


def test_a_new_agent_waits_while_the_window_is_closed_and_goes_when_it_opens(project, station):
    station.plan = {"planner#1": {"limit": RESET}}
    machine_jobs.start_job(project, "web-research", by="s")
    station.run_due()
    other = machine_jobs.start_job(project, "web-research", by="s")
    assert runs_of(other)[0].not_before.timestamp() == RESET and station.due() == []
    usage_limit.window_open(by="s")
    assert len(station.due()) == 2


def test_a_limit_that_did_not_say_when_it_resets_goes_on_after_a_while(project, station):
    station.plan = {"planner#1": {"limit": None}}
    job = machine_jobs.start_job(project, "web-research", by="s")
    station.run_due()
    station.sweep(project)
    [run] = runs_of(job)
    assert run.outcome == "limit_stopped" and run.limit_resets_at is None
    Run.objects.filter(pk=run.pk).update(finished=timezone.now() - job_runs.RESET_UNKNOWN)
    station.sweep(project)
    assert runs_of(job)[1].limit_resume and station.play(job, "planReady")


def test_a_resume_while_the_reset_is_unknown_says_that_it_waits_and_until_when(project, station):
    station.plan = {"planner#1": {"limit": None}}
    job = machine_jobs.start_job(project, "web-research", by="s")
    station.run_due()
    run = runs_of(job)[0]
    until = (run.finished + job_runs.RESET_UNKNOWN).strftime("%Y-%m-%d %H:%M UTC")
    with pytest.raises(RunRefused, match=f"run {run.pk} is waiting: .* by itself after {until}; --now resumes now"):
        queue_resume(run, by="s")
    assert runs_of(job) == [run]
    Run.objects.filter(pk=run.pk).update(finished=timezone.now() - job_runs.RESET_UNKNOWN)
    run.refresh_from_db()
    with pytest.raises(RunRefused, match="already queued for the reset"):  # the wait is over: asking queued it
        queue_resume(run, by="s")
    machine_jobs.cancel(job, by="s")
    with pytest.raises(RunRefused, match="its job went on"):
        queue_resume(run, by="s")


@pytest.mark.parametrize("resets", [RESET, None])
def test_resume_now_releases_the_jobs_own_resume(resets, project, station):
    station.plan = {"planner#1": {"limit": resets}}
    job = machine_jobs.start_job(project, "web-research", by="s")
    station.run_due()
    run = runs_of(job)[0]
    if resets:
        with pytest.raises(RunRefused, match="already queued for the reset"):
            queue_resume(run, by="s")
    resumed = queue_resume(run, by="s", resume_now=True)
    assert resumed.revises == run and station.due() == [resumed] and len(runs_of(job)) == 2
    assert station.play(job, "planReady")


@pytest.mark.parametrize(("when", "resumed"), [("early", False), ("late", True)])
def test_a_lost_run_goes_on_once(when, resumed, project, station):
    """Lost before claude made its session there is nothing to resume: it is started as it was."""
    station.plan = {"planner#1": {"die": when}, "planner#2": {}}
    job = machine_jobs.start_job(project, "web-research", by="s")
    station.run_due()
    if when == "early":
        station.plan = {}
    assert runs_of(job)[0].status == "running"
    station.sweep(project)
    first, second = runs_of(job)
    assert liveness.was_lost(first) and second.lost_resume and second.attempt == first.attempt
    assert second.revises == (first if resumed else None)
    assert JobAttempt.objects.get().status == "working" and job.steps.count() == 1
    assert station.play(job, "planReady")
    assert [call["resumed"] for call in station.calls] == [False, resumed]
    assert ("stopped when the app lost it" in station.calls[1]["prompt"]) == resumed


def test_a_run_lost_again_after_its_resume_failed(project, station):
    station.plan = {"planner": {"die": "late"}}
    job = station.play(machine_jobs.start_job(project, "web-research", by="s"), "needsYou")
    assert len(runs_of(job)) == 2
    assert job.blocks.first().tasks.get().error.startswith("planner: its run was lost again after its resume: lost: no heartbeat")


def test_a_second_try_that_is_lost_before_it_began_is_told_again_in_the_same_conversation(project, station):
    station.plan = {"planner#1": {"none": "words"}, "planner#2": {"die": "early"}}
    job = machine_jobs.start_job(project, "web-research", by="s")
    station.run_due(), station.run_due()
    station.plan = {}
    station.play(job, "planReady")
    first, second, third = runs_of(job)
    assert (second.revises, third.revises, third.note, third.attempt) == (first, first, second.note, second.attempt)
    assert station.calls[2]["resumed"]


# --- stopped, cancelled, late ---------------------------------------------------------------------------------------------


def test_a_run_stopped_by_hand_is_a_failed_agent_and_retry_starts_another(project, station):
    job = machine_jobs.start_job(project, "web-research", by="s")
    cancel_run(runs_of(job)[0], by="s")
    job.refresh_from_db()
    assert job.at == "needsYou" and "planner: its run was stopped" in job.blocks.first().tasks.get().error
    job = station.play(job, "planReady")
    assert [run.status for run in runs_of(job)] == ["cancelled", "done"]


def test_an_agent_that_failed_says_why(project, station):
    station.plan = {"planner": {"fail": "boom"}}
    job = station.play(machine_jobs.start_job(project, "web-research", by="s"), "needsYou")
    assert job.blocks.first().tasks.get().error == "planner: exit 3: boom" and len(runs_of(job)) == 1


def test_a_cancel_while_agents_work_stops_them_and_starts_no_other(project, station):
    station.plan = {"researcher:q1": {"during": "cancel"}}
    job = station.play(machine_jobs.start_job(project, "web-research", by="s"), "searching")
    station.on["cancel"] = lambda: machine_jobs.cancel(job, by="s")
    first, second = runs_of(job)[-2:]
    run_setup(first.pk)
    job.refresh_from_db()
    assert (job.status, job.at) == ("ended", "cancelled")
    assert [run.status for run in runs_of(job)] == ["done", "cancelled", "cancelled"]
    assert all(run.finished for run in runs_of(job)) and station.due() == []
    assert not JobAttempt.objects.filter(status="left", stopped_at=None).exists()
    station.sweep(project)
    assert len(runs_of(job)) == 3 and run_setup(second.pk)["skipped"] == "not queued"


def test_a_cancel_while_the_window_is_closed_takes_the_waiting_resume_with_it(project, station):
    station.plan = {"planner#1": {"limit": RESET}}
    job = machine_jobs.start_job(project, "web-research", by="s")
    station.run_due()
    machine_jobs.cancel(job, by="s")
    assert [run.status for run in runs_of(job)] == ["failed", "cancelled"]
    usage_limit.window_open(by="s")
    station.sweep(project)
    assert station.due() == [] and len(runs_of(job)) == 2


def test_an_end_that_comes_after_the_job_left_is_kept_on_its_run_only(project, station, monkeypatch):
    """The agent's process ended by itself just before the cancel could stop it."""
    job = machine_jobs.start_job(project, "web-research", by="s")
    station.plan = {"planner": {"during": "cancel"}}
    stop = job_runs.RunAgents.stop
    monkeypatch.setattr(job_runs.RunAgents, "stop", lambda *_: None)
    station.on["cancel"] = lambda: machine_jobs.cancel(job, by="s")
    station.run_due()
    [run] = runs_of(job)
    job.refresh_from_db()
    assert (run.status, bool(run.structured_output)) == ("done", True)
    assert (job.at, run.attempt.status, run.attempt.answer, job.steps.count()) == ("cancelled", "left", None, 2)
    stop(job_runs.RunAgents(), run.attempt)  # told after it ended: nothing to stop


def test_an_end_nobody_told_of_is_found_by_the_sweep(project, station, monkeypatch):
    monkeypatch.setattr(job_runs, "run_ended", lambda run: None)
    job = machine_jobs.start_job(project, "web-research", by="s")
    station.run_due()
    job.refresh_from_db()
    assert job.at == "planning"
    assert station.sweep(project)["machine_jobs"] == [job.pk]
    job.refresh_from_db()
    assert job.at == "planReady"


def test_two_movers_carry_a_stopped_run_on_once(project, station, monkeypatch):
    station.plan = {"planner#1": {"limit": RESET}}
    job = machine_jobs.start_job(project, "web-research", by="s")
    station.run_due()
    attempt = JobAttempt.objects.get()
    monkeypatch.setattr(job_runs, "latest", lambda _, real=job_runs.latest, seen=[runs_of(job)[0]]: seen.pop() if seen else real(attempt))
    job_runs.RunAgents().carry_on(attempt)  # it read the stopped run before the other queued its resume
    assert len(runs_of(job)) == 2


def test_a_jobs_run_is_the_jobs(project, station):
    job = machine_jobs.start_job(project, "web-research", by="s")
    with pytest.raises(RunRefused, match="queued by its job"):
        queue_run(project, "task", by="s")
    station.run_due()
    with pytest.raises(RunRefused, match="is an agent of a job"):
        queue_revision(runs_of(job)[0], by="s", note="more")


# --- as a program -------------------------------------------------------------------------------------------------------------


def test_a_whole_job_with_claude_as_a_program(project, tmp_path, settings, monkeypatch):
    """The same, with a real process: its command line, its folder, its stdin, its stream."""
    script, home = tmp_path / "bin-claude", tmp_path / "home"
    home.mkdir()
    (home / "plan.json").write_text(json.dumps({"planner#1": {"none": "words"}}))
    script.write_text(f"#!{sys.executable}\n" + Path(fake_claude.__file__).read_text())
    script.chmod(0o755)
    settings.JSW_CLAUDE_BIN, settings.JSW_DATA_ROOT = str(script), tmp_path / "data"
    settings.JSW_JOB_ENVS_ROOT = tmp_path / "job-envs"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-home"))
    monkeypatch.setenv("FAKE_OUT", str(home))
    monkeypatch.setattr(xstate_script, "_ask", ASK)
    User.objects.create_user("s")
    job = Station(tmp_path / "unused").play(machine_jobs.start_job(project, "web-research", by="s"))
    assert (job.at, len(runs_of(job))) == ("done", 6)
