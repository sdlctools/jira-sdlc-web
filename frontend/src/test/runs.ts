/** The fields a run's and an ask's JSON gained with JSW-38, at their "nothing set" values, for the tests' fixtures. */
import type { JobEnvironment } from "../api/jobs";
import type { RunAsk, SetupRun } from "../api/setup";

export const RUN_DEFAULTS: Pick<SetupRun, "allowed_tools" | "own_cost_usd" | "session_cost_usd" | "tokens_cost_usd" | "cache_missed" | "followup"> = {
  allowed_tools: [], own_cost_usd: null, session_cost_usd: null, tokens_cost_usd: null, cache_missed: null, followup: null,
};

/** A job's environment (JSW-101) in the project's main checkout: notes only, nothing to wipe. */
export const MAIN_ENVIRONMENT: JobEnvironment = {
  kind: "main", tools: [], path: null, branch: null, state: "main", error: "", instance: null, op: null, can_wipe: false,
};

export const ASK_DEFAULTS: Pick<RunAsk, "scope" | "rule" | "proposed_rule" | "proposed_rule_runs_code" | "allowed_by"> = {
  scope: "", rule: "", proposed_rule: "", proposed_rule_runs_code: false, allowed_by: null,
};

/**
 * A run as the server serves it: its `go_on` (`core/go_on.py`) as for a line of this run alone, unless the test gives one.
 * A stopped run that a test makes not `revisable` is one that ended before it had a conversation.
 */
export function served<T extends SetupRun>(run: Omit<T, "go_on"> & Partial<Pick<T, "go_on">>): T {
  if (run.go_on !== undefined) return run as T;
  const live = run.status === "queued" || run.status === "running";
  const how = run.status === "done" ? "changes" : !run.revisable ? "start" : run.outcome === "limit_stopped" ? "resume" : "continue";
  return { ...run, go_on: live ? null : { from: how === "start" ? null : run.id, how, refused: "" } } as unknown as T;
}
