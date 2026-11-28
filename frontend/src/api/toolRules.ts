/**
 * Allowed tools per project (JSW-38, `backend/server/core/tool_rules.py`): rules in Claude Code's own syntax a
 * project's runs may use without asking, beyond the fixed ones, at the project level or an issue's (which wins for
 * its rule either way). Reading needs no session; setting and clearing need a staff one.
 */
import { apiRequest } from "./client";

export type ToolRule = {
  id: number;
  rule: string;
  level: "project" | "issue";
  issue_key: string;
  allow: boolean;
  set_by: string;
  set_at: string;
  cleared_by: string;
  cleared_at: string | null;
  state: "active" | "cleared";
  /** The permission card whose "Allow for this project" set it. */
  source_ask: number | null;
  /** Why the check refuses this rule today (a Bash rule from before the decision): kept, in force no more; "" otherwise. */
  refused: string;
  /** The tool calls it covered in the project's runs (read at each run's end), and the last one's time. */
  uses: number;
  last_used: string | null;
};

export type ToolRules = {
  /** Every run's own allowed tools: a project can't remove them. */
  fixed: string[];
  /** The tool names a rule may use (Bash isn't one: a Bash command is allowed once or for a run, on its card). */
  tools: string[];
  /** Our own commands, whose prefix rules (`Bash(jsw:*)`) a project may set; empty until A0a ships `jsw`. */
  own_commands: string[];
  project: ToolRule[];
  issue: ToolRule[];
  /** The allow rules in force (for the issue, with one). */
  effective: ToolRule[];
  history: ToolRule[];
};

const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const path = (slug: string) => `/projects/${encodeURIComponent(slug)}/tool-rules/`;

export const getToolRules = (slug: string, issueKey = "") =>
  apiRequest<ToolRules>(`${path(slug)}${issueKey ? `?issue=${encodeURIComponent(issueKey)}` : ""}`);

export type ToolRuleFields = { rule: string; level: ToolRule["level"]; issue_key?: string; allow: boolean };

/** Set one (staff), replacing the one for the same rule at its level. 400 says why not (an unknown tool, a fixed one…). */
export const setToolRule = (slug: string, fields: ToolRuleFields) =>
  apiRequest<ToolRules & { tool_rule: ToolRule }>(path(slug), post(fields));

/** Clear one (staff); it is kept for the record. 409 when it was cleared already. */
export const clearToolRule = (slug: string, id: number) =>
  apiRequest<ToolRules & { tool_rule: ToolRule }>(`${path(slug)}${id}/clear/`, post({}));
