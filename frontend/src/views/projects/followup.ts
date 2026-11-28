/**
 * **Resume run N, or start fresh?** (JSW-38, `backlog/cache-resume-vs-fresh.md` §7, §8): the badge's rule, on the
 * numbers the server measured (`Followup`). Measured by default: warm and the session ≤ 200K → Resume, else Fresh.
 * Two optional inputs refine it: the fix depends on what the session knows (→ Resume, warm or cold), and the fix's
 * length; with a length, §7 exactly: cold → Fresh; warm and (≤ 200K and short, or ≤ 100K and long) → Resume; else Fresh.
 */
export const LARGE_SESSION = 200_000;
export const MEDIUM_SESSION = 100_000;
/** A short fix: up to this many turns (§7's "≤ 15 turns"); a long one up to ~40. */
export const SHORT_TURNS = 15;

export type FixLength = "short" | "long";

export type BadgeInput = {
  warm: boolean;
  /** The session's size in tokens. */
  context: number;
  /** Ticked: the fix depends on what the session knows or decided. */
  depends: boolean;
  /** Chosen: the fix's expected length; null = not said (the measured default). */
  length: FixLength | null;
};

/** Why the badge says what it says: each a sentence on the panel. */
export type BadgeReason = "depends" | "warmSmall" | "cold" | "large" | "warmFits" | "tooLarge";

export type Badge = { choice: "resume" | "fresh"; reason: BadgeReason; /** "resume anyway if the fix depends on…" */ hint: boolean };

export function followupBadge({ warm, context, depends, length }: BadgeInput): Badge {
  if (depends) return { choice: "resume", reason: "depends", hint: false };
  if (!warm) return { choice: "fresh", reason: "cold", hint: true };
  if (length === null) {
    return context <= LARGE_SESSION ? { choice: "resume", reason: "warmSmall", hint: false } : { choice: "fresh", reason: "large", hint: true };
  }
  const fits = length === "short" ? context <= LARGE_SESSION : context <= MEDIUM_SESSION;
  return fits ? { choice: "resume", reason: "warmFits", hint: false } : { choice: "fresh", reason: "tooLarge", hint: true };
}

/** Milliseconds the cache stays warm from `now` (0 once cold, or with no time known). */
export function warmLeftMs(warmUntil: string | null, now: number): number {
  if (warmUntil === null) return 0;
  const until = Date.parse(warmUntil);
  return Number.isNaN(until) ? 0 : Math.max(0, until - now);
}

/** A share of the 5-hour window, in percent, for `dollars` at K dollars per 1%; null without K. */
export const windowShare = (dollars: number, k: number | null) => (k === null || k <= 0 ? null : dollars / k);

/** The note a fresh run starts with: the findings quoted (the follow-up's text, else the reviewer's verdict). */
export function freshNote(runId: number, findings: string, max = 2000): string {
  const quoted = findings.trim().split("\n").map((line) => `> ${line}`).join("\n");
  const note = `A follow-up to run ${runId}, started fresh. The findings:\n\n${quoted}`;
  return note.length <= max ? note : note.slice(0, max);
}
