/**
 * The job page's pure mappings (JSW-62): a job's and a run's state as a `StateBadge` state, a run's transcript as the
 * conversation grid's lines, and the tile's figures. The screen words them.
 */
import { isActivity, type AppEvent } from "../../api/events";
import type { ConversationLine } from "../../blocks/conversations";
import type { StateBadgeState } from "../../design-system/components/feedback";
import type { JobRun, JobState } from "../../api/jobs";
import type { RunAsk, RunEntry, SetupRun } from "../../api/setup";
import { tokensOf } from "../shared/runNumbers";

export const JOB_STATE: Record<JobState, StateBadgeState> = {
  planning: "running",
  plan_ready: "waiting",
  running: "running",
  reporting: "running",
  done: "done",
  stopped: "failed",
  cancelled: "cancelled",
};

/** A run's state for its tile: waiting on a card (or the usage limit's reset) before running. */
export function runState(run: Pick<SetupRun, "status" | "waiting">): StateBadgeState {
  if (run.status === "running") return run.waiting > 0 ? "waiting" : "running";
  if (run.status === "queued") return "idle";
  return run.status;
}

/** A text's first line that says something: not blank, not a lone bracket of JSON output. */
const firstLine = (text: string) => {
  const lines = text.split("\n").map((line) => line.trim()).filter((line) => line !== "");
  return lines.find((line) => /[\p{L}\p{N}]/u.test(line)) ?? lines[0] ?? "";
};

/**
 * What an ask is about, in one line (JSW-66): a question's text (its first question's, else its header), or a
 * permission's tool and what the call says it does (the input's description, else its command or file path). The
 * screen words it: `tool` is null for a question, `text` "" when the call says nothing.
 */
export function askSummary(ask: RunAsk): { tool: string | null; text: string } {
  if (ask.kind === "question") {
    const first = ask.questions[0];
    return { tool: null, text: firstLine(first?.question || first?.header || "") };
  }
  const said = (key: string) => (typeof ask.input[key] === "string" ? firstLine(ask.input[key]) : "");
  const text = ["description", "command", "file_path", "notebook_path", "path", "url", "pattern"].map(said).find((v) => v !== "") ?? "";
  return { tool: ask.tool_name, text };
}

/** A transcript's entries as the grid's one-line lines; a system line, thinking and notes are left out, and the run's
 * final result too unless it is an error (it repeats the last message). */
export function linesOf(entries: readonly RunEntry[]): ConversationLine[] {
  const lines: ConversationLine[] = [];
  entries.forEach((entry, i) => {
    const id = String(i);
    if (entry.kind === "text" || entry.kind === "user") {
      const text = firstLine(entry.text);
      if (text) lines.push({ id, kind: entry.kind, text });
    } else if (entry.kind === "tool") {
      lines.push({ id, kind: "tool", text: entry.summary ? `${entry.name}: ${entry.summary}` : entry.name });
    } else if (entry.kind === "tool_result") {
      const text = firstLine(entry.text);
      if (text) lines.push({ id, kind: entry.is_error ? "error" : "result", text });
    } else if (entry.kind === "result" && entry.is_error) {
      const text = firstLine(entry.text);
      if (text) lines.push({ id, kind: "error", text });
    }
  });
  return lines;
}

const LINES = new WeakMap<readonly RunEntry[], ConversationLine[]>();

/** `linesOf`, once per read of a run's log (a new entries array): the job page's clock re-renders it every second. */
export function linesOnce(entries: readonly RunEntry[]): ConversationLine[] {
  let lines = LINES.get(entries);
  if (lines === undefined) {
    lines = linesOf(entries);
    LINES.set(entries, lines);
  }
  return lines;
}

/** A run's tokens: an ended run's from its summary, a live one's context so far; null when unmeasured. */
export function tokensUsed(run: JobRun): number | null {
  const ended = tokensOf(run.summary ?? null);
  if (ended !== null) return ended.input + ended.output;
  const activity = run.activity;
  return activity !== undefined && "context" in activity && typeof activity.context === "number" ? activity.context : null;
}

/** A run's own cost: its own, else (live) its activity's so far; null when unmeasured. */
export function costOf(run: JobRun): number | null {
  if (run.own_cost_usd !== null) return run.own_cost_usd;
  const activity = run.activity;
  return activity !== undefined && "cost_usd" in activity && typeof activity.cost_usd === "number" ? activity.cost_usd : null;
}

export function secondsOf(run: Pick<SetupRun, "started" | "finished">, now: number): number | null {
  if (run.started === null) return null;
  const end = run.finished === null ? now : new Date(run.finished).getTime();
  return Math.max(0, Math.round((end - new Date(run.started).getTime()) / 1000));
}

/** The Jobs section's groups (JSW-63), in this order: what moves, what waits on you, what ended well, what didn't. */
export const JOB_GROUPS = ["active", "waiting", "done", "failed"] as const;
export type JobGroup = (typeof JOB_GROUPS)[number];
export const JOB_GROUP: Record<JobState, JobGroup> = {
  planning: "active",
  running: "active",
  reporting: "active",
  plan_ready: "waiting",
  done: "done",
  stopped: "failed",
  cancelled: "failed",
};

/** A job that moves on its own or waits for its plan's Run: planning, its plan ready, running or reporting. */
export const isJobLive = (state: JobState) => JOB_GROUP[state] === "active" || JOB_GROUP[state] === "waiting";

/** The states Active shows a job in: live, or stopped (it waits for whoever drives). */
export const ACTIVE_JOB_STATES: JobState[] = ["planning", "plan_ready", "running", "reporting", "stopped"];

/** A job's page. */
export const jobPath = (slug: string, id: number) => `/projects/${slug}/jobs/${id}`;

/** An event about this job: its own (`job.*`), one of its runs' (`run.*` of a run it has, or a run it just queued), or
 * a card of one of its runs filed or answered (`ask.*`, whose subject is the ask: the run is in its payload). */
export const aboutJob = (id: number, runIds: ReadonlySet<number>) => (event: AppEvent) =>
  !isActivity(event) && (
    (event.subject_type === "Job" && event.subject_id === id)
    || (event.subject_type === "Run" && (runIds.has(event.subject_id) || event.payload.job === id))
    || (event.type.startsWith("ask.") && runIds.has(Number(event.payload.run))));
