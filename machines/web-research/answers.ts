// What the app checks an answer against before the machine is given it: an agent whose answer has another shape is told
// once what is wrong, and answers again. The fakes don't read this file, and neither does the machine.
//
// The types these stand for are in types.ts; the last lines fail to compile when the two say different things.
import type { RoleName } from "./roles";
import type { FromSchema, Schema } from "./schema";
import type { Check, Found, Plan, Question, Written } from "./types";

const text = { type: "string", minLength: 1 } as const;

const question = {
  type: "object",
  required: ["id", "text"],
  additionalProperties: false,
  properties: { id: { ...text, description: "short and its own: q1, q2" }, text },
} as const satisfies Schema;

const questions = { type: "array", items: question, minItems: 1, maxItems: 6 } as const satisfies Schema;

/** Each role's answer. */
export const answers = {
  planner: { type: "object", required: ["questions"], additionalProperties: false, properties: { questions } },
  researcher: {
    type: "object",
    required: ["findings"],
    additionalProperties: false,
    properties: {
      findings: {
        type: "array",
        items: {
          type: "object",
          required: ["questionId", "claim", "url", "quote", "readOn"],
          additionalProperties: false,
          properties: {
            questionId: { ...text, description: "the id of the question it answers" },
            claim: text,
            url: { ...text, pattern: "^https?://" },
            quote: { ...text, description: "the page's own words, short" },
            readOn: { ...text, pattern: "^\\d{4}-\\d{2}-\\d{2}$", description: "the day the page was read: 2026-12-23" },
          },
        },
      },
    },
  },
  checker: {
    type: "object",
    required: ["gaps"],
    additionalProperties: false,
    properties: {
      gaps: {
        type: "array",
        description: "empty when nothing is missing",
        items: { type: "object", required: ["question", "why"], additionalProperties: false, properties: { question: text, why: text } },
      },
    },
  },
  writer: {
    type: "object",
    required: ["report"],
    additionalProperties: false,
    properties: { report: { ...text, description: "the whole report, in Markdown" } },
  },
} as const satisfies Record<RoleName, Schema>;

/** What a person may hand back with a card's answer, by the card's state. A card that isn't here takes no data. */
export const cards = { planReady: questions } as const satisfies Record<string, Schema>;

type Same<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
type Of<Name extends RoleName> = FromSchema<(typeof answers)[Name]>;
true satisfies Same<Of<"planner">, Plan> & Same<Of<"researcher">, Found> & Same<Of<"checker">, Check> & Same<Of<"writer">, Written>;
true satisfies Same<FromSchema<typeof questions>, Question[]>;
