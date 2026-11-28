/**
 * The backlog (JSW-35, `backend/server/core/backlog.py` and `backlog_views.py`): findings and requests, triaged and
 * combined into requests for the assigner. Shapes as the server's payloads (`item_payload`, `request_payload`).
 */
import { apiRequest } from "./client";
import type { SetupRun } from "./setup";

export const ITEM_STATUSES = ["new", "triaged", "in_request", "planned", "merged", "rejected"] as const;
export type BacklogItemStatus = (typeof ITEM_STATUSES)[number];
export const URGENCIES = ["now", "soon", "later"] as const;
export type Urgency = (typeof URGENCIES)[number];
export const IMPACTS = ["high", "medium", "low"] as const;
export type Impact = (typeof IMPACTS)[number];
export const SOURCES = ["human", "session", "run", "review", "lead", "manager"] as const;
export type Source = (typeof SOURCES)[number];
export type RequestStatus = "draft" | "planning" | "planned" | "failed" | "discarded";

/** A planned issue as the Jira read model has it now (`known`: the sync has seen it). */
export type PlannedIssue = { key: string; summary: string; status: string; known: boolean };

export type BacklogEvent = { id: number; type: string; payload: Record<string, unknown>; created: string };

export type BacklogItem = {
  id: number;
  project: string;
  title: string;
  what: string;
  why: string;
  urgency: Urgency;
  impact: Impact;
  source: Source;
  by: string;
  /** The signed-in user who added it from the web ("" for one a session added). */
  added_by_user: string;
  run: number | null;
  refs: string[];
  status: BacklogItemStatus;
  merged_into: number | null;
  request: number | null;
  issue_keys: string[];
  issues: PlannedIssue[];
  reject_reason: string;
  created: string;
  updated: string;
};

export type ItemBrief = { id: number; title: string; status: BacklogItemStatus };

export type BacklogItemDetail = BacklogItem & {
  merged_into_item: ItemBrief | null;
  merged_items: ItemBrief[];
  requests: { id: number; title: string; status: RequestStatus }[];
  history: BacklogEvent[];
};

export type BacklogCounts = Record<BacklogItemStatus, number>;
export type BacklogList = { items: BacklogItem[]; counts: BacklogCounts };

export type BacklogRequest = {
  id: number;
  project: string;
  title: string;
  text: string;
  /** The assigner's limit on a request (`setup_runs.REQUEST_MAX`). */
  text_max: number;
  status: RequestStatus;
  items: (ItemBrief & { position: number })[];
  run: number | null;
  /** The newest run of its run's revision chain: the one a reply resumed. */
  current_run: number | null;
  waiting_for_reply: boolean;
  issue_keys: string[];
  issues: PlannedIssue[];
  error: string;
  by: string;
  created: string;
  updated: string;
};

export type BacklogRequestDetail = BacklogRequest & { run_detail: SetupRun | null; history: BacklogEvent[] };

export type ItemFilters = Partial<{ status: string; urgency: string; impact: string; source: string; q: string }>;
export type ItemFields = Partial<{
  title: string; what: string; why: string; urgency: Urgency; impact: Impact; source: Source; refs: string[];
}>;

const at = (slug: string, rest: string) => `/projects/${encodeURIComponent(slug)}/backlog/${rest}`;
const send = (method: "POST" | "PATCH", body: unknown = {}): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const listBacklog = (slug: string, filters: ItemFilters = {}) => {
  const query = new URLSearchParams(Object.entries(filters).filter(([, v]) => v !== undefined && v !== "") as [string, string][]);
  const qs = query.toString();
  return apiRequest<BacklogList>(at(slug, `items/${qs ? `?${qs}` : ""}`));
};
export const addBacklogItem = (slug: string, fields: ItemFields & { title: string }) =>
  apiRequest<BacklogItemDetail>(at(slug, "items/"), send("POST", fields));
export const getBacklogItem = (slug: string, id: number) => apiRequest<BacklogItemDetail>(at(slug, `items/${id}/`));
export const editBacklogItem = (slug: string, id: number, fields: ItemFields) =>
  apiRequest<BacklogItemDetail>(at(slug, `items/${id}/`), send("PATCH", fields));
export const triageBacklogItem = (slug: string, id: number) =>
  apiRequest<BacklogItemDetail>(at(slug, `items/${id}/triage/`), send("POST"));
export const mergeBacklogItem = (slug: string, id: number, into: number) =>
  apiRequest<BacklogItemDetail>(at(slug, `items/${id}/merge/`), send("POST", { into }));
export const rejectBacklogItem = (slug: string, id: number, reason: string) =>
  apiRequest<BacklogItemDetail>(at(slug, `items/${id}/reject/`), send("POST", { reason }));
export const reopenBacklogItem = (slug: string, id: number) =>
  apiRequest<BacklogItemDetail>(at(slug, `items/${id}/reopen/`), send("POST"));

export const listBacklogRequests = (slug: string) => apiRequest<{ requests: BacklogRequest[] }>(at(slug, "requests/"));
export const makeBacklogRequest = (slug: string, items: number[], title: string) =>
  apiRequest<BacklogRequestDetail>(at(slug, "requests/"), send("POST", { items, title }));
export const getBacklogRequest = (slug: string, id: number) => apiRequest<BacklogRequestDetail>(at(slug, `requests/${id}/`));
export const editBacklogRequest = (slug: string, id: number, fields: Partial<{ title: string; text: string; items: number[] }>) =>
  apiRequest<BacklogRequestDetail>(at(slug, `requests/${id}/`), send("PATCH", fields));
export const planBacklogRequest = (slug: string, id: number, profile: number | null = null) =>
  apiRequest<BacklogRequestDetail>(at(slug, `requests/${id}/plan/`), send("POST", { profile }));
export const discardBacklogRequest = (slug: string, id: number) =>
  apiRequest<BacklogRequestDetail>(at(slug, `requests/${id}/discard/`), send("POST"));
export const stopBacklogRequest = (slug: string, id: number) =>
  apiRequest<BacklogRequestDetail>(at(slug, `requests/${id}/stop/`), send("POST"));
