/**
 * Agent sessions (JSW-41, `backend/server/core/agents.py`, `core/actors.py`): a coding assistant's identity in the
 * app. Staff create one (a role, a lane, its scopes) and get its start code once; the agent trades the code for a
 * bearer token (`POST agent/exchange/`). Listing, creating and revoking are staff only; the lead seat is readable by
 * anyone and taken by a staff session (for the user) or a lead agent (for itself).
 */
import { apiRequest } from "./client";

/** What an agent may hold (`core.actors.SCOPES`); `plan` is a lead's only. */
export const AGENT_SCOPES = ["read", "run", "answer", "sync", "command", "plan", "merge"] as const;
export type AgentScope = (typeof AGENT_SCOPES)[number];
export type AgentRole = "lead" | "manager" | "station";
/** What a station session may hold (JSW-45, `core.agents.STATION_SCOPES`): a hub's read of this station. */
export const STATION_SCOPES: readonly AgentScope[] = ["read", "sync"];
/** `waiting`: its code isn't exchanged yet; `code_expired`: nor will it be. */
export type AgentState = "live" | "waiting" | "code_expired" | "expired" | "revoked";

export type AgentSession = {
  id: number;
  label: string;
  role: AgentRole;
  /** A manager's issue keys; [] = any issue (a lead and a station have none). */
  lane: string[];
  scopes: AgentScope[];
  /** The user it acts for. */
  for: string;
  /** What its rows and events say: `manager-2 for admin`. */
  name: string;
  state: AgentState;
  created: string;
  expires_at: string;
  code_expires_at: string;
  exchanged_at: string | null;
  revoked_at: string | null;
  revoked_by: string;
  last_call_at: string | null;
  last_call: string;
  holds_seat: boolean;
};

export type LeadSeat = {
  holder: "user" | "agent";
  session: number | null;
  label: string;
  taken_by: string;
  taken_at: string | null;
};

export type AgentSessions = { sessions: AgentSession[]; seat: LeadSeat; default_hours: number; code_minutes: number };

export type NewAgentSession = {
  role: AgentRole;
  label?: string;
  lane?: string[];
  scopes: AgentScope[];
  expires_hours?: number;
};

const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const getAgentSessions = () => apiRequest<AgentSessions>("/agent/sessions/");

/** A new session and its start code, in this answer only. */
export const createAgentSession = (fields: NewAgentSession) =>
  apiRequest<{ session: AgentSession; code: string }>("/agent/sessions/", post(fields));

/** End it now: its token gets 401 from then on, and a seat it held is the user's again. */
export const revokeAgentSession = (id: number) =>
  apiRequest<{ session: AgentSession; seat: LeadSeat }>(`/agent/sessions/${id}/revoke/`, post({}));

/** Take the lead seat for the user. */
export const takeLeadSeat = () => apiRequest<LeadSeat>("/agent/lead-seat/", post({}));
