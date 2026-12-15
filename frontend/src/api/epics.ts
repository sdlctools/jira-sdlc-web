/**
 * Epics (JSW-76, `backend/server/core/epics.py`): a Jira Epic, the whole topic in one place. Its issues and stories are
 * its children in Jira (the read model); the app links its own things to it, typed by kind (an idea, a backlog item, a
 * request, a job, a ref). Done and left are derived on every read. A new epic is made in Jira by the app (as the
 * assigner); linking is the user's or the lead's (`plan`).
 */
import { apiRequest } from "./client";
import type { PlannedIssue } from "./backlog";

export const LINK_KINDS = ["idea", "item", "request", "job", "ref"] as const;
export type EpicLinkKind = (typeof LINK_KINDS)[number];
export type Progress = "done" | "left" | "unknown";
export type ProgressCounts = Record<Progress, number>;
/** What an idea, item, request or job says of its epic. */
export type EpicRef = { key: string; summary: string };

type Linked = { link: number; by: string; linked: string; progress: Progress; gone?: boolean };

export type EpicIssue = {
  key: string;
  summary: string;
  type: string;
  status: string;
  status_category: string;
  progress: Progress;
  story: boolean;
  /** A story's state as its page last read it, and its features. */
  story_state?: string;
  features?: { key: string; summary: string; status: string; progress: Progress; state: string }[];
};

export type EpicIdea = Linked & {
  id: number;
  title?: string;
  status?: string;
  open_questions?: { number: number; text: string }[];
  answered_questions?: number;
};
export type EpicItem = Linked & { id: number; title?: string; status?: string; issues?: PlannedIssue[] };
export type EpicRequest = EpicItem;
export type EpicJob = Linked & { id: number; title?: string; state?: string };
export type EpicRefLink = { link: number; by: string; linked: string; ref: string };

export type EpicCounts = {
  issues: ProgressCounts;
  ideas: ProgressCounts;
  decisions: ProgressCounts;
  items: ProgressCounts;
  requests: ProgressCounts;
  jobs: ProgressCounts;
};

export type Epic = {
  key: string;
  project: string;
  summary: string;
  status: string;
  status_category: string;
  progress: Progress;
  issues: EpicIssue[];
  ideas: EpicIdea[];
  items: EpicItem[];
  requests: EpicRequest[];
  jobs: EpicJob[];
  refs: EpicRefLink[];
  counts: EpicCounts;
  total: ProgressCounts;
  /** Why this app makes no epic here ("" = it does): an instance's (JSW-29). */
  read_only: string;
};

export type EpicRow = {
  key: string;
  summary: string;
  status: string;
  status_category: string;
  progress: Progress;
  total: ProgressCounts;
  counts: EpicCounts;
  links: number;
  issues: number;
};

export type EpicJira = { key: string; url: string; summary: string; status: string; description: string };

const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const base = (key: string) => `/epics/${encodeURIComponent(key)}/`;

export const listEpics = (slug: string) => apiRequest<{ epics: EpicRow[]; count: number }>(`/projects/${encodeURIComponent(slug)}/epics/`);

/** A new Epic in the project's Jira, made by the app as the assigner. */
export const createEpic = (slug: string, summary: string, description: string) =>
  apiRequest<{ key: string; read: boolean; epic: Epic | null }>(`/projects/${encodeURIComponent(slug)}/epics/`, post({ summary, description }));

export const getEpic = (key: string) => apiRequest<Epic>(base(key));

/** The epic as Jira holds it now: its description as Markdown, read live. */
export const getEpicJira = (key: string) => apiRequest<EpicJira>(`${base(key)}jira/`);

/** Link a thing (its id) or a ref (its path or URL) to the epic: a thing on another epic moves. The epic's page. */
export const linkToEpic = (key: string, kind: EpicLinkKind, target: string | number) =>
  apiRequest<Epic>(`${base(key)}links/`, post({ kind, target, op: "add" }));

export const unlinkFromEpic = (key: string, kind: EpicLinkKind, target: string | number) =>
  apiRequest<Epic>(`${base(key)}links/`, post({ kind, target, op: "remove" }));
