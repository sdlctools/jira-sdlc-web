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
