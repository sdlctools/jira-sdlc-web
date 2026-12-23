// The building blocks a state can start. They are FAKES: here your buttons end them. In the app the real ones take
// their place under the same names, and the machine in main.ts stays as it is.
//
//   agent     one agent's run; ends with its data, or fails
//   agents    one agent per item, all at once; ends when every one has ended, and says of each how it went
//   askUser   a card for a person; ends with the answer
import { assign, enqueueActions, setup } from "xstate";

import { fakeAnswer } from "./simulator";
import type { Role, RoleName } from "./roles";

/** The simulator's own events: they end a fake. The app has none of them. */
export type SimEvent = { type: "EVENTS.SIM.AGENT.DONE"; output?: unknown } | { type: "EVENTS.SIM.AGENT.FAIL"; reason?: string };

export type AgentInput = { role: RoleName; runs: Role; task: unknown };

export const agent = setup({
  types: { input: {} as AgentInput, context: {} as AgentInput & { answer: unknown }, events: {} as SimEvent, output: {} as unknown },
  actions: {
    takeAnswer: assign({
      answer: ({ context, event }) => (event.type === "EVENTS.SIM.AGENT.DONE" ? event.output : undefined) ?? fakeAnswer(context.role, context.task),
    }),
    // A failure THROWS: the state that started it takes it as onError.
    fail: ({ context }, params: { reason: string }) => {
      throw new Error(`${context.role}: ${params.reason}`);
    },
  },
}).createMachine({
  id: "agent",
  context: ({ input }) => ({ ...input, answer: null }),
  initial: "working",
  states: {
    working: {
      on: {
        "EVENTS.SIM.AGENT.DONE": { target: "ended", actions: "takeAnswer" },
        "EVENTS.SIM.AGENT.FAIL": { actions: { type: "fail", params: ({ event }) => ({ reason: event.reason ?? "the run failed" }) } },
      },
    },
    ended: { type: "final" },
  },
  output: ({ context }: { context: { answer: unknown } }) => context.answer,
});

export type AgentsInput = { role: RoleName; runs: Role; tasks: { id: string }[] };
/** How one of several agents ended. */
export type Ended = { taskId: string; ok: true; data: unknown } | { taskId: string; ok: false; reason: string };
type ChildEnd = { type: "xstate.done.actor.*"; output: unknown } | { type: "xstate.error.actor.*"; error: unknown };

export const agents = setup({
  types: {
    input: {} as AgentsInput,
    context: {} as AgentsInput & { ended: Ended[] },
    events: {} as SimEvent | ChildEnd,
    output: {} as Ended[],
  },
  actors: { agent },
  guards: { allEnded: ({ context }) => context.ended.length === context.tasks.length },
  actions: {
    startEach: enqueueActions(({ context, enqueue }) => {
      for (const task of context.tasks) enqueue.spawnChild("agent", { id: task.id, input: { role: context.role, runs: context.runs, task } });
    }),
    // Your button ends the first one still working.
    passToNext: enqueueActions(({ context, event, enqueue }) => {
      const next = context.tasks.find((task) => !context.ended.some((e) => e.taskId === task.id));
      if (next !== undefined) enqueue.sendTo(next.id, event);
    }),
    noteEnd: assign({
      ended: ({ context, event }) => {
        const taskId = event.type.replace(/^xstate\.(done|error)\.actor\./, "");
        const one: Ended = "error" in event
          ? { taskId, ok: false, reason: event.error instanceof Error ? event.error.message : String(event.error) }
          : { taskId, ok: true, data: (event as { output: unknown }).output };
        return [...context.ended, one];
      },
    }),
  },
}).createMachine({
  id: "agents",
  context: ({ input }) => ({ ...input, ended: [] }),
  initial: "working",
  entry: "startEach",
  states: {
    working: {
      always: { guard: "allEnded", target: "ended" },
      on: {
        "EVENTS.SIM.AGENT.DONE": { actions: "passToNext" },
        "EVENTS.SIM.AGENT.FAIL": { actions: "passToNext" },
        "xstate.done.actor.*": { actions: "noteEnd" },
        "xstate.error.actor.*": { actions: "noteEnd" },
      },
    },
    ended: { type: "final" },
  },
  output: ({ context }) => context.ended,
});

/** What the card shows, and the answers it offers. */
export type AskInput = { title: string; show: unknown; answers: string[] };
export type Answer = { answer: string; note?: string; data?: unknown };
export type UserAnswer = { type: "ANSWER" } & Answer;

export const askUser = setup({
  types: { input: {} as AskInput, context: {} as AskInput & { given: Answer | null }, events: {} as UserAnswer, output: {} as Answer },
}).createMachine({
  id: "askUser",
  context: ({ input }) => ({ ...input, given: null }),
  initial: "waiting",
  states: {
    waiting: {
      on: { ANSWER: { target: "answered", actions: assign({ given: ({ event }) => ({ answer: event.answer, note: event.note, data: event.data }) }) } },
    },
    answered: { type: "final" },
  },
  output: ({ context }) => context.given ?? { answer: "" },
});
