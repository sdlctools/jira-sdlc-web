"""The XState script (``backend/xstate``, ``core.xstate_script``): what it says of a machine, what a step gives, and the
machines it refuses. Each request here is a real Node process."""

import json
import subprocess

import pytest
from django.conf import settings

from core import json_shape, xstate_script
from core.xstate_script import MachineError

HEAD = '''import { assign, enqueueActions, fromPromise, raise, sendTo, setup } from "xstate";
const block = fromPromise<unknown, unknown>(async () => null);
const own = () => {};
export const machine = setup({ types: { context: {} as Record<string, unknown> }, actors: { agent: block, agents: block, askUser: block, script: block }, actions: { own } }).createMachine({
  id: "m", context: {}, meta: { input: { type: "object" } }, initial: "a", states: { b: { type: "final" }, a: { '''


def machine(state: str, **files: str) -> dict[str, str]:
    """A machine whose first state is ``state``; its other one, ``b``, is final."""
    return {"main.ts": f"{HEAD}{state} }} }} }});\n", **files}


AGENT = 'invoke: { id: "it", src: "agent", input: { n: 1 }, onDone: "b", onError: "b" }'


def test_web_research_as_the_script_reads_it():
    about = xstate_script.describe(xstate_script.read_files("web-research"))
    assert (about["id"], about["blocks"]) == ("webResearch", ["agent", "agents", "askUser"])
    assert set(about["answers"]) == {"planner", "researcher", "checker", "writer"} and set(about["cards"]) == {"planReady"}
    assert "EVENTS.EXTERNAL.CANCEL" in about["events"] and not any(".SIM." in e for e in about["events"])
    assert json_shape.problems(json_shape.defaults(about["input"]), about["input"], "it") == ""


def test_a_step_gives_the_state_and_what_to_start_and_is_the_same_each_time():
    files = machine(AGENT)
    first = xstate_script.start(files, {})
    assert (first["at"], first["left"], first["ended"]) == ("a", [], False)
    assert first["start"] == [{"id": "it", "block": "agent", "at": "a", "input": {"n": 1}}]
    end = {"type": "xstate.done.actor.it", "output": None}
    last = xstate_script.step(files, first["state"], end)
    assert (last["at"], last["left"], last["ended"], last["start"]) == ("b", ["it"], True, [])
    assert xstate_script.step(files, first["state"], end) == last


def test_an_end_for_a_block_that_is_not_going_is_an_error():
    files = machine(AGENT)
    state = {**xstate_script.start(files, {})["state"], "children": {}}
    with pytest.raises(MachineError, match='no block "it" is going'):
        xstate_script.step(files, state, {"type": "xstate.done.actor.it"})


@pytest.mark.parametrize(("files", "why"), [
    (machine('invoke: { src: "script", onDone: "b" }'), 'a starts "script", and the blocks are agent, agents, askUser'),
    (machine('invoke: { src: fromPromise(async () => 1), onDone: "b" }'), "and the blocks are"),
    (machine('after: { 1000: "b" }'), r"a has a timer \(after\)"),
    (machine('invoke: { src: "agent", onSnapshot: "b" }'), 'a listens to "agent" while it works'),
    (machine('entry: "own"'), r'a runs code of its own in an action \("own"\)'),
    (machine('entry: () => {}'), "a runs code of its own in an action"),
    (machine('entry: { type: "nobodys" } as never'), 'names an action "nobodys" that nobody wrote'),
    (machine(AGENT, **{"answers.ts": 'export const answers = { x: { type: "string", format: "date" } };'}),
     "the x's answer uses format, which isn't checked here"),
    ({"main.ts": "export const machine = 1;"}, "exports no `machine`"),
    ({"main.ts": 'import "./gone";'}, 'main.ts: there is no file "./gone"'),
    ({"main.ts": 'import "../up";'}, 'main.ts: "../up" is outside the machine\'s folder'),
    ({"main.ts": 'import "node:fs";'}, 'a machine imports its own files and xstate, never "node:fs"'),
    ({"main.ts": "const x = ;"}, "Expression expected|Unexpected token"),
    ({"main.ts": 'throw new Error("at once");'}, r"at once \(main.ts:1\)"),
])
def test_a_machine_that_cannot_run_here_is_refused_when_it_is_loaded(files, why):
    with pytest.raises(MachineError, match=why):
        xstate_script.describe(files)


@pytest.mark.parametrize(("state", "why"), [
    ('entry: raise({ type: "x" } as never, { delay: 5 })', "set a timer"),
    ('entry: enqueueActions(({ enqueue }) => enqueue(() => {}))', "can't be carried out here"),
    ('entry: enqueueActions(({ enqueue }) => enqueue.spawnChild("agent", { id: "x" }))', 'started "x" in an action'),
    ('entry: assign({ child: ({ spawn }) => spawn("agent", { id: "x" }) })', 'started "x" in an action'),
    ('entry: assign({ when: () => new Date(0) })', "context.when can't be saved: Date isn't plain data"),
    ('initial: "x", states: { x: { always: "y" }, y: { always: "x" } }', "Infinite loop detected"),
])
def test_what_only_a_step_can_show_is_refused_in_the_step(state, why):
    with pytest.raises(MachineError, match=why):
        xstate_script.start(machine(state), {})


def test_a_machine_that_never_ends_a_step_is_stopped(settings):
    settings.JSW_STEP_TIMEOUT_S = 1
    with pytest.raises(MachineError, match="longer than 1 s over one step"):
        xstate_script.start(machine("entry: assign(() => { for (;;); })"), {})


def test_the_process_sees_no_environment_and_no_files(monkeypatch):
    monkeypatch.setenv("SOME_SECRET", "x")
    files = machine('entry: assign({ env: () => Object.keys(process.env).includes("SOME_SECRET") })')
    assert xstate_script.start(files, {})["state"]["context"] == {"env": False}
    reads = machine('entry: assign({ got: () => process.getBuiltinModule("fs").readFileSync("/etc/hostname", "utf8") })')
    with pytest.raises(MachineError, match="Access to this API has been restricted"):
        xstate_script.start(reads, {})


def test_what_a_machine_prints_does_not_reach_the_answer():
    assert xstate_script.start(machine('entry: assign(() => { console.log("hello"); return {}; })'), {})["at"] == "a"


def test_the_installed_xstate_is_the_one_the_lockfile_names():
    folder = settings.JSW_XSTATE_DIR
    wanted = json.loads((folder / "package.json").read_text())["dependencies"]["xstate"]
    assert json.loads((folder / "node_modules/xstate/package.json").read_text())["version"] == wanted
    assert subprocess.run([settings.JSW_NODE, "--version"], capture_output=True, text=True).stdout.startswith("v24.")


# --- the shapes ---------------------------------------------------------------------------------------------------------

THING = {"type": "object", "required": ["n"], "additionalProperties": False, "properties": {
    "n": {"type": "integer", "minimum": 1, "maximum": 3}, "s": {"type": "string", "minLength": 2, "maxLength": 3},
    "e": {"enum": ["a", "b"]}, "l": {"type": "array", "items": {"type": "string"}, "maxItems": 2, "uniqueItems": True}}}


@pytest.mark.parametrize(("value", "said"), [
    ({"n": 2, "s": "ab", "e": "a", "l": ["x", "y"]}, ""), ({"n": 2.0}, ""), (None, "it must be an object"),
    ({}, "it.n is missing"), ({"n": True}, "it.n must be an integer"), ({"n": 0}, "it.n must be at least 1"),
    ({"n": 4}, "it.n must be at most 3"), ({"n": 1, "s": "a"}, "it.s is shorter than 2 characters"),
    ({"n": 1, "s": "abcd"}, "it.s is longer than 3 characters"), ({"n": 1, "e": "c"}, "it.e must be one of a, b"),
    ({"n": 1, "l": ["x", "x"]}, "it.l has the same item twice"), ({"n": 1, "l": [1]}, "it.l[0] must be a string"),
    ({"n": 1, "l": ["x", "y", "z"]}, "it.l has 3 items, and takes at most 2"), ({"n": 1, "z": 1}, "it.z isn't a field of it"),
    ({"n": "1", "s": 2}, "it.n must be an integer; it.s must be a string"),
])
def test_a_shape_says_what_is_wrong(value, said):
    assert json_shape.problems(value, THING, "it") == said


def test_a_schema_that_would_be_half_checked_is_named():
    assert json_shape.unknown(THING, "it") == ""
    assert json_shape.unknown({"type": "array", "items": {"oneOf": []}}, "it") == "it[] uses oneOf, which isn't checked here"
    assert json_shape.unknown({"type": "date"}, "it") == "it has the type 'date'"
