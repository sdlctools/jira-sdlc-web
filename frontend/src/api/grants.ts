/**
 * Grants (JSW-33, `backend/server/core/grants.py`): standing answers to the app's own questions, per project and
 * overridden per issue: `resolve-conflicts` (start the resolver on a merge-conflict pause without asking), and `merge`
 * (JSW-44: who merges into the base, its allow's `value` the policy) and `qa` (JSW-51: QA off, reported or required). Reading needs no session; setting and clearing
 * need a staff one.
 */
import { apiRequest } from "./client";
import type { Grant, GrantsPayload } from "./types";

export const RESOLVE_SCOPE = "resolve-conflicts";

/** Who merges into the base (JSW-44): an allow's `value` is the policy; a deny, or no grant, is "you merge". */
export const MERGE_SCOPE = "merge";

export type MergePolicy = "you" | "approved-green" | "approved";

/** The policy a `merge` grant says (null: the default, "you merge"). */
export const mergePolicyOf = (grant: Grant | null): MergePolicy =>
  grant === null || !grant.allow ? "you" : grant.value === "approved" ? "approved" : "approved-green";

/** QA (JSW-51): an allow's `value` is the mode, `reported` (QA on: reported, not required) or `required`; a deny, or no
 * grant, is QA off (the default). */
export const QA_SCOPE = "qa";

export type QaMode = "off" | "reported" | "required";

/** The mode a `qa` grant says (null: the default, off). */
export const qaModeOf = (grant: Grant | null): QaMode =>
  grant === null || !grant.allow ? "off" : grant.value === "required" ? "required" : "reported";

export type GrantLevel = Grant["level"];

const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

const path = (slug: string) => `/projects/${encodeURIComponent(slug)}/grants/`;

/** The project's grants; with `issueKey`, that issue's too, and what resolves for it. */
export const getGrants = (slug: string, issueKey = "") =>
  apiRequest<GrantsPayload>(`${path(slug)}${issueKey ? `?issue=${encodeURIComponent(issueKey)}` : ""}`);

export type GrantFields = { scope: string; level: GrantLevel; issue_key?: string; allow: boolean; expires_at?: string; value?: string };

/** Set one (staff): it replaces the grant in force at its scope and level. 400 says why not. */
export const setGrant = (slug: string, fields: GrantFields) => apiRequest<GrantsPayload & { grant: Grant }>(path(slug), post(fields));

/** Clear one (staff); it is kept for the record. 409 when it was cleared already. */
export const clearGrant = (slug: string, grantId: number) =>
  apiRequest<GrantsPayload & { grant: Grant }>(`${path(slug)}${grantId}/clear/`, post({}));
