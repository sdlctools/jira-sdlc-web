/**
 * The backlog (JSW-35, `backend/server/core/backlog.py` and `backlog_views.py`): findings and requests, triaged and
 * combined into requests for the assigner. Shapes as the server's payloads (`item_payload`, `request_payload`).
 */
import type { EpicRef } from "./epics";
import { apiRequest } from "./client";
import type { SetupRun } from "./setup";
import type { TeamChange, TeamRef } from "./teams";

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
/** `story` (JSW-73): a Jira Story, planned with its features: its page is `/stories/<key>`. */
export type PlannedIssue = { key: string; summary: string; status: string; known: boolean; story?: boolean };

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
  /** The epic it is on (JSW-76), or null. */
  epic: EpicRef | null;
  /** Who added it, as the app knew it from the token (JSW-100). */
  added_by: AddedBy;
  /** What it is about (backlog 1020): names from the project's list, by name. */
  tags: string[];
};

/** A tag of the project's list (`core/backlog_tags.py`): `open` its items not planned yet, `total` all of them. */
export type BacklogTag = { name: string; open: number; total: number };
export type BacklogTagList = { tags: BacklogTag[] };

/** `kind`: `staff`, `agent` (its `session`), `run` (a job's manager run), `command`
 * (`manage.py backlog`), or "" for an item from before JSW-100. */
export type AddedBy = {
  kind: "staff" | "agent" | "run" | "command" | "";
  session: { id: number; label: string; role: string; name: string; conversation: string | null } | null;
  run: { id: number; kind: string; job: number | null; node: string | null; issue: string | null; conversation: string | null } | null;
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
  /** Its planning run waits for a reply, or stopped on the usage limit, and nobody has to go on with it: Stop ends the request. */
  can_stop: boolean;
  issue_keys: string[];
  issues: PlannedIssue[];
  error: string;
  by: string;
  /** Its team (JSW-61), picked at Plan it; null: its runs use the station's default team, else the built-in default. */
  team: TeamRef | null;
  /** Oldest first. */
  team_changes: TeamChange[];
  created: string;
  updated: string;
  /** The epic it is on (JSW-76): its assigner files what it creates under it. */
  epic: EpicRef | null;
};

export type BacklogRequestDetail = BacklogRequest & { run_detail: SetupRun | null; history: BacklogEvent[] };

export type ItemFilters = Partial<{ status: string; urgency: string; impact: string; source: string; q: string; /** The items that have all of them. */ tag: string[] }>;
export type ItemFields = Partial<{
  title: string; what: string; why: string; urgency: Urgency; impact: Impact; source: Source; refs: string[];
  /** `tags` replaces an item's; the other two put some on and take some off, in any state. */
  tags: string[]; add_tags: string[]; remove_tags: string[];
}>;

const at = (slug: string, rest: string) => `/projects/${encodeURIComponent(slug)}/backlog/${rest}`;
const send = (method: "POST" | "PATCH" | "DELETE", body: unknown = {}): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const listBacklog = (slug: string, filters: ItemFilters = {}) => {
  const query = new URLSearchParams(Object.entries(filters).flatMap(([k, v]) => (Array.isArray(v) ? v : [v])
    .filter((one): one is string => one !== undefined && one !== "").map((one) => [k, one])));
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

export const listBacklogTags = (slug: string) => apiRequest<BacklogTagList>(at(slug, "tags/"));
/** Every change of the list is answered with the list. */
export const addBacklogTag = (slug: string, name: string) => apiRequest<BacklogTagList>(at(slug, "tags/"), send("POST", { name }));
export const renameBacklogTag = (slug: string, tag: string, name: string) =>
  apiRequest<BacklogTagList>(at(slug, `tags/${encodeURIComponent(tag)}/`), send("PATCH", { name }));
export const mergeBacklogTag = (slug: string, tag: string, into: string) =>
  apiRequest<BacklogTagList>(at(slug, `tags/${encodeURIComponent(tag)}/merge/`), send("POST", { into }));
export const removeBacklogTag = (slug: string, tag: string) =>
  apiRequest<BacklogTagList>(at(slug, `tags/${encodeURIComponent(tag)}/`), send("DELETE"));

export const listBacklogRequests = (slug: string) => apiRequest<{ requests: BacklogRequest[] }>(at(slug, "requests/"));
/** `triage`: the new items among them are triaged on the way (backlog 1020); without it a new one is refused. */
export const makeBacklogRequest = (slug: string, items: number[], title: string, triage = false) =>
  apiRequest<BacklogRequestDetail>(at(slug, "requests/"), send("POST", { items, title, triage }));
export const getBacklogRequest = (slug: string, id: number) => apiRequest<BacklogRequestDetail>(at(slug, `requests/${id}/`));
export const editBacklogRequest = (slug: string, id: number, fields: Partial<{ title: string; text: string; items: number[] }>) =>
  apiRequest<BacklogRequestDetail>(at(slug, `requests/${id}/`), send("PATCH", fields));
/** Queue the assigner (the `plan` right): `team` a team's id (null: the station's default team, if any); `profile` the
 * assigner run's own override (null: its team's). */
export const planBacklogRequest = (slug: string, id: number, choice: { team?: number | null; profile?: number | null } = {}) =>
  apiRequest<BacklogRequestDetail>(at(slug, `requests/${id}/plan/`), send("POST", { team: choice.team ?? null, profile: choice.profile ?? null }));
/** **New issue** (JSW-145, the `plan` right): a request holding only `text` (no items), titled by its first line, on
 * `epic` (an epic's key of the project; null: none), with `team` (null: the station's default team, if any), planned at
 * once. A refusal leaves no request. */
export const planPrompt = (slug: string, fields: { text: string; epic: string | null; team: number | null }) =>
  apiRequest<BacklogRequestDetail>(at(slug, "requests/prompt/"), send("POST", fields));
/** Another team for a `planning` or `planned` request (409 otherwise): its runs not queued yet take it. */
export const setBacklogRequestTeam = (slug: string, id: number, team: number) =>
  apiRequest<BacklogRequestDetail>(at(slug, `requests/${id}/team/`), send("POST", { team }));
export const discardBacklogRequest = (slug: string, id: number) =>
  apiRequest<BacklogRequestDetail>(at(slug, `requests/${id}/discard/`), send("POST"));
export const stopBacklogRequest = (slug: string, id: number) =>
  apiRequest<BacklogRequestDetail>(at(slug, `requests/${id}/stop/`), send("POST"));
