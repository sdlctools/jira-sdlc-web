// ─── A JSON Schema literal, and the TypeScript type it declares ─────────────────────────────────────────────────
// idea 50 Q29 (a): a machine's input and each outside event's payload are declared once, as the JSON Schema of its
// root's `meta` (`input`, `events`), which the server checks and the forms are drawn from; their TypeScript types are
// derived from it here (`types.input: {} as FromSchema<typeof inputSchema>`, `EventsOf<typeof eventSchemas>`), so a
// run in plain XState takes the same values, of the same types, as the server does. Declare the schema `as const
// satisfies Schema`: the derivation needs its literals, and `Schema` refuses a keyword this file doesn't know.
//
// The subset the machines use, and nothing more (a `FromSchema`-like type, not json-schema-to-ts: `xstate` is a
// project's only bare import, machines/CLAUDE.md): an object's `properties`, `required` (a field is optional unless
// named there; a `default` is the form's first value, never a promise the field is given) and `additionalProperties:
// false` (else other keys are let in, `unknown`); an object with no `properties` is a `Record<string, unknown>`; an
// array's `items`; `string`, `integer` and `number`, `boolean`, `null`; `enum`, the union of its literals. The limits
// (`minLength`, `pattern`, `minimum`, …), `title`, `description`, `default` and our `x-record` say nothing about the
// type: the server checks them. Each project that declares a schema has its own copy of this file, the same bytes
// (runtime/test/schemaTypes.test.ts checks they are).

/** The JSON Schema keywords the machines write (`backend/core/schemas.py` checks them, the userapp draws them). */
export type Schema = {
  readonly type?: "object" | "array" | "string" | "integer" | "number" | "boolean" | "null";
  readonly title?: string;
  readonly description?: string;
  readonly default?: unknown;
  readonly enum?: readonly (string | number | boolean | null)[];
  readonly properties?: { readonly [name: string]: Schema };
  readonly required?: readonly string[];
  readonly additionalProperties?: boolean;
  readonly items?: Schema;
  readonly minItems?: number;
  readonly maxItems?: number;
  readonly uniqueItems?: boolean;
  readonly minLength?: number;
  readonly maxLength?: number;
  readonly pattern?: string;
  readonly minimum?: number;
  readonly maximum?: number;
  /** Ours: the kind of record the field names (the form's picker): a string's Browser record or credential, or an
   * integer's `artifact`, the id of a file of the instance, which the server checks is one (an event's only: a new
   * instance has no file). Several files: an array, the keyword on its `items`. */
  readonly "x-record"?: "browser" | "credential" | "artifact";
};

type Flat<T> = { [K in keyof T]: T[K] } & {};
type RequiredOf<S> = S extends { readonly required: readonly (infer R)[] } ? R : never;
type ObjectOf<S, P> = Flat<
  { -readonly [K in keyof P as K extends RequiredOf<S> ? K : never]: FromSchema<P[K]> } & {
    -readonly [K in keyof P as K extends RequiredOf<S> ? never : K]?: FromSchema<P[K]>;
  } & (S extends { readonly additionalProperties: false } ? unknown : { [key: string]: unknown })
>;

/** **The type a schema declares**: what the server lets in, as TypeScript sees it. */
export type FromSchema<S> = S extends { readonly enum: readonly (infer E)[] }
  ? E
  : S extends { readonly type: "string" }
    ? string
    : S extends { readonly type: "integer" | "number" }
      ? number
      : S extends { readonly type: "boolean" }
        ? boolean
        : S extends { readonly type: "null" }
          ? null
          : S extends { readonly type: "array"; readonly items: infer I }
            ? FromSchema<I>[]
            : S extends { readonly type: "array" }
              ? unknown[]
              : S extends { readonly type: "object"; readonly properties: infer P }
                ? ObjectOf<S, P>
                : S extends { readonly type: "object" }
                  ? Record<string, unknown>
                  : unknown;

/** **The outside events `meta.events` declares**, each its `type` and its payload's fields (a payload is the event's
 * fields besides `type`). */
export type EventsOf<M> = { [T in keyof M & string]: Flat<{ type: T } & FromSchema<M[T]>> }[keyof M & string];

// ─── What a waiting state's card says ───────────────────────────────────────────────────────────────────────────
// `setup({ types: { meta: {} as Meta<Context>, … } })` types each state's `meta.card`, and the `context` a card is given.

/** A waiting state's card (the server shows it: runtime/src/cardWords.ts). A `null` is one it doesn't say. */
export type Card = {
  title?: string | null;
  /** What it is about: plain text, its line breaks kept. */
  prompt?: string | null;
  /** The first values of its events' forms, by field name, in each form that has the field. */
  values?: Record<string, unknown> | null;
  /** Why the last answer was refused. */
  problem?: string | null;
};

/** A state's `meta`: its card is fixed, or made from the context, and never changes it. */
export type Meta<C> = { card?: Card | ((args: { context: C }) => Card); [key: string]: unknown };
