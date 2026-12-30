/**
 * **Timelines** (JSW-48, `core/timeline.py`): an issue's and a project's every recorded step, read from the app's rows
 * and its outbox, never guessed. The server merges, filters and pages them (`count`, `next`, `results`, as every list).
 */
import { apiRequest } from "./client";
import type { ContextStop, OverTime, RunActivity, RunLimit, SetupRun } from "./setup";
import type { Page } from "./types";

/** What an entry can be filtered by: each entry is in one or more. */
export const TIMELINE_GROUPS = ["plan", "runs", "reviews", "landings", "pauses", "stops", "status", "worktree"] as const;
export type TimelineGroup = (typeof TIMELINE_GROUPS)[number];

/** Who did it, as the row recorded it: an agent ("manager-2 for admin"), the app's own part ("landing 10"), a user. */
/** `unknown`: the row recorded a blank name (who did it isn't known; never taken for the app). */
export type TimelineWho = { name: string; kind: "user" | "agent" | "app" | "unknown" };

/** `qa` (JSW-51): a QA run, in the `reviews` group; its outcome one of the four QA outcomes. */
export type RunRole = "plan" | "build" | "resolve" | "qa" | "review" | "landing_review" | "resolution_review";

/** A run, as its row records it, and (live) what its stream last showed (JSW-47). */
export type TimelineRun = {
  run: number;
  /** `convert` (JSW-123): the run that made a converted issue, its plan (`role` `plan`). */
  kind: "executor" | "reviewer" | "assigner" | "qa" | "convert";
  role: RunRole;
  status: SetupRun["status"];
  outcome: SetupRun["outcome"];
  marker: string;
  error: string;
  /** "" = it wasn't: a usage-limit stop (`limit`) or its context limit (`full`), never a failure; lost, cancelled, or copied live into an instance. */
  interrupted: "" | "limit" | "full" | "lost" | "cancelled" | "copied";
  cancelled_by: string;
  revises: number | null;
  /** It carries on the run it revises, which had stopped short (JSW-177). */
  continues?: boolean;
  limit_resume: boolean;
  not_before: string | null;
  limit: RunLimit | null;
  created: string;
  started: string | null;
  finished: string | null;
  issue_key: string;
  pr_url: string;
  prs: { url: string; slug: string; number: number }[];
  session_cost_usd: number | null;
  /** A landing's own review: that landing; a resolver's or a resolution review's: that resolution. */
  landing: number | null;
  resolution: number | null;
  activity: RunActivity | Record<string, never>;
  last_line_at: string | null;
  waiting: number;
  quiet_min: number | null;
  quiet_after_min: number;
  /** Its limits, as `SetupRun` has them. */
  time_limit_min?: number | null;
  notice_at?: string | null;
  over_time?: OverTime | null;
  context_limit?: number | null;
  context_stop?: ContextStop | null;
  /** A run another station ran (JSW-46, its read-only copy; the entry's `station` names it): `<station>:<id>` (`run` is
   * its id there), and its issue on that station's own UI (`""` when this hub doesn't know its web address). */
  station_run?: string;
  link?: string;
};

export type TimelineLandingStep = { step: string; ok: boolean; detail: string; at: string | null };
export type TimelineLanding = {
  landing: number;
  status: string;
  steps: TimelineLandingStep[];
  merged: string[];
  error: string;
  /** `core.liveness` finished it as lost: queued and never started, or Dagster stopped holding it, or it stopped beating. */
  lost: boolean;
  resumes: number | null;
  policy: { policy: string; by: string } | null;
  created: string;
  started: string | null;
  finished: string | null;
};

export type TimelineResolution = {
  resolution: number;
  status: "resolving" | "reviewing" | "approved" | "failed" | "abandoned";
  by: "agent" | "hand";
  conflict: string;
  sensitive: string[];
  resolver_run: number | null;
  review_run: number | null;
  error: string;
  grant: number | null;
  screen: boolean;
  pushed: boolean;
  created: string;
  finished: string | null;
};

export type TimelineInstance = { instance: number; n: number | null; branch: string; path: string; reason?: string };

type Base<K extends string, D> = {
  /** Stable: the row or event it comes from (`run:12`). */
  id: string;
  at: string;
  kind: K;
  groups: TimelineGroup[];
  issue_keys: string[];
  /** null where nothing records who (Jira's transitions, a merge pushed outside the app). */
  who: TimelineWho | null;
  /** Where it ran (a run, a landing): the hub for now (JSW-46 adds others); null for what runs nowhere. */
  station: string | null;
  /** A run's own cost; null = unknown, never 0. */
  cost_usd: number | null;
  source: { type: string; id: number };
  detail: D;
};

export type TimelineEntry =
  | Base<"run", TimelineRun>
  | Base<"landing", TimelineLanding>
  | Base<"resolution", TimelineResolution>
  | Base<"backlog_item", { item: number; title: string; source: string }>
  | Base<"backlog_request", { request: number; title: string; run: number | null }>
  | Base<"approved", Record<string, never>>
  | Base<"edited", { fields: string[] }>
  | Base<"status", { from: string; to: string; done: boolean }>
  | Base<"paused", TimelineInstance & { sensitive: string[] }>
  | Base<"merged_outside", TimelineInstance>
  | Base<"wiped" | "gone", TimelineInstance>;

export type TimelinePage = Page<TimelineEntry> & {
  project: string;
  issue: string | null;
  /** What the filters can pick: the issues and stations among every entry, and the groups. */
  issues: string[];
  stations: string[];
  groups: TimelineGroup[];
};

export type TimelineQuery = {
  issue?: string;
  kinds?: readonly TimelineGroup[];
  station?: string;
  order?: "newest" | "oldest";
  limit?: number;
  offset?: number;
};

const query = ({ issue, kinds, station, order, limit, offset }: TimelineQuery) => {
  const q = new URLSearchParams();
  if (issue) q.set("issue", issue);
  if (kinds !== undefined && kinds.length > 0) q.set("kinds", kinds.join(","));
  if (station) q.set("station", station);
  if (order) q.set("order", order);
  if (limit !== undefined) q.set("limit", String(limit));
  if (offset) q.set("offset", String(offset));
  const text = q.toString().replace(/%2C/g, ",");
  return text === "" ? "" : `?${text}`;
};

/** A project's timeline: every issue's entries, newest first unless asked otherwise. */
export const getProjectTimeline = (slug: string, q: TimelineQuery = {}) =>
  apiRequest<TimelinePage>(`/projects/${encodeURIComponent(slug)}/timeline/${query(q)}`);

/** One issue's timeline. */
export const getIssueTimeline = (key: string, q: TimelineQuery = {}) =>
  apiRequest<TimelinePage>(`/issues/${encodeURIComponent(key)}/timeline/${query(q)}`);
