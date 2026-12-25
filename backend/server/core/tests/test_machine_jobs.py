"""Jobs version 2 (``core.machine_jobs``): the web research machine's paths with fake agents, its cards, events that come
together, twice or late, answers of the wrong shape, and jobs that can't go on. Crashes: test_machine_job_crashes.py."""

import shutil
import threading
from pathlib import Path as File

import pytest
from django.conf import settings as live_settings
from django.db import connection

from core import instance_guard, job_blocks, liveness, machine_jobs, xstate_script
from core.job_blocks import End
from core.machine_jobs import JobRefused
from core.models import Event, Job, JobAttempt, JobBlock, JobMachine, JobStep, JobTask, MachineJob, Project, Run, RunAsk
from core.tests.job_paths import EDITED, GAP, PATHS
from core.tests.job_world import QUESTIONS, Path, World, finding, remembering, states

ASK = remembering(xstate_script._ask)
MACHINES = File(live_settings.JSW_MACHINES_ROOT)

# A small machine for what web research can't show: an event from outside that moves it to another state with a block of
# the same name, a guard that throws.
SMALL = """
import { assign, setup } from "xstate";
import { agent } from "./blocks";
const it = (task: string) => ({ id: "it", src: "agent" as const, input: { role: "worker", runs: { model: "haiku", effort: "low", tools: [] }, task } });
export const machine = setup({
  types: { context: {} as { got: unknown[] } },
  actors: { agent },
  actions: { keep: assign({ got: ({ context, event }) => [...context.got, (event as { output?: unknown }).output] }) },
  guards: { broken: () => { throw new Error("this guard is broken"); } },
}).createMachine({
  id: "small", context: { got: [] }, initial: "first",
  meta: { input: { type: "object", properties: {} } },
  states: {
    first: { invoke: { ...it("one"), onDone: { target: "second", actions: "keep" }, onError: "second" }, on: { "EVENTS.EXTERNAL.SKIP": "second", "EVENTS.EXTERNAL.BREAK": { guard: "broken", target: "end" } } },
    second: { invoke: { ...it("two"), onDone: { target: "end", actions: "keep" } } },
    end: { type: "final" },
  },
  output: ({ context }) => context.got,
});
"""
SMALL_FILES = {
    "main.ts": SMALL,
    "blocks.ts": 'import { fromPromise } from "xstate";\nexport const agent = fromPromise<unknown, unknown>(async () => null);\n',
    "answers.ts": 'export const answers = { worker: { type: "object", required: ["said"], properties: { said: { type: "string" } } } };\n',
}


@pytest.fixture(autouse=True)
def asked_once(monkeypatch):
    monkeypatch.setattr(xstate_script, "_ask", ASK)


@pytest.fixture
def project(db) -> Project:
    return Project.objects.create(slug="app", name="App", repo_path="/nowhere")


@pytest.fixture
def world(monkeypatch):
    def of(path: Path | None = None) -> World:
        made = World(path or Path())
        monkeypatch.setattr(job_blocks, "AGENTS", made)
        return made

    return of


@pytest.fixture
def machines(tmp_path, settings) -> File:
    """A machines folder of the test's own: web research, and the small one."""
    root = tmp_path / "machines"
    shutil.copytree(MACHINES / "web-research", root / "web-research")
    (root / "small").mkdir()
    for name, text in SMALL_FILES.items():
        (root / "small" / name).write_text(text)
    settings.JSW_MACHINES_ROOT = root
    return root


def going(job: MachineJob) -> JobBlock:
    return job.blocks.get(status="working")


def attempt_of(job: MachineJob, position: int = 0) -> JobAttempt:
    return JobAttempt.objects.get(task__block=going(job), task__position=position, status="working")


# --- the paths ----------------------------------------------------------------------------------------------------------

P, Q, S, C, W, R, N = "planning planReady searching checking writing reportReady needsYou".split()
WENT = {
    "straight": [P, Q, S, C, W, R, "done"],
    "plan-changed": [P, Q, P, Q, S, C, W, R, "done"],
    "questions-edited": [P, Q, S, C, W, R, "done"],
    "report-changed": [P, Q, S, C, W, R, W, R, "done"],
    "gap-and-a-round": [P, Q, S, C, S, C, W, R, "done"],
    "gap-and-no-round": [P, Q, S, C, W, R, "done"],
    "one-researcher-failed": [P, Q, S, C, W, R, "done"],
    "nothing-found": [P, Q, S, N, S, C, W, R, "done"],
    "planner-failed": [P, N, P, Q, S, C, W, R, "done"],
    "checker-failed": [P, Q, S, C, N, C, W, R, "done"],
    "writer-failed": [P, Q, S, C, W, N, W, R, "done"],
    "wrong-shape-once": [P, Q, S, C, W, R, "done"],
    "wrong-shape-twice": [P, N, P, Q, S, C, W, R, "done"],
    "no-answer-at-all": [P, Q, S, C, W, N, W, R, "done"],
    **{f"cancelled-{state}": [P, Q, S, C, W, R][:i + 1] + ["cancelled"] for i, state in enumerate([P, Q, S, C, W, R])},
    "cancelled-needsYou": [P, N, "cancelled"],
}


@pytest.mark.parametrize("name", PATHS)
def test_each_path_goes_through_its_states(name, project, world):
    job = world(PATHS[name]).play(project)
    assert states(job) == WENT[name]
    assert (job.status, job.at) == ("ended", WENT[name][-1]) and job.finished
    assert not job.steps.filter(outcome="waiting").exists() and not job.blocks.filter(status__in=JobBlock.LIVE).exists()
    assert list(job.steps.values_list("number", flat=True)) == list(range(1, job.steps_taken + 1))
    # Version 1 and the runs know nothing of it.
    assert not (Job.objects.exists() or Run.objects.exists() or RunAsk.objects.exists())


def tasks_at(job: MachineJob, state: str, nth: int = 1) -> list[JobTask]:
    return list(job.blocks.filter(at=state)[nth - 1].tasks.all())


@pytest.mark.django_db
def test_the_straight_path_gives_each_agent_its_task_and_ends_with_the_report(project, world):
    job = world().play(project)
    [planner] = tasks_at(job, P)
    assert (planner.role, planner.model, planner.effort, planner.tools) == ("planner", "opus", "high", [])
    assert planner.task["topic"] == job.input["topic"] == "Tools for drawing state machines in the browser"
    researchers = tasks_at(job, S)
    assert [(t.task_id, t.model, t.tools, t.task) for t in researchers] == [(q["id"], "sonnet", ["web"], q) for q in QUESTIONS]
    assert job.output == {"report": "# Report 1", "openGaps": [], "findings": [finding("q1"), finding("q2")]}
    card = job.blocks.get(at=Q)
    assert card.input == {"title": "Research these questions?", "show": QUESTIONS, "answers": ["approve", "change"]}
    assert (card.answer, card.by, card.status) == ({"answer": "approve"}, "s", "taken")
    kinds = [e.type for e in Event.objects.order_by("pk")]
    assert kinds[0] == "machine_job.created" and kinds[-1] == "machine_job.ended"
    assert kinds.count("machine_job.moved") == job.steps_taken and kinds.count("machine_task.ended") == 5
    assert set(Event.objects.values_list("project", flat=True)) == {project.pk}


@pytest.mark.django_db
def test_what_the_person_says_reaches_the_agents(project, world):
    job = world(PATHS["plan-changed"]).play(project)
    assert tasks_at(job, P, 2)[0].task == {"topic": job.input["topic"], "before": QUESTIONS, "note": "Leave out the paid tools"}
    other = Project.objects.create(slug="b", name="B", repo_path="/b")
    job = world(PATHS["questions-edited"]).play(other)
    assert [t.task for t in tasks_at(job, S)] == EDITED


@pytest.mark.django_db
def test_gaps_are_searched_again_while_a_round_is_left_then_listed(project, world):
    job = world(PATHS["gap-and-a-round"]).play(project)
    assert [(t.task_id, t.task["text"]) for t in tasks_at(job, S, 2)] == [("gap1-1", GAP["question"])]
    other = Project.objects.create(slug="b", name="B", repo_path="/b")
    assert world(PATHS["gap-and-no-round"]).play(other).output["openGaps"] == [GAP]
    third = Project.objects.create(slug="c", name="C", repo_path="/c")
    job = world(PATHS["one-researcher-failed"]).play(third)
    assert job.output["openGaps"] == [{"question": QUESTIONS[1]["text"], "why": "researcher: the page didn't open"}]
    assert job.blocks.get(at=S).answer == [{"taskId": "q1", "ok": True, "data": {"findings": [finding("q1")]}},
                                           {"taskId": "q2", "ok": False, "reason": "researcher: the page didn't open"}]


@pytest.mark.django_db
def test_a_cancelled_jobs_agents_are_told_to_stop(project, world):
    w = world(PATHS["cancelled-searching"])
    job = w.play(project)
    left = JobAttempt.objects.filter(task__block__job=job, status="left")
    assert left.count() == 2 and sorted(w.stopped) == sorted(left.values_list("pk", flat=True))
    assert not left.filter(stopped_at=None).exists()
    assert [t.status for t in tasks_at(job, S)] == ["left", "left"]


# --- an answer's shape --------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_wrong_shape_is_told_once_and_answered_again(project, world):
    job = world(PATHS["wrong-shape-once"]).play(project)
    task = tasks_at(job, S)[0]
    first, second = task.attempts.all()
    assert (first.status, second.status, task.status) == ("failed", "done", "done")
    assert "the answer.findings[0].url doesn't match ^https?://" in second.told and "Answer again" in second.told
    assert task.answer == {"findings": [finding("q1")]}
    assert tasks_at(job, S)[1].attempts.count() == 1


@pytest.mark.django_db
def test_wrong_twice_or_no_answer_twice_fails_the_task(project, world):
    job = world(PATHS["wrong-shape-twice"]).play(project)
    task = tasks_at(job, P)[0]
    assert [a.error for a in task.attempts.all()] == ["the answer.questions has 0 items, and needs at least 1",
                                                      "the answer must be an object"]
    assert (task.status, task.error) == ("failed", "planner: the answer must be an object (asked 2 times)")
    assert job.blocks.get(at=N).input["title"] == f"Stopped at planning: {task.error}"
    other = Project.objects.create(slug="b", name="B", repo_path="/b")
    job = world(PATHS["no-answer-at-all"]).play(other)
    assert tasks_at(job, W)[0].error == "writer: there was no answer in the shape asked for (asked 2 times)"


NAN, INF = float("nan"), float("inf")


@pytest.mark.django_db
@pytest.mark.parametrize(("extra", "named", "kept"), [({"score": NAN}, "score is NaN", {"score": "NaN"}),
                                                      ({"of": [1, INF]}, "of[1] is Infinity", {"of": [1, "Infinity"]})])
def test_an_answer_with_a_number_json_does_not_have_is_a_wrong_shape(extra, named, kept, project, world, machines):
    """The small machine's answer may have other fields, so only the number is wrong. Such an answer can't be saved as it
    came, so the job used to stay ``running``, the same error at each sweep."""
    w = world(Path({("first", 1, 0, 1): End({"said": "x", **extra}), ("first", 1, 0, 2): End({"said": "x", **extra}),
                    ("second", 1, 0, 1): End({"said": "x", **extra})}))
    job = machine_jobs.start_job(project, "small", by="s")
    w.ends[attempt_of(job).pk] = End({"said": "x", **extra})  # it ended while the app was down: the sweep hears it
    assert machine_jobs.advance_project(project) == []
    first, second = job.blocks.get(at="first").tasks.get().attempts.all()
    assert (first.status, first.answer, second.status) == ("failed", {"said": "x", **kept}, "working")
    assert f"the answer.{named}, and JSON has no such number" in second.told and "Answer again" in second.told
    w.work(second)
    task = job.blocks.get(at="first").tasks.get()
    assert (task.status, task.answer, task.attempts.count()) == ("failed", None, 2)
    assert task.error == f"worker: the answer.{named}, and JSON has no such number (asked 2 times)"
    job.refresh_from_db()
    assert (job.status, job.at) == ("running", "second")
    # Told once, it may answer well.
    w.work(attempt_of(job))
    w.work(attempt_of(job))
    job.refresh_from_db()
    assert (job.status, job.at, job.output) == ("ended", "end", [{"said": "done"}])


def nested(deep: int) -> list:
    value: list = []
    for _ in range(deep - 1):
        value = [value]
    return value


@pytest.mark.django_db
@pytest.mark.parametrize("deep", [101, 1_000, 50_000])
def test_an_answer_nested_too_deep_is_a_wrong_shape(deep, project, world, machines):
    """Item 1016: looking into it raised ``RecursionError``, and the job stayed ``running``, the same error each sweep."""
    w = world()
    job = machine_jobs.start_job(project, "small", by="s")
    w.ends[attempt_of(job).pk] = End({"said": "x", "more": nested(deep)})
    machine_jobs.advance_project(project)
    first, second = job.blocks.get(at="first").tasks.get().attempts.all()
    assert (first.status, first.answer, second.status) == ("failed", None, "working")
    assert "the answer is nested more than 100 deep" in second.told
    machine_jobs.agent_ended(second, End({"said": "x", "more": nested(deep)}))
    job.refresh_from_db()
    assert (job.status, job.at) == ("running", "second")


@pytest.mark.django_db
def test_nothing_nested_too_deep_comes_in_from_outside(project, world, machines):
    world()
    with pytest.raises(JobRefused, match="^the input is nested more than 100 deep$"):
        machine_jobs.start_job(project, "small", {"much": nested(1_000)}, by="s")
    job = machine_jobs.start_job(project, "small", by="s")
    with pytest.raises(JobRefused, match="^the event is nested more than 100 deep$"):
        machine_jobs.send(job, "EVENTS.EXTERNAL.SKIP", {"n": nested(1_000)}, by="s")
    job = machine_jobs.send(job, "EVENTS.EXTERNAL.SKIP", {"n": nested(90)}, by="s")
    assert (job.at, job.steps.get(type="EVENTS.EXTERNAL.SKIP").payload) == ("second", {"n": nested(90)})


@pytest.mark.django_db
@pytest.mark.parametrize("payload", [[], ["x"], "text", "", 0, 7, False, True])
def test_an_events_payload_is_an_object_or_refused(payload, project, world):
    """Item 1017: such a step could never be taken, so its job stuck, and stuck again at each retry."""
    world()
    job = machine_jobs.start_job(project, "web-research", by="s")
    with pytest.raises(JobRefused, match="^what is sent with an event must be an object$") as refused:
        machine_jobs.send(job, "EVENTS.EXTERNAL.RETRY", payload, by="s")
    job.refresh_from_db()
    assert (refused.value.status, job.steps.count(), job.status) == (400, 1, "running")


@pytest.mark.django_db
def test_no_value_from_outside_brings_a_number_json_does_not_have(project, world, machines):
    """A job's input, an event's payload, a card's data: refused with the reason, and nothing is saved."""
    world()
    with pytest.raises(JobRefused, match="^the input.much is NaN, and JSON has no such number$") as refused:
        machine_jobs.start_job(project, "small", {"much": NAN}, by="s")
    assert refused.value.status == 400 and not MachineJob.objects.exists()
    small = machines / "small"
    main = small / "main.ts"
    main.write_text(main.read_text().replace("import { agent }", "import { agent, askUser }")
                    .replace("actors: { agent }", "actors: { agent, askUser }")
                    .replace('invoke: { ...it("two")', 'invoke: { id: "card", src: "askUser", input: { title: "Go on?", answers: ["yes"] }'))
    (small / "blocks.ts").write_text(SMALL_FILES["blocks.ts"] + SMALL_FILES["blocks.ts"].splitlines()[1].replace("agent", "askUser"))
    (small / "answers.ts").write_text(SMALL_FILES["answers.ts"] + 'export const cards = { second: { type: "object" } };\n')
    job = machine_jobs.start_job(project, "small", by="s")
    with pytest.raises(JobRefused, match=r"^the event.n\[0\] is -Infinity, and JSON has no such number$") as refused:
        machine_jobs.send(job, "EVENTS.EXTERNAL.SKIP", {"n": [-INF]}, by="s")
    assert refused.value.status == 400 and job.steps.count() == 1
    job = machine_jobs.send(job, "EVENTS.EXTERNAL.SKIP", {"n": [1]}, by="s")
    card = going(job)
    with pytest.raises(JobRefused, match="^the data.price is Infinity, and JSON has no such number$"):
        machine_jobs.answer_card(card, "yes", data={"price": INF}, by="s")
    assert going(job) == card
    job = machine_jobs.answer_card(card, "yes", data={"price": 2.5}, by="s")
    assert (job.at, job.output) == ("end", [{"answer": "yes", "data": {"price": 2.5}}])


@pytest.mark.django_db
def test_a_machine_that_makes_a_number_json_does_not_have_sticks_its_job(project, world, machines):
    world()
    main = machines / "small" / "main.ts"
    main.write_text(main.read_text().replace("(event as { output?: unknown }).output]", "0 / 0]"))
    job = machine_jobs.start_job(project, "small", by="s")
    job = machine_jobs.agent_ended(attempt_of(job), End({"said": "x"}))
    assert (job.status, job.at, job.steps_taken) == ("stuck", "first", 1)
    assert "context.got[0] can't be saved: NaN isn't plain data" in job.error


@pytest.mark.django_db
def test_an_agent_that_failed_is_not_asked_again_by_itself(project, world):
    job = world(PATHS["writer-failed"]).play(project)
    assert tasks_at(job, W)[0].attempts.count() == 1 and tasks_at(job, W, 2)[0].status == "done"


@pytest.mark.django_db
def test_an_answer_postgres_cannot_hold_is_cleaned(project, world):
    path = Path({(W, 1, 0, 1): End({"report": "a\0b \ud800"})})
    assert world(path).play(project).output["report"] == "a\ufffdb ?"


@pytest.mark.django_db
def test_two_questions_with_one_id_are_two_tasks(project, world):
    twins = End({"questions": [{"id": "q1", "text": "a"}, {"id": "q1", "text": "b"}]})
    job = world(Path({(P, 1, 0, 1): twins})).play(project)
    assert [t.task["text"] for t in tasks_at(job, S)] == ["a", "b"] and job.at == "done"


# --- twice, late, together ----------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_an_end_that_comes_twice_counts_once(project, world):
    world()
    job = machine_jobs.start_job(project, "web-research", by="s")
    attempt = attempt_of(job)
    job = machine_jobs.agent_ended(attempt, End({"questions": QUESTIONS}))
    again = machine_jobs.agent_ended(attempt, End({"questions": EDITED}))
    assert (again.at, again.steps_taken) == (job.at, job.steps_taken) == (Q, 2)
    assert again.state["context"]["questions"] == QUESTIONS


@pytest.mark.django_db
def test_a_card_is_answered_once_and_only_as_it_offers(project, world):
    w = world()
    job = machine_jobs.start_job(project, "web-research", by="s")
    w.work(attempt_of(job))
    card = going(job)
    for given, why in (({"chosen": "maybe"}, "the answers are approve, change"),
                       ({"chosen": "approve", "data": "q1"}, "the data must be an array"),
                       ({"chosen": "approve", "data": []}, "needs at least 1"),
                       ({"chosen": "approve", "data": [{"id": "q1"}]}, r"the data\[0\].text is missing"),
                       ({"chosen": "change", "note": 3}, "must be a text")):
        with pytest.raises(JobRefused, match=why):
            machine_jobs.answer_card(card, **given, by="s")
    assert going(job) == card
    machine_jobs.answer_card(card, "approve", by="ann")
    with pytest.raises(JobRefused, match="answered already: approve, by ann"):
        machine_jobs.answer_card(card, "change", by="bob")
    with pytest.raises(JobRefused, match="is no card"):
        machine_jobs.answer_card(going(job), "approve", by="s")
    machine_jobs.agent_ended(attempt_of(job, 0), End(error="x"))
    machine_jobs.agent_ended(attempt_of(job, 1), End(error="x"))
    card = going(job)
    with pytest.raises(JobRefused, match="takes no data"):
        machine_jobs.answer_card(card, "retry", data=EDITED, by="s")
    machine_jobs.cancel(job, by="s")
    with pytest.raises(JobRefused, match="closed"):
        machine_jobs.answer_card(card, "retry", by="s")
    with pytest.raises(JobRefused, match="is ended|has ended"):
        machine_jobs.cancel(job, by="s")


@pytest.mark.django_db
def test_a_late_end_is_never_taken_for_the_block_that_has_its_name_now(project, world, machines, monkeypatch):
    """Both states of the small machine call their block ``it``."""
    world()
    job = machine_jobs.start_job(project, "small", by="s")
    first = attempt_of(job)
    # The agent's end comes after the job left the state: nobody waits for it.
    job = machine_jobs.send(job, "EVENTS.EXTERNAL.SKIP", by="s")
    assert (job.at, going(job).name) == ("second", "it")
    job = machine_jobs.agent_ended(first, End({"said": "late"}))
    assert (job.at, job.steps_taken) == ("second", 2)
    # Both are saved before either is taken: the skip first, then the end of the block it leaves.
    other = Project.objects.create(slug="b", name="B", repo_path="/b")
    job = machine_jobs.start_job(other, "small", by="s")
    first = attempt_of(job)
    with monkeypatch.context() as held:
        held.setattr(machine_jobs, "advance", lambda job: job)
        machine_jobs.send(job, "EVENTS.EXTERNAL.SKIP", by="s")
        machine_jobs.agent_ended(first, End({"said": "late"}))
    job = machine_jobs.advance(job)
    late = job.steps.get(outcome="late")
    assert (job.at, late.number, late.why, late.type) == ("second", 3, "the job had left first", "xstate.done.actor.it")
    job = machine_jobs.agent_ended(attempt_of(job), End({"said": "mine"}))
    assert (job.at, job.output) == ("end", [{"said": "mine"}])


@pytest.mark.django_db
def test_an_event_nothing_takes_is_ignored_and_one_passed_to_a_card_too(project, world):
    world()
    job = machine_jobs.start_job(project, "web-research", by="s")
    before = job.state
    job = machine_jobs.send(job, "EVENTS.EXTERNAL.RETRY", by="s")
    step = job.steps.last()
    assert (step.outcome, step.why) == ("ignored", "nothing takes EVENTS.EXTERNAL.RETRY now")
    assert (job.state, job.status) == (before, "running")
    job = machine_jobs.agent_ended(attempt_of(job), End({"questions": QUESTIONS}))
    job = machine_jobs.send(job, "EVENTS.EXTERNAL.APPROVE", by="s")
    assert (job.at, job.steps.last().outcome) == (Q, "ignored") and 'passes EVENTS.EXTERNAL.APPROVE on to "card"' in job.steps.last().why
    for kind in ("EVENTS.SIM.AGENT.DONE", "xstate.done.actor.card", "EVENTS.EXTERNAL.NOPE"):
        with pytest.raises(JobRefused, match="no event"):
            machine_jobs.send(job, kind, by="s")


def together(*calls) -> list:
    """Each call in a thread of its own, all let go at once. What each raised."""
    gate, raised = threading.Barrier(len(calls)), []

    def run(call):
        try:
            gate.wait(10)
            call()
        except Exception as exc:  # noqa: BLE001 - the test's to judge
            raised.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(call,)) for call in calls]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    return raised


@pytest.mark.django_db(transaction=True)
def test_several_researchers_ending_together_end_the_block_once(project, world):
    six = [{"id": f"q{i}", "text": f"question {i}"} for i in range(6)]
    w = world(Path({(P, 1, 0, 1): End({"questions": six})}))
    job = machine_jobs.start_job(project, "web-research", by="s")
    w.work(attempt_of(job))
    machine_jobs.answer_card(going(job), "approve", by="s")
    attempts = [attempt_of(job, i) for i in range(6)]
    assert together(*[lambda a=a: machine_jobs.agent_ended(a, End({"findings": [finding(a.task.task_id)]})) for a in attempts]) == []
    job.refresh_from_db()
    assert (job.at, job.steps_taken, job.status) == (C, 4, "running")
    assert [f["questionId"] for f in job.state["context"]["findings"]] == [q["id"] for q in six]
    assert JobStep.objects.filter(job=job, type="xstate.done.actor.agent").count() == 2


@pytest.mark.django_db(transaction=True)
def test_two_events_at_the_same_moment_are_taken_one_after_the_other(project, world):
    w = world()
    job = machine_jobs.start_job(project, "web-research", by="s")
    w.work(attempt_of(job))
    card = going(job)
    raised = together(lambda: machine_jobs.answer_card(card, "approve", by="a"), lambda: machine_jobs.answer_card(card, "change", by="b"),
                      *[lambda: machine_jobs.advance(job)] * 3)
    assert [type(e) for e in raised] == [JobRefused] and "answered already" in str(raised[0])
    job.refresh_from_db()
    assert job.steps_taken == 3 and job.at in (S, P) and job.blocks.filter(status="working").count() == 1
    # An answer and a cancel: whichever comes first, the job is cancelled, once, and nothing is left going.
    [agent] = [a for a in JobAttempt.objects.filter(task__block=going(job))][:1]
    raised = together(lambda: machine_jobs.agent_ended(agent, End(error="x")), lambda: machine_jobs.cancel(job, by="a"),
                      lambda: machine_jobs.cancel(job, by="b"))
    assert all(isinstance(e, JobRefused) for e in raised)
    job.refresh_from_db()
    assert (job.status, job.at) == ("ended", "cancelled")
    assert Event.objects.filter(type="machine_job.ended").count() == 1
    assert not job.blocks.filter(status__in=JobBlock.LIVE).exists() and not job.steps.filter(outcome="waiting").exists()
    numbers = list(job.steps.exclude(number=None).order_by("number").values_list("number", flat=True))
    assert numbers == list(range(1, job.steps_taken + 1))


@pytest.mark.django_db
def test_a_step_another_mover_took_meanwhile_is_not_saved_again(project, world, monkeypatch):
    """The script is asked with no lock held: here another mover takes the same event while it answers."""
    w = world()
    job = machine_jobs.start_job(project, "web-research", by="s")
    asked = []

    def slow(**request):
        asked.append(request["do"])
        if len(asked) == 1:
            machine_jobs.advance(job)
        return ASK(**request)

    monkeypatch.setattr(xstate_script, "_ask", slow)
    w.work(attempt_of(job))
    job.refresh_from_db()
    assert asked == ["step", "step"] and (job.status, job.at, job.steps_taken) == ("running", Q, 2) and job.blocks.count() == 2
    assert Event.objects.filter(type="machine_job.moved").count() == 2


# --- found again --------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_sweep_moves_a_job_whose_agent_ended_unseen(project, world):
    w = world()
    job = machine_jobs.start_job(project, "web-research", by="s")
    assert "machine_jobs" not in liveness.sweep(project)
    w.ends[attempt_of(job).pk] = End({"questions": QUESTIONS})  # it ended while the app was down
    assert liveness.sweep(project)["machine_jobs"] == [job.pk]
    job.refresh_from_db()
    assert job.at == Q and "machine_jobs" not in liveness.sweep(project)


@pytest.mark.django_db
def test_an_agent_that_could_not_be_stopped_is_told_again(project, world, monkeypatch):
    w = world()
    job = machine_jobs.start_job(project, "web-research", by="s")
    attempt = attempt_of(job)

    def broken(attempt):
        raise RuntimeError("no answer")

    monkeypatch.setattr(w, "stop", broken)
    job = machine_jobs.cancel(job, by="s")
    assert job.status == "ended" and job_blocks.to_stop(job).get() == attempt
    monkeypatch.undo()
    monkeypatch.setattr(job_blocks, "AGENTS", w)
    machine_jobs.advance_project(project)
    assert w.stopped == [attempt.pk] and not job_blocks.to_stop(job).exists()


# --- a job that can't go on ---------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_job_keeps_the_files_it_started_with(project, world, machines):
    w = world()
    job = machine_jobs.start_job(project, "web-research", by="s")
    main = machines / "web-research" / "main.ts"
    main.write_text(main.read_text().replace('title: "Research these questions?"', 'title: "Go on?"'))
    w.work(attempt_of(job))
    assert going(job).input["title"] == "Research these questions?"
    other = Project.objects.create(slug="b", name="B", repo_path="/b")
    later = machine_jobs.start_job(other, "web-research", by="s")
    w.work(attempt_of(later))
    assert going(later).input["title"] == "Go on?" and later.machine != job.machine
    main.write_text("this is no machine")
    assert machine_jobs.cancel(job, by="s").at == "cancelled"
    assert JobMachine.objects.count() == 2


@pytest.mark.django_db
def test_a_machine_with_an_unknown_block_is_refused_and_no_job_is_made(project, world, machines):
    world()
    main = machines / "small" / "main.ts"
    main.write_text(main.read_text().replace('src: "agent" as const', 'src: "script" as const'))
    with pytest.raises(JobRefused, match='first starts "script", and the blocks are agent, agents, askUser'):
        machine_jobs.start_job(project, "small", by="s")
    with pytest.raises(JobRefused, match="there is no machine"):
        machine_jobs.start_job(project, "../secrets", by="s")
    assert not MachineJob.objects.exists() and not JobMachine.objects.exists()


@pytest.mark.django_db
def test_a_machine_that_throws_saves_nothing_says_why_and_can_be_tried_again(project, world, machines):
    w = world()
    job = machine_jobs.start_job(project, "small", by="s")
    before = (job.state, job.steps_taken, job.at)
    job = machine_jobs.send(job, "EVENTS.EXTERNAL.BREAK", by="s")
    assert job.status == "stuck" and "this guard is broken" in job.error
    assert (job.state, job.steps_taken, job.at) == before and going(job).at == "first"
    assert job.steps.get(outcome="waiting").type == "EVENTS.EXTERNAL.BREAK"
    stuck = Event.objects.get(type="machine_job.stuck").payload
    assert stuck["event"] == "EVENTS.EXTERNAL.BREAK" and "broken" in stuck["error"]
    machine_jobs.advance_project(project)  # the sweep doesn't try it by itself
    assert Event.objects.filter(type="machine_job.stuck").count() == 1
    job = machine_jobs.retry(job, by="s")
    assert job.status == "stuck" and Event.objects.filter(type="machine_job.stuck").count() == 2
    # An agent's end meanwhile waits its turn; a cancel doesn't need the machine.
    w.work(attempt_of(job))
    assert job.steps.filter(outcome="waiting").count() == 2
    job = machine_jobs.cancel(job, by="s")
    assert (job.status, job.at, job.error) == ("ended", "cancelled", "")
    assert not job.steps.filter(outcome="waiting").exists()


@pytest.mark.django_db
def test_a_script_that_cannot_run_sticks_the_job_and_a_retry_goes_on(project, world, settings, monkeypatch):
    w = world()
    job = machine_jobs.start_job(project, "web-research", by="s")
    with monkeypatch.context() as broken:
        broken.setattr(settings, "JSW_NODE", "/nowhere/node")
        broken.setattr(xstate_script, "_ask", ASK.__wrapped__)
        w.work(attempt_of(job))
    job.refresh_from_db()
    assert job.status == "stuck" and "can't be started (/nowhere/node)" in job.error and job.at == P
    with pytest.raises(JobRefused, match="is stuck"):
        machine_jobs.send(job, "EVENTS.EXTERNAL.CANCEL", by="s")
    job = machine_jobs.retry(job, by="s")
    assert (job.status, job.at, job.error) == ("running", Q, "")
    with pytest.raises(JobRefused, match="only a stuck job"):
        machine_jobs.retry(job, by="s")


@pytest.mark.django_db
def test_a_step_that_cannot_be_carried_out_saves_none_of_it(project, world, machines):
    """The second state asks for an agent with no schema for its answer: the step into it isn't saved."""
    world()
    main = machines / "small" / "main.ts"
    main.write_text(main.read_text().replace('...it("two")', '...it("two"), input: { role: "stranger", runs: {} }'))
    job = machine_jobs.start_job(project, "small", by="s")
    job = machine_jobs.agent_ended(attempt_of(job), End({"said": "x"}))
    assert job.status == "stuck" and "the role 'stranger', whose answer has no schema" in job.error
    assert (job.at, job.steps_taken) == ("first", 1) and job.blocks.count() == 1
    assert job.blocks.get().status == "ended"


@pytest.mark.django_db
def test_a_failure_nothing_in_the_machine_takes_sticks_the_job(project, world, machines):
    world()
    job = machine_jobs.start_job(project, "small", by="s")
    machine_jobs.agent_ended(attempt_of(job), End({"said": "x"}))
    job = machine_jobs.agent_ended(attempt_of(job), End(error="no luck"))  # ``second`` has no onError
    assert (job.status, job.error, job.at) == ("stuck", "worker: no luck", "second")


# --- starting -------------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_input_starts_as_the_form_does_and_is_checked(project, world):
    world()
    job = machine_jobs.start_job(project, "web-research", {"topic": "Tea"}, by="s")
    assert (job.input["topic"], job.input["extraRounds"], job.input["roles"]["planner"]["model"]) == ("Tea", 1, "opus")
    for given, why in (({"topic": ""}, "the input.topic is empty"), ({"extraRounds": 9}, "at most 5"),
                       ({"extraRounds": True}, "must be an integer"), ({"colour": "red"}, "isn't a field"),
                       ({"roles": {}}, "the input.roles.planner is missing"), (["x"], "must be an object")):
        with pytest.raises(JobRefused, match=why):
            machine_jobs.start_job(project, "web-research", given, by="s")
    assert MachineJob.objects.count() == 1


@pytest.mark.django_db
def test_no_job_starts_without_agents_or_in_an_instance(project, world, settings, monkeypatch):
    monkeypatch.setattr(job_blocks, "AGENTS", None)
    with pytest.raises(JobRefused, match="no agents to work with yet"):
        machine_jobs.start_job(project, "web-research", by="s")
    w = world()
    job = machine_jobs.start_job(project, "web-research", by="s")
    settings.JSW_INSTANCE = "9"  # its copied database holds the main app's jobs
    w.ends[attempt_of(job).pk] = End({"questions": QUESTIONS})
    assert machine_jobs.advance_project(project) == [] and machine_jobs.advance(job).at == P
    for act in (lambda: machine_jobs.start_job(project, "web-research", by="s"), lambda: machine_jobs.cancel(job, by="s"),
                lambda: machine_jobs.retry(job, by="s"), lambda: machine_jobs.send(job, "EVENTS.EXTERNAL.CANCEL", by="s")):
        with pytest.raises(instance_guard.InstanceRefused):
            act()

