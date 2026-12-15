/**
 * Ideas (JSW-52, `backend/server/core/ideas.py`): a stage before the backlog. An idea is a "what if" in the user's words,
 * explored in a Markdown body, with open questions as rows; it is promoted into backlog items, parked or dropped.
 * Shapes as the server's payloads (the issue's contract: a row, a detail, a question).
 */
import type { EpicRef } from "./epics";
import { apiRequest } from "./client";
import type { BacklogItemStatus, Impact, Source, Urgency } from "./backlog";

export const IDEA_STATUSES = ["seed", "exploring", "shaped", "promoted", "parked", "dropped"] as const;
export type IdeaStatus = (typeof IDEA_STATUSES)[number];
/** The statuses a status change can move to: `promoted` only through promote. */
export const SETTABLE_STATUSES = ["seed", "exploring", "shaped", "parked", "dropped"] as const satisfies readonly IdeaStatus[];
export const QUESTION_STATUSES = ["open", "answered", "withdrawn"] as const;
export type QuestionStatus = (typeof QUESTION_STATUSES)[number];
export const LINK_KINDS = ["depends_on", "alternative_to", "part_of"] as const;
export type LinkKind = (typeof LINK_KINDS)[number];

export type IdeaBrief = { id: number; title: string; status: IdeaStatus };

export type Idea = {
  id: number;
  /** The project's slug. */
  project: string;
  title: string;
  status: IdeaStatus;
  source: Source;
  by: string;
  open_questions: number;
  questions: number;
  items: number;
  created: string;
  updated: string;
  /** The epic it is on (JSW-76), or null. */
  epic: EpicRef | null;
};

export type IdeaQuestion = {
  id: number;
  /** Its order within the idea, never reused. */
  number: number;
  text: string;
  /** Markdown. */
  suggestion: string;
  status: QuestionStatus;
  /** Markdown, the user's words. */
  answer: string;
  answered_by: string;
  answered_at: string | null;
  /** A session recorded an answer the user gave in chat. */
  relayed: boolean;
  /** Why it was withdrawn ("" unless withdrawn with a reason). */
  withdraw_reason: string;
  created: string;
};

/** A question as the workspace's list gives it: with its idea and project. */
export type WaitingQuestion = IdeaQuestion & { idea: IdeaBrief; project: { slug: string; name: string } };

export type IdeaLinks = {
  depends_on: IdeaBrief[];
  alternative_to: IdeaBrief[];
  part_of: IdeaBrief[];
  /** The ideas part of this one. */
  parts: IdeaBrief[];
  depended_on_by: IdeaBrief[];
};

/** In the detail, `questions` and `items` are the lists (the row's counts of the same name are replaced). */
export type IdeaDetail = Omit<Idea, "questions" | "items"> & {
  words: string;
  body: string;
  drop_reason: string;
  added_by_user: string;
  refs: string[];
  conversation: { id: number; session_id: string; provider: string } | null;
  moment: string;
  links: IdeaLinks;
  questions: IdeaQuestion[];
  items: { id: number; title: string; status: BacklogItemStatus }[];
};

export type IdeaCounts = Record<IdeaStatus, number>;
export type IdeaList = { ideas: Idea[]; counts: IdeaCounts };
export type IdeaFilters = Partial<{ status: string; q: string }>;
export type IdeaFields = Partial<{ title: string; words: string; body: string; refs: string[] }>;
export type IdeaLinkIds = Partial<Record<LinkKind, number[]>>;
export type PromoteItem = { title: string; what?: string; why?: string; urgency?: Urgency; impact?: Impact };

const at = (slug: string, rest: string) => `/projects/${encodeURIComponent(slug)}/ideas/${rest}`;
const send = (method: "POST" | "PATCH", body: unknown = {}): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const listIdeas = (slug: string, filters: IdeaFilters = {}) => {
  const query = new URLSearchParams(Object.entries(filters).filter(([, v]) => v !== undefined && v !== "") as [string, string][]);
  const qs = query.toString();
  return apiRequest<IdeaList>(at(slug, qs ? `?${qs}` : ""));
};
export const getIdea = (slug: string, id: number) => apiRequest<IdeaDetail>(at(slug, `${id}/`));
export const addIdea = (slug: string, fields: IdeaFields & { title: string }) => apiRequest<IdeaDetail>(at(slug, ""), send("POST", fields));
export const editIdea = (slug: string, id: number, fields: IdeaFields & { links?: IdeaLinkIds }) =>
  apiRequest<IdeaDetail>(at(slug, `${id}/`), send("PATCH", fields));
export const setIdeaStatus = (slug: string, id: number, status: string, reason?: string) =>
  apiRequest<IdeaDetail>(at(slug, `${id}/status/`), send("POST", reason === undefined ? { status } : { status, reason }));
export const promoteIdea = (slug: string, id: number, items: PromoteItem[]) =>
  apiRequest<IdeaDetail>(at(slug, `${id}/promote/`), send("POST", { items }));
export const addIdeaQuestion = (slug: string, id: number, text: string, suggestion = "") =>
  apiRequest<IdeaQuestion>(at(slug, `${id}/questions/`), send("POST", { text, suggestion }));
/** A staff session's answer (relayed false: the user's own, in the app). */
export const answerIdeaQuestion = (slug: string, id: number, n: number, answer: string) =>
  apiRequest<IdeaQuestion>(at(slug, `${id}/questions/${n}/answer/`), send("POST", { answer }));
export const withdrawIdeaQuestion = (slug: string, id: number, n: number, reason = "") =>
  apiRequest<IdeaQuestion>(at(slug, `${id}/questions/${n}/withdraw/`), send("POST", reason === "" ? {} : { reason }));

/** Every project's questions in `status` (open by default), newest idea first, then by number. */
export const listWaitingQuestions = (status = "open") =>
  apiRequest<{ questions: WaitingQuestion[]; count: number }>(`/ideas/questions/?status=${encodeURIComponent(status)}`);
