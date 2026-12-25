/**
 * The lead's open threads (backlog 992, `backend/server/core/lead_threads.py`): what was agreed with or promised to the
 * user, isn't finished, and is written nowhere else. One list, the lead seat's: the next lead has it. The live lead and
 * the user write it; what the user changes here, the app tells the lead until it says it has read it (`user_change`).
 */
import { apiRequest } from "./client";

/** What a thread hangs on: `path` a page of the app, `url` one outside it; neither when the app no longer has it. */
export type ThreadLink = {
  kind: "issue" | "idea" | "item" | "run" | "pr" | "page";
  label: string; title: string;
  /** Its status as its own record has it ("In Review", "planned"), or "". */
  state: string;
  path: string; url: string;
};

export type LeadThread = {
  id: number;
  text: string;
  /** `user`, `lead`, or what else it waits for, in words. */
  waits_on: string;
  /** What it hangs on as written (`JSW-12`, `idea:19`, an address), "" for nothing; `link` is what that names. */
  ref: string;
  link: ThreadLink | null;
  /** What it hangs on is done: said, never closed by the app. */
  may_be_finished: boolean;
  status: "open" | "closed";
  by: string;
  created: string;
  closed_at: string | null;
  closed_by: string;
  ending: string;
  /** What the user did that the lead hasn't said it has read; "" when there is none. */
  user_change: "" | "added" | "edited" | "closed" | "reopened";
};

export type LeadThreads = {
  /** The open ones: the user's first, then the lead's, then the rest, each the longest open first. Closed: the last closed first. */
  threads: LeadThread[];
  counts: { open: number; closed: number };
};

export type ThreadFields = Pick<LeadThread, "text" | "waits_on" | "ref">;

const at = "/agent/lead/threads/";
const send = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const listThreads = (status: "open" | "closed") => apiRequest<LeadThreads>(`${at}?status=${status}`);
export const addThread = (fields: ThreadFields) => apiRequest<LeadThread>(at, send("POST", fields));
/** Only the fields given change. */
export const editThread = (id: number, fields: Partial<ThreadFields>) => apiRequest<LeadThread>(`${at}${id}/`, send("PATCH", fields));
export const closeThread = (id: number, ending: string) => apiRequest<LeadThread>(`${at}${id}/close/`, send("POST", { ending }));
export const reopenThread = (id: number) => apiRequest<LeadThread>(`${at}${id}/reopen/`, send("POST", {}));
