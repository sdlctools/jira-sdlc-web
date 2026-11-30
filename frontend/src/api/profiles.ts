/**
 * Worker profiles (JSW-20, `backend/server/core/profiles.py`): runs are given a profile (a name for a model and an
 * effort), never a model name. The profiles are workspace level (`profiles/`); a team (JSW-61, `teams.ts`) picks one per
 * role. Every write needs a staff session.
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

const send = (method: "POST" | "PUT" | "PATCH", body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const getProfiles = () => apiRequest<{ profiles: WorkerProfile[] }>("/profiles/");

export const createProfile = (fields: WorkerProfileFields) => apiRequest<WorkerProfile>("/profiles/", send("POST", fields));

export const updateProfile = (id: number, fields: Partial<WorkerProfileFields> & { retired?: boolean }) =>
  apiRequest<WorkerProfile>(`/profiles/${id}/`, send("PATCH", fields));
