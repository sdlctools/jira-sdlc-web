// What the steps hand each other. An agent answers with data, so the machine can choose the way by itself.
import { rolesSchema } from "./roles";
import type { FromSchema, Schema } from "./schema";

export type Question = { id: string; text: string };
/** One thing a researcher found, with what is needed to check it. */
export type Finding = { questionId: string; claim: string; url: string; quote: string; readOn: string };
/** Something still missing: it goes back to searching as a question, or into the report. */
export type Gap = { question: string; why: string };

/** What each role answers. */
export type Plan = { questions: Question[] };
export type Found = { findings: Finding[] };
export type Check = { gaps: Gap[] };
export type Written = { report: string };

/** What the job is started with: the start form's fields, each with what it starts as. The machine keeps them in its
 * context and asks nobody later. */
export const inputSchema = {
  type: "object",
  required: ["topic", "extraRounds", "roles"],
  additionalProperties: false,
  properties: {
    topic: { title: "Topic", type: "string", minLength: 1, default: "Tools for drawing state machines in the browser" },
    extraRounds: { title: "Extra rounds", description: "How many times it may search again for gaps", type: "integer", minimum: 0, maximum: 5, default: 1 },
    roles: rolesSchema,
  },
} as const satisfies Schema;
export type JobInput = FromSchema<typeof inputSchema>;
