// **The XState script**: one request on stdin, one answer on stdout, both JSON. A calculation: a saved state and an event
// in, the new state and what to start out. It starts nothing, remembers nothing and reads no database;
// backend/server/core/xstate_script.py calls it, and core/machine_jobs.py saves what it answers.
//
//   { do: "describe", files }                → { id, input, answers, cards, prompts, blocks, events }
//   { do: "start", files, input }            → a step
//   { do: "step", files, state, event }      → a step: { state, at, ended, output, start, left, taken, why }
//
// An answer is { ok: true, … } or { ok: false, error }, and then nothing is to be saved.
//
// `event` is one from outside ({ type, … }), or a block's own end: { type: "xstate.done.actor.<id>", output } or
// { type: "xstate.error.actor.<id>", error: "why" }.
//
// **The blocks** are three names, `agent`, `agents` and `askUser`. The machine's folder holds fakes of them for the editor;
// here each is replaced by a stand-in that does nothing, whose place in the saved state says that the block is going.
// `start` lists the ones a step began, with what they were given, and `left` the ones whose state it left.
import { Console } from "node:console";
import { readFileSync, writeSync } from "node:fs";
import { createActor, initialTransition, transition, type AnyActorLogic, type AnyMachineSnapshot, type AnyStateMachine, type ExecutableActionObject } from "xstate";

import { exportsOf, placeOf, provide, type Files } from "./load.ts";

type Request =
  | { do: "describe"; files: Files }
  | { do: "start"; files: Files; input: unknown }
  | { do: "step"; files: Files; state: Saved; event: { type: string; error?: unknown; [key: string]: unknown } };
type Saved = { children: Record<string, { snapshot: object }>; [key: string]: unknown };
type Node = AnyStateMachine["root"];

const BLOCKS = ["agent", "agents", "askUser"];
const OUTSIDE = "EVENTS.EXTERNAL.";
/** More steps than this for one event is a machine going round for ever. */
const MAX_ITERATIONS = 10_000;
/** XState's own actions that need nothing carried out: the blocks' (read off the state itself), an event the machine raised
 * for itself (the step has taken it already), and a log line. */
const KNOWN_ACTIONS = ["xstate.spawnChild", "xstate.stopChild", "xstate.raise", "xstate.cancel", "xstate.log"];

/** A block's place in the state: `active` until its end is given to the machine. */
const standIn = {
  transition: (snapshot: object) => snapshot,
  getInitialSnapshot: () => ({ status: "active" }),
  getPersistedSnapshot: (snapshot: object) => snapshot,
  restoreSnapshot: (snapshot: object) => snapshot,
} as unknown as AnyActorLogic;

/** **The machine, its blocks replaced, or why it can't run here**: found when it is loaded, so none is ever half run. */
async function load(files: Files): Promise<AnyStateMachine> {
  provide(files);
  const entry = await exportsOf("main.ts", files);
  if (entry === null) throw new Error("the machine's folder has no main.ts");
  const machine = entry.machine as AnyStateMachine | undefined;
  if (typeof machine?.provide !== "function" || !("root" in machine)) throw new Error("main.ts exports no `machine` (an XState machine)");
  const problems = nodesOf(machine.root).flatMap((node) => problemsOf(node, machine));
  if (problems.length > 0) throw new Error(`this machine can't run here: ${[...new Set(problems)].join("; ")}`);
  const ours = machine.provide({ actors: Object.fromEntries(BLOCKS.map((name) => [name, standIn])) });
  ours.options = { ...ours.options, maxIterations: MAX_ITERATIONS };
  return ours;
}

const nodesOf = (node: Node): Node[] => [node, ...Object.values(node.states).flatMap((child) => nodesOf(child as Node))];
const nameOf = (node: Node) => node.path.join(".") || "the machine";

function problemsOf(node: Node, machine: AnyStateMachine): string[] {
  const at = nameOf(node);
  const found: string[] = [];
  for (const { src, onSnapshot } of node.invoke as unknown as { src: string; onSnapshot?: unknown }[]) {
    if (!BLOCKS.includes(src)) found.push(`${at} starts "${src}", and the blocks are ${BLOCKS.join(", ")}`);
    if (onSnapshot !== undefined) found.push(`${at} listens to "${src}" while it works, and hears only its end here`);
  }
  if (node.after.length > 0) found.push(`${at} has a timer (after), which isn't there yet`);
  const transitions = [...node.transitions.values()].flat().concat(node.always ?? [], node.initial ?? []);
  for (const action of [...node.entry, ...node.exit, ...transitions.flatMap((t) => t.actions ?? [])] as unknown[]) {
    const name = typeof action === "string" ? action : typeof action === "function" ? action.name || "an unnamed one" : (action as { type: string }).type;
    const made = typeof action === "function" ? action : (machine.implementations.actions as Record<string, unknown>)[name];
    if (typeof made !== "function") found.push(`${at} names an action "${name}" that nobody wrote`);
    else if (!("resolve" in made)) found.push(`${at} runs code of its own in an action ("${name}")`);
    else if ((made as { type?: string }).type === "xstate.spawnChild") found.push(`${at} starts an actor in an action, and only a state starts a block`);
  }
  return found;
}

async function describe(files: Files) {
  const machine = await load(files);
  const answers = await exportsOf("answers.ts", files);
  return {
    id: machine.id,
    input: (machine.root.meta as { input?: unknown } | undefined)?.input ?? null,
    answers: answers?.answers ?? {},
    cards: answers?.cards ?? {},
    prompts: (await exportsOf("prompts.ts", files))?.prompts ?? {},
    blocks: [...new Set(nodesOf(machine.root).flatMap((node) => node.invoke.map(({ src }) => src as unknown as string)))].sort(),
    events: [...machine.root.events].filter((type) => type.startsWith(OUTSIDE)).sort(),
  };
}

/** What a step came to, or a throw: then the machine did something that can't be carried out here. */
function stepOf(machine: AnyStateMachine, before: AnyMachineSnapshot | null, [after, actions]: readonly [AnyMachineSnapshot, ExecutableActionObject[]]) {
  if (after.status === "error") throw after.error;
  for (const { type, params } of actions) {
    if (!KNOWN_ACTIONS.includes(type)) throw new Error(`an action of the machine can't be carried out here: ${type}`);
    if ((params as { delay?: unknown } | undefined)?.delay !== undefined) throw new Error("the machine set a timer, which isn't there yet");
  }
  const going = after.status === "active" ? (after.children as Record<string, unknown>) : {};
  const was = (before?.children ?? {}) as Record<string, unknown>;
  const start = Object.entries(going).filter(([id, child]) => was[id] !== child).map(([id, child]) => {
    const node = (after._nodes as Node[]).find((one) => one.invoke.some((invoke) => invoke.id === id));
    const made = actions.find(({ params }) => (params as { actorRef?: unknown } | undefined)?.actorRef === child);
    if (node === undefined || made === undefined) throw new Error(`the machine started "${id}" in an action, and only a state starts a block`);
    const { src, input } = made.params as { src: string; input: unknown };
    return { id, block: src, at: nameOf(node), input: input ?? null };
  });
  const left = Object.keys(was).filter((id) => was[id] !== going[id]);
  const at = (after._nodes as Node[]).filter((node) => node.type === "atomic" || node.type === "final").map(nameOf).join(", ");
  const state = machine.getPersistedSnapshot(after) as unknown as Saved;
  if (after.status !== "active") state.children = {};
  return { state, at, ended: after.status === "done", output: after.output ?? null, start, left, taken: true, why: "" };
}

function takeStep(machine: AnyStateMachine, saved: Saved, given: { type: string; error?: unknown; [key: string]: unknown }) {
  const [, how, id] = /^xstate\.(done|error)\.actor\.(.+)$/s.exec(given.type) ?? [];
  let event = given;
  if (id !== undefined) {
    if (saved.children[id] === undefined) throw new Error(`no block "${id}" is going, and its end came`);
    const ended = { ...saved.children[id], snapshot: { status: "done" } };
    saved = { ...saved, children: { ...saved.children, [id]: ended } };
    // As XState makes it: a machine reads `event.error.message`.
    event = how === "error" ? { type: given.type, actorId: id, error: new Error(String(given.error)) } : { type: given.type, actorId: id, output: given.output };
  }
  const before = createActor(machine, { snapshot: saved as never }).getSnapshot() as AnyMachineSnapshot;
  if (before.status === "error") throw before.error;
  const unmoved = (why: string) => {
    if (id !== undefined) throw new Error(`${why}, and "${id}" has ended`);
    return { ...stepOf(machine, before, [before, []]), state: saved, taken: false, why };
  };
  if (how !== "error" && !before.can(event as never)) return unmoved(`nothing takes ${given.type} now`);
  const next = transition(machine, before, event as never);
  const passedOn = next[1].find(({ type }) => type === "xstate.sendTo");
  if (passedOn !== undefined) {
    return unmoved(`the machine passes ${given.type} on to "${(passedOn.params as { targetId?: string }).targetId}", which takes no events here: answer it instead`);
  }
  return stepOf(machine, before, next);
}

/** Plain JSON, or a throw that names what isn't: a Date or a Map would come back as something else at the next step. */
function plain(value: unknown, path: string): void {
  if (value === null || value === undefined || typeof value === "string" || typeof value === "boolean") return;
  if (typeof value === "number") {
    if (Number.isFinite(value)) return;
  } else if (typeof value === "object") {
    const proto = Object.getPrototypeOf(value);
    if (Array.isArray(value)) return value.forEach((one, i) => plain(one, `${path}[${i}]`));
    if (proto === Object.prototype || proto === null) return Object.entries(value).forEach(([key, one]) => plain(one, `${path}.${key}`));
  }
  throw new Error(`${path} can't be saved: ${typeof value === "object" ? value?.constructor?.name : String(value)} isn't plain data`);
}

async function answer(request: Request): Promise<object> {
  if (request.do === "describe") return describe(request.files);
  const machine = await load(request.files);
  const step = request.do === "start" ? stepOf(machine, null, initialTransition(machine, request.input)) : takeStep(machine, request.state, request.event);
  plain(step.state.context, "context");
  plain(step.output, "output");
  step.start.forEach((one) => plain(one.input, `the input of "${one.id}"`));
  return step;
}

globalThis.console = new Console(process.stderr); // stdout is the answer's
let out: object;
try {
  out = { ok: true, ...(await answer(JSON.parse(readFileSync(0, "utf8")))) };
} catch (error) {
  out = { ok: false, error: `${error instanceof Error ? error.message : JSON.stringify(error)}${placeOf(error)}` };
}
const bytes = Buffer.from(JSON.stringify(out));
for (let at = 0; at < bytes.length; ) at += writeSync(1, bytes, at);
