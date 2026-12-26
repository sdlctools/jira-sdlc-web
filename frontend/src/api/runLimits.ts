/**
 * A project's two limits per kind of run (`backend/server/core/run_limits.py`): after how many minutes of work one notice
 * is given (time never stops a run), and how many tokens its conversation may hold before it is told to stop. A change
 * counts at once, for the runs under way too. Reading needs no session; setting and clearing need a staff one.
 */
import { apiRequest } from "./client";
import type { RunKind } from "./setup";

/** Every kind of run a limit applies to: the panels' kinds and the lead's handover run (JSW-56). */
export type LimitKind = RunKind | "handover";
export type LimitWhat = "time" | "context";

/** One limit of one kind: `value` is what is in force, the project's own when `set`, else the default. */
export type KindLimit<V> = { default: number; set: boolean; value: V; set_by: string; set_at: string | null };

export type RunLimitKind = {
  kind: LimitKind;
  /** Minutes; `value` null: no notice. */
  time: KindLimit<number | null>;
  /** Tokens; null: this kind has no such limit (the lead's handover run). */
  context: KindLimit<number> | null;
};

export type RunLimitRow = {
  id: number;
  kind: LimitKind;
  what: LimitWhat;
  minutes: number | null;
  tokens: number | null;
  set_by: string;
  set_at: string;
  cleared_by: string;
  cleared_at: string | null;
  state: "active" | "cleared";
};

export type LimitRange = { min: number; max: number };

export type RunLimits = {
  kinds: RunLimitKind[];
  /** The ranges a limit may take (the server checks them). */
  minutes: LimitRange;
  tokens: LimitRange;
  /** Every row, newest first: the cleared ones kept for the record. */
  history: RunLimitRow[];
};

const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const path = (slug: string) => `/projects/${encodeURIComponent(slug)}/run-limits/`;

export const getRunLimits = (slug: string) => apiRequest<RunLimits>(path(slug));

/** Set one of a kind's limits (staff), replacing the one in force; `minutes` null: no notice. 400 says why not. */
export const setRunLimit = (slug: string, kind: LimitKind, limit: { minutes: number | null } | { tokens: number }) =>
  apiRequest<RunLimits & { run_limit: RunLimitRow }>(path(slug), post({ kind, ...limit }));

/** Clear one of a kind's limits (staff): its default counts again; the row is kept. 409 when it had none. */
export const clearRunLimit = (slug: string, kind: LimitKind, what: LimitWhat) =>
  apiRequest<RunLimits & { run_limit: RunLimitRow }>(`${path(slug)}${encodeURIComponent(kind)}/clear/`, post({ what }));
