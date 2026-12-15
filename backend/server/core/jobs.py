"""Jobs (JSW-62, slice 1; JSW-63, slice 2): work for the system itself (an architecture review, an investigation, an
audit) as a project's job: a skill or a prompt, a manager and its agents, all app runs.

**A job** (``models.Job``) runs a skill (``skill``, ``args``) for a project. It starts from a **kind** (JSW-63,
``core.job_kinds``: a skill added on purpose, its card's defaults filled in and changeable), or from a **prompt** (an
instruction written at the start, kept with the job: an inline skill; the same steps, plan card, agents and report). Its **manager** holds the skill's judgment,
in steps; its **agents** do the work, one per node of the plan. The app holds the mechanics: the state, the plan, the
agents in the station's slots, the record, the step mover. Every state change emits ``job.<what>``.

| step | who | what |
| -- | -- | -- |
| ``plan`` | a ``manager`` run (``job_node`` ``plan``) | measures the work and proposes the plan: ``jsw job plan JOB --propose FILE`` (``propose``) → ``plan_ready`` |
| the plan card | the user (in the app) | merge, drop, add nodes, then **Run** (``run_plan``: the plan as run recorded, with the edits) → ``running``; or **Revise with a note** (``revise_plan``) → ``planning``, the plan step again with the note |
| ``start`` | a ``manager`` run (``start``) | starts each node's agent: ``jsw job agent start JOB --node ID`` (``start_agent``), never sub-agents of its own |
| the agents | ``agent`` runs (``job_node`` the node's id) | read-only in the project's main checkout, each its node's brief as its prompt; every one ended → ``reporting`` |
| ``report`` | a ``manager`` run (``report``) | verifies, writes the report in the project's notes folder, hands it: ``jsw job report JOB FILE`` (``hand_report``) → ``done`` |

**Who drives** (``Job.drive``, chosen at the start): ``fresh``, the app queues a fresh manager run per step (each
starts with the skill's invocation, or the prompt: ``manager_note``); ``continue``, the app resumes one manager conversation step by step (the first
step's session, ``Job.session_id``); ``terminal``, the user's own conversation runs the skill (``jsw job start --drive
terminal``): it proposes and shows the plan in its chat, the user runs it on the plan card (never that conversation,
whatever its session row and after a Take over: the conversation that proposed a plan doesn't approve it, JSW-100),
and the conversation starts the agents and reports,
through its own jsw session (``Job.driver``), while the app runs the agents and keeps the same record. **Take over** (``take_over``, the user's): once that conversation has gone quiet, the app drives on
(``continue``, resuming the terminal conversation's session where it ran, ``Job.cwd``).

**The step mover** (``advance``): reads the job's recorded state (its row and its runs), never a process's memory, and
queues what is due. It runs when a job's run ends (``run_ended``), on every write here, and on the liveness sweep's
minute (``core.liveness.sweep``), so a job moves on after a restart. Under the job's row lock, so two callers queue a
step once. **A node that stops for a mechanical reason resumes by itself** (idea 13's rule):

| a node's latest run | then |
| -- | -- |
| stopped on the usage limit (``outcome`` ``limit_stopped``, JSW-47; found wherever the refusal is in its last turn, JSW-65) | its session resumes at the window's reset (``not_before``, while ``limit_hold`` holds); the job shows "paused" until then, and **Resume now** (``resume_job``, ``resume_run``) resumes it at once |
| lost (``core.liveness``: a restart, a dead worker) | its session resumes once (``lost_resume``; one lost while queued is queued again once); lost again → stopped |
| failed, cancelled, a step that ended without its output (no plan proposed, a node with no agent, no report) | **stopped** (``stop_reason``, ``stop_run``): ``job.stopped`` wakes whoever drives; **Retry** (``retry``) queues that run's step or node again |

**Nodes not started yet wait instead of starting into the limit**: a job run queued while the usage window is closed
(``limit_hold``) is queued not before its reset. The window is closed while a run of the station stopped on the limit,
its reset ahead, is still the latest evidence: no run started after that stop, made a request (its usage has turns,
JSW-69) and ended without one (a resume of it, or any other run). Once newer evidence shows the window reopened, the liveness sweep releases every queued run still
waiting for it (``release_window_waits``, ``run.released``), a limit resume's own wait included (JSW-64).

**Resume now** (JSW-65, a run's or a paused job's: ``resume_run``, ``resume_job``; a run's: staff, or an agent with
``run``; a job's: staff, or the lead, ``plan``, JSW-100: the lead's scheduling choice): the user's word that the window is open (another plan, say), recorded with its time and who
said it (``window_open``: a ``WindowWord``, ``limit.window_open``). ``limit_hold`` takes it as newer evidence than every
limit stop that ended before it, so every queued run of the station waiting for the window is released at once
(``run.released`` with ``by`` and ``why``), and a limit-stopped run's session resumes with no wait (a revision, never a
fresh run; a resume already queued is released, not queued twice). If the window is in fact still closed, the runs
stop on the limit again: that stop is newer than the word, so the hold comes back by itself.

**The environment** (``Job.environment``, JSW-101, D1): where the job's runs work, chosen at its start (the kind's
default, ``JobKind.environment``; New job and ``jsw job start --environment`` override it):

| environment | the runs work in | made |
| -- | -- | -- |
| ``main`` | the project's main checkout, notes-only: the app never passes a writing tool | nothing to make |
| ``worktree`` | a dedicated worktree, ``<JSW_JOB_ENVS_ROOT>/<project>/job-<id>`` on a branch ``job/<id>`` cut from the base | at the start, by an ``InstanceOp`` ``make`` (``core.instance_ops``) |
| ``instance`` | that worktree with its own instance of the stack (its own N, ``./stack start --instance auto --kind job``: the lowest free of ``JOB_RANGE``) | the same op, which starts it too |

A dedicated environment is an ``Instance`` of kind ``job`` (``Job.env``), so its make, stop and wipe are instance ops,
with their liveness, logs and events. The step mover queues nothing until it is made (``environment_wait``); a make
that failed stops the job, and **Retry** makes it again. As the job ends (done, cancelled) it is **released**, once
(``release_environment``, from ``_set_state``): an instance holding an N is stopped; the worktree is kept, shown on the job
page. Nothing else releases it, so a failed stop isn't queued again and an instance started afterwards keeps running.
**Wipe** (``wipe_environment``) is the user's, or the lead's under its away Wipe box or the user's wipe grant
(``refusal``'s ``wipe_environment``); refused while the job runs, and by the op while the worktree holds uncommitted or
unpushed work (``repos.sh remove-check``).

**What a run is given** (``run_tools``, recorded on the run: ``allowed_tools``, ``disallowed_tools``):

| run | allowed | disallowed |
| -- | -- | -- |
| manager, any environment (fixed) | ``Read``, ``Grep``, ``Glob``; ``jsw`` (``tool_rules.JSW_RULE``, on the server); no project rule | ``Write``, ``Edit``, ``NotebookEdit``, ``Agent``, ``Task``, ``Monitor``; any other call, a Bash command but jsw included, is refused on the server (``tool_refusal``), never a card |
| agent, main checkout | ``Read``, ``Grep``, ``Glob``, and the project's reading rules (``READ_RULES``) | ``Bash``, ``Monitor`` and every writing tool, ``Agent``, ``Task`` |
| agent, dedicated, by its boxes (``Job.tools``) | the same, plus: ``web`` ``WebFetch``, ``WebSearch``; ``write`` ``Write``, ``Edit``, ``Bash`` | ``NotebookEdit``, ``Agent``, ``Task``; ``Write``, ``Edit`` and ``Monitor`` without ``write``; ``Bash`` without ``shell`` or ``write`` (``shell``: Claude Code's own read-only commands run, any other is a card) |

Every job run is started with ``--tools`` (``tool_names``): only the built-in tools it is given are offered at all.

``AskUserQuestion`` reaches the human from every run (``core.asks``). The manager hands its plan, a node's brief and its
report through ``jsw``'s standard input (a quoted here-document), so it needs no Write tool.

**Runs** (``queue_job_run``): a manager run works in the job's environment (a taken-over terminal job's, where that
conversation ran), and a token (``JSW_TOKEN``) bound to its own session and good only for its job's verbs, gone when
the run ends (``run_for_token``); an agent run as above, its node's brief as its prompt (``Agent`` and ``Task``
disallowed, since a node is one agent and fan-out is the plan's, JSW-65). None takes the project's main-checkout lock.
A run given a writing tool (``Write``, ``Edit``, ``Bash``: only in a dedicated environment) takes the environment's
one checkout slot (``jsw/checkout`` its path, ``pipeline/setup.py``), so two never write there at once; every other
job run holds no checkout slot and runs beside the others, in the station's skill-run slots
(``pipeline/dagster.yaml``). Their profiles: the job's team (``Job.team``, else the station's default), the kind's
manager seat (``Job.manager_seat``) for the manager, each agent the seat for its node's role (the kind's
``agent_role`` when the plan names none; ``core.teams``).

**The report** (``hand_report``): handed through ``jsw job report JOB -`` (its text on standard input), kept by the app
under its data root (``jobs/<id>/report.md``) for the job page; a terminal job's conversation may hand a file in the
project's notes folder (``NOTES_DIR``, ``backlog/``) instead, which the job links.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import epics
from .events import emit
from .models import Job, Project, Run

log = logging.getLogger(__name__)

KINDS = ("manager", "agent")
STEPS = ("plan", "start", "report")
DRIVES = ("fresh", "continue", "terminal")
LIVE_STATES = ("planning", "plan_ready", "running", "reporting")
ENDED_STATES = ("done", "cancelled")
RUN_LIVE = ("queued", "running")
NOTES_DIR = "backlog"  # a project's notes folder, until the file store (idea 9)
SKILL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:._-]{0,99}$")
NODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")
TITLE_MAX, ARGS_MAX, BRIEF_MAX, NOTE_MAX, NODES_MAX, SIZE_MAX = 200, 4000, 16000, 4000, 40, 40
PROMPT_MAX = 32000
SKILL_GONE = ("skill: a job starts from a kind or a prompt since JSW-63: add the skill as a kind (Jobs → Kinds) and "
              "start it with kind (jsw job start --kind NAME), or write a prompt (--prompt-file F)")
REPORT_MAX = 2_000_000
AGENT_TOOLS = ("Read", "Grep", "Glob")
# A run of before JSW-101 (no ``disallowed_tools`` recorded): an agent wrote nothing and started no sub-agent (JSW-65).
AGENT_DISALLOWED = ("Edit", "Write", "NotebookEdit", "Agent", "Task")
# JSW-101 (D1): where a job's runs work, and the extended boxes a dedicated environment offers (none ticked by default).
ENVIRONMENTS = ("main", "worktree", "instance")
DEDICATED = ("worktree", "instance")
EXTENDED = ("shell", "web", "write")
BASE_TOOLS = ("Read", "Grep", "Glob")  # every job run's; the manager's are these, fixed, with jsw (on the server)
WEB_TOOLS = ("WebFetch", "WebSearch")
WRITE_TOOLS = ("Write", "Edit", "Bash")  # the write box's: passed only in a dedicated environment
NEVER = ("NotebookEdit", "Agent", "Task")  # no job run's: a node is one agent, fan-out is the plan's
RUNNERS = ("Monitor",)  # a tool that runs shell commands besides Bash: a job's run gets it only with the write box
READ_RULES = ("WebFetch", "WebSearch", "Skill")  # the project's rules an agent takes: reading, never running
EDITING = ("Write", "Edit", "NotebookEdit", "MultiEdit")
ENV_BRANCH = "job/{id}"
AGENT_ROLES = ("reviewer", "executor", "assigner", "qa")  # an agent's seat: any role but the manager's
DEFAULT_ROLE = "reviewer"
# Take over: the terminal conversation's session quiet for this long (no jsw call), or ended.
TAKE_OVER_QUIET = timedelta(minutes=5)
LOST_NOTE = "Your run stopped when the app lost it (a restart, or its worker died) at {at}; continue where you stopped."
LOST_PROMPT = """{note}

Carry on with what this session was asked to do, in the same place, and end as it asks you to end.
"""

JOB_FRAME = """This is job {id} of the jira-sdlc web app, for project {project}{title}. The app runs it in steps, and \
this run is its **{step}** step. Learn the job's state from the app, never from memory: `bash {jsw} job show {id}` \
gives the plan, each node's agent run and its report, and the user's edits and notes. `jsw` is already signed in for \
this run: its token is good for this job's verbs only, and only while this run runs.

You are the job's manager, and you work notes-only: read and search ({where}), ask the user (AskUserQuestion), and \
call `bash {jsw} …` as a plain command. You have no Write or Edit tool and no other shell command. Whatever you hand \
the app (a plan, a brief, the report) goes on jsw's standard input, as a quoted here-document: the command's first \
line ends with <<'EOF', the text follows, and the last line is EOF alone. End the step's final message with one last \
line alone: END OF JOB OUTPUT (the app tells the step's output from a later reply by it).

"""
STEP_TEXT = {
    "plan": """Plan the work and propose it: a JSON list of nodes, each {{"id", "title", "size", "brief", "role"}}: \
role is the team seat its agent takes ({role} by default), and brief is everything that agent needs, since it sees \
nothing else. Hand it with `bash {jsw} job plan {id} --propose - <<'EOF'`, the JSON, then EOF, and end. \
The user shapes the plan on the app's plan card (merge, drop and add nodes, or revise it with a note), and the app \
starts the next step. Start no agents and no sub-agents in this step.""",
    "start": """The user ran the plan: `bash {jsw} job show {id}` gives the plan as run (the nodes kept, merged and \
added, with their briefs, and the edits that made them). Start each node's agent with \
`bash {jsw} job agent start {id} --node ID`, one call per node. Only when a merged or added node's brief needs \
rewriting from the briefs it combines, hand the new brief: `bash {jsw} job agent start {id} --node ID --brief-file - \
<<'EOF'`, the brief, then EOF. Never use sub-agents of your own: the app wouldn't see them. Then end. The app runs the \
agents in the job's environment ({where}), and starts the report step once every one has ended.""",
    "report": """Every agent of the plan has ended: `bash {jsw} job show {id}` lists each node's run and its report, \
and `bash {jsw} run show RUN` shows one in full. Verify what they found, then hand the job's report, in markdown, \
with `bash {jsw} job report {id} - <<'EOF'`, the report, then EOF. The app keeps it with the job. Then end.""",
}
REVISE_TEXT = """The user asked to revise the plan:

{revise_notes}

Propose the revised plan the same way: `bash {jsw} job plan {id} --propose - <<'EOF'`, the JSON, then EOF, and \
end."""
# A prompt job's instruction, and a kind added by a path its run can't invoke by name (JSW-63): each in the place of the
# skill's invocation, on a manager's first prompt.
PROMPT_TEXT = """Your instruction for this job, written by {by} when it started (it is this job's skill: follow it in \
every step, within the step's own instructions below):

{prompt}

"""
FOLLOW_TEXT = """This job runs the skill at {path}: read its SKILL.md first and follow it (as if invoked{args}), within \
the step's own instructions below.

"""
AGENT_PROMPT = """You are an agent of job {id} of the jira-sdlc web app (project {project}): node {node}, {title}.
You work in {where}. {may} Start no sub-agents: you are one node of the job's plan. \
Do what your brief asks and nothing else, then end with your output as your final message, which the job's manager \
reads, and after it one last line alone: END OF JOB OUTPUT (the app tells your output from a later reply by it).

Your brief:

{brief}
"""


class JobRefused(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def jsw_path() -> str:
    from .tool_rules import jsw_path as path

    return path()


def app_url() -> str:
    """The app's origin as ``jsw`` takes it (``JSW_URL``): the API's URL without ``/api/v1``."""
    url = settings.JSW_API_URL.rstrip("/")
    return url[:-len("/api/v1")] if url.endswith("/api/v1") else url


def data_dir(job: Job) -> Path:
    return Path(settings.JSW_DATA_ROOT) / "jobs" / str(job.pk)


# --- tokens (a manager run's JSW_TOKEN) ------------------------------------------------------------------------------


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token(run: Run) -> str:
    """A manager run's ``JSW_TOKEN``: only its hash is kept (``Run.job_token_hash``)."""
    token = secrets.token_urlsafe(32)
    run.job_token_hash = _hash(token)
    return token


def run_for_token(token: str, conversation: str = "") -> Run | None:
    """The manager run a bearer token is the job token of (None: it isn't one), while it runs and only from its own
    session (``X-Jsw-Conversation``: Claude Code's ``CLAUDE_CODE_SESSION_ID`` in the run's shell). ``TokenRefused``
    with the reason for a token that was one."""
    from .agents import TokenRefused

    if not token:
        return None
    run = Run.objects.select_related("job", "project").filter(job_token_hash=_hash(token)).first()
    if run is None:
        return None
    if run.status != "running":
        raise TokenRefused(f"run {run.pk} is {run.status}: its job token ended with it")
    if not run.session_id or conversation != run.session_id:
        raise TokenRefused(f"run {run.pk}'s job token is bound to its own session ({run.session_id}): this call comes "
                           f"from {('conversation ' + conversation[:80]) if conversation else 'no conversation'}")
    return run


def actor_name_of(run: Run) -> str:
    return f"job-{run.job_id} {run.job_node} (run {run.pk})"[:40]


# --- who may do what --------------------------------------------------------------------------------------------------

# A verb's step: the manager run's step that may call it.
VERB_STEP = {"propose": "plan", "agent": "start", "report": "report"}


def refusal(actor, job: Job, verb: str) -> str:
    """Why ``actor`` (``core.actors.Actor``) may not do ``verb`` on ``job`` ("" when it may).

    - the skill's verbs (``propose``, ``agent``, ``report``): the job's own manager run, in its step; a terminal job's
      driver; staff.
    - the plan card (``run_plan``, ``revise``): staff, or the lead conversation (``plan``); never the conversation that
      proposed the plan (JSW-100, D6, ``_proposer``): its driver's row, or any session of the job's conversation, whatever
      the drive (after the user's Take over too, or a new lead code in the same conversation).
    - ``cancel``, ``retry``, ``resume`` (Resume now, a scheduling choice, JSW-65): staff, or the lead (``plan``, JSW-100,
      D4: as starting one), a terminal job's driver included when it is the lead.
    - ``take_over``: the user's (staff).
    - ``wipe_environment`` (JSW-101): the user's (staff); the lead only when the user said so, under its away mode's Wipe
      box or the user's ``wipe`` grant on the project (``core.actors``' ``wipe``, a deny winning); never another agent,
      a terminal job's driver that isn't the lead, or a job's run."""
    from . import actors

    if actor.kind == "staff":
        return ""
    if actor.kind == "none":
        return "staff session required"
    run = getattr(actor, "run", None)
    if run is not None:  # a manager run's job token
        if run.job_id != job.pk:
            return f"run {run.pk} is job {run.job_id}'s: its token acts on its own job only"
        step = VERB_STEP.get(verb)
        if step is None:
            return f"run {run.pk} is job {job.pk}'s manager: {verb} is the user's"
        if run.job_node != step:
            return f"run {run.pk} is job {job.pk}'s {run.job_node} step: {verb} is the {step} step's"
        return ""
    session = actor.session
    terminal = job.drive == "terminal"
    driver = terminal and job.driver_id == session.pk
    if verb in VERB_STEP:
        if driver:
            return ""
        if terminal:
            return f"job {job.pk} is driven by {job.driver.label if job.driver_id else 'a terminal conversation'}: " \
                   f"{session.label} isn't it"
        return f"job {job.pk} is driven by the app: {verb} is its manager run's"
    if verb == "take_over":
        return actors.refusal(actor, "settings")
    if verb == "wipe_environment":
        if session.role != "lead":
            return (f"{session.label} can't wipe job {job.pk}'s environment: that is the user's, or the lead's under its "
                    "away mode's Wipe box or the user's wipe grant")
        return actors.refusal(actor, "wipe", None, job.project)
    if verb in ("run_plan", "revise") and _proposer(job, session):
        return (f"{session.label} is job {job.pk}'s conversation and proposed its plan: running or revising it is the "
                "user's, on the plan card (or the lead's, from another conversation)")
    return actors.refusal(actor, "plan")


def _proposer(job: Job, session) -> bool:
    """Whether ``session`` is the conversation that proposed ``job``'s plan (D6): its driver's row, or any session bound
    to the job's conversation (``Job.session_id``), whatever the drive: a Take over turns a terminal job into
    ``continue`` and a new lead code makes another row, and neither makes it another conversation."""
    if job.driver_id is not None and job.driver_id == session.pk:
        return True
    return bool(job.session_id) and session.conversation_id == job.session_id


# --- reading ----------------------------------------------------------------------------------------------------------


def _run_brief(run: Run) -> dict:
    from .setup_runs import payload

    p = payload(run)
    return {**p, "job_node": run.job_node, "role": run.role, "lost_resume": run.lost_resume}


def guard(project: Project) -> None:
    """An instance's refusal (JSW-126, ``InstanceRefused``): a job's runs work in a project's checkout, and an instance
    never writes to the real world."""
    from . import instance_guard

    instance_guard.refuse("act on a job", path="/jobs")


def limit_hold(now=None):
    """``(resets_at, window)`` while the usage window is closed now; None when it is open (JSW-47, JSW-64, JSW-65).

    A limit stop is the latest evidence about the window only until newer evidence exists: it holds while its reset is
    ahead and no run of the station started after it ended (its ``finished``) and itself ended without a limit stop (a
    resume of it, or any other run), and the user hasn't said since that the window is open (a ``WindowWord``: "Resume
    now", ``resume_now``). A later limit stop is newer evidence, judged the same way, so a stop after the word brings
    the hold back. The latest reset of the stops that still hold is the hold. Every reader (``queue_job_run``,
    ``paused``, ``release_window_waits``) takes it as is.

    **Only a run that made a request is evidence** (JSW-69): its ``usage`` (read from its stream at its end,
    ``run_costs.read_usage``) has ``turns`` above 0. A run that never reached the API (failed at its claim, cancelled
    before a request, found lost by liveness: its usage empty, ``{"unread": …}``, or no turns) says nothing about the
    window, though its claim stamped ``started``."""
    from django.db.models import Exists, IntegerField, OuterRef
    from django.db.models.fields.json import KeyTextTransform
    from django.db.models.functions import Cast

    from .models import WindowWord

    now = now or timezone.now()
    # The key's text cast to a number: a missing key and a JSON null are both SQL NULL, never > 0. ``usage__turns__gt``
    # isn't: on SQLite it compares a JSON null as the text 'null', which sorts above every number.
    turns = Cast(KeyTextTransform("turns", "usage"), IntegerField())
    reopened = (Run.objects.alias(turns=turns)
                .filter(started__isnull=False, started__gt=OuterRef("finished"), finished__isnull=False, turns__gt=0)
                .exclude(outcome="limit_stopped"))
    stops = Run.objects.filter(outcome="limit_stopped", limit_resets_at__gt=now).filter(~Exists(reopened))
    word = WindowWord.objects.order_by("-at").values_list("at", flat=True).first()
    if word is not None:
        stops = stops.filter(finished__gt=word)
    return stops.order_by("-limit_resets_at").values_list("limit_resets_at", "limit_window").first()


def release_window_waits(project: Project, now=None, *, by: str = "liveness", why: str = "",
                         word: bool = False) -> list[int]:
    """The project's queued runs waiting for the usage window (``not_before`` ahead: stamped from ``limit_hold``, or
    a limit resume's own reset) released once ``limit_hold`` holds nothing (JSW-64): ``not_before`` set to now, so the
    sensor requests them on its next tick and liveness counts their queued time from the release, with
    ``run.released`` (``by``, ``why``). Called on the liveness sweep's minute, and by "Resume now" (JSW-65) once the
    user's word opened the window. The ids released."""
    from . import instance_guard
    from .setup_runs import event

    if instance_guard.is_instance():  # an instance leaves the main app's rows as they are (JSW-126)
        return []
    now = now or timezone.now()
    waiting = list(project.runs.filter(status="queued", not_before__gt=now).values_list("pk", flat=True))
    if not waiting or limit_hold(now) is not None:
        return []
    why = why or "a later run proved the usage window reopened"
    released = []
    for pk in waiting:
        with transaction.atomic():
            run = Run.objects.select_for_update().filter(pk=pk, status="queued", not_before__gt=now).first()
            if run is None:  # started, cancelled or released meanwhile
                continue
            was = run.not_before
            run.not_before = now
            run.save(update_fields=["not_before"])
            emit(event(run, "released"), run, {"key": run.issue_key, "job": run.job_id, "was": was.isoformat(),
                                               "not_before": now.isoformat(), "resume": run.limit_resume,
                                               "by": by, "why": why, **({"now": True} if word else {})})
        released.append(pk)
    return released


def window_open(*, by: str, run: Run | None = None, job: Job | None = None, now=None) -> list[int]:
    """The user's word that the usage window is open (JSW-65): recorded (``WindowWord``, ``limit.window_open``), then
    every queued run of the station still waiting for the window released (``release_window_waits``). If the window
    is in fact still closed, the runs stop on the limit again, and that stop, newer than the word, brings the hold
    back. The ids released."""
    from .models import WindowWord

    now = now or timezone.now()
    with transaction.atomic():
        word = WindowWord.objects.create(at=now, by=by[:40], run=run, job=job)
        emit("limit.window_open", word, {"by": by, "run": run.pk if run else None, "job": job.pk if job else None,
                                         "at": now.isoformat()})
    why = f"{by} said the usage window is open (Resume now)"
    released = []
    for project in Project.objects.all():
        released += release_window_waits(project, now, by=by, why=why, word=True)
    return released


def queued_resume(run: Run) -> Run | None:
    """The limit resume of ``run`` queued now (a revision of its session waiting to start), if any."""
    return run.revisions.filter(status="queued", limit_resume=True).order_by("-pk").first()


def resume_run(job: Job, run: Run, *, by: str, now: bool) -> Run:
    """"Resume now" or "Resume after the reset" on a job's run that stopped on the usage limit (JSW-65): a revision of
    its session (``RESUME_NOTE``, ``limit_resume``), never a fresh run. Its resume already queued: ``now`` releases it
    (``window_open``), else it is refused. ``now`` also records the user's word that the window is open."""
    from .setup_runs import RESUME_NOTE, resumable
    from datetime import timezone as dt_timezone

    if run.outcome != "limit_stopped":
        raise JobRefused(f"run {run.pk} didn't stop on the usage limit: Retry the job instead", 409)
    if not resumable(run):
        raise JobRefused(run.reply_closed or f"run {run.pk} is {run.status}: only a run that ended with a session can be "
                         "resumed", 409)
    if job.state not in LIVE_STATES:
        raise JobRefused(f"job {job.pk} is {job.state}: its runs resume while it runs", 409)
    latest = job.runs.filter(kind=run.kind, job_node=run.job_node).order_by("-pk").first()
    held = queued_resume(run)
    if latest is not None and latest.pk != run.pk and latest != held:
        raise JobRefused(f"run {run.pk} isn't {_what(run).split(' (')[0]}'s latest run: run {latest.pk} is", 409)
    if held is not None:
        if not now:
            raise JobRefused(f"run {run.pk}'s resume (run {held.pk}) is already queued for the reset; --now resumes now",
                             409)
        window_open(by=by, run=run, job=job)
        held.refresh_from_db()
        return held
    if now:
        window_open(by=by, run=run, job=job)
    at = (run.finished or timezone.now()).astimezone(dt_timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    reset = run.limit_resets_at if run.limit_resets_at and run.limit_resets_at > timezone.now() else None
    with transaction.atomic():
        job = _lock(job)
        if queued_resume(run) is not None:  # the step mover queued it meanwhile
            raise JobRefused(f"run {run.pk}'s resume is already queued", 409)
        return queue_job_run(job, run.kind, run.job_node, by=by, note=RESUME_NOTE.format(at=at), revises=run,
                             not_before=None if now else reset, limit_resume=True, role=run.role, now=now)


def resume_job(job: Job, *, by: str) -> Job:
    """"Resume now" on a paused job (JSW-65): the user's word that the window is open (``window_open``), which releases
    every held node (a limit resume queued for the reset, a node queued behind the hold); a node whose latest run
    stopped on the limit with no resume queued yet is resumed in its session now."""
    from .setup_runs import resumable

    runs = list(job.runs.order_by("pk"))
    stopped = [r for r in _latest(runs).values()
               if r.outcome == "limit_stopped" and resumable(r) and queued_resume(r) is None]
    if job.state not in LIVE_STATES or (paused(job, runs) is None and not stopped):
        raise JobRefused(f"job {job.pk} isn't paused on the usage limit: nothing to resume", 409)
    window_open(by=by, job=job)
    with transaction.atomic():
        job = _lock(job)
        for run in stopped:
            if queued_resume(run) is None:
                from datetime import timezone as dt_timezone

                from .setup_runs import RESUME_NOTE

                at = (run.finished or timezone.now()).astimezone(dt_timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

                queue_job_run(job, run.kind, run.job_node, by=by, note=RESUME_NOTE.format(at=at), revises=run,
                              limit_resume=True, role=run.role, now=True)
        emit("job.resumed", job, {"by": by, "now": True, "state": job.state,
                                  "resumed": [r.pk for r in stopped]})
    advance(job)
    return job


def paused(job: Job, runs: list[Run], now=None) -> dict | None:
    """``{window, resumes_at}`` while a node of the job waits for the usage limit's reset (a resume queued not before
    it, or a run queued behind it); None otherwise."""
    now = now or timezone.now()
    waiting = [r for r in runs if r.status == "queued" and r.not_before and r.not_before > now]
    if not waiting:
        return None
    at = max(r.not_before for r in waiting)
    window = next((r.revises.limit_window for r in waiting if r.revises_id and r.revises.limit_window), "")
    if not window:
        hold = limit_hold(now)
        window = hold[1] if hold else ""
    return {"window": window or "five_hour", "resumes_at": at}


def _cost(runs: list[Run]) -> float | None:
    from .run_costs import costs_payload

    known = [c for c in (costs_payload(r).get("own_cost_usd") for r in runs) if c is not None]
    return round(sum(known), 6) if known else None


def _seconds(run: Run) -> int | None:
    if run.started is None:
        return None
    return int(((run.finished or timezone.now()) - run.started).total_seconds())


def nodes_payload(job: Job, runs: list[Run]) -> list[dict]:
    """The plan as run (else as proposed), each node with its agent runs (oldest first), cost and time."""
    plan = job.plan or job.plan_proposed or []
    out = []
    for node in plan:
        mine = [r for r in runs if r.kind == "agent" and r.job_node == node.get("id")]
        latest = mine[-1] if mine else None
        times = [s for s in (_seconds(r) for r in mine) if s is not None]
        out.append({**node, "runs": [r.pk for r in mine], "run": latest.pk if latest else None,
                    "status": latest.status if latest else "", "outcome": latest.outcome if latest else "",
                    "cost_usd": _cost(mine), "seconds": sum(times) if times else None})
    return out


def _agents(job: Job, runs: list[Run]) -> dict:
    """The plan's agents (as run, else as proposed): ``{total, live, done}``, each node by its latest agent run."""
    plan = job.plan or job.plan_proposed or []
    latest = _latest([r for r in runs if r.kind == "agent"])
    states = [latest[("agent", n.get("id"))].status for n in plan if ("agent", n.get("id")) in latest]
    return {"total": len(plan), "live": sum(1 for s in states if s in RUN_LIVE), "done": states.count("done")}


def payload(job: Job, *, runs: list[Run] | None = None) -> dict:
    """A job as the list shows it."""
    runs = list(job.runs.order_by("pk")) if runs is None else runs
    times = [s for s in (_seconds(r) for r in runs) if s is not None]
    agents = _agents(job, runs)
    return {
        "id": job.pk, "project": job.project.slug, "title": job.title, "skill": job.skill, "args": job.args,
        "type": "prompt" if job.prompt else "skill",
        "kind": {"id": job.kind_id, "name": job.kind.name, "title": job.kind.title} if job.kind_id else None,
        "manager_seat": job.manager_seat, "agent_role": job.agent_role,
        "drive": job.drive, "state": job.state, "team": {"id": job.team_id, "name": job.team.name} if job.team_id else None,
        "by": job.by, "driver": job.driver.label if job.driver_id else None, "session_id": job.session_id,
        "created": job.created, "updated": job.updated, "finished": job.finished,
        "nodes": len(job.plan or job.plan_proposed or []), "runs": len(runs),
        "live_runs": sum(1 for r in runs if r.status in RUN_LIVE), "agents": agents,
        "cost_usd": _cost(runs), "seconds": sum(times) if times else None,
        "stop_reason": job.stop_reason, "paused": paused(job, runs),
        "report": job.report_path or (f"jobs/{job.pk}/report.md" if job.report_copy else None),
        "environment": environment_payload(job),  # JSW-101
        "epic": epics.brief_of(job.project_id, "job", job.pk),  # JSW-76
    }


def detail(job: Job) -> dict:
    """``GET jobs/<id>/``: the job, its plan as proposed and as run with each node's runs, its manager's steps, every
    run, the edits and notes, the report."""
    runs = list(job.runs.select_related("revises", "profile").order_by("pk"))
    managers = [r for r in runs if r.kind == "manager"]
    return {
        **payload(job, runs=runs),
        "plan_proposed": job.plan_proposed, "plan": job.plan, "plan_edits": job.plan_edits, "plan_notes": job.plan_notes,
        "plan_run_by": job.plan_run_by, "plan_run_at": job.plan_run_at,
        "node_runs": nodes_payload(job, runs),
        "steps": [{"step": r.job_node, "run": r.pk, "status": r.status, "outcome": r.outcome} for r in managers],
        "run_details": [_run_brief(r) for r in runs],
        "report_path": job.report_path, "report_at": job.report_at, "report_text": report_text(job),
        "stopped_from": job.stopped_from, "stop_run": job.stop_run_id, "error": job.error,
        "cwd": job.cwd, "notes_dir": NOTES_DIR, "prompt": job.prompt,
        "can_take_over": take_over_refusal(job) == "",
    }


def report_text(job: Job) -> str | None:
    if not job.report_copy:
        return None
    try:
        return Path(job.report_copy).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def across(states: list[str]) -> dict:
    """Every project's jobs in ``states`` (all, when none is named), newest first: the Waiting list's plan cards."""
    rows = Job.objects.select_related("team", "driver", "project", "kind", "env").order_by("-created", "-pk")
    if states:
        rows = rows.filter(state__in=states)
    return {"jobs": [{**payload(j), "project_name": j.project.name} for j in rows[:200]]}


def listing(project: Project) -> dict:
    jobs = list(project.jobs.select_related("team", "driver", "project", "kind", "env").order_by("-created", "-pk")[:200])
    return {"jobs": [payload(j) for j in jobs]}



# --- the environment (JSW-101) --------------------------------------------------------------------------------------


def env_path(job: Job) -> str:
    return str(Path(settings.JSW_JOB_ENVS_ROOT) / job.project.slug / f"job-{job.pk}")


def where(job: Job) -> str:
    """Where the job's runs work, as their prompts say it."""
    if job.environment in DEDICATED and job.env_id:
        what = "worktree" if job.environment == "worktree" else "worktree, with its own instance of the stack"
        return f"the job's dedicated {what}, {job.env.worktree_path}"
    return "the project's main checkout, which no job run writes in"


def _latest_op(instance, action: str):
    return instance.ops.filter(action=action).order_by("-pk").first()


def environment_wait(job: Job) -> str | None:
    """None when the job's runs may start (main checkout, or its environment made); ``""`` while it is being made;
    else why it couldn't be (the job stops on it)."""
    if job.environment not in DEDICATED:
        return None
    instance = job.env
    if instance is None:
        return "its environment is gone (its row was removed)"
    if instance.retired:
        return f"its environment was {instance.state}"
    made = _latest_op(instance, "make")
    if made is None:
        return "its environment was never asked for"
    if made.status in RUN_LIVE:
        return ""
    if made.status == "failed":
        return f"its environment couldn't be made: {(made.error or 'no reason given')[:500]}"
    if not os.path.isdir(instance.worktree_path):
        return f"its environment's worktree is gone: {instance.worktree_path}"
    return None


def _make_environment(job: Job, *, by: str) -> None:
    """The job's dedicated environment: its row (an ``Instance`` of kind ``job``), and its make op queued. Called inside
    the job's transaction; ``core.instance_ops`` runs the op."""
    from .instance_ops import OpRefused, queue_op
    from .models import Instance

    instance = job.env
    if instance is None:
        instance = Instance.objects.create(project=job.project, kind="job", worktree_path=env_path(job),
                                           branch=ENV_BRANCH.format(id=job.pk), state="absent",
                                           checked_at=timezone.now())
        job.env = instance
        job.save(update_fields=["env", "updated"])
    try:
        queue_op(instance, "make", by=by)
    except OpRefused as exc:
        raise JobRefused(f"job {job.pk}'s environment: {exc}", 409) from None


def release_environment(job: Job, *, by: str = "job") -> str:
    """A job's environment released, once, as the job ends (the user's choice, JSW-101): its instance stopped whenever
    it holds an N (all its services, however partly it started); the worktree kept until the user wipes it. Called on
    the job's move to an ended state (``_set_state``), and at its make's end when the job ended while it ran; never on
    another op's end, so a failed stop isn't queued again and an instance the user starts afterwards is left running.
    ``""``, or what was asked (``stop``)."""
    from .instance_ops import OpRefused, live_op, queue_op, refusal as op_refusal

    instance = job.env if job.environment == "instance" else None
    if job.state not in ENDED_STATES or instance is None or instance.retired or instance.n is None:
        return ""
    if live_op(instance) is not None:
        return ""  # a make or a start runs: its end releases it (env_op_ended)
    if op_refusal(instance, "stop"):
        return ""
    try:
        queue_op(instance, "stop", by=by)
    except OpRefused:
        log.exception("job %s: stop its instance", job.pk)
        return ""
    return "stop"


def wipe_environment(job: Job, *, by: str):
    """**Wipe** on an ended job's environment: its instance torn down, its worktree and branch removed, the row kept,
    ``wiped``. Refused while the job runs, and by the op while the worktree holds uncommitted or unpushed work
    (``repos.sh remove-check``, as an issue worktree's: the user's decision on JSW-101). Who may ask is ``refusal``'s
    ``wipe_environment``: the user, or the lead under its away Wipe box or the user's wipe grant."""
    from .instance_ops import OpRefused, queue_op

    if job.environment not in DEDICATED or job.env_id is None:
        raise JobRefused(f"job {job.pk} ran in the main checkout: it has no environment of its own", 409)
    if job.state not in ENDED_STATES:
        raise JobRefused(f"job {job.pk} is {job.state}: its environment is wiped once the job has ended (done or "
                         "cancelled)", 409)
    try:
        return queue_op(job.env, "wipe", by=by)
    except OpRefused as exc:
        raise JobRefused(str(exc), 409) from None


def env_op_ended(instance, op) -> None:
    """A job environment's op ended (``core.instance_ops.run_op``, or ``core.liveness`` finding it lost). A make moves a
    live job on (its runs start). A make or a start asked while the job still ran, ending after the job did, releases the
    instance (``release_environment`` skipped it while that op was live: review 3 of JSW-101); one the user asked after
    the job ended is left as it is. Best effort."""
    if op.action not in ("make", "start"):
        return
    job = Job.objects.filter(env=instance).first()
    if job is None:
        return
    try:
        if job.state not in ENDED_STATES:
            if op.action == "make":
                advance(job)
        elif job.finished is None or op.created <= job.finished:
            release_environment(job)
    except Exception:  # noqa: BLE001 - the op's end is kept; the sweep moves the job on
        log.exception("job %s after its environment's %s", job.pk, op.action)


def environment_payload(job: Job) -> dict:
    """What the job page shows of its environment: where, its state (making, ready, failed, released, wiped), its
    instance (N, state, URLs) and its latest op."""
    from .instance_ops import op_payload

    out = {"kind": job.environment, "tools": list(job.tools or []), "path": None, "branch": None, "state": "main",
           "instance": None, "op": None, "error": "", "can_wipe": False}
    if job.environment not in DEDICATED:
        return out
    instance = job.env
    if instance is None:
        return {**out, "state": "gone"}
    op = instance.ops.order_by("-pk").first()
    made = _latest_op(instance, "make")
    if instance.retired:
        state = instance.state  # wiped, gone
    elif made is None or made.status in RUN_LIVE:
        state = "making"
    elif made.status == "failed":
        state = "failed"
    elif job.state in ENDED_STATES:
        state = "released"
    else:
        state = "ready"
    return {**out, "path": instance.worktree_path, "branch": instance.branch, "state": state,
            "error": made.error if made is not None and made.status == "failed" else "",
            "instance": {"id": instance.pk, "n": instance.n, "state": instance.state, "urls": instance.urls or {}}
            if job.environment == "instance" else None,
            "op": op_payload(op), "can_wipe": state in ("released", "failed") and job.state in ENDED_STATES}


def run_tools(job: Job, kind: str, project: Project) -> tuple[list[dict], list[str]]:
    """``(allowed entries, disallowed tools)`` a job's run is queued with (the module's table). The manager's are fixed:
    no rule of the project's. An agent takes the project's read-only rules (``READ_RULES``) only: never Monitor (it runs
    commands, review 1 of JSW-101), a Bash, a writing tool's or a sub-agent's."""
    from . import tool_rules

    fixed = lambda tools: [{"rule": t, "source": "fixed", "id": None} for t in tools]  # noqa: E731
    allowed = fixed(BASE_TOOLS)
    if kind == "manager":
        return allowed, ["Write", "Edit", *NEVER, *RUNNERS]
    boxes = set(job.tools or []) if job.environment in DEDICATED else set()
    for rule in tool_rules.in_force(project, ""):
        if rule.rule.split("(", 1)[0].strip() in READ_RULES:
            allowed.append({"rule": rule.rule, "source": rule.level, "id": rule.pk})
    if "web" in boxes:
        allowed += fixed(WEB_TOOLS)
    if "write" in boxes:
        allowed += fixed(WRITE_TOOLS)
    disallowed = [*NEVER]
    if "write" not in boxes:
        disallowed = ["Write", "Edit", *disallowed, *RUNNERS]
    if not boxes & {"shell", "write"}:
        disallowed.append("Bash")
    seen: set[str] = set()
    return [e for e in allowed if not (e["rule"] in seen or seen.add(e["rule"]))], disallowed


def tool_names(allowed: list[dict], disallowed: list[str]) -> list[str]:
    """The built-in tools a job's run is offered at all (``--tools``): its allowed tools' names, Bash when it isn't
    disallowed (a manager's jsw, a shell agent's), and AskUserQuestion; nothing else (no Monitor, Workflow, CronCreate,
    EnterWorktree…)."""
    names = [str(e.get("rule") or "").split("(", 1)[0] for e in allowed]
    names += [t for t in ("Bash", "AskUserQuestion") if t not in disallowed]
    seen: set[str] = set()
    return [n for n in names if n and n not in disallowed and not (n in seen or seen.add(n))]


def writes(entries: list[dict]) -> bool:
    """A run given a writing tool: it takes its environment's checkout slot (``pipeline/setup.py``)."""
    return any(e.get("rule") in WRITE_TOOLS for e in entries or [])


def tool_refusal(run: Run, tool_name: str, tool_input: dict) -> str:
    """Why a job's run may not make this call, refused on the server without a card ("" when it may ask the human):
    for a manager, anything but a call of jsw (``tool_rules.is_jsw_call``: the app allows that one by its own rule);
    for an agent, a tool it wasn't offered (``tool_names``), a writing tool or a command runner without the write box,
    Bash without a shell."""
    from .tool_rules import is_jsw_call

    if not run.job_id or run.kind not in KINDS:
        return ""
    if run.kind == "manager":
        if tool_name == "Bash" and is_jsw_call((tool_input or {}).get("command")):
            return ""
        if tool_name == "Bash":
            return (f"a job's manager runs no shell command but jsw, as a plain command: bash {jsw_path()} <job|run "
                    "show|backlog add> … with plain words or quoted strings (a plan, brief or report on its standard "
                    "input: <<'EOF' as the first line's last word, EOF alone on the last)")
        return (f"{tool_name} is never given to a job's manager: it reads (Read, Grep, Glob), asks the user and calls "
                "jsw, nothing else (JSW-101)")
    job = run.job
    boxes = set(job.tools or []) if job.environment in DEDICATED else set()
    if tool_name in EDITING and "write" not in boxes:
        return (f"{tool_name} is never given to this agent: a job's agents write only in a dedicated environment, with "
                "the write box ticked (JSW-101)")
    if tool_name in RUNNERS and "write" not in boxes:
        return f"{tool_name} runs commands: a job's agent gets it only with the write box (JSW-101)"
    if tool_name == "Bash" and not boxes & {"shell", "write"}:
        return "this agent was given no shell: the job's environment and boxes don't include one (JSW-101)"
    if run.disallowed_tools and tool_name not in tool_names(run.allowed_tools or [], run.disallowed_tools):
        return f"{tool_name} isn't among this agent's tools (JSW-101)"
    return ""


# --- starting a job ----------------------------------------------------------------------------------------------------


def _text(value, field: str, limit: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise JobRefused(f"{field} must be a string")
    value = value.strip()
    if required and not value:
        raise JobRefused(f"{field} is required")
    if len(value) > limit:
        raise JobRefused(f"{field} is longer than {limit} characters")
    return value


def _environment(data: dict, default: str) -> tuple[str, list[str]]:
    """``(environment, extended boxes)`` a start asks for (JSW-101): the kind's environment when the body names none;
    the boxes only in a dedicated environment, none ticked unless named."""
    env = data.get("environment") or default
    if env not in ENVIRONMENTS:
        raise JobRefused(f"environment must be one of {', '.join(ENVIRONMENTS)}")
    tools = data.get("tools") or []
    if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
        raise JobRefused(f"tools: a list of the extended boxes ({', '.join(EXTENDED)})")
    unknown = sorted(set(tools) - set(EXTENDED))
    if unknown:
        raise JobRefused(f"tools: unknown box(es) {', '.join(unknown)} (the extended ones: {', '.join(EXTENDED)}; "
                         "Read, Grep, Glob, jsw and AskUserQuestion are every run's)")
    if tools and env not in DEDICATED:
        raise JobRefused("tools: the extended boxes go with a dedicated environment (worktree or instance); in the main "
                         "checkout a job's runs are notes-only")
    return env, [t for t in EXTENDED if t in tools]


def start_job(project: Project, data, *, by: str, actor=None) -> Job:
    """A new job: ``{kind | prompt, args?, title?, drive?, team?, cwd?, environment?, tools?}``. A kind (its name or
    id) fills in what the body leaves out (its arguments, who drives, its team, its environment; a key present, even
    empty, is the caller's); its skill is checked for this project and resolved to how its run invokes it
    (``job_kinds.check``). A prompt is the job's instruction (``PROMPT_TEXT``). ``fresh`` and ``continue`` start the
    plan step at once (a dedicated environment first: ``environment_wait``); ``terminal`` is the caller's conversation's
    (an agent session bound to one), which drives it."""
    from .instances import has_stack

    from . import job_kinds
    from .teams import TeamRefused, pick

    if not isinstance(data, dict):
        raise JobRefused("body must be an object")
    if "skill" in data:
        raise JobRefused(SKILL_GONE)
    has_kind, has_prompt = data.get("kind") not in (None, ""), data.get("prompt") not in (None, "")
    if has_kind == has_prompt:
        raise JobRefused("a job starts from a kind (its name or id) or a prompt: name one of the two")
    kind, prompt, skill, seats = None, "", "", {}
    if has_kind:
        try:
            kind = job_kinds.find(data["kind"])
            checked = job_kinds.check(kind.skill, project)
        except job_kinds.KindRefused as exc:
            raise JobRefused(str(exc), exc.status) from None
        if not checked["found"]:
            raise JobRefused(f"kind {kind.name}'s skill {kind.skill} isn't found for project {project.slug}: "
                             f"{checked['problems'][0]}", 409)
        skill = checked["invoke"].lstrip("/") or checked["path"]
        seats = {"manager_seat": kind.manager_seat, "agent_role": kind.agent_role}
        if "args" in data:
            args = _text(data.get("args"), "args", ARGS_MAX)
        else:
            args = kind.args
        title = _text(data.get("title"), "title", TITLE_MAX) or kind.title
        drive = data.get("drive") or kind.drive
        team_value = data["team"] if "team" in data else (kind.team_id or None)
        environment, tools = _environment(data, kind.environment)
    else:
        prompt = _text(data.get("prompt"), "prompt", PROMPT_MAX, required=True)
        if _text(data.get("args"), "args", ARGS_MAX):
            raise JobRefused("args are a skill's: a prompt job's instruction is its prompt")
        args = ""
        title = _text(data.get("title"), "title", TITLE_MAX) or _first_line(prompt)
        drive = data.get("drive") or "fresh"
        team_value = data.get("team")
        environment, tools = _environment(data, "main")
    if drive not in DRIVES:
        raise JobRefused(f"drive must be one of {', '.join(DRIVES)}")
    try:
        team = pick(team_value)
    except TeamRefused as exc:
        raise JobRefused(str(exc)) from None
    driver, session_id, cwd = None, "", ""
    if drive == "terminal":
        session = getattr(actor, "session", None)
        if session is None or not session.conversation_id:
            raise JobRefused("a terminal job is driven by the conversation that starts it: start it with jsw from that "
                             "conversation, signed in (jsw login), not from the app")
        driver, session_id = session, session.conversation_id
        cwd = _text(data.get("cwd"), "cwd", 500)
        if cwd and not os.path.isabs(cwd):
            raise JobRefused("cwd must be an absolute path: where the conversation runs")
    else:
        guard(project)
        if not os.path.isdir(project.repo_path):
            raise JobRefused(f"the main checkout is missing: {project.repo_path}")
    if environment in DEDICATED:
        guard(project)  # the environment is made on this station's main checkout
    if environment == "instance" and not has_stack(project.repo_path):
        raise JobRefused(f"project {project.slug} has no ./stack: an instance needs one (pick a worktree instead)", 409)
    with transaction.atomic():
        job = Job.objects.create(project=project, kind=kind, skill=skill, prompt=prompt, args=args, title=title,
                                 drive=drive, team=team, by=by[:40], driver=driver, session_id=session_id, cwd=cwd,
                                 environment=environment, tools=tools, **seats)
        if environment in DEDICATED:
            _make_environment(job, by=by)
        emit("job.created", job, {"by": by, "kind": kind.name if kind else None, "skill": skill,
                                  "prompt": bool(prompt), "drive": drive, "title": title,
                                  "team": team.name if team else None, "driver": driver.label if driver else None,
                                  "environment": environment, "tools": tools})
    advance(job)
    return job


def _first_line(text: str) -> str:
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    return line if len(line) <= 80 else line[:79].rstrip() + "…"


# --- the plan ----------------------------------------------------------------------------------------------------------


def _size(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise JobRefused("size: a number or a short text")
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str) and len(value.strip()) <= SIZE_MAX:
        return value.strip()
    raise JobRefused(f"size: a number or a text of at most {SIZE_MAX} characters")


def _role(value, default: str = DEFAULT_ROLE) -> str:
    role = value or default
    if role not in AGENT_ROLES:
        raise JobRefused(f"role must be one of {', '.join(AGENT_ROLES)} (a team seat; the manager's is its own)")
    return role


def _node(raw, index: int, taken: set[str], role: str = DEFAULT_ROLE) -> dict:
    if not isinstance(raw, dict):
        raise JobRefused(f"node {index + 1}: an object {{id, title, size, brief, role}}")
    unknown = set(raw) - {"id", "title", "size", "brief", "role"}
    if unknown:
        raise JobRefused(f"node {index + 1}: unknown field(s) {', '.join(sorted(unknown))}")
    node_id = raw.get("id")
    node_id = str(node_id).strip() if node_id not in (None, "") else f"n{index + 1}"
    if not NODE_RE.match(node_id):
        raise JobRefused(f"node {index + 1}: id is up to 40 letters, digits, '.', '_' or '-'")
    if node_id in taken:
        raise JobRefused(f"node {node_id}: two nodes have this id")
    taken.add(node_id)
    return {"id": node_id, "title": _text(raw.get("title"), f"node {node_id}'s title", TITLE_MAX, required=True),
            "size": _size(raw.get("size")), "brief": _text(raw.get("brief"), f"node {node_id}'s brief", BRIEF_MAX,
                                                             required=True),
            "role": _role(raw.get("role"), role)}


def _nodes(value, role: str = DEFAULT_ROLE) -> list[dict]:
    if not isinstance(value, list) or not value:
        raise JobRefused("nodes: a non-empty list of {id, title, size, brief, role}")
    if len(value) > NODES_MAX:
        raise JobRefused(f"a plan has at most {NODES_MAX} nodes")
    taken: set[str] = set()
    return [_node(raw, i, taken, role) for i, raw in enumerate(value)]


def _lock(job: Job) -> Job:
    return Job.objects.select_for_update(of=("self",)).select_related("project").get(pk=job.pk)


def _set_state(job: Job, state: str, event: str, payload: dict, **fields) -> None:
    ending = state in ENDED_STATES and job.state not in ENDED_STATES
    job.state = state
    for key, value in fields.items():
        setattr(job, key, value)
    if state in ENDED_STATES and job.finished is None:
        job.finished = timezone.now()
    job.save()
    if ending:  # JSW-101: its environment released, once, as it ends
        release_environment(job, by=str(payload.get("by") or "job"))
    emit(f"job.{event}", job, {"state": state, **payload})


def propose(job: Job, nodes, *, by: str) -> Job:
    """The manager's plan (``jsw job plan JOB --propose FILE``): the plan card waits for the user."""
    plan = _nodes(nodes, job.agent_role)
    with transaction.atomic():
        job = _lock(job)
        if job.state != "planning":
            raise JobRefused(f"job {job.pk} is {job.state}: a plan is proposed while it plans", 409)
        _set_state(job, "plan_ready", "plan_proposed", {"by": by, "nodes": len(plan)}, plan_proposed=plan)
    return job


def _merged(nodes: list[dict], title: str) -> dict:
    sizes = [n["size"] for n in nodes]
    if all(isinstance(s, (int, float)) for s in sizes):
        size = sum(sizes)
    else:
        size = " + ".join(str(s) for s in sizes if s not in (None, "")) or None
    brief = "\n\n".join(f"## {n['title']}\n\n{n['brief']}" for n in nodes)
    return {"id": nodes[0]["id"], "title": title or " + ".join(n["title"] for n in nodes), "size": size,
            "brief": brief[:BRIEF_MAX], "role": nodes[0]["role"], "merged": [n["id"] for n in nodes]}


def apply_edits(proposed: list[dict], edits, role: str = DEFAULT_ROLE) -> tuple[list[dict], list[dict]]:
    """``(plan as run, the edits as recorded)``: the user's ``merge``, ``drop``, ``add`` and ``edit`` applied in order
    to the proposed plan, each checked. ``merge {nodes: [ids], title?}`` keeps the first's id; ``add {title, brief,
    role?, size?}`` gets ``a1``, ``a2``…; ``edit {node, title?, brief?, role?, size?}``."""
    if edits is None:
        edits = []
    if not isinstance(edits, list):
        raise JobRefused("edits: a list of {op: merge|drop|add|edit, …}")
    plan = [dict(n) for n in proposed]
    recorded = []
    added = 0
    for i, edit in enumerate(edits):
        if not isinstance(edit, dict) or edit.get("op") not in ("merge", "drop", "add", "edit"):
            raise JobRefused(f"edit {i + 1}: {{op: merge|drop|add|edit, …}}")
        op = edit["op"]
        ids = [n["id"] for n in plan]
        if op == "drop":
            node = edit.get("node")
            if node not in ids:
                raise JobRefused(f"edit {i + 1}: no node {node} to drop")
            plan = [n for n in plan if n["id"] != node]
            recorded.append({"op": "drop", "node": node})
        elif op == "merge":
            nodes = edit.get("nodes")
            if not isinstance(nodes, list) or len(nodes) < 2 or len(set(nodes)) != len(nodes):
                raise JobRefused(f"edit {i + 1}: merge names two nodes or more, once each")
            missing = [n for n in nodes if n not in ids]
            if missing:
                raise JobRefused(f"edit {i + 1}: no node {', '.join(map(str, missing))} to merge")
            title = _text(edit.get("title"), f"edit {i + 1}'s title", TITLE_MAX)
            chosen = [n for n in plan if n["id"] in nodes]
            chosen.sort(key=lambda n: nodes.index(n["id"]))
            merged = _merged(chosen, title)
            at = min(ids.index(n) for n in nodes)
            plan = [n for n in plan if n["id"] not in nodes]
            plan.insert(at, merged)
            recorded.append({"op": "merge", "nodes": nodes, "into": merged["id"], "title": merged["title"]})
        elif op == "add":
            added += 1
            node_id = f"a{added}"
            while node_id in ids:
                added += 1
                node_id = f"a{added}"
            node = {"id": node_id, "title": _text(edit.get("title"), f"edit {i + 1}'s title", TITLE_MAX, required=True),
                    "size": _size(edit.get("size")),
                    "brief": _text(edit.get("brief"), f"edit {i + 1}'s brief", BRIEF_MAX, required=True),
                    "role": _role(edit.get("role"), role), "added": True}
            plan.append(node)
            recorded.append({"op": "add", "node": node_id, "title": node["title"], "role": node["role"]})
        else:
            node_id = edit.get("node")
            if node_id not in ids:
                raise JobRefused(f"edit {i + 1}: no node {node_id} to edit")
            node = plan[ids.index(node_id)]
            changed = {}
            for key in ("title", "brief"):
                if key in edit:
                    limit = TITLE_MAX if key == "title" else BRIEF_MAX
                    node[key] = changed[key] = _text(edit[key], f"edit {i + 1}'s {key}", limit, required=True)
            if "role" in edit:
                node["role"] = changed["role"] = _role(edit["role"])
            if "size" in edit:
                node["size"] = changed["size"] = _size(edit["size"])
            if not changed:
                raise JobRefused(f"edit {i + 1}: edit changes title, brief, role or size")
            recorded.append({"op": "edit", "node": node_id, "fields": sorted(changed)})
    if not plan:
        raise JobRefused("the plan as run needs one node at least: drop fewer, or cancel the job")
    return plan, recorded


def run_plan(job: Job, edits, *, by: str) -> Job:
    """**Run** on the plan card (``jsw job plan JOB --run``): the plan as run is recorded with the edits that made it,
    and the job runs. Nothing runs before it."""
    with transaction.atomic():
        job = _lock(job)
        if job.state != "plan_ready":
            raise JobRefused(f"job {job.pk} is {job.state}: Run is the plan card's, once a plan is proposed", 409)
        plan, recorded = apply_edits(job.plan_proposed, edits, job.agent_role)
        now = timezone.now()
        _set_state(job, "running", "plan_run", {"by": by, "nodes": len(plan), "edits": recorded},
                   plan=plan, plan_edits=[{**e, "by": by, "at": now.isoformat()} for e in recorded],
                   plan_run_by=by[:40], plan_run_at=now)
    advance(job)
    return job


def revise_plan(job: Job, note, *, by: str) -> Job:
    """**Revise with a note**: the plan step again, with the user's note (a terminal job's conversation reads it from
    ``jsw job show``)."""
    note = _text(note, "note", NOTE_MAX, required=True)
    with transaction.atomic():
        job = _lock(job)
        if job.state != "plan_ready":
            raise JobRefused(f"job {job.pk} is {job.state}: a plan is revised from its card, once proposed", 409)
        notes = [*job.plan_notes, {"note": note, "by": by, "at": timezone.now().isoformat()}]
        _set_state(job, "planning", "plan_revise", {"by": by, "note": note}, plan_notes=notes)
    advance(job)
    return job


# --- agents ------------------------------------------------------------------------------------------------------------


def start_agent(job: Job, node_id, *, by: str, brief=None) -> Run:
    """``jsw job agent start JOB --node ID [--brief-file F]``: the node's agent, a run of its own. Refused for a node
    the plan as run doesn't hold, a job not in its run step, and a node whose agent is live or has ended done."""
    if brief is not None:
        brief = _text(brief, "brief", BRIEF_MAX, required=True)
    with transaction.atomic():
        job = _lock(job)
        if job.state != "running":
            raise JobRefused(f"job {job.pk} is {job.state}: agents start in its run step (once the plan is run)", 409)
        node = next((n for n in job.plan if n.get("id") == node_id), None)
        if node is None:
            held = ", ".join(n["id"] for n in job.plan)
            raise JobRefused(f"job {job.pk}'s plan as run holds no node {node_id} (its nodes: {held})", 409)
        mine = job.runs.filter(kind="agent", job_node=node_id).order_by("-pk").first()
        if mine is not None and (mine.status in RUN_LIVE or mine.status == "done"):
            raise JobRefused(f"node {node_id}'s agent is {mine.status} already (run {mine.pk})", 409)
        if brief is not None and brief != node["brief"]:
            node["brief"] = brief
            job.save(update_fields=["plan", "updated"])
        run = queue_job_run(job, "agent", node_id, by=by, note=node["brief"], role=node.get("role") or job.agent_role)
    return run


# --- the report --------------------------------------------------------------------------------------------------------


def _notes_roots(job: Job) -> list[Path]:
    roots = [Path(job.project.repo_path)]
    if job.cwd:
        roots.append(Path(job.cwd))
    return [(r / NOTES_DIR).resolve() for r in roots]


def hand_report(job: Job, path, text, *, by: str) -> Job:
    """``jsw job report JOB -`` (JSW-101): the report's text, kept by the app with the job. ``jsw job report JOB FILE``
    (a terminal job's conversation, which may write): the file stays where it is, in the project's notes folder; the
    job links it and the app keeps a copy. A terminal job is done with it; an app job once its report step's run ends."""
    if path is not None and not isinstance(path, str):
        raise JobRefused("path: the report's file, an absolute path, or none (its text alone)")
    path = (path or "").strip()
    if not isinstance(text, str) or not text.strip():
        raise JobRefused("text: the report's text (jsw reads it from the file)")
    if len(text) > REPORT_MAX:
        raise JobRefused(f"the report is longer than {REPORT_MAX} characters")
    if job.state not in ("running", "reporting"):  # again under the lock, below
        raise JobRefused(f"job {job.pk} is {job.state}: a report is handed once its agents ran", 409)
    found = root = None
    if path:
        found = Path(path).expanduser().resolve()
        roots = _notes_roots(job)
        root = next((r for r in roots if found == r or r in found.parents), None)
        if root is None:
            raise JobRefused(f"the report goes in the project's notes folder ({roots[0]}/), not {found}")
        if not found.is_file():
            raise JobRefused(f"no file at {found}")
    copy = data_dir(job) / "report.md"
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_text(text, encoding="utf-8")
    with transaction.atomic():
        job = _lock(job)
        if job.state not in ("running", "reporting"):
            raise JobRefused(f"job {job.pk} is {job.state}: a report is handed once its agents ran", 409)
        if job.runs.filter(kind="agent", status__in=RUN_LIVE).exists():
            raise JobRefused(f"job {job.pk} has agents still running: report once every one has ended", 409)
        job.report_path = str(found.relative_to(root.parent)) if found is not None else ""
        job.report_copy, job.report_at = str(copy), timezone.now()
        job.save()
        emit("job.report", job, {"by": by, "path": job.report_path or None, "chars": len(text)})
        if job.drive == "terminal":
            _set_state(job, "done", "done", {"by": by})
    advance(job)
    return job


# --- control -------------------------------------------------------------------------------------------------------------


def cancel(job: Job, *, by: str) -> Job:
    """Cancel the job and every live run of it."""
    from .setup_runs import RunRefused, cancel_run

    with transaction.atomic():
        job = _lock(job)
        if job.state in ENDED_STATES:
            raise JobRefused(f"job {job.pk} is {job.state}", 409)
        _set_state(job, "cancelled", "cancelled", {"by": by})
    for run in job.runs.filter(status__in=RUN_LIVE):
        try:
            cancel_run(run, by=by)
        except RunRefused:
            pass
    return job


def take_over_refusal(job: Job, now=None) -> str:
    """Why the app can't take a terminal job over now ("" when it can): its conversation must have gone quiet."""
    if job.drive != "terminal":
        return f"job {job.pk} is driven by the app already"
    if job.state not in LIVE_STATES and job.state != "stopped":
        return f"job {job.pk} is {job.state}"
    if not job.session_id:
        return f"job {job.pk} has no conversation to resume"
    now = now or timezone.now()
    driver = job.driver
    if driver is not None:
        from .agents import is_live

        if is_live(driver, now) and driver.last_call_at and now - driver.last_call_at < TAKE_OVER_QUIET:
            minutes = int(TAKE_OVER_QUIET.total_seconds() // 60)
            return (f"its conversation ({driver.label}) called the app in the last {minutes} min: take over once it "
                    "has ended")
    return ""


def take_over(job: Job, *, by: str) -> Job:
    """The app drives a terminal job on: ``continue``, resuming its conversation's session where it ran."""
    with transaction.atomic():
        job = _lock(job)
        if reason := take_over_refusal(job):
            raise JobRefused(reason, 409)
        job.drive = "continue"
        job.save(update_fields=["drive", "updated"])
        emit("job.taken_over", job, {"by": by, "state": job.state, "session_id": job.session_id})
    advance(job)
    return job


def retry(job: Job, *, by: str) -> Job:
    """A stopped job carries on: the run that stopped it, its step's or its node's, queued again (fresh)."""
    with transaction.atomic():
        job = _lock(job)
        if job.state != "stopped":
            raise JobRefused(f"job {job.pk} is {job.state}: only a stopped job is retried", 409)
        stopped = job.stop_run
        state = job.stopped_from or "planning"
        _set_state(job, state, "retried", {"by": by, "run": stopped.pk if stopped else None},
                   stop_reason="", stopped_from="", stop_run=None)
        if environment_wait(job):  # its environment couldn't be made: made again (JSW-101), its runs wait for it
            if job.env is None or job.env.retired:
                raise JobRefused(f"job {job.pk}'s environment is {job.env.state if job.env else 'gone'}: start a new "
                                 "job", 409)
            _make_environment(job, by=by)
            stopped = None
        if stopped is not None and not (job.drive == "terminal" and stopped.kind == "manager"):
            # Fresh: a manager step's prompt made again from the job; an agent's, its node's brief.
            node = next((n for n in job.plan if n.get("id") == stopped.job_node), None)
            note = ((node or {}).get("brief") or stopped.note) if stopped.kind == "agent" else ""
            queue_job_run(job, stopped.kind, stopped.job_node, by=by, note=note, role=stopped.role, retry=True)
    advance(job)
    return job


# --- queueing a job's run ------------------------------------------------------------------------------------------------


def manager_note(job: Job, step: str, *, first: bool) -> str:
    """A manager step's prompt: the skill's invocation (a fresh run per step, or the conversation's first; a prompt
    job's instruction, or a followed skill's path, in its place), the job's frame and the step's text. Recorded on the
    run as its note."""
    fmt = {"id": job.pk, "jsw": jsw_path(), "notes": NOTES_DIR, "role": job.agent_role, "where": where(job)}
    text = STEP_TEXT[step].format(**fmt)
    if step == "plan" and job.plan_notes:
        notes = "\n".join(f"- {n['note']} ({n['by']})" for n in job.plan_notes)
        revise = REVISE_TEXT.format(revise_notes=notes, **fmt)
        text = text + "\n\n" + revise if first else revise
    frame = JOB_FRAME.format(id=job.pk, project=job.project.slug, title=f": {job.title}" if job.title else "",
                             step=step, jsw=jsw_path(), where=where(job))
    return f"{_invocation(job) if first else ''}{frame}{text}"


def _invocation(job: Job) -> str:
    if job.prompt:
        return PROMPT_TEXT.format(by=job.by, prompt=job.prompt)
    if os.path.isabs(job.skill):
        return FOLLOW_TEXT.format(path=job.skill, args=f" with: {job.args}" if job.args else "")
    return f"/{job.skill} {job.args}".strip() + "\n\n"


AGENT_MAY = {
    "": "Read and search; you have no shell and no writing tool, so never edit, write, commit or push.",
    "shell": "Read, search and run read-only commands (any other command reaches the user as a permission card); you "
             "have no writing tool, so never edit, write, commit or push.",
    "write": "You may read, write, edit and run commands here: it is the job's own environment, never the main "
             "checkout. Never push.",
}


def agent_prompt(run: Run) -> str:
    job = run.job
    node = next((n for n in job.plan if n.get("id") == run.job_node), {"title": run.job_node})
    boxes = set(job.tools or []) if job.environment in DEDICATED else set()
    may = AGENT_MAY["write" if "write" in boxes else "shell" if "shell" in boxes else ""]
    if "web" in boxes:
        may += " You may search and fetch from the web."
    return AGENT_PROMPT.format(id=job.pk, project=job.project.slug, node=run.job_node, title=node.get("title", ""),
                               brief=run.note, where=where(job), may=may)


def queue_job_run(job: Job, kind: str, node: str, *, by: str, note: str = "", role: str = "", revises: Run | None = None,
                  not_before=None, limit_resume: bool = False, lost_resume: bool = False, retry: bool = False,
                  now: bool = False) -> Run:
    """A job's run, queued: a manager step (``kind`` manager, ``node`` its step) or a node's agent, in the job's
    environment with its tools (``run_tools``). It takes no checkout lock. A resume (``revises``) keeps its run's
    profile and session; a new one waits for a usage limit's reset still ahead (``limit_hold``). ``now``: queued by
    "Resume now" (JSW-65), its event says so. Called inside the job's lock."""
    from . import profiles
    from .setup_runs import event

    if kind not in KINDS:
        raise JobRefused(f"kind must be one of {', '.join(KINDS)}")
    project = job.project
    # Where it works (JSW-101): a taken-over terminal job's manager where that conversation ran; else the job's
    # environment (the main checkout: "", the project's repo_path).
    if kind == "manager" and job.cwd and job.drive != "terminal":
        checkout = job.cwd
    elif job.environment in DEDICATED and job.env_id:
        checkout = job.env.worktree_path
    else:
        checkout = ""
    if revises is None and not_before is None and (hold := limit_hold()) is not None:
        not_before = hold[0]
    if revises is None and kind == "manager" and not note:
        first = job.drive == "fresh" or not job.session_id
        note = manager_note(job, node, first=first)
    seat = job.manager_seat if kind == "manager" else (role or job.agent_role)
    chosen, model, effort, team = profiles.resolve(project, kind, revises=revises, role=seat, team=job.team)
    allowed, disallowed = run_tools(job, kind, project)
    run = Run.objects.create(
        project=project, kind=kind, requested_by=by[:40], note=note, revises=revises, checkout_path=checkout,
        profile=chosen, model=model, effort=effort, team=team, allowed_tools=allowed, disallowed_tools=disallowed,
        not_before=not_before,
        limit_resume=limit_resume, lost_resume=lost_resume, job=job, job_node=node,
        role=seat)
    emit(event(run, "queued"), run, {"kind": kind, "by": by, "revises": revises.pk if revises else None, "key": "",
                                     "profile": chosen.name if chosen else None, "team": team or None,
                                     "job": job.pk, "node": node,
                                     **({"not_before": not_before.isoformat()} if not_before else {}),
                                     **({"resume": True} if limit_resume else {}),
                                     **({"lost_resume": True} if lost_resume else {}),
                                     **({"retry": True} if retry else {}),
                                     **({"now": True} if now else {})})
    return run


# --- the step mover -----------------------------------------------------------------------------------------------------


def _latest(runs: list[Run]) -> dict[tuple[str, str], Run]:
    latest: dict[tuple[str, str], Run] = {}
    for run in runs:
        latest[(run.kind, run.job_node)] = run
    return latest


def _what(run: Run) -> str:
    return f"the {run.job_node} step (run {run.pk})" if run.kind == "manager" else f"node {run.job_node}'s agent (run {run.pk})"


def _stop(job: Job, run: Run | None, reason: str) -> None:
    _set_state(job, "stopped", "stopped", {"reason": reason, "run": run.pk if run else None, "from": job.state},
               stop_reason=reason[:2000], stopped_from=job.state, stop_run=run)


def _resume(job: Job, run: Run, now) -> str:
    """Resume ``run`` for a mechanical stop: ``""`` when it did (or nothing was due), else why the node stops."""
    from . import liveness
    from .setup_runs import resumable

    if run.outcome == "limit_stopped":
        if not resumable(run):
            return f"{_what(run)} stopped on the usage limit and can't be resumed: {run.reply_closed or 'no session'}"
        # Not before the reset, while the window is closed: the user's word (JSW-65) or a later run may have opened it.
        ahead = run.limit_resets_at if run.limit_resets_at and run.limit_resets_at > now else None
        not_before = ahead if ahead and limit_hold(now) is not None else None
        from .setup_runs import RESUME_NOTE
        from datetime import timezone as dt_timezone

        at = (run.finished or now).astimezone(dt_timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        queue_job_run(job, run.kind, run.job_node, by="job", note=RESUME_NOTE.format(at=at), revises=run,
                      not_before=not_before, limit_resume=True, role=run.role)
        return ""
    if liveness.was_lost(run):
        if run.lost_resume:
            return f"{_what(run)} was lost again after its resume: {run.error}"
        at = (run.finished or now).strftime("%Y-%m-%d %H:%M UTC")
        if run.session_id:
            queue_job_run(job, run.kind, run.job_node, by="job", note=LOST_NOTE.format(at=at), revises=run,
                          lost_resume=True, role=run.role)
        else:  # lost before it started: queued again as it was
            queue_job_run(job, run.kind, run.job_node, by="job", note=run.note, lost_resume=True, role=run.role)
        return ""
    return "not mechanical"


def advance(job: Job) -> Job:
    """The step mover: read the job's recorded state and queue what is due (the module's tables). An instance leaves a
    job as it is (its copy of the main database holds the main app's jobs, JSW-126)."""
    from . import instance_guard

    if instance_guard.is_instance():
        return job
    try:
        with transaction.atomic():
            job = _lock(job)
            if job.state not in LIVE_STATES:
                return job
            _advance(job)
    except JobRefused:
        log.exception("job %s: advance", job.pk)
    return job


def _advance(job: Job) -> None:
    now = timezone.now()
    # 0. A dedicated environment first (JSW-101): nothing is queued until it is made; one that couldn't be stops the job.
    wait = environment_wait(job)
    if wait is not None:
        if wait:
            _stop(job, None, wait)
        return
    runs = list(job.runs.order_by("pk"))
    latest = _latest(runs)
    app = job.drive != "terminal"
    # 1. Each node's and step's latest run that ended: resumed (a mechanical stop), or the job stops (its work's own).
    for run in latest.values():
        if run.status in RUN_LIVE or run.status == "done":
            continue
        if run.status == "cancelled":
            return _stop(job, run, f"{_what(run)} was cancelled ({run.error or 'by the user'})")
        why = _resume(job, run, now)
        if why == "not mechanical":
            return _stop(job, run, f"{_what(run)} failed: {(run.error or 'no reason given')[:500]}")
        if why:
            return _stop(job, run, why)
    runs = list(job.runs.order_by("pk"))
    latest = _latest(runs)
    managers_live = any(r.kind == "manager" and r.status in RUN_LIVE for r in runs)
    agents = [r for r in runs if r.kind == "agent"]
    # 2. The steps.
    if job.state == "planning":
        if not app:
            return
        plan_run = latest.get(("manager", "plan"))
        noted = datetime.fromisoformat(job.plan_notes[-1]["at"]) if job.plan_notes else None
        due = plan_run is None or (noted is not None and plan_run.created < noted)
        if due and not managers_live:
            queue_job_run(job, "manager", "plan", by="job")
        elif plan_run is not None and plan_run.status == "done" and not due:
            _stop(job, plan_run, f"{_what(plan_run)} ended without proposing a plan (jsw job plan --propose)")
        return
    if job.state == "running":
        start_run = latest.get(("manager", "start"))
        if app and start_run is None and not managers_live:
            queue_job_run(job, "manager", "start", by="job")
            return
        if app and start_run is not None and start_run.status in RUN_LIVE:
            return
        ended = {n["id"]: latest.get(("agent", n["id"])) for n in job.plan}
        if all(r is not None and r.status == "done" for r in ended.values()):
            _set_state(job, "reporting", "reporting", {"agents": len(agents)})
            if app:
                queue_job_run(job, "manager", "report", by="job")
            return
        if app and start_run is not None and start_run.status == "done":
            missing = [node for node, r in ended.items() if r is None]
            if missing:
                _stop(job, start_run, f"{_what(start_run)} ended without starting node(s) {', '.join(missing)}")
        return
    if job.state == "reporting":
        report_run = latest.get(("manager", "report"))
        if job.report_copy and not managers_live:
            _set_state(job, "done", "done", {"by": "job"})
            return
        if not app:
            return
        if report_run is None and not managers_live:
            queue_job_run(job, "manager", "report", by="job")
        elif report_run is not None and report_run.status == "done":
            _stop(job, report_run, f"{_what(report_run)} ended without a report (jsw job report)")


def advance_project(project: Project) -> list[int]:
    """Every live job of the project moved on (the liveness sweep's minute)."""
    moved = []
    for job in project.jobs.filter(state__in=LIVE_STATES):
        before = (job.state, job.runs.count())
        job = advance(job)
        job.refresh_from_db()
        if (job.state, job.runs.count()) != before:
            moved.append(job.pk)
    return moved


def run_ended(run: Run) -> None:
    """A job's run ended (its worker, a cancel, liveness): the job moves on. Best effort: the run's end is kept."""
    if not run.job_id:
        return
    try:
        advance(run.job)
    except Exception:  # noqa: BLE001 - the run's end is kept; the sweep tries again
        log.exception("job %s after run %s", run.job_id, run.pk)


def claim_session(run: Run) -> tuple[str, bool]:
    """``(session id, resume)`` a job's run starts on, at its claim: a resume's (``revises``) its run's session; a
    ``continue`` job's manager the job's conversation (a taken-over terminal job's, or its first step's, recorded on
    the job here); else a new one."""
    import uuid

    if run.revises_id:
        return run.revises.session_id, True
    job = run.job
    if run.kind == "manager" and job.drive == "continue":
        if job.session_id:
            return job.session_id, True
        session = str(uuid.uuid4())
        Job.objects.filter(pk=job.pk, session_id="").update(session_id=session)
        return session, False
    return str(uuid.uuid4()), False
