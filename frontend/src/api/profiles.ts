/**
 * Worker profiles (JSW-20, `backend/server/core/profiles.py`): runs are given a profile (a name for a model and an
 * effort), never a model name. The profiles are workspace level (`profiles/`); each project has a default per role
 * (`projects/<slug>/profiles/`). Every write needs a staff session.
 */
import { apiRequest } from "./client";

export const EFFORTS = ["low", "medium", "high", "xhigh", "max"] as const;
export type Effort = (typeof EFFORTS)[number];

export type WorkerProfile = {
  id: number;
  name: string;
  /** What `claude --model` takes: a model's full name or an alias. */
  model: string;
  /** What `claude --effort` takes; "" leaves the CLI's default. */
  effort: Effort | "";
  note: string;
  /** Kept for the runs that ran with it; can't be picked for a new run. */
  retired: boolean;
};

export type WorkerProfileFields = { name: string; model: string; effort: Effort | ""; note: string };

/** The roles a project sets a default profile for; `landing` and `manager` have no run yet. `qa` (JSW-51): without a
 * project default, a QA run gets this station's QA profile (Settings → QA), else Sonnet. */
export const PROFILE_ROLES = ["assigner", "executor", "qa", "reviewer", "landing", "manager"] as const;
export type ProfileRole = (typeof PROFILE_ROLES)[number];

/** A role the server doesn't send yet (a server before it) reads as none. */
export type ProjectProfiles = { defaults: Partial<Record<ProfileRole, WorkerProfile | null>>; profiles: WorkerProfile[] };

const send = (method: "POST" | "PUT" | "PATCH", body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const getProfiles = () => apiRequest<{ profiles: WorkerProfile[] }>("/profiles/");

export const createProfile = (fields: WorkerProfileFields) => apiRequest<WorkerProfile>("/profiles/", send("POST", fields));

export const updateProfile = (id: number, fields: Partial<WorkerProfileFields> & { retired?: boolean }) =>
  apiRequest<WorkerProfile>(`/profiles/${id}/`, send("PATCH", fields));

export const getProjectProfiles = (slug: string) =>
  apiRequest<ProjectProfiles>(`/projects/${encodeURIComponent(slug)}/profiles/`);

/** Set the roles named (`null` clears one: the CLI's default model). */
export const setProjectProfiles = (slug: string, defaults: Partial<Record<ProfileRole, number | null>>) =>
  apiRequest<ProjectProfiles>(`/projects/${encodeURIComponent(slug)}/profiles/`, send("PUT", defaults));
