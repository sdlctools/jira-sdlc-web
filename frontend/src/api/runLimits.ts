/**
 * Run time limits per project and run kind (JSW-114, `backend/server/core/run_limits.py`): how long each kind of run
 * may take, in minutes, over its default. A run takes its kind's limit when it starts and keeps it; time it waits on a
 * card doesn't count. Reading needs no session; setting and clearing need a staff one.
 */
import { apiRequest } from "./client";
import type { RunKind } from "./setup";

/** Every kind of run a limit applies to: the panels' kinds and the lead's handover run (JSW-56). */
export type LimitKind = RunKind | "handover";

export type RunLimitKind = {
  kind: LimitKind;
  /** Its default, minutes: what it runs with when the project has no row for it. */
  default_min: number;
  /** The project's own limit, minutes; null = none, the default applies. */
  minutes: number | null;
  /** The limit in force: the project's, else the default. */
  effective_min: number;
  /** The row in force (null without one), who set it and when. */
  id: number | null;
  set_by: string;
  set_at: string | null;
};

export type RunLimitRow = {
  id: number;
  kind: LimitKind;
  minutes: number;
  set_by: string;
  set_at: string;
  cleared_by: string;
  cleared_at: string | null;
  state: "active" | "cleared";
};

export type RunLimits = {
  kinds: RunLimitKind[];
  /** The range a limit may take, minutes (the server checks it). */
  min: number;
  max: number;
  /** Every row, newest first: the cleared ones kept for the record. */
  history: RunLimitRow[];
};

const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const path = (slug: string) => `/projects/${encodeURIComponent(slug)}/run-limits/`;

export const getRunLimits = (slug: string) => apiRequest<RunLimits>(path(slug));

/** Set a kind's limit (staff), replacing the one in force. 400 says why not (out of range, not whole minutes…). */
export const setRunLimit = (slug: string, kind: LimitKind, minutes: number) =>
  apiRequest<RunLimits & { run_limit: RunLimitRow }>(path(slug), post({ kind, minutes }));

/** Clear a kind's limit (staff): its runs take the default again; the row is kept. 409 when it had none. */
export const clearRunLimit = (slug: string, kind: LimitKind) =>
  apiRequest<RunLimits & { run_limit: RunLimitRow }>(`${path(slug)}${encodeURIComponent(kind)}/clear/`, post({}));
