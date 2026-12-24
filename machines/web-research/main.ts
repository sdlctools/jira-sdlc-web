// A web research job (jira-sdlc's idea 59), draft 1.
//
//   planning → planReady → searching → checking → writing → reportReady → done
//
// Every state does the same thing: it starts one building block (blocks.ts) and waits for its answer.
// What an agent answers decides the way, never an agent's opinion about the way: no gaps, on to writing.
//
// To be asked somewhere else, copy planReady to that place and point the arrows at it.
//
// The project's files:
//   main.ts        the job (this file)
//   roles.ts       its roles, and the model and effort suggested for each
//   prompts.ts     what each role is told to do (the app's agents; the fakes don't read it)
//   types.ts       what the steps hand each other, and what the job is started with (its input's schema)
//   schema.ts      a type from a schema (agentic-state's file, the same in every machine)
//   blocks.ts      the building blocks, as fakes
//   simulator.ts   what the fakes answer
import { assign, sendTo, setup } from "xstate";

import { agent, agents, askUser, type Answer, type Ended } from "./blocks";
import { rolesSchema, type RoleName } from "./roles";
import { inputSchema, type Check, type Finding, type Found, type Gap, type JobInput, type Plan, type Question, type Written } from "./types";

/** What the job starts with when it is given nothing: what its start form starts as. */
const { topic, extraRounds, roles } = inputSchema.properties;
const suggested: JobInput = { topic: topic.default, extraRounds: extraRounds.default, roles: roles.default };

/** What the Flow view shows of a state: who works in it, what comes out, how far it is. Words, or a function of the
 * snapshot for what changes. An arrow's words are XState's own `description`. */
type FlowOf = { context: Context; children: Record<string, { getSnapshot: () => { context?: unknown } } | undefined> };
type Words = string | ((snapshot: FlowOf) => string | null);
type Flow = { who: "agent" | "agents" | "person"; role?: Words; model?: Words; gives?: Words; progress?: Words };
const flow = (it: Flow) => ({ flow: it });
/** A role's name, and the model and effort it was started with: on its card, a chip. */
const role = (name: RoleName) => ({
  role: rolesSchema.properties[name].title,
  model: ({ context }: FlowOf) => `${context.roles[name].model} · ${context.roles[name].effort}`,
});
/** "2 of 3 ended", from the block that runs the researchers. */
const howMany: Words = ({ children }) => {
  const at = children.agent?.getSnapshot().context as { ended?: unknown[]; tasks?: unknown[] } | undefined;
  return at?.ended && at.tasks ? `${at.ended.length} of ${at.tasks.length} ended` : null;
};

type AgentState = "planning" | "searching" | "checking" | "writing";

type Context = JobInput & {
  questions: Question[];
  /** What this round of searching looks for: the questions, then only the gaps. */
  toSearch: Question[];
  findings: Finding[];
  gaps: Gap[];
  roundsUsed: number;
  /** Your last "change this", for the agent that does the work again. */
  note: string | null;
  report: string | null;
  failure: { at: AgentState; reason: string } | null;
};

type JobEvent =
  // Yours: in the app, the buttons of a card.
  | { type: "EVENTS.EXTERNAL.APPROVE"; questions?: Question[] }
  | { type: "EVENTS.EXTERNAL.CHANGE"; note?: string }
  | { type: "EVENTS.EXTERNAL.RETRY" }
  | { type: "EVENTS.EXTERNAL.CANCEL" }
  // The simulator's: they end a fake agent.
  | { type: "EVENTS.SIM.AGENT.DONE"; output?: unknown }
  | { type: "EVENTS.SIM.AGENT.FAIL"; reason?: string }
  | { type: "EVENTS.SIM.CHECKER.FOUND_GAP"; gaps?: Gap[] };

/** A block's answer, as the type its role gives. */
const answerOf = <T>(event: unknown) => (event as { output: T }).output;
const errorOf = (event: unknown) => {
  const { error } = event as { error: unknown };
  return error instanceof Error ? error.message : String(error);
};
const foundBy = (ended: Ended[]) => ended.flatMap((one) => (one.ok ? (one.data as Found).findings : []));

export const machine = setup({
  types: { input: {} as JobInput | undefined, context: {} as Context, events: {} as JobEvent },
  actors: { agent, agents, askUser },
  guards: {
    approved: ({ event }) => answerOf<Answer>(event).answer === "approve",
    nothingFound: ({ context, event }) => context.findings.length === 0 && foundBy(answerOf<Ended[]>(event)).length === 0,
    gapsAndRoundsLeft: ({ context, event }) => context.gaps.length + answerOf<Check>(event).gaps.length > 0 && context.roundsUsed < context.extraRounds,
    failedAt: ({ context }, params: { state: AgentState }) => context.failure?.at === params.state,
  },
  actions: {
    takePlan: assign({ questions: ({ event }) => answerOf<Plan>(event).questions, note: null }),
    // You may have edited the questions on the card.
    takeApproval: assign(({ context, event }) => {
      const questions = (answerOf<Answer>(event).data as Question[] | undefined) ?? context.questions;
      return { questions, toSearch: questions };
    }),
    takeNote: assign({ note: ({ event }) => answerOf<Answer>(event).note ?? null }),
    // A researcher that failed doesn't stop the job: its question is a gap.
    takeFindings: assign(({ context, event }) => {
      const ended = answerOf<Ended[]>(event);
      return {
        findings: [...context.findings, ...foundBy(ended)],
        gaps: ended.flatMap((one) => (one.ok ? [] : [{ question: context.toSearch.find((q) => q.id === one.taskId)?.text ?? one.taskId, why: one.reason }])),
      };
    }),
    takeGaps: assign({ gaps: ({ context, event }) => [...context.gaps, ...answerOf<Check>(event).gaps] }),
    searchGapsNext: assign({
      roundsUsed: ({ context }) => context.roundsUsed + 1,
      toSearch: ({ context }) => context.gaps.map((gap, i) => ({ id: `gap${context.roundsUsed + 1}-${i + 1}`, text: gap.question })),
    }),
    takeReport: assign({ report: ({ event }) => answerOf<Written>(event).report, note: null }),
    noteFailure: assign({ failure: ({ event }, params: { at: AgentState }) => ({ at: params.at, reason: errorOf(event) }) }),
    noteNothingFound: assign({ failure: { at: "searching", reason: "no researcher found anything" } }),
    clearFailure: assign({ failure: null }),
    // The buttons, passed to the block that waits for them.
    answer: sendTo("card", (_, params: Answer) => ({ type: "ANSWER", ...params })),
    toAgent: sendTo("agent", ({ event }) => event as { type: "EVENTS.SIM.AGENT.DONE" }),
    checkerFoundGap: sendTo("agent", ({ event }) => ({
      type: "EVENTS.SIM.AGENT.DONE",
      output: { gaps: (event as { gaps?: Gap[] }).gaps ?? [{ question: "What does it cost in 2026?", why: "the sources are from 2024" }] },
    })),
  },
}).createMachine({
  id: "webResearch",
  meta: { mainPath: ["planning", "planReady", "searching", "checking", "writing", "reportReady", "done"], input: inputSchema },
  context: ({ input }) => ({
    ...(input ?? suggested),
    questions: [], toSearch: [], findings: [], gaps: [], roundsUsed: 0, note: null, report: null, failure: null,
  }),
  initial: "planning",
  on: { "EVENTS.EXTERNAL.CANCEL": { target: ".cancelled", description: "cancel" } },
  states: {
    // Planner: the topic → 3 to 6 questions.
    planning: {
      meta: flow({ who: "agent", ...role("planner"), gives: "3 to 6 questions" }),
      invoke: {
        id: "agent",
        src: "agent",
        input: ({ context }) => ({ role: "planner", runs: context.roles.planner, task: { topic: context.topic, before: context.questions, note: context.note } }),
        onDone: { target: "planReady", description: "questions", actions: "takePlan" },
        onError: { target: "needsYou", description: "the agent failed", actions: { type: "noteFailure", params: { at: "planning" } } },
      },
      on: { "EVENTS.SIM.AGENT.DONE": { actions: "toAgent" }, "EVENTS.SIM.AGENT.FAIL": { actions: "toAgent" } },
    },

    // You: are these the right questions?
    planReady: {
      meta: flow({ who: "person", gives: "approve, or change this" }),
      invoke: {
        id: "card",
        src: "askUser",
        input: ({ context }) => ({ title: "Research these questions?", show: context.questions, answers: ["approve", "change"] }),
        onDone: [{ guard: "approved", target: "searching", description: "approved", actions: "takeApproval" }, { target: "planning", description: "change this", actions: "takeNote" }],
      },
      on: {
        "EVENTS.EXTERNAL.APPROVE": { actions: { type: "answer", params: ({ event }) => ({ answer: "approve", data: event.questions }) } },
        "EVENTS.EXTERNAL.CHANGE": { actions: { type: "answer", params: ({ event }) => ({ answer: "change", note: event.note }) } },
      },
    },

    // Researchers, one per question, all at once.
    searching: {
      meta: flow({ who: "agents", ...role("researcher"), gives: "findings with their quotes", progress: howMany }),
      invoke: {
        id: "agent",
        src: "agents",
        input: ({ context }) => ({ role: "researcher", runs: context.roles.researcher, tasks: context.toSearch }),
        onDone: [{ guard: "nothingFound", target: "needsYou", description: "nothing was found", actions: "noteNothingFound" }, { target: "checking", description: "all ended", actions: "takeFindings" }],
        onError: { target: "needsYou", description: "the agent failed", actions: { type: "noteFailure", params: { at: "searching" } } },
      },
      on: { "EVENTS.SIM.AGENT.DONE": { actions: "toAgent" }, "EVENTS.SIM.AGENT.FAIL": { actions: "toAgent" } },
    },

    // Checker: are the quotes really there, and what is missing?
    checking: {
      meta: flow({
        who: "agent", ...role("checker"), gives: "a list of gaps",
        progress: ({ context }) => `extra rounds used: ${context.roundsUsed} of ${context.extraRounds}`,
      }),
      invoke: {
        id: "agent",
        src: "agent",
        input: ({ context }) => ({ role: "checker", runs: context.roles.checker, task: { questions: context.questions, findings: context.findings } }),
        onDone: [
          { guard: "gapsAndRoundsLeft", target: "searching", description: "gaps, a round left", actions: ["takeGaps", "searchGapsNext"] },
          { target: "writing", description: "no gaps, or no round left", actions: "takeGaps" },
        ],
        onError: { target: "needsYou", description: "the agent failed", actions: { type: "noteFailure", params: { at: "checking" } } },
      },
      on: {
        "EVENTS.SIM.AGENT.DONE": { actions: "toAgent" },
        "EVENTS.SIM.CHECKER.FOUND_GAP": { actions: "checkerFoundGap" },
        "EVENTS.SIM.AGENT.FAIL": { actions: "toAgent" },
      },
    },

    // Writer: the report, with the gaps that are left listed in it.
    writing: {
      meta: flow({ who: "agent", ...role("writer"), gives: "the report" }),
      invoke: {
        id: "agent",
        src: "agent",
        input: ({ context }) => ({
          role: "writer",
          runs: context.roles.writer,
          task: { topic: context.topic, findings: context.findings, openGaps: context.gaps, before: context.report, note: context.note },
        }),
        onDone: { target: "reportReady", description: "report", actions: "takeReport" },
        onError: { target: "needsYou", description: "the agent failed", actions: { type: "noteFailure", params: { at: "writing" } } },
      },
      on: { "EVENTS.SIM.AGENT.DONE": { actions: "toAgent" }, "EVENTS.SIM.AGENT.FAIL": { actions: "toAgent" } },
    },

    // You: is the report good? "Change this" goes back to the writer.
    reportReady: {
      meta: flow({ who: "person", gives: "approve, or change this" }),
      invoke: {
        id: "card",
        src: "askUser",
        input: ({ context }) => ({ title: "Is the report good?", show: { report: context.report, openGaps: context.gaps }, answers: ["approve", "change"] }),
        onDone: [{ guard: "approved", target: "done", description: "approved" }, { target: "writing", description: "change this", actions: "takeNote" }],
      },
      on: {
        "EVENTS.EXTERNAL.APPROVE": { actions: { type: "answer", params: { answer: "approve" } } },
        "EVENTS.EXTERNAL.CHANGE": { actions: { type: "answer", params: ({ event }) => ({ answer: "change", note: event.note }) } },
      },
    },

    // An agent failed, or nothing was found: you say whether to try that step again. (Cancel is there in every state.)
    needsYou: {
      meta: flow({ who: "person", gives: "try that step again", progress: ({ context }) => context.failure && `${context.failure.at}: ${context.failure.reason}` }),
      invoke: {
        id: "card",
        src: "askUser",
        input: ({ context }) => ({ title: `Stopped at ${context.failure?.at}: ${context.failure?.reason}`, show: context.failure, answers: ["retry"] }),
        onDone: [
          { guard: { type: "failedAt", params: { state: "searching" } }, target: "searching", description: "try again", actions: "clearFailure" },
          { guard: { type: "failedAt", params: { state: "checking" } }, target: "checking", description: "try again", actions: "clearFailure" },
          { guard: { type: "failedAt", params: { state: "writing" } }, target: "writing", description: "try again", actions: "clearFailure" },
          { target: "planning", description: "try again", actions: "clearFailure" },
        ],
      },
      on: { "EVENTS.EXTERNAL.RETRY": { actions: { type: "answer", params: { answer: "retry" } } } },
    },

    done: { type: "final" },
    cancelled: { type: "final" },
  },
  output: ({ context }) => ({ report: context.report, openGaps: context.gaps, findings: context.findings }),
});

/** What the controls send with an event while their payload field is empty. */
export const payloads = {
  "EVENTS.EXTERNAL.CHANGE": { note: "Leave out the paid tools" },
  "EVENTS.SIM.AGENT.FAIL": { reason: "the page didn't open" },
  "EVENTS.SIM.CHECKER.FOUND_GAP": { gaps: [{ question: "What does it cost in 2026?", why: "the sources are from 2024" }] },
};
