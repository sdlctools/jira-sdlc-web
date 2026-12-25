// The job's roles. The machine names a role, never a model. Each has a suggested model and effort, which the start
// form shows and you can change: what you pick comes in as the job's input.
//
// The schema is the one declaration: the form is drawn from it, and the types below are derived from it.
import type { FromSchema, Schema } from "./schema";

/** The two checkboxes of a role, in words. */
const toolsAre =
  "web: search the web and open pages. project (Read the project): read the project's files, never its secrets. " +
  "Be careful with both for one role: a web page may carry hidden instructions, and an agent that also reads the project " +
  "could be led to send something of it out in a web address.";

const role = <Title extends string>(title: Title) =>
  ({
    title,
    type: "object",
    required: ["model", "effort", "tools"],
    additionalProperties: false,
    properties: {
      model: { title: "Model", type: "string", enum: ["opus", "sonnet", "haiku", "fable"] },
      effort: { title: "Effort", type: "string", enum: ["low", "medium", "high", "xhigh", "max"] },
      tools: { title: "Tools", description: toolsAre, type: "array", items: { type: "string", enum: ["web", "project"] }, uniqueItems: true },
    },
  }) as const satisfies Schema;

const roles = {
  title: "Roles",
  type: "object",
  required: ["planner", "researcher", "checker", "writer"],
  additionalProperties: false,
  properties: { planner: role("Planner"), researcher: role("Researchers"), checker: role("Checker"), writer: role("Writer") },
} as const satisfies Schema;

export type Roles = FromSchema<typeof roles>;
export type RoleName = keyof Roles;
export type Role = Roles[RoleName];

const suggestedRoles: Roles = {
  planner: { model: "opus", effort: "high", tools: [] },
  researcher: { model: "sonnet", effort: "high", tools: ["web"] },
  checker: { model: "opus", effort: "high", tools: ["web"] }, // it opens the pages again to check the quotes
  writer: { model: "opus", effort: "high", tools: [] },
};

/** The roles in the job's input, starting as suggested. */
export const rolesSchema = { ...roles, default: suggestedRoles } as const satisfies Schema;
