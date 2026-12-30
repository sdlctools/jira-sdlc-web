"""Setup runs: the plugin's onboarding skills run headless for a project (docs/onboarding.md §6.1).

**Queue** (``queue_run``, the Setup tab's Run button): one run at a time per project, since both
skills make a worktree and a branch, which the app then delivers as a PR. A run Dagster lost is finished first by
``core.liveness`` (its rule, also swept every minute), so it never blocks the next one; a queued run
Dagster holds (``note_held``, from the sensor) waits as long as Dagster's queue has it.

**Run** (``run_setup``, Dagster's ``setup_run`` job): claim the row, then one ``claude -p`` in
the project's main checkout, in its own process group (``worker_proc.run_in_group``):

    claude -p --output-format stream-json --verbose --plugin-dir <JSW_PLUGIN_ROOT>
      [--plugin-dir <JSW_STACK_PLUGIN_ROOT>]                  # the Stack tab's runs: the stack plugin (JSW-132)
      --session-id <uuid> --permission-mode default --disallowedTools NotebookEdit
      --mcp-config runs/setup-<id>/mcp.json --strict-mcp-config
      --permission-prompt-tool mcp__jsw__permit
      [--model <model>] [--effort <effort>]                  # the run's worker profile (JSW-20)
      --allowedTools Bash Read Grep Glob Write Edit [rules…]  # the fixed ones, then its project's rules (JSW-38)
    stdin: /stack:survey [the human's note]

**The Stack tab's runs** (JSW-132): ``survey``, ``stack`` and ``release`` (JSW-143) are the stack plugin's
``/stack:survey``, ``/stack:build`` and ``/stack:release`` (``JSW_STACK_PLUGIN_ROOT``, beside jira-sdlc in the marketplace), told the project's settings as the
plugin's own options (``stack_options``: ``STACK_BASE``, ``STACK_WORKTREES_DIR``, ``STACK_MEMBERS``, ``STACK_CONFS``).
They commit on a local branch (``stack/survey``, ``stack/build``, ``stack/release``) and never push: their marker names the branch, and
the app delivers it at the run's end with jira-sdlc's credentials (``deliver``: ``repos.sh deliver``, members first),
its PRs the run's. ``STACK WRITTEN, TRIAL FAILED: <step> <branch>`` is a failed run (``trial_failed``): nothing is
delivered, the branch stays with its commits and the trial's logs, and the two ways on are a new build run (it
continues on the branch) or a fix by hand and the trial alone.

**Profiles** (JSW-20, ``core.profiles``): a run is queued with a worker profile, the one picked for it or the project's
default for its role, and records the model and effort it said then; without one it runs on the CLI's default model.

Its stdout goes to ``runs/setup-<id>/stream.jsonl`` line by line (the stream is the truth: a
server restart or a closed tab loses nothing), stderr to ``stderr.txt``. Every 10 s the run
heartbeats; a row the human cancelled stops it (the whole group is killed). The process's pid is
``Run.pid``: when the Dagster run dies, ``core.liveness`` kills the group by it.

**Asking** (slice 4b, ``core.asks``): the skill's ``AskUserQuestion`` and any tool outside the
allowed ones reach ``core/permit_mcp.py`` (the MCP config, ``0600``, holds the run's own token and
is removed when the run ends), which files a ``RunAsk`` the human answers on the Setup tab. The
run's clock is paused while one waits; its pending asks expire when it ends or is cancelled.

**Ask for changes** (slice 4c, ``queue_revision``): a finished step's latest run can be revised.
The revision is a run of its own (``revises``) that resumes the same session (``--resume``, same
session id), so the skill keeps its context, worktree and branch; its prompt is the human's note
in ``REVISION_PROMPT``, a framing of the request, not process logic: what to do with it is the
skill's. It asks and ends like any run.

**A run that stopped goes on** (JSW-177, ``queue_resume``, Continue): cancelled, failed or lost, it is carried on by a run of the
same session, told how it stopped and what the person adds (``run_again.continue_note``), never asked for changes. Whether a
conversation goes on, from which run and how is ``core.go_on``'s alone to say: ``queue_run`` asks it under the project's lock,
``run_setup`` again as the run starts, and every reader has it as the run's ``go_on`` (``payload``). A cancelled run holds what it
works in until its process has ended (``core.liveness.BUSY``). A start that Dagster failed is asked for again, three in all
(``pipeline.setup.next_start``, ``never_started``).

**QA** (JSW-51, ``core.qa``): a ``qa`` run is ``/jira-sdlc:jira-task-qa`` in an issue's worktree, queued when an executor
run ends with a QA plan (``qa.executor_ended``), one at a time per worktree with the executor and the reviewer, and one
at a time on the station (its Dagster request's ``jsw/browser`` tag). It runs with ``--chrome``, Claude in Chrome's tools
(``qa.QA_TOOLS``) added to its allowed ones and ``Edit`` to its disallowed ones; its prompt adds ``evidence=`` (its
session's ``qa/`` folder) to its note; its marker gives ``outcome``, and its end keeps the heads it checked, as a
reviewer run's does. A reviewer run under "QA required" waits for it (``qa.review_refusal``), and its note gains
``qa-report=`` when a QA report covers the head it reviews (``qa.report_line``).

**Convert to issue** (JSW-123, ``core.convert``): a ``convert`` run is ``/jira-sdlc:jira-task-assigner`` in a
playground's worktree, its note's first line ``mode=playground-to-issue``. It holds the worktree as an issue's runs hold
theirs (``HOLDS_WORKTREE``), is refused on an instance as the assigner is, runs on the assigner's seat's profile, and
ends on its marker (``CONVERTED <KEY> <PR urls>`` / ``NOT CONVERTED: <reason>``): ``converted`` sets its ``issue_key``,
and its ``after_run`` moves the playground's row to the issue (``convert.adopt``) before reading anything back.

**A handover run** (JSW-56, ``core.lead_start``): ``/jira-sdlc:handover mode=late`` in a fork of an ended lead's
conversation (``--resume <its id> --fork-session --session-id <ours>``), where that conversation ran, holding no checkout
and waiting for none; it reads only (``HANDOVER_TOOLS``), and its final message is stored as that lead's brief.

**The end**: the result event's text ends with the skill's marker line, which gives ``outcome``
and the PR's URL. **A run's record comes from the world, never its final message's wording** (JSW-128): an executor's
and a reviewer's PRs are their issue's on GitHub (``world_prs``: ``repos.sh next``'s repo rows), an assigner's issues
the ones its Jira account created in its window (``world_keys``, read at its end by ``read_made`` and saved with its
status, so its ``run.finished`` carries its final outcome, JSW-144; kept once, ``keep_made``'s rule); the final message stays
the run's report, for people. ``relink`` reads a finished run's record again (``jsw run relink``). A handover's brief and
a job's output end with their mark (``RUN_MARKS``). ``done`` = the process ended on its own with a result; ``failed`` = an exit
code or no result, or anything that went wrong after the claim; ``cancelled`` = the
human stopped it. A row ``core.liveness`` finished meanwhile (lost) is left as it found it. A run that ended with its
worker gone (the database down just then) isn't lost: the sweep ends it from its stream, by the same ``_end``
(``end_unwatched``).

**A job's runs** (JSW-62, ``core.jobs``): ``manager`` (a step of the job's skill) and ``agent`` (a node of its plan),
queued by ``core.jobs.queue_job_run``, never here, in the job's environment (JSW-101: the main checkout, or its
dedicated worktree or instance) with the tools it gives them (``jobs.run_tools``: recorded ``allowed_tools`` and
``disallowed_tools``, passed as they are). They take no project lock; only a run given a writing tool (in a dedicated
environment) takes a ``jsw/checkout`` slot, its environment's. A manager run's prompt is its note (the skill's
invocation, the job's frame, the step), its environment carries ``JSW_TOKEN`` (its job token, ``core.jobs``),
``JSW_URL`` and ``JSW_JOB``; an agent run's prompt is its brief, framed (``jobs.agent_prompt``). Their end moves the job
(``jobs.run_ended``).

**A job of version 2's agents** (``core.job_runs``): ``task``, queued there, never here. How one is started (its command,
its prompt, its folder and the settings that close it) is that module's; its claim, its beats, its end, its usage limit
and its cancel are these, as every run's. Its end keeps its answer as data (``structured_output``) and moves the job on.

**Live activity and the usage limit** (JSW-47, ``core.run_activity``): each heartbeat keeps on the row what the
stream last showed (its last line's time, its last tool call, turns, context, cost so far) and emits ``run.activity``.
A run whose result is the API's 429 after a ``rejected`` rate-limit event, by Claude Code's own fields and never by words
(``run_activity.limit_stop``), ends ``failed`` with ``outcome``
``limit_stopped``, its window and reset time kept (``limit_window``, ``limit_resets_at``), and ``run.limit_stopped``
emitted: an interruption, not a crash. ``queue_resume`` resumes its session with ``run_again.resume_note`` (a revision,
``limit_resume``): at once when the reset has passed, else not before it (``not_before``: the sensor doesn't request
the row earlier, and ``core.liveness`` counts its queued time from then), or until a later run proves the window
reopened (``core.usage_limit.release_window_waits``, JSW-64). It holds its worktree while it waits, and a
cancel cancels it like any queued run. **Resume now** (JSW-65, ``queue_resume(resume_now=True)``, a job's run too):
the resume starts at once (one already queued for the reset is released, never a second queued), and the press is
the user's word that the window is open (``core.usage_limit.window_open``, a ``WindowWord``): ``limit_hold`` takes it as newer
evidence than every stop before it, so every run of the station waiting for the window goes too. If the window was in
fact still closed, they stop on the limit again, and that stop brings the hold back. The heartbeat sees the stop as it
happens and ends a process that lives on after it, for a command in the background (``core.run_watch``). A limit stop is found wherever
the refusal is in the run's last turn (``run_activity.limit_stop``), so a background task's notice after it doesn't
make it a failure.

**Its limits** (``core.run_limits``): no run is stopped by time, whatever its kind: its worker gets no timeout, and past its
minutes the heartbeat gives one notice (``core.run_watch``). Its conversation is what has a limit, dealt with in
``core.context_limit``: told of it at its start and when it reaches it, the run stops there, ``failed`` with the outcome
``context_limit``, an interruption as a usage limit's stop. ``queue_revision`` and a chat's message say before they start that
a session has little room left. Every run is started with auto-compact off, so what this computer's own Claude Code settings
say decides nothing.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import InterfaceError, OperationalError, transaction
from django.db.models import Q
from django.utils import timezone

from . import (agents, asks, context_limit, files, go_on, instance_guard, instances, job_runs, jobs, liveness, profiles, run_activity,
               run_again, run_costs, run_limits, run_subagents, run_watch, stack_branches, statuscheck, tool_rules, transcript, usage_limit,
               worker_proc)
from .events import emit
from .run_again import resume_note
from .safe_git import safe_git
from .models import Instance, Project, Run
from .resolutions import is_resolver, resolver_marker

COMMANDS = {"survey": "/stack:survey", "stack": "/stack:build", "release": "/stack:release", "executor": "/jira-sdlc:jira-task-executor",
            "assigner": "/jira-sdlc:jira-task-assigner", "reviewer": "/jira-sdlc:jira-task-reviewer",
            "qa": "/jira-sdlc:jira-task-qa", "handover": "/jira-sdlc:handover",
            # JSW-123: the assigner's playground mode, in a playground's worktree (core.convert)
            "convert": "/jira-sdlc:jira-task-assigner"}
# The Stack tab's steps, the stack plugin's skills (JSW-132); the executor's runs belong to an issue's worktree (slice 6a).
SETUP_KINDS = ("survey", "stack", "release")  # release: /stack:release's workflows (JSW-143)
# What a Stack tab step's delivered PR is called (JSW-132).
DELIVERY_TITLES = {"survey": "stack survey: stack.d/STACK.md", "stack": "stack build: ./stack",
                   "release": "stack release: the release workflows"}
# The kinds that work in the main checkout (pull the base branch, cut worktrees): one at a time per project.
MAIN_CHECKOUT_KINDS = (*SETUP_KINDS, "assigner")
# A playground's chat turn (JSW-124, ``core.playground_chat``): no skill, the message is its prompt.
PLAYGROUND = "playground"
# The kinds that work in an issue's worktree, on its branch (``queue_executor``'s).
ISSUE_KINDS = ("executor", "reviewer", "qa")
# The kinds that hold a worktree while they run (one at a time in it, no wipe meanwhile): those, and in a playground's
# its chat turns (JSW-124) and Convert to issue (JSW-123, ``core.convert``), which have no issue (a convert's until it ends).
HOLDS_WORKTREE = (*ISSUE_KINDS, PLAYGROUND, "convert")
# Of those, the ones whose order decides what an approval covers: a QA run after it (it never pushes) changes nothing.
CHANGE_KINDS = ("executor", "reviewer")
JOB_KINDS = ("manager", "agent")  # a job's (JSW-62): queued by core.jobs, never by queue_run


def _what(kind: str) -> str:
    """A run of ``kind`` in an instance's refusal (JSW-126): "a reviewer run", "a job's agent run", "a QA run"."""
    if kind == PLAYGROUND:
        return "a playground's chat turn"
    if kind in JOB_KINDS:
        return f"a job's {kind} run"
    if kind == job_runs.KIND:
        return "a job's agent"
    name = {"qa": "QA", "convert": "Convert to issue"}.get(kind, kind)
    return f"{'an' if name[0] in 'aeiou' else 'a'} {name} run"
# A handover run (JSW-56, ``core.lead_start``): an ended lead's conversation forked where it ran, holding no checkout.
# It writes nothing and runs nothing: it reads, and its final message is the brief.
HANDOVER_TOOLS = ["Read", "Grep", "Glob"]
HANDOVER_DISALLOWED = ["Bash", "Edit", "Write", "NotebookEdit"]
ALLOWED_TOOLS = list(tool_rules.FIXED)  # every run's; a project adds rules after them (JSW-38)
HEARTBEAT_S = liveness.HEARTBEAT_S
LIVE = liveness.LIVE
# The stack skills' last line (JSW-132, contract: setup-markers): its outcome and the local branch it committed on,
# its last word (none on a NOT WRITTEN).
MARKER_RE = re.compile(
    r"^`?(SURVEY NOT WRITTEN|SURVEY WRITTEN|STACK WRITTEN, TRIAL NOT RUN|STACK WRITTEN, TRIAL FAILED|STACK WRITTEN"
    r"|STACK SKIPPED|STACK NOT WRITTEN|RELEASE NOT WRITTEN|RELEASE WRITTEN)\b:?\s*(.*?)`?\s*$")
OUTCOME_OF = {
    "SURVEY WRITTEN": "written", "STACK WRITTEN": "written", "STACK SKIPPED": "skipped",
    # the build wrote the stack but its trial didn't run (a shared service down, or declined): delivered as a draft PR.
    "STACK WRITTEN, TRIAL NOT RUN": "untried",
    # the trial still failed after the run's two fix rounds: a failed run, nothing delivered, the branch kept.
    "STACK WRITTEN, TRIAL FAILED": "trial_failed",
    "SURVEY NOT WRITTEN": "not_written", "STACK NOT WRITTEN": "not_written",
    # /stack:release (JSW-143): its workflows written, or not (nothing to change is a NOT WRITTEN too).
    "RELEASE WRITTEN": "written", "RELEASE NOT WRITTEN": "not_written",
}
# The outcomes whose branch the app delivers (``deliver``); an untried stack as a draft.
DELIVERED = ("written", "untried", "skipped")
# Each step's branch (contract: setup-markers): the app delivers this one and no other, whatever the marker names, since
# a delivery may replace origin's copy of it (JSW-132 round 2: a marker naming the base would have rewritten it).
STACK_BRANCH = {"survey": "stack/survey", "stack": "stack/build", "release": "stack/release"}
BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
URL_RE = re.compile(r"https://github\.com/\S+/pull/\d+")
# A pull request's own address in a report (JSW-42): its repo and number, nothing after them (``/files``, punctuation).
PR_RE = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/(\d+)(?![0-9])")
# The text a run is started with, as its prompt (through stdin from the run's prompt.md: no argv limit). Sized so a
# request made of several designed backlog items, or a long revision note, fits; only a guard against a runaway paste
# (backlog item 74: 8,000 and 2,000 had no technical reason and made the lead cut designs to fit).
NOTE_MAX = 16000
REQUEST_MAX = 64000  # an assigner's request: the work to plan, its items' texts included
ASSIGNMENT_MARKER = "Assignment report"  # the assigner's report starts with it (its step 7)
# Its line, read bare (contract: assigner-report): the marker alone, or followed by a colon or a dash and more.
ASSIGNMENT_RE = re.compile(r"^Assignment report(\s*[:—–-].*)?$")
# An assigner run for a backlog request is told so (JSW-128): its note's first line (contract: assigner-report).
REQUEST_LINE = "backlog-request={id}"
# The role whose Jira account the assigner creates issues as: what a run made is read by it (JSW-128).
ASSIGNER_ROLE = "assigner"
# The marks a run whose final message is its output ends with (JSW-128, contract: run-marks): a handover's brief, a
# job's run's output. report_rank reads them, so a reply to a later notice never replaces that output.
RUN_MARKS = {"handover": "END OF HANDOVER BRIEF", "job": "END OF JOB OUTPUT", context_limit.REACHED: context_limit.MARK}
# A resume after the usage limit's reset (JSW-47): the note it is queued with, and the prompt that frames it.
# ``run_again.resume_note`` names its subagents that stopped with it after this line.
RESUME_NOTE = "You stopped on the usage limit at {at}; continue where you stopped."
# Any run that carries on one that stopped short: after the limit, or Continue (``run_again.continue_note``).
RESUME_PROMPT = """{note}

Carry on with what this session was asked to do, in the same place (the same checkout or worktree and branch), and end
as it asks you to end.{once} Ask (AskUserQuestion) if something is unclear.
"""
# What a second time from the top would make twice.
ONCE = {"assigner": " Never start again from the top: look first at which issues, branches and worktrees you made already, and "
                    "make only what is missing.",
        "convert": " Carry on the same conversion, never start it again from the top: that would make a second issue."}
REVISION_PROMPT = """The human read what you did in this session and asks for changes:

{note}

Make them where you made the rest (the same worktree and branch), commit and push, so the same pull request
updates; open a new one only if that one was merged or closed. Ask (AskUserQuestion) if the request is unclear.
{ending}
"""
# The reviewer reviews and comments; it never commits, so its follow-up isn't framed as changes to make.
REVIEW_PROMPT = """The human asks, about this review:

{note}

Carry on in the same worktree and session. Ask (AskUserQuestion) if it is unclear. If it changes your verdict,
post the new verdict as before; end with your review report, as before.
"""
# A QA run's follow-up: it checks and reports, never edits (JSW-51).
QA_PROMPT = """The human asks, about this QA run:

{note}

Carry on in the same worktree and session, and keep the evidence in the same folder. QA never edits code, commits or
pushes. Ask (AskUserQuestion) if it is unclear. End with your QA report and its marker line, as before.
"""
# A Stack tab step's revision (JSW-132): the stack skills never push; the app delivers the branch again at its end.
STACK_REVISION_PROMPT = """The human read what you did in this session and asks for changes:

{note}

Make them where you made the rest (the same worktree and branch) and commit them. Never push: when you end, the app
delivers the branch again, so its pull request updates. Ask (AskUserQuestion) if the request is unclear.
{ending}
"""
REVISION_ENDING = {"survey": "End with your marker line, as before.", "stack": "End with your marker line, as before.",
                   "release": "End with your marker line, as before.",
                   "executor": "End with your run report, as before (in chat and as the issue's Jira comment)."}
# What a run's process gets from the app's environment (core.instances.PASSTHROUGH_ENV, plus git over
# SSH and Claude Code's own settings): never the app's database credentials, Django secrets or tokens,
# since an executor run executes the project's code, its tests and its ./stack.
# The assigner asks open questions in prose, which ends a headless run; the human's answer is a
# follow-up run in the same session (slice 6b), framed as a reply rather than a request for changes.
REPLY_PROMPT = """The human answers you:

{note}

Carry on from where you stopped, in the same checkout. Ask (AskUserQuestion) if something is still unclear.
Once the issues, branches and worktrees exist, end with your Assignment report, as before.
"""
# A convert run's follow-up (JSW-123): the human answers it; it carries on the same conversion and ends on its marker.
CONVERT_PROMPT = """The human answers you:

{note}

Carry on with the same conversion, from where you stopped, in the same playground worktree: never start it again from
the top (that would make a second issue). Ask (AskUserQuestion) if something is still unclear. End on your marker line,
as before: CONVERTED <KEY> <PR urls>, or NOT CONVERTED: <reason>.
"""
log = logging.getLogger(__name__)
RUN_ENV_EXTRA = ("SSH_AUTH_SOCK", "SSH_AGENT_PID", "TERM", "CLAUDE_CONFIG_DIR", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
                 "http_proxy", "https_proxy", "no_proxy")


DATABASE_GONE = (OperationalError, InterfaceError)


class RunRefused(ValueError):
    pass


def event(run: Run, what: str) -> str:
    """The event's type: ``setup_run.<what>`` for a Setup tab step, ``run.<what>`` for an executor run."""
    return f"{'setup_run' if run.kind in SETUP_KINDS else 'run'}.{what}"


def run_dir(run: Run) -> Path:
    return Path(settings.JSW_DATA_ROOT) / "runs" / f"setup-{run.pk}"


# --- queueing ------------------------------------------------------------------------------------


def note_held(run_ids: list[int]) -> int:
    """The sensor found Dagster holding these rows' runs (JSW-18): their queued clock restarts."""
    return liveness.note_held(Run, run_ids)


def queue_run(project: Project, kind: str, *, by: str, note: str = "", revises: Run | None = None,
              instance=None, profile=None, resolution=None, not_before=None, limit_resume: bool = False,
              lead=None, checkout: str = "", model: str = "", backlog_request=None,
              resume_now: bool = False, agent=None, images=(), subagents=None, runs_on: Run | None = None) -> Run:
    """A queued run. A Setup tab step runs one at a time per project (both make a worktree, push and
    open a PR); an executor run, one at a time per worktree (``instance``'s), beside the others.
    ``profile`` is the worker profile picked for this run (else its team's, ``core.profiles.resolve``: the team of
    ``backlog_request``, the request an assigner run plans, or of the request the issue belongs to, JSW-61); a revision
    keeps its run's (a playground's chat turn may bring another). ``resolution``: a reviewer run that is that merge-conflict
    resolution's review (JSW-33), the one review the pause lets start; with ``revises``, the resolution whose resolver or
    review run that was, which this run takes over (a resume after the usage limit, JSW-47). ``not_before``: a queued
    row not started before then; ``limit_resume``: the run resumes one stopped on the usage limit (JSW-47);
    ``resume_now``: "Resume now" queued it (JSW-65), its event says so.
    A ``handover`` run (JSW-56, ``core.lead_start.queue_handover_run``): ``lead`` the lead whose conversation it forks,
    ``checkout`` where that conversation ran, ``model`` its model; it holds no checkout and waits for none.
    ``agent`` (JSW-111): the agent session asking (``actors.agent_session_of``), None for a staff session or the app. The
    run is that session's (``agent_session``, its ``jsw wait --mine``), except a revision's or a resume's: the run it
    carries on keeps its session while that session is live, whoever asks, so a chain stays in the watch of the session
    that began it. A chain whose session has ended (a lead handed over) is the asking session's, so the new lead watches
    the revision it queues; with no asker (the user's resume, the app's) it stays where it was. One that began as no
    session's becomes the asking session's (``_owner``).
    ``images``: a chat turn's pictures (``files.Checked``), kept with the run, their caption its note; ``FileRefused``
    when one can't be, and no run is queued. ``subagents``: a chat turn's, what its subagents run on
    (``profiles.subagents_of``'s; None: as the run it revises, so a resume keeps its turn's); ``runs_on``: the turn whose
    profile it keeps when that isn't the one it revises (one picked with a message claude never answered)."""
    if kind in (*JOB_KINDS, job_runs.KIND):
        raise RunRefused("a job's runs are queued by its job, not here")
    if kind not in COMMANDS and kind != PLAYGROUND:
        raise RunRefused(f"kind must be one of {', '.join(COMMANDS)}")
    if kind == "handover":
        return _queue_handover(project, by=by, lead=lead, checkout=checkout, model=model)
    in_worktree = kind in HOLDS_WORKTREE
    # An instance runs no skill at all, its own issue's included (JSW-126): every one writes to the real world.
    refused_key = instance.issue_key if in_worktree and instance is not None else ""
    instance_guard.refuse(f"start {_what(kind)}", key=refused_key, path=f"/projects/{project.slug}")
    if not os.path.isdir(project.repo_path):
        raise RunRefused(f"the main checkout is missing: {project.repo_path}")
    if in_worktree and (reason := _no_place(kind, instance)):  # as its caller read it; again below, under its lock
        raise RunRefused(reason)
    note = (note or "").strip()
    limit = REQUEST_MAX if kind == "assigner" else NOTE_MAX
    added = 0  # the line the app adds (queue_assigner) is no part of the request's text_max
    if kind == "assigner" and backlog_request is not None and note.startswith(
            line := REQUEST_LINE.format(id=backlog_request.pk) + "\n"):
        added = len(line)
    if len(note) - added > limit:
        raise RunRefused(f"the {'request' if kind == 'assigner' else 'note'} is longer than {limit} characters")
    try:
        chosen, model, effort, team = profiles.resolve(
            project, kind, chosen=profile, revises=runs_on or revises,
            issue_key=instance.issue_key if in_worktree and instance is not None else "", request=backlog_request)
    except profiles.ProfileRefused as exc:
        raise RunRefused(str(exc)) from None
    subagents_profile, subagents_model, subagents_effort = subagents or profiles.subagents_of(None, revises)
    from . import qa

    if kind == "qa" and not qa.station_setting().enabled:  # one browser, on a station that has one (JSW-51)
        raise RunRefused(f"QA: no browser on {qa.station_name()}: this station doesn't run QA (Settings → QA)")
    if in_worktree and resolution is None and (reason := _qa_holds(kind, instance, revises)):
        raise RunRefused(reason)
    if kind == "reviewer" and resolution is None and revises is None and (line := qa.report_line(instance)):
        note = f"{note}\n{line}".strip()
    with transaction.atomic():
        # The project's lock, then the worktree's: a wipe, a landing and the merge screen are asked for under that one, so
        # whichever comes second sees the other. ``no_key``: their rows may point at both meanwhile (JSW-177).
        Project.objects.select_for_update(no_key=True).filter(pk=project.pk).first()
        if in_worktree:
            instance = Instance.objects.select_for_update(no_key=True, of=("self",)).select_related("project").get(pk=instance.pk)
            if reason := _no_place(kind, instance):  # wiped, or converted, since its caller read it
                raise RunRefused(reason)
        if revises is not None:
            revises = Run.objects.select_related("project", "instance", "agent_session").get(pk=revises.pk)
        liveness.expire(project.runs.all())
        live = project.runs.filter(liveness.BUSY)
        busy = (live.filter(kind__in=HOLDS_WORKTREE, checkout_path=instance.worktree_path) if in_worktree
                else live.filter(kind__in=MAIN_CHECKOUT_KINDS)).first()
        if busy is not None:
            where = "this worktree" if in_worktree else "this project"
            soon = ": try again in a few seconds" if busy.status == "cancelled" else ""
            raise RunRefused(f"a {busy.get_kind_display()} run is {liveness.standing(busy)} for {where} (run {busy.pk}){soon}")
        if in_worktree and instance.ops.filter(action="wipe", status__in=LIVE).exists():
            raise RunRefused("a wipe of this worktree is under way")
        if in_worktree:  # the merge screen's session holds the worktree mid-merge (JSW-34)
            from .merge_screen import open_session_refusal

            if reason := open_session_refusal(instance):
                raise RunRefused(reason)
        if kind == "reviewer":  # every way a review starts meets here: the issue, a revision, a landing (JSW-32)
            from .landing import paused

            if reason := paused(instance, review_of=resolution):
                raise RunRefused(reason)
        if revises is not None:  # under the project's lock: a Stop that just closed it, or another press, wins
            now = go_on.conversation(revises)
            if now.refused or now.run is None or now.run.pk != revises.pk:
                raise RunRefused(now.refused or f"run {revises.pk} has no conversation to go on with")
            if liveness.process_alive(now.run):
                raise RunRefused(f"run {revises.pk}'s process still runs: try again in a few seconds")
            if in_worktree:
                from .landing import live_landing

                if (landing := live_landing(project, instance.worktree_path)) is not None:
                    raise RunRefused(f"a landing of {landing.issue_key} is {landing.status} in this worktree (landing "
                                     f"{landing.pk}): wait for it to end")
        key = instance.issue_key if in_worktree else ""
        owner = _owner(revises, agent)
        run = Run.objects.create(
            project=project, kind=kind, requested_by=by[:40], note=note, revises=revises,
            issue_key=key, checkout_path=instance.worktree_path if in_worktree else "",
            instance=instance if in_worktree else None, profile=chosen, model=model, effort=effort, team=team,
            subagents_profile=subagents_profile, subagents_model=subagents_model, subagents_effort=subagents_effort,
            # Recorded like the profile's model (JSW-38): the rules in force now, and a revision's chain's run rules.
            allowed_tools=_allowed(kind, tool_rules.allowed_for(project, key, revises)), not_before=not_before,
            limit_resume=limit_resume, agent_session=owner)
        if images:
            run.files.set([files.keep(image, caption=note) for image in images])
        if resolution is not None and revises is not None:  # the resume carries the resolution on (JSW-47)
            type(resolution).objects.filter(pk=resolution.pk).update(
                **{"resolver_run" if kind == "executor" else "review_run": run})
        emit(event(run, "queued"), run, {"kind": kind, "by": by, "revises": revises.pk if revises else None,
                                         "key": run.issue_key, "profile": chosen.name if chosen else None,
                                         "team": team or None,
                                         # JSW-111: whose run it is, and the session that queued it (null: not one);
                                         # the two differ when it is queued on that session's behalf.
                                         "agent_session": owner.pk if owner else None,
                                         "by_agent_session": agent.pk if agent else None,
                                         **({"not_before": not_before.isoformat()} if not_before else {}),
                                         **({"resume": True} if limit_resume else {}),
                                         **({"now": True} if resume_now else {})})
    return run


def _no_place(kind: str, instance) -> str:
    """Why no run of ``kind`` starts in ``instance``'s worktree now: the rule's lasting reasons (``go_on.no_place``), and, for a
    Convert to issue, an op of the playground under way (JSW-123)."""
    if instance is None:
        return f"{_what(kind)} needs its worktree, and none is named"
    if reason := go_on.no_place(kind, instance):
        return reason
    if kind != "convert":
        return ""
    from .convert import refusal

    return refusal(instance)


def _qa_holds(kind: str, instance, revises: Run | None) -> str:
    """Why QA holds a run back that judges an issue's code ("" when it doesn't), a new one and one that goes on alike, asked as
    it is queued and as it starts (JSW-177): under "QA required" a review waits for QA on the code as it is now (JSW-51), and
    a QA run goes on only with the code it had looked at, since its verdict counts for the code at its end. Never asked of a
    merge conflict's resolution review."""
    from . import qa

    if kind == "reviewer":
        return qa.review_refusal(instance)
    return qa.moved_refusal(instance, revises) if kind == "qa" and revises is not None else ""


def carries_on(revises: Run | None) -> bool:
    """Whether a run that revises ``revises`` carries on what that one was asked: it stopped short. Else what is asked is new."""
    return revises is not None and revises.status != "done"


def _owner(revises: Run | None, agent):
    """The agent session a run is for (JSW-111): the chain's while it is live, else the asker's, else the chain's."""
    chain = revises.agent_session if revises is not None else None
    if chain is None or (agent is not None and not agents.is_live(chain)):
        return agent
    return chain


def _queue_handover(project: Project, *, by: str, lead, checkout: str, model: str) -> Run:
    if lead is None or not lead.conversation_id:
        raise RunRefused("a handover run forks a lead conversation, and none is named")
    instance_guard.refuse("start a lead's handover run", path="/settings/lead")
    if not checkout or not os.path.isdir(checkout):
        raise RunRefused(f"the lead conversation ran in {checkout or 'an unknown folder'}, which isn't on this station")
    with transaction.atomic():
        # The lead's row is the lock (JSW-56): two clicks at once queue one run, the second is refused here.
        from .models import AgentSession

        AgentSession.objects.select_for_update().filter(pk=lead.pk).first()
        if (busy := lead.handover_runs.filter(status__in=LIVE).first()) is not None:
            raise RunRefused(f"a handover run for {lead.label} is {busy.status} already (run {busy.pk})")
        run = Run.objects.create(
            project=project, kind="handover", requested_by=by[:40], checkout_path=checkout, lead=lead, model=model,
            allowed_tools=[{"rule": rule, "source": "fixed", "id": None} for rule in HANDOVER_TOOLS])
        emit(event(run, "queued"), run, {"kind": "handover", "by": by, "revises": None, "key": "", "profile": None,
                                         "lead": lead.label, "conversation": lead.conversation_id})
    return run


def _allowed(kind: str, entries: list[dict]) -> list[dict]:
    """A QA run's tools (JSW-51): Claude in Chrome's added, ``Edit`` taken away (it is disallowed too)."""
    if kind != "qa":
        return entries
    from .qa import QA_DISALLOWED, QA_TOOLS

    kept = [e for e in entries if e["rule"] not in QA_DISALLOWED]
    return kept + [{"rule": rule, "source": "fixed", "id": None} for rule in QA_TOOLS
                   if all(e["rule"] != rule for e in kept)]


def queue_assigner(project: Project, *, by: str, request: str, profile=None, backlog_request=None, agent=None) -> Run:
    """Plan ``request`` with the assigner in the main checkout (slice 6b): issues, branches, worktrees.
    ``backlog_request``: the backlog request it plans, whose team it takes its profile from (JSW-61), named on the
    note's first line (``REQUEST_LINE``, JSW-128)."""
    instance_guard.refuse("start an assigner run", path=f"/projects/{project.slug}")  # first, before anything else
    if not (request or "").strip():
        raise RunRefused("say what to plan")
    if backlog_request is not None:  # it is told which request it plans (JSW-128): its report says so
        request = f"{REQUEST_LINE.format(id=backlog_request.pk)}\n{request.strip()}"
    return queue_run(project, "assigner", by=by, note=request, profile=profile, backlog_request=backlog_request,
                     agent=agent)


def queue_executor(instance, *, by: str, note: str = "", kind: str = "executor", profile=None, resolution=None,
                   agent=None) -> Run:
    """Run the executor (slice 6a), the reviewer (``kind``, slice 6c) or QA (JSW-51) in ``instance``'s worktree:
    the issue's key comes from its branch. A QA run's note is built (``qa.note_for``), a human's added under it."""
    if kind not in ISSUE_KINDS:
        raise RunRefused(f"kind must be one of {', '.join(ISSUE_KINDS)}")
    instance_guard.refuse(f"start {_what(kind)}", key=instance.issue_key)  # before the row's own refusals (JSW-126)
    if reason := _no_place(kind, instance):
        raise RunRefused(reason)
    # a note naming its plan (a story's round: a feature's plan, or its findings, JSW-92) is the QA run's note already
    if kind == "qa" and not any(line.startswith(("plan=", "findings=")) for line in (note or "").splitlines()):
        from .qa import note_for

        note = "\n".join(part for part in (note_for(instance), (note or "").strip()) if part)
    return queue_run(instance.project, kind, by=by, note=note, instance=instance, profile=profile,
                     resolution=resolution, agent=agent)


def _way_on(run: Run, *, anyway: bool) -> go_on.GoOn:
    """How ``run`` goes on, or its refusal: the rule's (``core.go_on``), then a linked subagent at work beside a conversion."""
    found = go_on.answer(run)
    if found is None:
        raise RunRefused(f"run {run.pk} is {run.status}: nothing has stopped yet")
    if found.refused:
        raise RunRefused(found.refused)
    if found.run is None:
        raise RunRefused(f"run {run.pk} ended before it had a conversation, and so did any before it: {go_on.afresh(run.kind)}")
    if run.kind == "convert" and run.instance is not None:
        from .convert import waits

        waits(run.instance, anyway)
    if run.kind == PLAYGROUND and run.instance is not None and not anyway:  # as a message waits for it (JSW-177)
        from .playground_agents import INSTEAD, refusal

        if reason := refusal(run.instance, INSTEAD):
            raise RunRefused(reason)
    return found


def _queue_from(found: Run, *, by: str, note: str, agent, anyway: bool, little_room: bool, **more) -> Run:
    """The run that goes on with ``found``'s conversation, on its profile. With little room left in it, it says so and starts
    only with ``anyway`` or ``little_room``; at its context limit never (``context_limit.refusal``)."""
    if reason := context_limit.refusal(found, anyway=anyway or little_room, fresh=go_on.with_report(found.kind)):
        raise RunRefused(reason)
    if reason := go_on.end_process(found, go_on.line(found)):  # before the project's lock: it can take seconds
        raise RunRefused(reason)

    def queue() -> Run:
        return queue_run(found.project, found.kind, by=by, note=note, revises=found, instance=found.instance, agent=agent, **more)

    if found.kind != "assigner":
        return queue()
    from .backlog import BacklogRefused, goes_on

    try:
        return goes_on(found, queue, by=by)  # its backlog request comes back with it (JSW-177)
    except BacklogRefused as exc:
        raise RunRefused(str(exc)) from None


def queue_revision(run: Run, *, by: str, note: str, agent=None, anyway: bool = False, little_room: bool = False) -> Run:
    """Ask for changes: a run that goes on with ``run``'s conversation, told the human's note. ``anyway`` also: a Convert to
    issue goes on beside a linked subagent at work (``convert.waits``), which ``little_room`` says nothing of."""
    instance_guard.refuse(f"revise {_what(run.kind)}", key=run.issue_key)  # before the run's own refusals
    found = _way_on(run, anyway=anyway)
    if not (note or "").strip():
        raise RunRefused("say what to change")
    return _queue_from(found.run, by=by, note=note, agent=agent, anyway=anyway, little_room=little_room)


def queue_resume(run: Run, *, by: str, note: str = "", now=None, resume_now: bool = False, agent=None, anyway: bool = False,
                 little_room: bool = False) -> Run:
    """**The way on for a run that stopped** (JSW-177): Continue, with a message or without one, after a cancel, a failure or
    a lost run; Resume after the usage limit (JSW-47). One that finished is asked for changes instead (``queue_revision``),
    unless what was asked after it never started: then the message is what is asked.

    Resume: a revision with ``run_again.resume_note``, at once when its window's reset has passed (or isn't known), else not
    before it. A resolution's resolver or review that stopped is carried on by it (its run is the resume's now).
    "Resume now" (``resume_now``, JSW-65): with no wait, and the user's word that the usage window is
    open (``usage_limit.window_open``: every queued run of the station still waiting for the window is released). A resume of
    it already queued for the reset is released instead of a second one queued; without ``resume_now`` that is refused.
    A job's run (``jobs.resume_run``) resumes the same way, under its job."""
    instance_guard.refuse(f"resume {_what(run.kind)}", key=run.issue_key)
    note = (note or "").strip()
    if run.job_id or run.attempt_id:
        if run.outcome != "limit_stopped" or note:
            raise RunRefused(go_on.answer(run).refused if run.status not in LIVE else f"run {run.pk} is {run.status}")
        if run.attempt_id:
            return job_runs.resume_run(run, by=by, now=resume_now)
        try:
            return jobs.resume_run(run.job, run, by=by, now=resume_now)
        except jobs.JobRefused as exc:
            raise RunRefused(str(exc)) from None
    held = run if run.limit_resume and run.status == "queued" else usage_limit.queued_resume(run)
    if held is not None:
        if not resume_now:
            raise RunRefused(f"run {held.revises_id}'s resume (run {held.pk}) is already queued for the reset: Resume now "
                             "(--now) starts it at once")
        if note:
            raise RunRefused(f"run {held.pk} is queued already and takes no message: cancel it to say something with the "
                             "resume, or leave the message out")
        usage_limit.window_open(by=by, run=held.revises)
        held.refresh_from_db()
        return held
    way = _way_on(run, anyway=anyway)
    found, now = way.run, now or timezone.now()
    asks_for = {"note": note, "by": by, "agent": agent, "anyway": anyway, "little_room": little_room}
    if way.how != go_on.RESUME:
        if resume_now:
            raise RunRefused(f"run {found.pk} didn't stop on the usage limit, so there is no reset to pass over: continue it "
                             "without that")
        if found.status == "done" and (way.how == go_on.CHANGES or not note):
            raise RunRefused(f"run {found.pk} finished its work: say what to change (Ask for changes; an executor's or a "
                             "reviewer's: jsw run executor|reviewer KEY --revise --note FILE)" if way.how == go_on.CHANGES else
                             f"run {found.pk} finished its work, and what was asked after it never started: say it again in "
                             "the message")
        return _queue_from(found, **asks_for)
    from .models import Resolution

    waiting = Resolution.objects.filter(status__in=Resolution.LIVE, instance=found.instance)
    resolution = next((r for r in waiting if go_on.stands(r.resolver_run if r.status == "resolving" else r.review_run) == found), None)
    asks_for["note"] = run_again.with_message(resume_note(found, now), note)
    not_before = found.limit_resets_at if found.limit_resets_at and found.limit_resets_at > now and not resume_now else None
    resumed = _queue_from(found, resolution=resolution, not_before=not_before, limit_resume=True, resume_now=resume_now, **asks_for)
    if resume_now:  # once it is queued: a refusal says nothing of the window
        usage_limit.window_open(by=by, run=found)
    return resumed


def cancel_run(run: Run, *, by: str) -> Run:
    """Queued → cancelled now; running → cancelled, and the run's next heartbeat kills it. A running
    run whose worker is gone (``core.liveness``) never beats again: its group is killed here, its
    ``mcp.json`` removed (its worker would have, as ``liveness`` does), and it is finished now."""
    instance_guard.refuse(f"cancel {_what(run.kind)}", key=run.issue_key)
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=run.pk)
        if run.status not in LIVE:
            raise RunRefused(f"run {run.pk} is {run.status}")
        was = run.status
        dead = was == "running" and bool(liveness.lost(run))
        killed = liveness.kill(run) if dead else False
        if dead:
            (run_dir(run) / "mcp.json").unlink(missing_ok=True)  # it holds the run's token
        run.status = "cancelled"
        if was == "queued" or dead:
            run.finished = timezone.now()
        run.error = f"cancelled by {by}"
        run.save(update_fields=["status", "finished", "error"])
        emit(event(run, "cancelled"), run, {"by": by, "was": was, **({"lost": True, "killed": killed} if dead else {})})
    asks.expire_for_run(run.pk, "run cancelled")
    if run.kind == "assigner" and run.finished is not None:  # a backlog request it plans moves on (JSW-35)
        from .backlog import run_ended

        run_ended(run)
    if run.job_id and run.finished is not None:  # its job stops, unless the job itself is being cancelled (JSW-62)
        jobs.run_ended(run)
    if run.attempt_id and run.finished is not None:
        job_runs.run_ended(run)
    return run


# --- running -------------------------------------------------------------------------------------


PERMIT_MCP = Path(__file__).resolve().parent / "permit_mcp.py"
AGENT_EFFORT = PERMIT_MCP.with_name("agent_effort.py")
PERMIT_TOOL = "mcp__jsw__permit"


def command(run: Run, mcp_config: Path) -> list[str]:
    # A revision resumes its run's session under the same id; a new run gets the id we chose; a handover run forks its
    # lead's conversation into a new one, under the id we chose (JSW-56), so the old one stays as it was.
    resume = run.revises_id or getattr(run, "resume_session", False)  # a job's run may resume its job's (JSW-62)
    session = (["--resume", run.lead.conversation_id, "--fork-session", "--session-id", run.session_id]
               if run.kind == "handover" else
               ["--resume", run.session_id] if resume else ["--session-id", run.session_id])
    if run.kind == job_runs.KIND:
        return job_runs.command(run, run_dir(run), mcp_config, session)
    return [
        settings.JSW_CLAUDE_BIN, "-p", "--output-format", "stream-json", "--verbose",
        "--plugin-dir", str(settings.JSW_PLUGIN_ROOT),
        # The Stack tab's runs are the stack plugin's skills (JSW-132): loaded beside jira-sdlc.
        *(["--plugin-dir", str(settings.JSW_STACK_PLUGIN_ROOT)] if run.kind in SETUP_KINDS else []),
        *session,
        "--permission-mode", "default",
        # A job's run (JSW-101): only the built-in tools its environment gives it are offered at all (no Monitor,
        # Workflow, CronCreate…); a run of before, whose disallowed list isn't recorded, as it was.
        *(["--tools", *jobs.tool_names(run.allowed_tools or [], run.disallowed_tools)]
          if run.kind in JOB_KINDS and run.disallowed_tools else []),
        # A QA run: Claude in Chrome (JSW-51), and never an edit.
        *(["--chrome"] if run.kind == "qa" else []),
        # A playground's chat turn (JSW-124): its rules on every turn, so a resumed or compacted session keeps them.
        # A new session is told of its limit there too; a resumed one keeps the one it began with, so its prompt says it.
        *(["--append-system-prompt", system] if (system := playground_rules(run) if run.kind == PLAYGROUND else
                                                 "" if resume else context_limit.at_start(run)) else []),
        "--settings", json.dumps(run_settings(run)),
        # A job's run: what its environment and boxes left out, as recorded (JSW-101); one of before, its kind's list.
        "--disallowedTools", *(HANDOVER_DISALLOWED if run.kind == "handover" else
                               list(run.disallowed_tools) if run.kind in JOB_KINDS and run.disallowed_tools else
                               list(jobs.AGENT_DISALLOWED) if run.kind == "agent" else
                               ["NotebookEdit", *(["Edit"] if run.kind == "qa" else [])]),
        "--mcp-config", str(mcp_config), "--strict-mcp-config",
        "--permission-prompt-tool", PERMIT_TOOL,
        # Its worker profile's, as recorded when it was queued (JSW-20); none = the CLI's default.
        *(["--model", run.model] if run.model else []),
        *(["--effort", run.effort] if run.effort else []),
        # The fixed tools, then the rules it was queued with (JSW-38); a run from before has none recorded.
        # A rule the check refuses today (a row from before it tightened) is left out: Claude Code matches its own list.
        "--allowedTools", *([e["rule"] for e in tool_rules.passable(run.allowed_tools)]
                            or (list(jobs.AGENT_TOOLS) if run.kind == "agent" else ALLOWED_TOOLS)),  # last
    ]


def playground_rules(run: Run) -> str:
    """A chat turn's standing rules (``core.playground_chat.RULES``): the playground's branch and where it runs."""
    from .playground_chat import rules

    return rules(run)


def subagents_env(run: Run) -> dict[str, str]:
    """What fixes the model of a chat turn's subagents (Claude Code 2.1.357): forced, the Agent tool takes no model and
    an agent's own definition doesn't count, whoever starts it (a subagent's own too) or wakes it. Forks always run on
    the chat's model, so there are none. The effort is a default only: ``run_settings``."""
    return {"CLAUDE_CODE_SUBAGENT_MODEL": run.subagents_model, "CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1",
            "CLAUDE_CODE_FORK_SUBAGENT": "0",
            **({"CLAUDE_CODE_SUBAGENT_EFFORT": run.subagents_effort} if run.subagents_effort else {})}


def run_settings(run: Run) -> dict:
    """The ``--settings`` of every run: what is about its context (``context_limit.settings``), and, for a chat turn whose
    subagents are fixed to a profile, the hook that writes their effort on every call of the Agent tool
    (``core/agent_effort.py``), which takes one whatever the environment says."""
    found = context_limit.settings(run, run_dir(run))
    if run.subagents_model:
        effort = context_limit.hook(AGENT_EFFORT, run.subagents_effort)
        found.setdefault("hooks", {}).setdefault("PreToolUse", []).append({"matcher": "Agent", "hooks": [effort]})
    return found


def write_mcp_config(path: Path, run: Run, token: str) -> None:
    """The run's permit server, ``python -I core/permit_mcp.py``, with its token: ``0600``."""
    config = {"mcpServers": {"jsw": {
        "command": sys.executable, "args": ["-I", str(PERMIT_MCP)],
        "env": {"JSW_API_URL": settings.JSW_API_URL, "JSW_SETUP_RUN_ID": str(run.pk), "JSW_RUN_TOKEN": token,
                "JSW_PERMIT_POLL_S": str(settings.JSW_PERMIT_POLL_S)},
    }}}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(config, f)


def prompt(run: Run) -> str:
    """What a run is started with. A resumed session is told of its limits first (a new one is in its system prompt; a chat's
    rules say it)."""
    text = _prompt(run)
    resumed = run.revises_id or getattr(run, "resume_session", False)
    if resumed and run.kind not in (PLAYGROUND, job_runs.KIND) and (told := context_limit.at_start(run)):
        return f"{told}\n\n{text}"
    return text


def _prompt(run: Run) -> str:
    if run.kind == job_runs.KIND:
        return job_runs.prompt(run)
    if run.revises_id:
        if run.limit_resume:  # JSW-47: whatever the skill, it carries on as it was asked to
            text = RESUME_PROMPT.format(note=run.note, once=ONCE.get(run.kind, ""))
            if run.kind == PLAYGROUND:  # what the others did meanwhile, first (backlog 930), and its subagents' model
                from .playground_chat import notes

                return notes(run) + text
            return text
        if run.lost_resume:  # JSW-62: a job's run the app lost, resumed once
            return jobs.LOST_PROMPT.format(note=run.note)
    if run.kind == PLAYGROUND:  # its message, with what the app must tell it and where its pictures are
        from .playground_chat import prompt as chat_prompt

        return chat_prompt(run)
    if run.kind == "manager":  # its note is the whole prompt (core.jobs.manager_note)
        return run.note.rstrip() + "\n"
    if run.kind == "agent":
        return jobs.agent_prompt(run)
    if carries_on(run.revises):  # Continue (JSW-177): the truth about its stop first, then the human's message
        return RESUME_PROMPT.format(note=run_again.continue_note(run), once=ONCE.get(run.kind, ""))
    if run.revises_id:
        if run.kind == "assigner":
            return REPLY_PROMPT.format(note=run.note)
        if run.kind == "convert":
            return CONVERT_PROMPT.format(note=run.note)
        if run.kind == "reviewer":
            return REVIEW_PROMPT.format(note=run.note)
        if run.kind == "qa":
            return QA_PROMPT.format(note=run.note)
        if run.kind in SETUP_KINDS:
            return STACK_REVISION_PROMPT.format(note=run.note, ending=REVISION_ENDING[run.kind])
        return REVISION_PROMPT.format(note=run.note, ending=REVISION_ENDING[run.kind])
    text = COMMANDS[run.kind]
    if run.kind == "handover":  # late: no jsw write (the fork is no lead), its final message is the brief (JSW-56)
        return f"{text} mode=late\n"
    if run.kind == "qa":  # where its evidence goes: its own run's folder (JSW-51)
        from .qa import evidence_dir

        note = "\n".join(line for line in (run.note or "").splitlines() if not line.startswith("evidence="))
        return f"{text} {note}".rstrip() + f"\nevidence={evidence_dir(run)}\n"
    return f"{text} {run.note}".strip() + "\n"


def _env(run: Run | None = None, job_token: str = "") -> dict:
    """A run's environment, built from an allow-list (``RUN_ENV_EXTRA``): never the app's own
    secrets, and never a parent Claude Code session's markers (a stack started from inside one
    must not make the run look nested). Every run gets ``JSW_RUN``, its id, which a record it posts names (JSW-87). A
    job's manager run (JSW-62) also gets its job token and where the app is, for ``jsw``: ``JSW_TOKEN``, ``JSW_URL``,
    ``JSW_JOB``, ``JSW_PROJECT``. No run is told a time: it has none (``core.run_limits``). A chat turn whose
    subagents are fixed to a profile gets what fixes them (``subagents_env``)."""
    env = instances.stack_env()
    extra = set(RUN_ENV_EXTRA) | {k.strip() for k in settings.JSW_RUN_ENV_PASS.split(",") if k.strip()}
    env.update({k: v for k, v in os.environ.items() if k in extra or k.startswith("ANTHROPIC_")})
    if run is not None and run.pk:
        env["JSW_RUN"] = str(run.pk)  # the run a record names (repos.sh record review: run app:<id>, JSW-87)
    if run is not None and run.job_id and job_token:
        env.update({"JSW_TOKEN": job_token, "JSW_URL": jobs.app_url(), "JSW_JOB": str(run.job_id),
                    "JSW_PROJECT": run.project.slug})
    if run is not None and run.kind in SETUP_KINDS:  # the stack plugin's options (JSW-132)
        env.update(stack_options(run.project))
    if run is not None and run.subagents_model:
        env.update(subagents_env(run))
    return env


def worktrees_dir_from(rows: list[dict]) -> str:
    """The worktrees folder a statuscheck's rows name (its ``worktrees_dir`` row, INFO "<dir> (present)"; contract:
    statuscheck, the ``worktrees-*`` cases). "" when it is unset, missing or not absolute."""
    for row in rows:
        if row.get("name") == "worktrees_dir" and row.get("status") in ("OK", "INFO"):
            detail = row.get("detail") or ""
            if detail.endswith(" (present)") and detail.startswith("/"):
                return detail[: -len(" (present)")]
    return ""


def worktrees_dir(project: Project) -> str:
    """The project's ``WORKTREES_DIR`` as its latest statuscheck read it (``worktrees_dir_from``): the app never opens
    the local env file that holds it. "" when no check found it."""
    from .models import StatusCheck

    for check in StatusCheck.objects.filter(project=project, finished__isnull=False).order_by("-created")[:5]:
        for result in (check.results or {}).values():
            if folder := worktrees_dir_from((result or {}).get("rows", []) if isinstance(result, dict) else []):
                return folder
    return ""


def stack_options(project: Project) -> dict[str, str]:
    """What a Stack tab run is told (JSW-132), as the stack plugin's own options (its skills read them with
    ``printenv``; an unset one takes the plugin's default): ``STACK_BASE``, the project's base branch;
    ``STACK_WORKTREES_DIR``, where its worktrees go (``worktrees_dir``); ``STACK_MEMBERS``, the members its
    ``stack.d/stack.conf`` records now, if any (a suggestion: the survey decides the members and records them there,
    JSW-151); ``STACK_CONFS``, every other
    stack's ``resources.conf`` on the station (the registry's and ``JSW_STACK_CONFS_EXTRA``'s), for the build's clash
    check."""
    from . import resources, stack_conf

    options: dict[str, str] = {}
    if base := statuscheck.base_branch(project):
        options["STACK_BASE"] = base
    if folder := worktrees_dir(project):
        options["STACK_WORKTREES_DIR"] = folder
    if members := stack_conf.members_of(project.repo_path):
        options["STACK_MEMBERS"] = " ".join(members)
    own = os.path.realpath(resources.conf_path(project) or os.path.join(project.repo_path, "stack.d", "resources.conf"))
    if confs := [c for c in resources.all_confs() if os.path.realpath(c) != own]:
        options["STACK_CONFS"] = ":".join(confs)
    return options


def _claim(run_id: int) -> tuple[Run, str] | None:
    """The run, now running, and the token its permit server files asks with. A job's manager run also gets its job
    token (``run.job_token``, JSW-62), and a job's run may resume its job's session (``run.resume_session``)."""
    with transaction.atomic():
        run = Run.objects.select_for_update(of=("self",)).select_related("project", "job").filter(pk=run_id).first()
        if run is None or run.status != "queued":
            return None
        run.status, run.started, run.heartbeat_at = "running", timezone.now(), timezone.now()
        # Its project's limits for its kind as they are now: its heartbeat follows a change (core.run_watch).
        run.time_limit_min = run_limits.minutes_for(run.project, run.kind)
        run.context_limit = run_limits.effective(run_limits.tokens_for(run.project, run.kind), run_costs.model_window(run.model))
        run.resume_session = False
        if run.job_id:
            run.session_id, run.resume_session = jobs.claim_session(run)
        else:
            run.session_id = run.revises.session_id if run.revises_id else str(uuid.uuid4())
        token = asks.new_token(run)
        run.job_token = jobs.new_token(run) if run.kind == "manager" else ""
        run.save(update_fields=["status", "started", "heartbeat_at", "session_id", "ask_token_hash", "job_token_hash",
                                "time_limit_min", "context_limit"])
        emit(event(run, "started"), run, {"session_id": run.session_id, "time_limit_min": run.time_limit_min,
                                          "context_limit": run.context_limit})
    return run, token


def _heartbeat(run_id: int) -> bool:
    """Still wanted? Records the heartbeat; False once the human cancelled it (or it was found lost)."""
    return liveness.beat(Run, run_id)()


def marker_of(text: str) -> tuple[str, str, str]:
    """``(marker line, outcome, branch)`` from the skill's final text; empty when it has none. The branch is the
    marker's last word, the local branch the skill committed on (none on a NOT WRITTEN, or one that isn't a branch).

    The plugin's contract: ``contract: setup-markers`` in the stack plugin's survey/SKILL.md and build/SKILL.md (JSW-132),
    its cases in jira-sdlc's ``skills/_shared/contracts/setup-markers.txt`` (``core/tests/test_contracts.py``).
    """
    for line in reversed([ln.strip() for ln in (text or "").splitlines() if ln.strip()]):
        m = MARKER_RE.match(line)
        if m:
            outcome, words = OUTCOME_OF[m.group(1)], (m.group(2) or "").split()
            branch = words[-1] if outcome != "not_written" and words and BRANCH_RE.match(words[-1]) else ""
            return line.strip("`"), outcome, branch
        break
    return "", "", ""


def trial_step(marker: str) -> str:
    """The step a ``STACK WRITTEN, TRIAL FAILED: <step> <branch>`` marker names ("" for any other)."""
    m = MARKER_RE.match(marker or "")
    if not m or OUTCOME_OF[m.group(1)] != "trial_failed":
        return ""
    words = (m.group(2) or "").split()
    return " ".join(words[:-1])


# --- delivering a stack skill's branch (JSW-132) -------------------------------------------------------------------

DELIVER_TIMEOUT_S = 300
REPORT_IN_BODY_MAX = 50_000  # GitHub's body limit is 65,536 characters
DELIVERY_NEXT = {
    "survey": "Merging this PR confirms the document; then run the build (`/stack:build`, the Stack tab's Build).",
    "stack": "With member repos, their PRs merge first (with a merge commit, so this one's pointers stay on their "
             "history), this one last.",
    "release": "With member repos, their PRs merge first, this one last. Then release from GitHub: Actions → Cut "
               "release (Release all in a workspace); the project's Releases show what was shipped.",
}


def parse_deliver(out: str) -> dict:
    """``repos.sh deliver``'s answer: ``{branch, base, rows: [{repo, slug, pr, action, url}], error}``.

    The plugin's contract: ``contract: repos-deliver`` in ``repos.sh``, its cases in
    ``skills/_shared/contracts/repos-deliver.txt`` (``core/tests/test_contracts.py``).
    """
    found: dict = {"branch": "", "base": "", "rows": [], "error": ""}
    header = False
    for line in (out or "").splitlines():
        if line.startswith(("branch=", "base=", "error=")):
            key, _, value = line.partition("=")
            found[key] = value
        elif line == "repo\tslug\tpr\taction\turl":
            header = True
        elif header and line.count("\t") == 4:
            repo, slug, pr, action, url = line.split("\t")
            found["rows"].append({"repo": repo, "slug": slug, "pr": int(pr) if pr.isdigit() else None,
                                  "action": action, "url": url})
    return found


def delivery_body(run: Run, branch: str, outcome: str, report: str) -> str:
    """The delivered PR's body: what it is, what comes next, and the run's report (its marker line left out)."""
    lines = [ln for ln in (report or "").splitlines() if not MARKER_RE.match(ln.strip())]
    text = "\n".join(lines).strip()
    if len(text) > REPORT_IN_BODY_MAX:
        text = text[:REPORT_IN_BODY_MAX] + "\n\n… (cut: the whole report is on the run's page)"
    untried = ("\n\nThe trial didn't run, so this PR is a draft: run it before merging "
               "(`stack-trial.sh --ref <sha>`, from the main checkout).") if outcome == "untried" else ""
    return (f"`{COMMANDS[run.kind]}` committed this on `{branch}` (the jira-sdlc web app's run {run.pk}); the stack "
            f"plugin never pushes, so the app delivered it.{untried}\n\n{DELIVERY_NEXT[run.kind]}\n\n"
            f"<details><summary>The run's report</summary>\n\n{text or '(none)'}\n\n</details>\n")


def deliver(run: Run, branch: str, outcome: str, report: str) -> tuple[list[dict], str, str]:
    """``(prs, pr_url, error)``: the branch a Stack tab run committed on, delivered by jira-sdlc (``repos.sh deliver``,
    from the main checkout: pushed, members first, a PR per repo, the root's last; an untried stack's as drafts). Its
    PRs are ``[{url, slug, number}]`` as ``world_prs`` gives them, the root's the ``pr_url``; ``error`` says why
    it wasn't (all) delivered, the PRs it did open kept. Run as the landing's git pushes are (``landing._run``): the
    agent socket and the proxy variables reach it, since its pushes go over SSH."""
    from .landing import _run

    folder = run_dir(run)
    folder.mkdir(parents=True, exist_ok=True)
    body = folder / "pr-body.md"
    body.write_text(delivery_body(run, branch, outcome, report), encoding="utf-8")
    argv = ["bash", str(settings.JSW_REPOS_SH), "deliver", "--branch", branch, "--title", DELIVERY_TITLES[run.kind],
            "--body-file", str(body)]
    # Into the base stack.d/stack.conf records (JSW-148): the checkout's, else (a first survey, the record not merged
    # yet) the delivered branch's own; neither is no delivery, with the reader's reason, never a default base.
    repo = run.project.repo_path
    here = stack_branches.read(repo)
    base = here["base"] or stack_branches.read_at(repo, f"refs/heads/{branch}")["base"]
    if not base:
        return [], "", f"{branch} wasn't delivered: {here['error']}"[:2000]
    argv += ["--base", base]
    if outcome == "untried":
        argv.append("--draft")
    code, out, err = _run(argv, run.project.repo_path, DELIVER_TIMEOUT_S)
    found = parse_deliver(out)
    prs = [{"url": r["url"], "slug": r["slug"], "number": r["pr"]} for r in found["rows"] if r["pr"] is not None]
    pr_url = prs[-1]["url"] if prs else ""
    if code == 0:
        return prs, pr_url, ""
    why = found["error"] or (err.strip().splitlines() or [""])[-1] or ("timed out" if code is None else f"exit {code}")
    return prs, pr_url, f"{branch} wasn't delivered: {why}"[:2000]


def prs_in(text: str) -> list[dict]:
    """The pull requests a report lists, in order, once each (JSW-42): ``[{url, slug, number}]``. Only a pull request's
    own address counts, not every link in the text (an issue's, a compare page's, a commit's)."""
    found: dict[tuple[str, int], dict] = {}
    for m in PR_RE.finditer(text or ""):
        slug, number = m.group(1), int(m.group(2))
        found.setdefault((slug.lower(), number),
                         {"url": f"https://github.com/{slug}/pull/{number}", "slug": slug, "number": number})
    return list(found.values())


def stream_results(stream: Path) -> list[dict]:
    """The stream's ``result`` events, in order: one per turn. A run has more than one when a turn comes after its
    report: a background task's notice (Claude Code delivers it as a new turn), a reply to it (JSW-116)."""
    found: list[dict] = []
    try:
        with open(stream, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"type":"result"' in line.replace(" ", ""):
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(event, dict):
                        found.append(event)
    except OSError:
        return []
    return found


def final_result(stream: Path) -> dict | None:
    """The stream's ``result`` event (the last one), or None."""
    results = stream_results(stream)
    return results[-1] if results else None


# The reviewer's report's own line (JSW-93): its heading, ``## Review Status: <outcome title>``, read bare as every
# marker (a heading or list mark, emphasis and ticks stripped). The plugin's contract: ``contract: reviewer-report`` in
# skills/_shared/templates/review-report.md, its cases in ``skills/_shared/contracts/reviewer-report.txt``
# (``core/tests/test_contracts.py``). It only tells the report from a later reply; the verdict is the record.
REVIEW_STATUS_RE = re.compile(r"^[ \t]*(?:[-*+>][ \t]+|\d+[.)][ \t]+)?[*_`# \t]*Review Status: \S", re.MULTILINE)


def report_rank(run: Run, text: str) -> int:
    """How surely a result's ``text`` is the run's report (JSW-116), by what the app reads off it for this kind: 2, it
    carries the report's own line (the executor's QA line, resolve mode's marker; the QA run's, the assigner's and a
    setup step's marker); 1, only a PR link (an executor's or a reviewer's: a report without its line still names its
    PRs, and so may a late reply: "CI is still running on #102"); 0, neither. A reviewer's report's line is its
    ``Review Status:`` heading (``REVIEW_STATUS_RE``, JSW-93: the verdict line is gone, the verdict is its
    ``jsw/review`` record, ``core.records``), so a later result naming a PR is never taken over it. A handover's
    brief and a job's output end with their mark (``RUN_MARKS``, JSW-128): 2; without it 0, so their last result is
    theirs, as before. A playground's chat turn has none: its last result is its reply."""
    from . import qa

    if not text.strip():
        return 0
    if run.kind == "executor" and is_resolver(run):
        return 2 if resolver_marker(text)[0] else 0
    if run.kind == "executor":
        return 2 if qa.plan_line(text)[0] != "" else 1 if URL_RE.search(text) else 0
    if run.kind == "qa":
        return 2 if qa.marker_of(text)[0] else 0
    if run.kind == "reviewer":
        return 2 if REVIEW_STATUS_RE.search(text) else 1 if URL_RE.search(text) else 0
    if run.kind == "assigner":
        return 2 if assignment_of(text) else 0
    if run.kind == "convert":
        from .convert import convert_marker

        return 2 if convert_marker(text)[0] else 0
    if run.kind == "handover":
        return 2 if run_mark(text) == "handover" else 0
    if run.kind in JOB_KINDS:
        return 2 if run_mark(text) == "job" else 0
    if run.kind in (PLAYGROUND, job_runs.KIND):
        return 0
    return 2 if marker_of(text)[0] else 0


def bare(line: str) -> str:
    """A line read as every marker is (the contracts' README): its list mark or quote, a heading's ``#``, emphasis and
    code ticks around it taken off."""
    line = re.sub(r"^[ \t]*(?:[-*+>][ \t]+|\d+[.)][ \t]+)?", "", line)
    return re.sub(r"[*_`\s]+$", "", re.sub(r"^[*_`#\s]+", "", line))


def run_mark(text: str) -> str:
    """Which of ``RUN_MARKS`` a final message carries on a line of its own (``handover``, ``job``), else ""."""
    marks = {mark: name for name, mark in RUN_MARKS.items()}
    for line in (text or "").splitlines():
        if (name := marks.get(bare(line))) is not None:
            return name
    return ""


def report_result(run: Run, results: list[dict]) -> dict | None:
    """The result whose text is the run's report (JSW-116): the last one with the report's own line (``report_rank``
    2); with none, the last with a PR link (1); else the last one, as before. A run that wrote its report, then answered
    a background task's notice in a later turn (run 258: a CI watcher hit its time limit after the report), keeps its
    report, its PRs, its marker and its QA line, even when the reply names a PR; the run's status, cost and usage
    still come from the stream's last result."""
    best, best_rank = (results[-1] if results else None), 0
    for found in reversed(results):
        rank = report_rank(run, found.get("result") or "")
        if rank == 2:
            return found
        if rank > best_rank:
            best, best_rank = found, rank
    return best


def run_setup(run_id: int) -> dict:
    """Dagster's op: claim, run the skill, record how it ended. Whatever goes wrong after the claim,
    the row finishes (R-H4): here, or, when it is the database that went away, on the liveness sweep."""
    claimed = _claim(run_id)
    if claimed is None:
        return {"run": run_id, "skipped": "not queued"}
    run, token = claimed
    # Never on an instance, whose Dagster defines no setup_run job (JSW-126): one more guard, if it ever did.
    if reason := instance_guard.refusal(f"start {_what(run.kind)}", key=run.issue_key):
        return _fail(run, reason)
    try:
        if run.instance_id is not None and (reason := _not_now(run)):
            return _fail(run, reason)
        # It may have waited for hours (JSW-177): asked again whether its conversation goes on, and from there.
        if run.revises_id and (reason := go_on.at_start(run)):
            return _fail(run, reason)
        return _run_claimed(run, token)
    except DATABASE_GONE:
        raise  # says nothing of the run: core.liveness reads how it ended from its stream, or finds it lost
    except Exception as exc:  # noqa: BLE001 - the row must finish
        return _fail(run, f"{type(exc).__name__}: {exc}")


def _not_now(run: Run) -> str:
    """Why ``run``, which judges an issue's code, doesn't start after all, though it was let in as it was queued: the issue was
    paused since (JSW-32), or its code moved on, or QA on it is owed (JSW-177)."""
    from .landing import paused
    from .models import Resolution

    if run.kind not in ("reviewer", "qa"):
        return ""
    review_of = Resolution.objects.filter(review_run=run).first()  # a resolution's own review (JSW-33)
    if run.kind == "reviewer" and (reason := paused(run.instance, review_of=review_of)):
        return reason
    return "" if review_of is not None else _qa_holds(run.kind, run.instance, run.revises)


def never_started(run_id: int, *, starts: int, why: str) -> dict:
    """A queued run that Dagster was asked for ``starts`` times and that no start took (``pipeline.setup.next_start``, JSW-177):
    failed at once, with ``why``, Dagster's own words. One taken or cancelled meanwhile is left as it is."""
    run = Run.objects.select_related("project", "job").get(pk=run_id)
    return _fail(run, f"Dagster couldn't start it: it tried {starts} times, and the last try ended with: {why}", queued=True)


def _fail(run: Run, why: str, *, queued: bool = False) -> dict:
    """Finish a claimed run that broke (an exception after the claim), or one that never got to its claim (``queued``):
    ``failed`` with ``why``, its asks expired, its MCP config gone. A run already finished is left as it is."""
    (run_dir(run) / "mcp.json").unlink(missing_ok=True)
    asks.expire_for_run(run.pk, "run ended")
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=run.pk)
        if run.status not in (("queued",) if queued else ("running", "cancelled")) or run.finished is not None:
            return {"run": run.pk, "status": run.status, "skipped": "ended elsewhere", "error": why}
        if run.status != "cancelled":
            run.status, run.error = "failed", why[:2000]
        run.finished = timezone.now()
        run.save(update_fields=["status", "error", "finished"])
        emit(event(run, "finished"), run, {"status": run.status, "error": run.error})
    if run.kind in ISSUE_KINDS:  # a resolver or a resolution review that broke fails its resolution (JSW-33)
        from .resolutions import run_ended

        run_ended(run)
    elif run.kind == "assigner":  # a backlog request it plans fails (JSW-35)
        from .backlog import run_ended

        run_ended(run)
    elif run.job_id:  # the job moves on (JSW-62)
        jobs.run_ended(run)
    elif run.attempt_id:
        job_runs.run_ended(run)
    return {"run": run.pk, "status": run.status, "outcome": "", "marker": ""}


def _run_claimed(run: Run, token: str) -> dict:
    folder = run_dir(run)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "prompt.md").write_text(prompt(run), encoding="utf-8")
    if run.kind == PLAYGROUND:  # what its session has been told of its rules, for its next turn
        from .playground_chat import keep_rules

        keep_rules(run)
    if run.kind == "qa":
        from .qa import evidence_dir

        evidence_dir(run).mkdir(parents=True, exist_ok=True)
        # The code it begins with, for one whose end nobody reads (its end keeps the code then, ``_end``).
        Run.objects.filter(pk=run.pk).update(heads=reviewed_heads(run))
    if run.kind == job_runs.KIND:
        job_runs.prepare(run, folder)
    stream, stderr, mcp_config = folder / "stream.jsonl", folder / "stderr.txt", folder / "mcp.json"
    write_mcp_config(mcp_config, run, token)

    def on_start(pid: int) -> None:
        Run.objects.filter(pk=run.pk).update(pid=pid)

    @contextmanager
    def starting():
        """Its row held while its process starts and its pid is kept: a cancel that came first starts none, one that comes
        now waits, and finds a process to end (JSW-177). Its row alone: runs are ordered by their project, so without ``of``
        the project's is taken too, which a run being queued holds while it waits for this one."""
        with transaction.atomic():
            row = Run.objects.select_for_update(of=("self",)).filter(pk=run.pk).first()
            yield row is not None and row.status == "running"

    tail = run_activity.Tail(stream, run.model)  # its activity, read on each beat (JSW-47)
    watch = run_watch.Watch(run, tail, folder)  # and what its limits ask for then

    def beat() -> bool:
        return _heartbeat(run.pk) and watch.beat()

    try:
        with open(folder / "prompt.md", "rb") as stdin, open(stream, "wb") as out, open(stderr, "wb") as err:
            result = worker_proc.run_in_group(
                command(run, mcp_config), timeout_s=None,  # time never stops a run: core.run_limits
                heartbeat=beat, heartbeat_s=HEARTBEAT_S, on_start=on_start, starting=starting,
                paused=lambda: asks.paused(run.pk), moved=watch.moved,  # due asks expire here, never on a read (JSW-68)
                cwd=run.checkout_path or run.project.repo_path, env=_env(run, getattr(run, "job_token", "")),
                stdin=stdin, stdout=out, stderr=err,
            )
        exit_code, why, stopped = result.exit_code, ("cancelled" if result.stopped and not watch.ended_it else ""), result.stopped
    except OSError as exc:
        exit_code, why, stopped = None, f"could not start {settings.JSW_CLAUDE_BIN}: {exc}", False
    finally:
        mcp_config.unlink(missing_ok=True)
    return _end(run, watch, exit_code=exit_code, why=why, stopped=stopped)


def end_unwatched(run_id: int) -> dict:
    """The end of a run whose worker died before it could record it (the database was down when it ended, Dagster was
    stopped), read from its stream as the worker would have: ``core.liveness``'s sweep, which found that the stream holds
    it. Whatever goes wrong, the row finishes, as in ``run_setup``."""
    if not _heartbeat(run_id):  # and from here ``_end`` beats, as in its worker
        return {"run": run_id, "skipped": "not running"}
    run = Run.objects.select_related("project", "job").get(pk=run_id)
    folder = run_dir(run)
    (folder / "mcp.json").unlink(missing_ok=True)  # it holds the run's token
    tail = run_activity.Tail(folder / "stream.jsonl", run.model)
    try:
        watch = run_watch.Watch(run, tail, folder)
        watch.resume()
        run.finished = tail.at  # when its stream last grew, not when somebody came to read it
        return _end(run, watch, unwatched=True)
    except DATABASE_GONE:
        raise  # again: the next sweep reads it
    except Exception as exc:  # noqa: BLE001 - the row must finish
        return _fail(run, f"{type(exc).__name__}: {exc}")


def _end(run: Run, watch: run_watch.Watch, *, exit_code: int | None = None, why: str = "", stopped: bool = False,
         unwatched: bool = False) -> dict:
    """A run's end, once its process is gone: what its stream says, kept on its row, and what it moves on. ``stopped``: its
    heartbeat stopped it (a cancel, or a limit: ``watch.ended_it``); ``unwatched``: nobody was there when it ended, so there is no exit code: its last result says how."""
    folder, tail, ended_at = watch.folder, watch.tail, run.finished
    stream, stderr = folder / "stream.jsonl", folder / "stderr.txt"

    def ending() -> None:
        """The end phase's beat, between its reads of the stream (JSW-70, R-6): its process is gone, so without one
        liveness would count a slow end as a dead run after ``PROCESS_GONE_AFTER``. Nothing is left to stop, so its
        answer is ignored, and a beat that can't be written is logged (the final transaction finds what liveness did)."""
        try:
            liveness.beat_ending(run)
        except Exception:  # noqa: BLE001 - liveness decides whether the row is lost
            log.exception("run %s: its end phase couldn't beat", run.pk)

    ending()
    asks.expire_for_run(run.pk, "run ended")

    results = stream_results(stream)
    final = results[-1] if results else None  # the run's status, cost and window: its last turn's
    finished_well = (unwatched or exit_code == 0) and final is not None and not final.get("is_error")
    ending()
    # Its report, PRs, marker and QA line: the last result that carries them, a notice's late reply aside (JSW-116).
    text = (report_result(run, results) or {}).get("result") or ""
    ending()
    # Whether it ended at its context limit, and who ended it (core.context_limit): its report then, else its last words.
    left = context_limit.report_of(results) if watch.told else ""
    at_limit = "" if run_activity.limit_stop(stream) else context_limit.ended(
        run, told=watch.told, report=left, full=watch.full is not None or run_activity.prompt_too_long(final),
        finished_well=finished_well, reported=report_rank(run, text) == 2)
    if at_limit:
        text = left or (text if at_limit == "run" else context_limit.last_words(stream))
    ending()
    keys: list[str] = []
    heads: dict = {}
    branch = ""  # a Stack tab step's, from its marker (JSW-132)
    key = run.issue_key
    prs = prs_in(text)  # the PRs its report lists: a kind whose PRs GitHub has reads them there instead (JSW-128)
    prs_unread = ""  # why GitHub couldn't give them: a done run's error (JSW-128)
    made, made_unread = None, ""  # an assigner's issues read from Jira at its end, or why not (JSW-144)
    # Its reads of GitHub (repos.sh next, the jsw/review records) beat the row while they wait: repos.sh next alone
    # can take minutes, and a row that stops beating is lost after PROCESS_GONE_AFTER (review of run 680).
    if run.kind == "convert":
        # The playground mode's last line (JSW-123): CONVERTED <KEY> <PR urls> (members first, the root's last), or
        # NOT CONVERTED: <reason>. Its key is the run's issue from here on; after_run moves the playground's row.
        from .convert import convert_marker

        marker, outcome, converted, urls = convert_marker(text)
        pr_url = urls[-1] if urls else ""
        if converted:
            key, keys = converted, [converted]
    elif run.kind == "executor" and is_resolver(run):
        # Resolve mode (JSW-33): its last line is its marker, CONFLICT RESOLVED … / CONFLICT NOT RESOLVED: <reason>.
        marker, outcome = resolver_marker(text)
        with worker_proc.beating(ending):
            prs, pr_url, prs_unread = read_prs(run)  # its issue's PRs on GitHub, never its report's links (JSW-128)
    elif run.kind == "executor":
        # No marker: its issue's PRs are GitHub's, by its branch in each repo (JSW-128), never its report's links.
        marker, outcome = "", ""
        with worker_proc.beating(ending):
            prs, pr_url, prs_unread = read_prs(run)
        heads = reviewed_heads(run)  # what it pushed: QA's "QA: none" is for this code (JSW-51)
    elif run.kind == "qa":
        # Its last line is its marker (JSW-51): QA PASSED n/n, QA FAILED …, QA INCOMPLETE …, QA NOT NEEDED: ….
        from . import qa

        marker, outcome = qa.marker_of(text)
        pr_url = ""
        heads = reviewed_heads(run)  # what it checked: each repo's branch tip as it ended
        if marker:
            qa.ended(run, text)
    elif run.kind == "reviewer":
        # Its verdict is its record (JSW-87): the jsw/review status on each repo's branch tip as it ended (JSW-33),
        # read from GitHub, never its text; an approval covers the heads that carry it.
        from . import records

        with worker_proc.beating(ending):
            prs, pr_url, prs_unread = read_prs(run)  # the PRs it reviewed: GitHub's, by the issue's branch (JSW-128)
            outcome, marker, heads = records.review_outcome(run, reviewed_heads(run))
    elif run.kind == "handover":
        # Its final message is the brief (JSW-56): stored on its lead after the row is saved, unless it is too
        # long for a start line to carry (backlog 992): then it isn't stored, never clipped, and its outcome says so.
        from .lead_start import late_text, too_long

        marker, pr_url, brief = "", "", late_text(text)
        outcome = "brief_too_long" if too_long(brief, run.lead, "late") else "written" if brief else "not_written"
    elif run.kind in JOB_KINDS or run.kind == PLAYGROUND:
        # Its final text is its output (a job's, JSW-62, read by its manager) or its reply (a chat turn's, JSW-124).
        marker, outcome, pr_url = "", "", ""
    elif run.kind == job_runs.KIND:  # its answer is data, kept below; a link its text names is no PR of its own
        marker, outcome, pr_url, prs = "", "", "", []
    elif run.kind == "assigner":
        # Its report's first line is the marker, read only to tell the report from a question; what it made is
        # Jira's (the issues its account created in its window, JSW-128), read here, before the row is saved, so its
        # run.finished carries its final outcome (JSW-144). Jira unreadable: kept later (after_run, the catch-up).
        marker, outcome, pr_url = assignment_of(text), "", ""
        with worker_proc.beating(ending):
            made, made_unread = read_made(run)
    else:
        # A Stack tab step (JSW-132): its marker names the branch it committed on, delivered below once it ended well.
        marker, outcome, branch = marker_of(text)
        pr_url, prs = "", []
    ending()
    usage = run_costs.read_usage(stream, timezone.now())
    if reported := run_costs.reported_window(final, usage.get("model") or run.model):  # its window, as reported (JSW-58)
        usage["context_window"] = reported
    ending()
    uses = tool_rules.rule_uses(run, stream)  # each project or issue rule's matched calls, for the panel (JSW-38)
    ending()
    # JSW-47; a refusal anywhere in the last turn, whatever its last result says (JSW-65), and whoever ended its process
    limit = run_activity.limit_stop(stream)
    ending()
    tail.read()  # what arrived since the last beat: the row's last activity is the run's last
    last = tail.activity()
    ending()
    delivery_error = ""
    ended_well = finished_well and limit is None and not at_limit and not stopped
    if run.kind in SETUP_KINDS and ended_well and outcome in DELIVERED and branch != STACK_BRANCH[run.kind]:
        # The step's own branch or nothing (JSW-132 round 2): a marker naming another is the run's error, undelivered.
        delivery_error = (f"the marker names {branch or 'no branch'}, not {STACK_BRANCH[run.kind]}: "
                          "nothing was delivered")
    elif run.kind in SETUP_KINDS and ended_well and outcome in DELIVERED:
        with worker_proc.beating(ending):  # git pushes and gh: it beats while they run
            try:
                prs, pr_url, delivery_error = deliver(run, branch, outcome, text)
            except Exception as exc:  # noqa: BLE001 - the run's end goes on: its error says so
                log.exception("run %s: delivering %s failed", run.pk, branch)
                delivery_error = f"{branch} wasn't delivered: {exc}"[:2000]
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=run.pk)
        if run.status not in ("running", "cancelled") or run.finished is not None:
            # core.liveness found it lost and finished it meanwhile (or a cancel took it for dead): kept.
            return {"run": run.pk, "status": run.status, "skipped": "ended elsewhere"}
        run.exit_code, run.finished = exit_code, ended_at or timezone.now()
        run.marker, run.outcome, run.pr_url, run.issue_keys, run.heads = marker, outcome, pr_url, keys, heads
        run.issue_key = key  # a convert run's, once its marker names the issue it made (JSW-123)
        run.cost_usd = (final or {}).get("total_cost_usd")
        run.usage = usage  # its requests' tokens, for its costs and a follow-up's estimate (JSW-38)
        run.rule_uses = uses
        run.structured_output = job_runs.answer_text(final) if run.kind == job_runs.KIND else ""
        run.report, run.prs = text, prs  # what it reported (JSW-42), and its PRs (GitHub's, JSW-128)
        run.activity, run.last_line_at = last, tail.at or run.last_line_at
        if run.status == "cancelled" or (stopped and not watch.ended_it):
            run.status = "cancelled"
        elif limit is not None:  # an interruption, not a verdict: failed, and its outcome says why (JSW-47)
            # Taken before the rest (JSW-65): a task's notice after the 429 can end the stream with a clean result.
            run.status, run.outcome = "failed", "limit_stopped"
            run.limit_window, run.limit_resets_at = limit["window"], limit["resets_at"]
            resets = limit["resets_at"].isoformat() if limit["resets_at"] else "at an unknown time"
            run.error = f"stopped on the usage limit ({limit['window'] or 'unknown window'}), resets {resets}"
        elif at_limit:  # an interruption too, never a failure of its work
            run.status, run.outcome, run.marker = "failed", context_limit.REACHED, ""
            run.context_stop = {"at": run.finished.isoformat(), "limit": run.context_limit, **run.context_stop,
                                "context": last.get("context") or run.context_stop.get("context"), "by": at_limit}
            run.error = context_limit.words(run)
        elif finished_well and outcome == "trial_failed":
            # JSW-132: the build's trial still failed after its two fix rounds: a failed run, its branch kept, undelivered.
            run.status = "failed"
            run.error = (f"the trial failed at {trial_step(marker) or 'a step'}: the stack is on {branch or 'its branch'}, "
                         "with its commits and the trial's logs, not delivered")
        elif finished_well:
            run.status = "done"
            if prs_unread:  # said on the run, never a silent "no PR": jsw run relink reads them again
                run.error = prs_unread
            elif delivery_error:  # JSW-132: a Stack tab step's branch not delivered: said, its PRs so far kept
                run.error = delivery_error
        else:
            run.status = "failed"
            said = stderr.read_text(errors="replace").strip()[-500:] if stderr.exists() else ""
            how = "its last result is an error" if unwatched else f"exit {exit_code}"
            run.error = why or how + (f": {said}" if said else "")
        if run.kind == "assigner":  # its issues, kept once (keep_made's rule) in the same save as its end (JSW-144)
            if made is not None and run.keys_kept_at is None:
                run.issue_keys, run.keys_kept_at = made, timezone.now()
                if run.status == "done":
                    run.outcome = assigner_outcome(run.marker, made)
            elif made is None and run.status == "done" and not run.error:
                run.error = made_unread  # said on the run: after_run, the catch-up or relink read them later
        run.save()
        emit(event(run, "finished"), run, {"status": run.status, "outcome": run.outcome, "pr_url": run.pr_url})
        if run.outcome == "limit_stopped":
            emit(event(run, "limit_stopped"), run, {
                "key": run.issue_key, "window": run.limit_window,
                "resets_at": run.limit_resets_at.isoformat() if run.limit_resets_at else None})
    if run.kind in (*ISSUE_KINDS, "assigner", "convert"):  # never a chat turn (JSW-124): it has no issue to move on
        after_run(run)
    elif run.job_id:  # the job moves on (JSW-62)
        jobs.run_ended(run)
    elif run.attempt_id:
        job_runs.run_ended(run)
    elif run.kind == "handover":
        from .lead_start import handover_run_ended

        handover_run_ended(run)
    return {"run": run.pk, "status": run.status, "outcome": run.outcome, "marker": run.marker}


def reviewed_heads(run: Run) -> dict:
    """Each repo's ``origin/<branch>`` tip in the run's worktree as it ended (``landing.branch_heads``): the run fetched
    (and, landing, pushed) them, so they are what it reviewed. ``{}`` when the branch can't be read."""
    from .landing import branch_heads, head_state

    state = head_state(run.checkout_path) if run.checkout_path else None
    if not state or state[0] != "ref" or not state[1].startswith("refs/heads/"):
        return {}
    return branch_heads(run.checkout_path, state[1][len("refs/heads/"):])


def assignment_of(text: str) -> str:
    """``ASSIGNMENT_MARKER`` when the assigner's final text holds its report: a line that is the marker, read bare
    (``ASSIGNMENT_RE``; the model may say a sentence before it), else "". It tells the report from a question; what the
    run planned is Jira's (``keep_made``), never this line's. The plugin's contract: ``contract: assigner-report`` in
    jira-task-assigner/SKILL.md, its cases in ``skills/_shared/contracts/assigner-report.txt``."""
    return ASSIGNMENT_MARKER if any(ASSIGNMENT_RE.match(bare(ln)) for ln in (text or "").splitlines()) else ""


# Jira's clock and ours: an issue created this close outside a run still counts as the run's.
CREATED_SLACK = timedelta(minutes=2)


def jira_time(text: str) -> datetime | None:
    """A Jira timestamp as Jira writes it (``2026-11-27T17:16:46.996+0200``); ``None`` when it isn't one."""
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def _window(run: Run) -> tuple[datetime, datetime]:
    """The run's window, as Jira's clock may read it: started to finished (now, while it runs), ``CREATED_SLACK`` wider
    on each side."""
    return run.started - CREATED_SLACK, (run.finished or timezone.now()) + CREATED_SLACK


def _claimed(run: Run, since: datetime) -> set[str]:
    """The keys another assigner or Convert to issue run of the project kept already (both create as the assigner's
    account): an issue is one run's, the one whose window read it first (back-to-back runs share the slack)."""
    rows = (Run.objects.filter(project=run.project, kind__in=("assigner", "convert"), started__gte=since - timedelta(days=1))
            .exclude(pk=run.pk).values_list("issue_keys", flat=True))
    return {key for keys in rows for key in keys or []}


def world_keys(run: Run) -> list[str]:
    """The issues an assigner run made, from Jira (JSW-128): the ones the assigner role's account created in the run's
    window (``jira_sync.created_by_role``, which also upserts them, creator included, into the read model), oldest
    first, less any another run kept. Never the keys its report names: a report worded otherwise (run 665 had no
    ``Assignment report`` line) loses nothing, and one that names an issue it only read (run 53) gains nothing. Raises
    ``jira_sync.JiraError`` when Jira can't answer."""
    from .jira_sync import created_by_role

    if not run.project.jira_key or run.started is None:
        return []
    start, end = _window(run)
    found = created_by_role(run.project, ASSIGNER_ROLE, (start - timedelta(days=1)).date(),
                            (end + timedelta(days=2)).date())
    claimed = _claimed(run, start)
    keys = []
    for issue in found:
        at = jira_time(issue.created)
        if at is not None and start <= at <= end and issue.key not in claimed:
            keys.append(issue.key)
    return list(dict.fromkeys(keys))


def assigner_outcome(marker: str, keys: list[str]) -> str:
    """A done assigner run's outcome once its issues are read (JSW-128): ``planned`` (its report and issues),
    ``unmarked`` (issues, no report line: said on the run, never a lost record), ``no_issues`` (the line, no issue) or
    ``asked`` (neither: it ended on a question, and the human's reply is a revision)."""
    if keys:
        return "planned" if marker else "unmarked"
    return "no_issues" if marker else "asked"


UNREAD = "its issues couldn't be read from Jira"


def read_made(run: Run) -> tuple[list[str] | None, str]:
    """``(keys, unread)`` at an assigner run's end (JSW-144), as ``read_prs`` is an executor's: ``world_keys`` while the
    run is still unfinished (its window ends now), kept with its end in one save. Jira unreadable: None, and ``unread``
    says why (a done run's error, cleared by ``keep_made`` once a later read succeeds)."""
    try:
        return world_keys(run), ""
    except Exception as exc:  # noqa: BLE001 - the run's end goes on: after_run, the catch-up or relink read them later
        log.warning("run %s: %s: %s", run.pk, UNREAD, exc)
        return None, f"{UNREAD}: {exc}"[:2000]


def keep_made(run: Run, *, force: bool = False, found: list[str] | None = None) -> list[str] | None:
    """An assigner run's ``issue_keys``, read from Jira (``world_keys``, or ``found`` when the caller read them), kept
    once with ``keys_kept_at`` (JSW-35). The run's end keeps them itself (``read_made``, JSW-144); when Jira didn't
    answer there, ``after_run`` calls this once its syncs ran, ``core.backlog``'s catch-up after a
    grace period for a run whose ``after_run`` never ran or couldn't read Jira. **Once** (JSW-128): whichever comes
    second finds the keys kept and leaves them (and so the request) as the first left them, under the row's lock;
    ``force`` (``relink``) reads them again. A done run's ``outcome`` says what was found (``assigner_outcome``). Jira
    unreadable: nothing kept, None, and the run's error says so (cleared once a read succeeds)."""
    if found is None:
        try:
            found = world_keys(run)
        except Exception as exc:  # noqa: BLE001 - kept later: the catch-up reads again each sweep
            log.warning("run %s: %s: %s", run.pk, UNREAD, exc)
            if run.status == "done":
                Run.objects.filter(pk=run.pk, keys_kept_at__isnull=True, error="").update(
                    error=f"{UNREAD}: {exc}"[:2000])
            return None
    with transaction.atomic():
        row = Run.objects.select_for_update().get(pk=run.pk)
        if row.keys_kept_at is None or force:
            row.issue_keys, row.keys_kept_at = list(found), timezone.now()
            if row.status == "done":
                row.outcome = assigner_outcome(row.marker, row.issue_keys)
                if row.error.startswith(UNREAD):
                    row.error = ""
            row.save(update_fields=["issue_keys", "keys_kept_at", "outcome", "error"])
    run.issue_keys, run.keys_kept_at, run.outcome, run.error = row.issue_keys, row.keys_kept_at, row.outcome, row.error
    return list(row.issue_keys)


class LinkError(RuntimeError):
    """The world couldn't be read for a run's record (GitHub's PRs)."""


# The kinds whose PRs are their issue's, read from GitHub (JSW-128).
PR_KINDS = ("executor", "reviewer")


# repos.sh next's exits that are a complete read (contract: repos-next): 0, 3 blocked, 5 stopped. 4 is unknown (Jira or
# GitHub couldn't answer completely), 1 a refusal.
COMPLETE_EXITS = (0, 3, 5)


def world_prs(run: Run) -> list[dict]:
    """An executor's or a reviewer's PRs, from GitHub (JSW-128): each repo's PR by the issue's branch, members
    included, as the story machine reads them (``repos.sh next``: the open one, else the newest merged, else the
    newest closed), the members' first and the root's last, ``[{url, slug, number}]``. Never the links in its report:
    one without URLs ("web PR #67", run 262) lost them, and a PR quoted under "Found outside this issue" became the
    run's.

    A read only (``machine.repos`` and ``parse_next``): never ``machine.read_next``, which stores the answer and runs
    its follow-ups, so a conflict first seen here, while the run is still running, would refuse the grant's resolver
    and never retry (review of run 680). Raises ``LinkError`` unless the read is complete: a refusal, no answer, exit 4
    or ``state=unknown``, or any repo row in ``error`` (its PR unknown, never "no PR")."""
    from . import machine

    if not run.issue_key:
        return []
    code, out, err = machine.repos(run.project, "next", run.issue_key)
    answer = machine.parse_next(out)
    if answer["error"]:
        why = answer["error"]
    elif answer["key"] != run.issue_key:
        why = f"no answer: {machine.said(code, out, err)}"
    elif code not in COMPLETE_EXITS or answer["state"] == "unknown":
        why = f"unknown (exit {code}): {answer['reason'] or machine.said(code, out, err)}"
    else:
        unread = [r["repo"] for r in answer["repos"] if r.get("state") == "error"]
        why = f"{', '.join(unread)} couldn't be read" if unread else ""
    if why:
        raise LinkError(f"repos.sh next {run.issue_key}: {why}")
    rows = answer["repos"]
    ordered = [r for r in rows if r.get("repo") != "."] + [r for r in rows if r.get("repo") == "."]
    return [{"url": f"https://github.com/{r['slug']}/pull/{r['pr']}", "slug": r["slug"], "number": r["pr"]}
            for r in ordered if isinstance(r.get("pr"), int) and r.get("slug") not in (None, "", "-")]


PRS_UNREAD = "its PRs couldn't be read from GitHub"


def read_prs(run: Run) -> tuple[list[dict], str, str]:
    """``(prs, pr_url, unread)`` at a run's end: ``world_prs``, its last (the root's when it has one) the ``pr_url``.
    GitHub unreadable: none, and ``unread`` says why (a done run's error, until ``jsw run relink`` reads them)."""
    try:
        prs = world_prs(run)
    except Exception as exc:  # noqa: BLE001 - the run's end goes on: relink catches up
        log.warning("run %s: %s: %s", run.pk, PRS_UNREAD, exc)
        return [], "", f"{PRS_UNREAD}: {exc}"[:2000]
    return prs, prs[-1]["url"] if prs else "", ""


def relink(run: Run, *, by: str) -> dict:
    """``jsw run relink RUN`` (JSW-128): a finished run's record read from the world again, for a run whose end missed
    it (a report worded otherwise, before JSW-128; GitHub or Jira down at its end). An assigner's issues from Jira
    (``keep_made``, forced), then the backlog request it plans moves on (``backlog.run_ended``); an executor's
    (resolve mode's too) or a reviewer's PRs from GitHub (``world_prs``). ``run.relinked`` records what was and what
    is. Refused (``RunRefused``): a live run, another kind, a world that couldn't be read completely (``world_prs``'s
    unknown read too), and Jira reading no issue for an assigner run that kept some (never erased). A PR read clears
    the run's ``PRS_UNREAD`` error, its end's. ``{kind, was, now, request}``:
    ``request`` the backlog request's id and status after it, or null."""
    if run.status in LIVE or run.finished is None:
        raise RunRefused(f"run {run.pk} is {run.status}: relink reads a finished run")
    request = None
    if run.kind == "assigner":
        if not run.project.jira_key:
            raise RunRefused(f"run {run.pk}'s project has no Jira key")
        try:
            found = world_keys(run)
        except Exception as exc:  # noqa: BLE001 - the caller's answer
            raise RunRefused(f"run {run.pk}: {UNREAD}: {exc}") from None
        was = list(run.issue_keys)
        if was and not found:  # Jira's nothing (its account changed since?) never erases what the run kept
            raise RunRefused(f"run {run.pk}: Jira reads no issue its account created in its window, and it keeps "
                             f"{', '.join(was)}: kept as it is")
        now = keep_made(run, force=True, found=found) or []
        from .backlog import request_of, run_ended

        run_ended(run)
        if (req := request_of(run)) is not None:
            request = {"id": req.pk, "status": req.status}
    elif run.kind in PR_KINDS:
        try:
            prs = world_prs(run)
        except Exception as exc:  # noqa: BLE001 - the caller's answer
            raise RunRefused(f"run {run.pk}'s PRs couldn't be read from GitHub: {exc}") from None
        was, now = [p["url"] for p in run.prs or []], [p["url"] for p in prs]
        run.prs, run.pr_url = prs, prs[-1]["url"] if prs else ""
        if run.error.startswith(PRS_UNREAD):  # its end couldn't read them: now read
            run.error = ""
        Run.objects.filter(pk=run.pk).update(prs=run.prs, pr_url=run.pr_url, error=run.error)
    else:
        raise RunRefused(f"run {run.pk} is a {run.get_kind_display()} run: relink reads an assigner's issues or an "
                         "executor's or a reviewer's PRs")
    relinked = {"kind": run.kind, "was": was, "now": now, "request": request}
    with transaction.atomic():
        emit("run.relinked", run, {"by": by, **relinked})  # an assigner, executor or reviewer: never a setup step
    return relinked


def _best_effort(run: Run, what: str, step, *args) -> None:
    """``after_run``'s steps: one that raises, whatever it raises, is logged, and the next one runs (JSW-70, FU-2)."""
    try:
        step(*args)
    except Exception:  # noqa: BLE001 - best effort: the run's outcome is kept, and so are the steps after this one
        log.exception("after run %s: %s failed", run.pk, what)


def after_run(run: Run) -> None:
    """What an executor or assigner run changed, read back, then what its end moves on. Best effort, step by step: a
    step that raises anything (a sync's own error, git's ``TimeoutExpired``, a database error) is logged and the rest
    still run (JSW-70, FU-2), so the QA run is queued and the resolution or backlog request moves on whatever the read
    back met; the run's outcome is kept. Read back: issues and their status from Jira, branches and worktrees from git,
    and the instances (an executor's hook started one; an assigner's worktrees are new ones). An assigner run whose end
    kept its issues (JSW-144) moves its backlog request first, before those syncs; one whose end couldn't read Jira keeps
    them after the syncs (``keep_made``), then moves it. A story it made is read after the Jira sync either way."""
    from .git_sync import sync_project_git
    from .instances import sync_project_instances
    from .jira_sync import sync_project_jira

    project = run.project
    if run.kind == "convert":  # first, before its own sync below: the playground's row becomes the issue's (JSW-123)
        from .convert import adopt

        _best_effort(run, "convert.adopt", adopt, run)

    def read_back(sync) -> None:
        sync(project)
        project.refresh_from_db()

    # An assigner run whose end kept its issues (JSW-144): its backlog request moves on now, never after the syncs.
    request_moved = run.kind == "assigner" and run.keys_kept_at is not None
    if request_moved:
        from .backlog import run_ended

        _best_effort(run, "backlog.run_ended", run_ended, run)
    for sync in (sync_project_jira, sync_project_git, sync_project_instances):
        _best_effort(run, getattr(sync, "__name__", "a sync"), read_back, sync)
    # Its end couldn't read Jira: now that Jira's issues are read back, an assigner run keeps the ones it created.
    if run.kind == "assigner" and not request_moved:
        _best_effort(run, "keep_made", keep_made, run)
    if run.kind == "executor":
        _best_effort(run, "hook_urls", _show_hook_urls, run)
        from .qa import executor_ended  # its report's QA plan queues the QA run (JSW-51)

        _best_effort(run, "qa.executor_ended", executor_ended, run)
    if run.kind in ISSUE_KINDS:  # a resolver's or a resolution review's end moves its resolution (JSW-33)
        from .resolutions import run_ended

        _best_effort(run, "resolutions.run_ended", run_ended, run)
        from .stories import run_ended as story_run_ended  # its story's plan moved; a story's QA goes on (JSW-73)

        _best_effort(run, "stories.run_ended", story_run_ended, run)
    elif run.kind == "assigner":  # with its kept keys: the backlog request it plans moves on (JSW-35)
        if not request_moved:
            from .backlog import run_ended

            _best_effort(run, "backlog.run_ended", run_ended, run)
        from .stories import assigner_ended  # a story it made gets its plan read (JSW-73): after the Jira sync

        _best_effort(run, "stories.assigner_ended", assigner_ended, run)


def _show_hook_urls(run: Run) -> None:
    """The hook started the instance, not the app: its URLs are the hook's last line, in the transcript."""
    urls = hook_urls(run)
    if urls and run.instance_id:
        from .models import Instance

        Instance.objects.filter(pk=run.instance_id, state="running").update(urls=urls)


def hook_urls(run: Run) -> dict:
    """The URLs the bootstrap hook printed (``{"urls": …}``, its last line) in an executor run's
    tool output, the latest such line; ``{}`` when there is none."""
    from .instance_ops import parse_urls

    found: dict = {}
    try:
        with open(run_dir(run) / "stream.jsonl", encoding="utf-8", errors="replace") as f:
            for line in f:
                if "urls" not in line:  # cheap skip; inside a tool result its quotes are escaped
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                for entry in transcript.claude_entries(event) if isinstance(event, dict) else []:
                    if entry.get("kind") == "tool_result":
                        found = parse_urls(entry.get("text") or "") or found
    except OSError:
        return {}
    return found


# --- reading -------------------------------------------------------------------------------------


def payloads(runs) -> list[dict]:
    """``payload`` of each of ``runs``, a line read once however many of them are in it."""
    lines: list[go_on.Line] = []
    found = []
    for run in runs:
        line = next((one for one in lines if run.pk in one.place), None)
        if line is None and go_on.asks_its_line(run):
            lines.append(line := go_on.read_line(run))
        found.append(payload(run, line))
    return found


def payload(run: Run | None, line: go_on.Line | None = None) -> dict | None:
    """A run as every reader gets it. ``line``: its line as read already (``go_on.read_line``), for many runs of one."""
    if run is None:
        return None
    from .qa import station_name

    waiting = run.asks.filter(status="pending").count() if run.status == "running" else 0
    way = go_on.answer(run, line)
    goes = way is not None and way.run is not None
    levels, ended = run_costs.context_levels(), run.finished is not None and bool(run.session_id)
    return {
        "id": run.pk, "kind": run.kind, "status": run.status, "requested_by": run.requested_by, "note": run.note,
        "created": run.created, "started": run.started, "finished": run.finished, "session_id": run.session_id,
        "exit_code": run.exit_code, "outcome": run.outcome, "marker": run.marker, "pr_url": run.pr_url,
        # A Stack tab step's (JSW-132): the local branch its marker names, and the step a failed trial stopped at.
        "branch": marker_of(run.marker)[2] if run.kind in SETUP_KINDS else "",
        "trial_step": trial_step(run.marker) if run.kind in SETUP_KINDS else "",
        "cost_usd": run.cost_usd, "error": run.error,
        # A pending question or permission: the run waits for the human (slice 4b).
        "waiting": waiting,
        "revises": run.revises_id,
        "continues": carries_on(run.revises),  # that one stopped short: this run carries on what it was asked (JSW-177)
        "cancelled_by": run_again.cancelled_by(run),  # who stopped it ("" when nobody did)
        # JSW-177, how it goes on (``core.go_on``): {from, how: resume | continue | changes | start, refused}; null while it is
        # under way. The two after it are worked out from it: its conversation takes a message; it resumes after the limit.
        "go_on": way.payload() if way is not None else None,
        "ended_long_ago": go_on.long_ago(way),  # what to know first when that was more than a day ago; else null
        "revisable": goes and not way.refused,
        "resumable": goes and way.how == go_on.RESUME and (not way.refused or bool(run.job_id or run.attempt_id)),
        # Why its question can no longer be answered ("" = it can): a backlog request stopped waiting (JSW-35).
        "reply_closed": run.reply_closed,
        # An executor run (slice 6a): its issue, its worktree and its instance.
        "issue_key": run.issue_key, "checkout_path": run.checkout_path, "instance": run.instance_id,
        # An assigner run (slice 6b): the issues it created, and when they were read from Jira (JSW-144: null = not
        # read yet, at its end or after; an empty list then means none was made).
        "issue_keys": run.issue_keys, "keys_kept_at": run.keys_kept_at,
        # A reviewer run a landing queued to review its landing PR (JSW-21): that landing's id, else null (JSW-25).
        # a landing's reviewer run, from before JSW-87 (a landing no longer runs the reviewer): "landing <pk>"
        "landing_review": (int(m.group(1)) if run.kind == "reviewer"
                           and (m := re.match(r"^landing (\d+)$", run.requested_by or "")) else None),
        # Its worker profile (JSW-20), and the model and effort it recorded at queue time ("" = the CLI's default).
        "profile": profiles.payload(run.profile), "model": run.model, "effort": run.effort,
        # A playground's chat turn: what the person fixed its subagents to ({profile, model, effort}); null = as the chat.
        "subagents": profiles.subagents_payload(run),
        # JSW-61: the team it took its profile from (its name then), "built-in", or "" (a profile picked for it).
        "team": run.team,
        # JSW-38: the --allowedTools it was queued with ({rule, source, id}; a run from before: the fixed ones), and
        # its costs: a revision's own share beside the session's running total, the cost from its own tokens, a resume
        # that missed the cache, and what a follow-up would cost (resume or fresh).
        "allowed_tools": run.allowed_tools if run.attempt_id else  # a job's agent: none may mean none
        run.allowed_tools or [{"rule": t, "source": "fixed", "id": None} for t in ALLOWED_TOOLS],
        **run_costs.costs_payload(run),
        # JSW-47: what its stream last showed ({at, tool, turns, context, cost_usd}; {} before its first line), quiet
        # minutes once its stream is quiet for the threshold (null otherwise, or while it waits on a card), a limit
        # stop ({window, resets_at}, else null), and a queued row's not-before time.
        "activity": run.activity or {}, "last_line_at": run.last_line_at,
        "quiet_min": run_activity.quiet_min(run, waiting=waiting > 0) if run.status == "running" else None,
        "quiet_after_min": settings.JSW_RUN_QUIET_MIN,
        "limit": run_activity.limit_payload(run),
        "not_before": run.not_before, "limit_resume": run.limit_resume,
        # JSW-58: the row's numbers. An ended run's summary ({turns, context, window, window_source, share, totals},
        # null while live or unmeasured; a live run's are its activity's), the context warnings' thresholds and the
        # level it was warned of, and the station it runs on.
        "summary": run_costs.summary(run), "context_levels": levels,
        "context_warned": run.context_warned, "station": station_name(),
        "prs": run.prs,  # the PRs its report lists (JSW-42), for its row's links
        # JSW-62: a job's run: its job, its part in it (a manager's step, an agent's node), the seat it took.
        "job": run.job_id, "job_node": run.job_node, "role": run.role,
        # A job of version 2's agent: the attempt it works on (null: another run).
        "attempt": run.attempt_id,
        # Its limits (core.run_limits): the minutes after which one notice is given (null: none, not started, or a run from
        # before) and when that is, moved later by what a card held it (held_s); once past, {limit_min, worked_min}. How
        # many tokens its conversation may hold.
        "time_limit_min": run.time_limit_min, "notice_at": run_watch.notice_at(run), "held_s": run.held_s,
        "over_time": run_watch.over_time(run), "context_limit": run.context_limit,
        # Its context limit (core.context_limit): when it was told of it and at what size, and who ended it there ({at,
        # context, limit, by: run | app}; null: it never reached it). Once it ended, whether its session has room for another
        # round ({context, limit, state: enough | little | none}).
        "context_stop": run.context_stop or None, "room": context_limit.room(run, levels) if ended else None,
    }


def detail(run: Run) -> dict:
    """``GET runs/<id>/`` (JSW-42): the run as ``payload`` gives it (its outcome, marker, cost and own cost, issue keys),
    with what its end kept (its report, the PRs it lists, its usage), its asks, its project's slug, the id of its
    limit resume queued now (JSW-65), the agent session it is for (JSW-111) and the subagents its end names
    (``unfinished_subagents``: ``core.run_subagents``)."""
    held = usage_limit.queued_resume(run) if run.outcome == "limit_stopped" else None
    # JSW-65: its project (jsw's resume calls the project's route) and its limit resume queued now, if any.
    owner = run.agent_session
    return {**payload(run), "report": run.report, "prs": run.prs, "usage": run.usage, "asks": asks.run_asks(run.pk),
            "project": run.project.slug, "queued_resume": held.pk if held else None,
            "unfinished_subagents": run_subagents.of_run(run),
            # JSW-111: the agent session it is for, or null (a staff session's, the app's own).
            "agent_session": {"id": owner.pk, "label": owner.label} if owner else None}


AGENT_RUNS_MAX = 100
# An executor run that ended done gets its QA run in ``after_run``, after the read back: until its ``qa`` is kept, for
# this long at most (``backlog.KEYS_GRACE``'s reason: after_run may still be reading back, or never ran), it is pending.
QA_PENDING_GRACE = timedelta(minutes=10)


def _mine(session) -> Q:
    """Whose runs are ``session``'s for ``jsw wait --mine`` (JSW-115): a lead's are the seat's, every lead session's
    (an earlier lead's live runs, and the app's limit-resumes of them, are the new lead's to watch; nothing is written
    at the handover); any other session's are its own, and those of the sessions its conversation held before it (it
    signed in again, ``core.login_requests``: its runs went on meanwhile)."""
    if session.role == "lead":
        return Q(agent_session__role="lead")
    own = Q(agent_session=session)
    return own | Q(agent_session__role=session.role, agent_session__conversation_id=session.conversation_id) \
        if session.conversation_id else own


def agent_pending(session) -> list[dict]:
    """What ``session`` caused that queues its run a moment later (JSW-111), so ``jsw wait --mine`` doesn't answer idle
    in between: a story's Start not finished (its executor run comes once the feature is cut), and an executor run of
    its own that ended done whose QA isn't read yet (``qa.executor_ended`` queues its QA run). A lead's: the seat's
    (``_mine``)."""
    from .models import StoryAction
    from .resolutions import is_resolver

    starts = StoryAction.objects.filter(_mine(session), kind="start", status__in=LIVE).order_by("pk")
    qa_due = Run.objects.filter(_mine(session), kind="executor", status="done", qa={},
                                finished__gt=timezone.now() - QA_PENDING_GRACE).order_by("pk")
    return ([{"kind": "story_start", "id": a.pk, "issue_key": a.target} for a in starts]
            + [{"kind": "qa", "id": r.pk, "issue_key": r.issue_key} for r in qa_due
               if not is_resolver(r)])  # resolve mode gets no QA run (qa.executor_ended)


def agent_runs(session, *, live: bool = False, after: int | None = None) -> list[dict]:
    """``GET agent/runs/`` (JSW-111): ``session``'s own runs (``Run.agent_session``), newest first; a lead's are the
    seat's, every lead session's (``_mine``, JSW-115). ``live``: the ones queued or running; ``after`` (an event id: a
    wait's cursor) adds the ones with an event after it, so a run that ended between two waits is still in the next
    one's watch, and its end is read. Both: either."""
    from .models import Event

    runs = Run.objects.filter(_mine(session))
    since = Q(pk__in=Event.objects.filter(subject_type="Run", id__gt=after).values("subject_id")) if after is not None \
        else None
    if live:
        runs = runs.filter(Q(status__in=LIVE) | since if since is not None else Q(status__in=LIVE))
    elif since is not None:
        runs = runs.filter(since)
    return [{"id": r.pk, "kind": r.kind, "status": r.status, "outcome": r.outcome, "issue_key": r.issue_key,
             "project": r.project.slug, "revises": r.revises_id, "limit_resume": r.limit_resume,
             "not_before": r.not_before, "requested_by": r.requested_by, "created": r.created, "finished": r.finished}
            for r in runs.select_related("project").order_by("-pk")[:AGENT_RUNS_MAX]]


def assigner_runs(project: Project) -> dict:
    """A project's assigner runs: the latest, and its history."""
    runs = project.runs.filter(kind="assigner").order_by("-created")
    return {"latest": payload(runs.first()), "history": payloads(runs[:10])}


def instance_runs(instance, kind: str = "executor") -> dict:
    """An instance's runs of ``kind`` (the executor's, the reviewer's): the latest, and its history."""
    runs = instance.own_runs().filter(kind=kind).order_by("-created")
    return {"latest": payload(runs.first()), "history": payloads(runs[:10])}


def latest_runs(project: Project) -> dict:
    setup = project.runs.filter(kind__in=SETUP_KINDS)
    latest = {kind: payload(setup.filter(kind=kind).order_by("-created").first()) for kind in SETUP_KINDS}
    latest["history"] = payloads(setup.order_by("-created")[:10])
    return latest


def entries_of(event: dict) -> list[dict]:
    """A stream-json event as the transcript's entries (``core.transcript``, the one format every
    viewer reads)."""
    return transcript.claude_entries(event)


def read_stream(run: Run, offset: int) -> dict:
    """The transcript's entries from byte ``offset`` to the last complete line; the new offset, and how many lines
    that read (``lines``: the run's stream, ``runs/<id>/stream``, counts by line, JSW-42)."""
    path = run_dir(run) / "stream.jsonl"
    entries: list[dict] = []
    try:
        with open(path, "rb") as f:
            f.seek(max(offset, 0))
            data = f.read()
    except OSError:
        return {"entries": [], "offset": offset, "lines": 0, "status": run.status}
    end = data.rfind(b"\n") + 1  # a half-written last line waits for the next read
    lines = data[:end].count(b"\n")
    for raw in data[:end].splitlines():
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            entries.extend(entries_of(event))
    return {"entries": entries, "offset": offset + end, "lines": lines, "status": run.status}


def read_follow(run: Run, offset: int) -> dict:
    """What the Setup tab follows: the transcript from ``offset``, the run, and its asks."""
    return {**read_stream(run, offset), "run": {**payload(run), "unfinished_subagents": run_subagents.of_run(run)}, "asks": asks.run_asks(run.pk)}


# --- the survey's document (slice 4c, JSW-5) -----------------------------------------------------

SURVEY_BRANCH = STACK_BRANCH["survey"]  # the stack plugin's /stack:survey commits on it (JSW-132)
DOCUMENT = "stack.d/STACK.md"
DOCUMENT_MAX = 400_000


def _worktree_on(repo: str, branch: str) -> str | None:
    """The checkout of ``repo`` (main or linked) that has ``branch`` checked out, if any."""
    listed = safe_git(repo, "worktree", "list", "--porcelain")
    path = None
    for line in listed.stdout.splitlines() if listed.returncode == 0 else []:
        if line.startswith("worktree "):
            path = line[len("worktree "):]
        elif line == f"branch refs/heads/{branch}":
            return path
    return None


def _base_refs(repo: str, base: str) -> list[str]:
    """The base as known here: origin's, as last fetched, and the local branch (those that exist)."""
    return [ref for ref in (f"refs/remotes/origin/{base}", f"refs/heads/{base}")
            if safe_git(repo, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}").returncode == 0]


def _commit_time(repo: str, *args: str) -> int:
    shown = safe_git(repo, "log", "-1", "--format=%ct", *args)
    return int(shown.stdout.strip()) if shown.returncode == 0 and shown.stdout.strip().isdigit() else 0


def _ahead_of_base(repo: str, ref: str, bases: list[str]) -> bool:
    """Is ``ref`` (the survey's branch, or its worktree's HEAD) still ahead of the base's document? Not once the base
    holds it (merged), nor once the base's last change to the document is as new as its tip (squashed, or merged and
    then changed): the branch stays after its PR merged, and would keep showing the document from before."""
    if any(safe_git(repo, "merge-base", "--is-ancestor", ref, b).returncode == 0 for b in bases):
        return False
    return _commit_time(repo, ref) > max([_commit_time(repo, b, "--", DOCUMENT) for b in bases], default=0)


def survey_document(project: Project) -> dict:
    """``stack.d/STACK.md`` as the survey's PR has it (JSW-132), read without the network: from the skill's
    worktree on ``stack/survey`` (what it is writing, committed, delivered or about to be), else that branch here, else
    as last fetched, else the base branch, origin's as last fetched, then the local one. The survey's worktree and branch
    count only while they are ahead of the base's document (``_ahead_of_base``): both stay after the PR merged.
    ``{text, source}``; ``text`` is None when none has it."""
    repo = project.repo_path
    # The base the checkout's stack.d/stack.conf records (JSW-148), else (a first survey: no record here yet) the one the
    # survey's own document records, on its branch or as last fetched; none is no base to compare with.
    base = statuscheck.base_branch(project) or next(
        (b for ref in (f"refs/heads/{SURVEY_BRANCH}", f"refs/remotes/origin/{SURVEY_BRANCH}")
         if (b := stack_branches.read_at(repo, ref)["base"])), "")
    bases = _base_refs(repo, base) if base else []
    if (wt := _worktree_on(repo, SURVEY_BRANCH)) is not None:
        path = Path(wt) / DOCUMENT
        writing = safe_git(wt, "status", "--porcelain", "--", DOCUMENT)
        if path.is_file() and ((writing.returncode == 0 and writing.stdout.strip()) or _ahead_of_base(wt, "HEAD", bases)):
            return {"text": path.read_text(encoding="utf-8", errors="replace")[:DOCUMENT_MAX],
                    "source": f"the survey's worktree ({SURVEY_BRANCH})"}
    for ref, source in ((f"refs/heads/{SURVEY_BRANCH}", SURVEY_BRANCH),
                        (f"refs/remotes/origin/{SURVEY_BRANCH}", f"origin/{SURVEY_BRANCH}, as last fetched")):
        if safe_git(repo, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}").returncode != 0 \
                or not _ahead_of_base(repo, ref, bases):
            continue
        shown = safe_git(repo, "show", f"{ref}:{DOCUMENT}")
        if shown.returncode == 0:
            return {"text": shown.stdout[:DOCUMENT_MAX], "source": source}
    for ref in bases:
        shown = safe_git(repo, "show", f"{ref}:{DOCUMENT}")
        if shown.returncode == 0:
            return {"text": shown.stdout[:DOCUMENT_MAX],
                    "source": f"origin/{base}, as last fetched" if ref.startswith("refs/remotes/") else base}
    return {"text": None, "source": ""}
