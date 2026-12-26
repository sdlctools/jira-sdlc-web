/**
 * **Resume run N, or start fresh?** (JSW-38, `backlog/cache-resume-vs-fresh.md` §7, §8): the badge's rule, on the
 * numbers the server measured (`Followup`). Measured by default: warm and the session ≤ the short limit → Resume, else
 * Fresh. Two optional inputs refine it: the fix depends on what the session knows (→ Resume, warm or cold), and the
 * fix's length; with a length, §7 exactly: cold → Fresh; warm and (≤ the short limit and short, or ≤ the long limit and
 * long) → Resume; else Fresh. The limits are staff settings beside K (Settings → Prices); §7's 200K and 100K by default.
 */
export type ResumeLimits = { short: number; long: number };
export const DEFAULT_LIMITS: ResumeLimits = { short: 200_000, long: 100_000 };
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
  /** The session sizes a short and a long fix resume up to. */
  limits: ResumeLimits;
};

/** Why the badge says what it says: each a sentence on the panel. */
export type BadgeReason = "depends" | "warmSmall" | "cold" | "large" | "warmFits" | "tooLarge";

export type Badge = { choice: "resume" | "fresh"; reason: BadgeReason; /** "resume anyway if the fix depends on…" */ hint: boolean };

export function followupBadge({ warm, context, depends, length, limits }: BadgeInput): Badge {
  if (depends) return { choice: "resume", reason: "depends", hint: false };
  if (!warm) return { choice: "fresh", reason: "cold", hint: true };
  if (length === null) {
    return context <= limits.short ? { choice: "resume", reason: "warmSmall", hint: false } : { choice: "fresh", reason: "large", hint: true };
  }
  const fits = length === "short" ? context <= limits.short : context <= limits.long;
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

/** How much of a report a fresh run's note carries (`core/setup_runs.py` NOTE_MAX is 16,000). */
const REPORT_NOTE_MAX = 15_000;

/** A quoted report in at most `max` characters: a longer one keeps its start and, for the most part, its end, where "Left to
 * do" is. */
function keepEnds(quoted: string, max: number): string {
  if (quoted.length <= max) return quoted;
  const gap = "…\n>\n> [The middle of this report is left out: it was too long.]\n>\n> …";
  const start = Math.floor((max - gap.length) / 4);
  const end = max - gap.length - start;
  // A cut never leaves half of a character that takes two.
  return quoted.slice(0, start).replace(/[\uD800-\uDBFF]$/, "") + gap + quoted.slice(-end).replace(/^[\uDC00-\uDFFF]/, "");
}

/** The note of the fresh run after one that reached its context limit: that run's report, quoted; "" without one. Claude
 * reads it, so it is the same words in every language. */
export function reportNote(runId: number, report: string): string {
  if (report.trim() === "") return "";
  const quoted = report.trim().split("\n").map((line) => `> ${line}`).join("\n");
  const intro = `Run ${runId} did this until it reached its context limit; go on from there. Its work is in this place already. Its report:\n\n`;
  return intro + keepEnds(quoted, REPORT_NOTE_MAX - intro.length);
}
