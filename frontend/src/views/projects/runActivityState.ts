/** What the run panels and Active compute from a run's JSW-47 fields: quiet, a resume's wait, a limit stop's words. */
import type { TFunction } from "i18next";

import type { OverTime, SetupRun } from "../../api/setup";
import type { StateBadgeState } from "../../design-system/components/feedback";

/** How often "quiet for N min" is read again from the clock (no event comes while a run is quiet). */
export const QUIET_TICK_MS = 30_000;
const QUIET_DEFAULT_MIN = 10;

/** Minutes a running run's stream has been quiet, once that reaches its threshold; null otherwise, and while it waits
 * on a card (waiting on you is not quiet). Read from its last line (else its start), never its heartbeat. */
export function quietMinutes(run: Pick<SetupRun, "status" | "waiting" | "last_line_at" | "started" | "quiet_after_min">, now: number): number | null {
  if (run.status !== "running" || run.waiting > 0) return null;
  const since = run.last_line_at ?? run.started;
  if (since === null || since === undefined) return null;
  const min = Math.floor((now - new Date(since).getTime()) / 60_000);
  return min >= (run.quiet_after_min ?? QUIET_DEFAULT_MIN) ? min : null;
}

/** A running run past the minutes after which it gets its notice, by the clock: how many, and how long it has worked (what a
 * card held it left out); null before, for one with none, and while a card holds it (its time stands still). */
export function overTime(run: Pick<SetupRun, "status" | "waiting" | "started" | "time_limit_min" | "notice_at" | "over_time">, now: number): OverTime | null {
  if (run.status !== "running" || run.time_limit_min == null || run.notice_at == null) return null;
  const past = Math.floor((now - new Date(run.notice_at).getTime()) / 60_000);
  if (run.waiting > 0) return run.over_time ?? null;
  return past >= 0 ? { limit_min: run.time_limit_min, worked_min: run.time_limit_min + past } : null;
}

/** A queued resume still waiting for the reset: its not-before time; null when it starts as soon as it can. */
export function scheduledFor(run: Pick<SetupRun, "status" | "not_before">, now: number): string | null {
  return run.status === "queued" && run.not_before && new Date(run.not_before).getTime() > now ? run.not_before : null;
}

/** "Stopped: usage limit, resets <time>" (JSW-47), the badge's words for a run that stopped on the limit. */
export function limitLabel(run: Pick<SetupRun, "limit">, when: (v: string) => string, t: TFunction) {
  const resets = run.limit?.resets_at ?? null;
  return resets === null ? t("setup.runs.limit.stopped") : t("setup.runs.limit.stoppedResets", { when: when(resets) });
}

const RUN_STATE: Record<SetupRun["status"], StateBadgeState> = {
  queued: "waiting", running: "running", done: "done", failed: "failed", cancelled: "cancelled",
};

/** A run's state badge: "Waiting for you" while a card is pending, "Stopped: usage limit" for a limit stop (never
 * "failed", JSW-47), "Reached its context limit" for a run that did, else its status. */
export function runBadge(run: Pick<SetupRun, "status" | "waiting" | "outcome">, t: TFunction): { state: StateBadgeState; label: string } {
  if (run.status === "running" && run.waiting > 0) return { state: "waiting", label: t("setup.runs.waitingForYou") };
  if (run.outcome === "limit_stopped") return { state: "waiting", label: t("setup.runs.limit.stopped") };
  if (run.outcome === "context_limit") return { state: "waiting", label: t("setup.runs.contextLimit.reached") };
  return { state: RUN_STATE[run.status], label: t(`setup.runs.status.${run.status}`) };
}
