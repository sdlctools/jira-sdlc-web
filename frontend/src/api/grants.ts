/**
 * Grants (JSW-33, `backend/server/core/grants.py`): standing answers to the app's own questions, per project and
 * overridden per issue. Today one scope can be set, `resolve-conflicts` (start the resolver on a merge-conflict pause
 * without asking). Reading needs no session; setting and clearing need a staff one.
 */
import { apiRequest } from "./client";
import type { Grant, GrantsPayload } from "./types";

export const RESOLVE_SCOPE = "resolve-conflicts";

export type GrantLevel = Grant["level"];

const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

const path = (slug: string) => `/projects/${encodeURIComponent(slug)}/grants/`;

/** The project's grants; with `issueKey`, that issue's too, and what resolves for it. */
export const getGrants = (slug: string, issueKey = "") =>
  apiRequest<GrantsPayload>(`${path(slug)}${issueKey ? `?issue=${encodeURIComponent(issueKey)}` : ""}`);

export type GrantFields = { scope: string; level: GrantLevel; issue_key?: string; allow: boolean; expires_at?: string };

/** Set one (staff): it replaces the grant in force at its scope and level. 400 says why not. */
export const setGrant = (slug: string, fields: GrantFields) => apiRequest<GrantsPayload & { grant: Grant }>(path(slug), post(fields));

/** Clear one (staff); it is kept for the record. 409 when it was cleared already. */
export const clearGrant = (slug: string, grantId: number) =>
  apiRequest<GrantsPayload & { grant: Grant }>(`${path(slug)}${grantId}/clear/`, post({}));
