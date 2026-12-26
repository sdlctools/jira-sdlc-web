/**
 * **What a run's row shows of its numbers** (JSW-58), from either source: this station's run (`SetupRun`, the issue
 * view's `runs.<kind>[]`) or another station's copy (`StationRun`, JSW-46). Pure: the component words and lays it out.
 * Unmeasured is null here, never 0: the row shows it as a dash titled "not measured".
 */
import type { ContextLevels, OverTime, RunActivity, RunSummary, SetupRun } from "../../api/setup";
import type { StationRun } from "../../api/types";

/** The defaults the backend's `CostSetting` ships with, for a copy or a run from before that carries none. */
export const CONTEXT_LEVELS_DEFAULT: ContextLevels = { warn: 90, high: 97 };

export type NumbersRun = {
  status: SetupRun["status"];
  waiting: number;
  outcome: string;
  started: string | null;
  finished: string | null;
  not_before: string | null;
  /** The worker profile's name ("" = none), else the model and effort it ran with. */
  profile: string;
  model: string;
  effort: string;
  /** The team it took its profile from (JSW-61): a name, `"built-in"`, or `""` for none to show. */
  team: string;
  /** Its live activity, when the stream showed a request or a line (`turns` present); null otherwise. */
  activity: RunActivity | null;
  last_line_at: string | null;
  quiet_after_min: number | undefined;
  summary: RunSummary | null;
  levels: ContextLevels;
  own_cost_usd: number | null;
  session_cost_usd: number | null;
  /** A revision: its own cost is a share of the session's, shown beside it. */
  revision: boolean;
  /** Its PRs' URLs, in order, each once. */
  prs: string[];
  /** After how many minutes of work it gets its notice, when that is, and that it is past it as the server read it; null =
   * none, or not known (not started, a run from before, a copy). */
  time_limit_min: number | null;
  notice_at: string | null;
  over_time: OverTime | null;
  /** The station's name to show; null where the row already says it. */
  station: string | null;
};

/** A run's activity once its stream showed something (`{}` before its first line). */
export const shownActivity = (activity: SetupRun["activity"]): RunActivity | null => (activity && "turns" in activity ? (activity as RunActivity) : null);
const prsOf = (prs: { url: string }[] | undefined, prUrl: string) => [...new Set([...(prs ?? []).map((p) => p.url), ...(prUrl ? [prUrl] : [])])];

/** This station's run. */
export function fromSetupRun(run: SetupRun): NumbersRun {
  return {
    status: run.status, waiting: run.waiting, outcome: run.outcome, started: run.started, finished: run.finished,
    not_before: run.not_before ?? null, profile: run.profile?.name ?? "", model: run.model, effort: run.effort, team: run.team ?? "",
    activity: shownActivity(run.activity), last_line_at: run.last_line_at ?? null, quiet_after_min: run.quiet_after_min,
    summary: run.summary ?? null, levels: run.context_levels ?? CONTEXT_LEVELS_DEFAULT,
    own_cost_usd: run.own_cost_usd, session_cost_usd: run.session_cost_usd, revision: run.revises !== null,
    prs: prsOf(run.prs, run.pr_url), station: run.station ?? null,
    time_limit_min: run.time_limit_min ?? null, notice_at: run.notice_at ?? null, over_time: run.over_time ?? null,
  };
}

/** Another station's copy: what it doesn't carry stays unmeasured. Its row has the station's badge already. */
export function fromStationRun(run: StationRun): NumbersRun {
  const own = run.own_cost_usd;
  return {
    status: run.status, waiting: run.waiting, outcome: run.outcome, started: run.started, finished: run.finished,
    not_before: null, profile: run.profile, model: run.model, effort: run.effort, team: run.team ?? "",
    activity: shownActivity(run.activity), last_line_at: run.last_line_at, quiet_after_min: undefined,
    summary: run.summary ?? null, levels: CONTEXT_LEVELS_DEFAULT,
    own_cost_usd: own, session_cost_usd: run.cost_usd,
    // A copy names no revised run: a session total above its own share says it resumed one.
    revision: own !== null && run.cost_usd !== null && run.cost_usd > own,
    prs: prsOf(run.prs, run.pr_url), station: null, time_limit_min: null, notice_at: null, over_time: null,
  };
}

/** The profile's words: its name, else the model and effort it ran with; "" when it ran on the CLI's default. */
export function profileText(run: Pick<NumbersRun, "profile" | "model" | "effort">): string {
  return run.profile || [run.model, run.effort].filter(Boolean).join(" · ");
}

/** An ended run's tokens over every model: in (input + cache read + cache writes), out, and the cache share (cache
 * reads out of all input); null when unmeasured. */
export function tokensOf(summary: RunSummary | null): { input: number; cacheRead: number; output: number; cached: number | null } | null {
  const totals = Object.values(summary?.totals ?? {});
  if (totals.length === 0) return null;
  let input = 0, cacheRead = 0, output = 0;
  for (const t of totals) {
    input += t.input + t.cache_read + t.cache_write_5m + t.cache_write_1h;
    cacheRead += t.cache_read;
    output += t.output;
  }
  return { input, cacheRead, output, cached: input > 0 ? cacheRead / input : null };
}

/** The live context: tokens, how many the conversation may hold (`max`: its limit, else its model's window; null = neither is
 * known), the window, and the share of `max`. */
export function liveContext(activity: RunActivity | null): { context: number; max: number | null; limit: number | null; window: number | null; share: number | null } | null {
  if (activity === null || activity.context === null) return null;
  const window = activity.window ?? null;
  const limit = activity.limit ?? null;
  const max = limit ?? window;
  return { context: activity.context, max, limit, window, share: max ? activity.context / max : null };
}

/** A tool call's short form for the row: its name, without the description. */
export const toolName = (tool: string) => tool.split(":")[0].trim();

/** Seconds since `at` (never negative). */
export const secondsSince = (at: string, now: number) => Math.max(0, Math.round((now - new Date(at).getTime()) / 1000));
