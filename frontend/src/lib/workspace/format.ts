/** Figures and timestamps as the screens show them. Pure; the language is the caller's. */

/** `10.4B`, `950K`, `1,234` — a large count, compact. `null` (not measured) is the caller's dash. */
export function compactNumber(value: number, language: string): string {
  return new Intl.NumberFormat(language, { notation: "compact", maximumFractionDigits: 1 }).format(value);
}

/** The same inside words that run left to right ("395.6K of 1M"): without the direction mark Hebrew's ends in, which would
 * turn what follows it around. */
export function compactLtr(value: number, language: string): string {
  return compactNumber(value, language).replace(/\u200f/g, "");
}

/** A count in the page's digits. */
export function fullNumber(value: number, language: string): string {
  return new Intl.NumberFormat(language).format(value);
}

/** `+85%` / `-15%`: a change as a signed whole percentage. */
export function signedPercent(value: number): string {
  const rounded = Math.round(value);
  return `${rounded > 0 ? "+" : ""}${rounded}%`;
}

/**
 * A timestamp's day as written (`2026-11-10`) — never re-zoned: a commit's day is the day its
 * author saw (the GitHub Web Viewer's rule, kept).
 */
export function dayOf(timestamp: string): string {
  return timestamp.slice(0, 10);
}

/** A timestamp as a short date in the page's language, read from its own day (no time zone shift). */
export function shortDate(timestamp: string, language: string): string {
  const day = dayOf(timestamp);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return timestamp;
  const [y, m, d] = day.split("-").map(Number);
  return new Intl.DateTimeFormat(language, { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" }).format(
    new Date(Date.UTC(y!, m! - 1, d!)),
  );
}

/** `1 h 05 m`, `12 m`, `40 s` — a duration in seconds. */
export function duration(seconds: number): string {
  if (seconds < 60) return `${seconds} s`;
  const m = Math.floor(seconds / 60);
  if (m < 60) return `${m} m`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} m`;
}
