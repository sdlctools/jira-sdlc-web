import type { StateBadgeState } from "../../design-system/components/feedback";

/**
 * A Jira status as a generic state — the one mapping. Boards name their statuses freely, so this
 * reads the words: done/closed/resolved → done, review/QA → waiting, progress/development →
 * running, cancelled/won't do → cancelled, anything else (To Do, Backlog) → idle. The status's own
 * words are always what the badge shows.
 */
export function jiraState(status: string): StateBadgeState {
  const s = status.toLowerCase();
  if (/\b(done|closed|resolved|released)\b/.test(s)) return "done";
  if (/(cancel|won.?t|rejected|declined)/.test(s)) return "cancelled";
  if (/(review|qa\b|testing|verify)/.test(s)) return "waiting";
  if (/(progress|development|doing|started)/.test(s)) return "running";
  return "idle";
}

/** Whether a status ends the issue's life (hidden by "Hide done"). */
export function isDone(status: string): boolean {
  const state = jiraState(status);
  return state === "done" || state === "cancelled";
}
