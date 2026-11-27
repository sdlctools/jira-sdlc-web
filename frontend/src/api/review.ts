/**
 * Review the issues an assigner run created (JSW-17, `backend/server/core/issue_review.py`): one issue read
 * live from Jira, its summary and description (as Markdown) edited, and an approval that gates nothing.
 * Reads are open; an edit and an approval need a staff session.
 */
import { ApiError, apiRequest } from "./client";

/** The latest approval comment on the issue: who approved (the app's user) and when (UTC, or Jira's time). */
export type IssueApproval = { by: string; at: string; author: string; comment_id: string };

export type IssueReview = {
  key: string;
  /** The issue's page on the project's Jira site; empty when the site isn't known yet. */
  url: string;
  summary: string;
  /** The description as Markdown; what Markdown can't hold is a fenced `adf` block (`kept`). */
  description: string;
  /** What the description holds that is kept as ADF, by type (`table`, `mention`, `formatting`…). */
  kept: string[];
  status: string;
  type: string;
  updated: string;
  approval: IssueApproval | null;
  /** The Jira roles the app reads and writes this issue as. */
  roles: { read: string; write: string };
  /** Why this app doesn't save or approve it ("" = it does): an instance writes only its own worktree's issue (JSW-29). */
  read_only: string;
};

/** Why a review request was refused (`{"error", "reason"}`): the screen explains each in its own words. */
export type ReviewRefusal = "auth" | "not_found" | "validation" | "forbidden" | "jira" | "changed" | "markdown" | "invalid" | "not_reviewable" | "instance";

export function reviewRefusal(cause: unknown): ReviewRefusal | null {
  const body = cause instanceof ApiError ? (cause.body as { reason?: unknown } | null) : null;
  return typeof body?.reason === "string" ? (body.reason as ReviewRefusal) : null;
}

const at = (slug: string, key: string, rest = "") =>
  `/projects/${encodeURIComponent(slug)}/issues/${encodeURIComponent(key)}/review/${rest}`;

export const getIssueReview = (slug: string, key: string) => apiRequest<IssueReview>(at(slug, key));

/** What changed, and what the edit started from (a field Jira changed since is refused, not overwritten). */
export type IssueEdit = { summary?: string; description?: string; base: { summary: string; description: string } };

export const saveIssueReview = (slug: string, key: string, edit: IssueEdit) =>
  apiRequest<IssueReview>(at(slug, key), {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(edit),
  });

export const approveIssue = (slug: string, key: string) => apiRequest<IssueReview>(at(slug, key, "approve/"), { method: "POST" });
