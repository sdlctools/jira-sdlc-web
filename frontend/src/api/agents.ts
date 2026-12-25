/**
 * Agent sessions (JSW-41, `backend/server/core/agents.py`, `core/actors.py`): a coding assistant's identity in the
 * app. Staff create one (a role, a lane, its scopes) and get its start code once; the agent trades the code for a
 * bearer token (`POST agent/exchange/`). Listing, creating and revoking are staff only. A lead conversation (JSW-55)
 * is a session too, made in the Lead view (`api/lead.ts`), never here.
 */
import { apiRequest } from "./client";

/** What an agent may hold (`core.actors.SCOPES`); `plan` is the lead conversation's only; `backlog` (JSW-100) is granted on purpose, never by default. */
export const AGENT_SCOPES = ["read", "run", "answer", "sync", "command", "plan", "merge", "backlog"] as const;
export type AgentScope = (typeof AGENT_SCOPES)[number];
export type AgentRole = "lead" | "manager" | "station";
/** What Settings → Agents creates (`core.agents.CREATABLE`): a lead is made in the Lead view. */
export type CreatableRole = Exclude<AgentRole, "lead">;
/** What a station session may hold (JSW-45, `core.agents.STATION_SCOPES`): a hub's read of this station, `read` only (JSW-100). */
export const STATION_SCOPES: readonly AgentScope[] = ["read"];
/** `waiting`: its code isn't exchanged yet; `code_expired`: nor will it be; `handed_over`: a lead, to the next one;
 * `replaced`: its conversation signed in again by a link (`api/loginRequests.ts`). */
export type AgentState = "live" | "waiting" | "code_expired" | "expired" | "revoked" | "handed_over" | "replaced";

/** A lead's away grant as it stands now (`core.agents.away`, JSW-55). */
export type AwayGrant = {
  /** The switch, its end not passed. */
  on: boolean;
  until: string | null;
  /** It ran out at `until`. */
  ended: boolean;
  boxes: Record<string, boolean>;
  /** The boxes the lead may use this moment. */
  in_force: string[];
  set_by: string;
  set_at: string | null;
};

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
  /** Null: no expiry (a lead conversation). */
  expires_at: string | null;
  /** A station's token was last traded for a new one by its hub (it renews itself); null: never. */
  renewed_at: string | null;
  code_expires_at: string;
  exchanged_at: string | null;
  revoked_at: string | null;
  revoked_by: string;
  /** How it ended: `revoked`, `handover` (a lead's, to the next lead) or `replaced`; "" while it hasn't. */
  ended_how: "" | "revoked" | "handover" | "replaced";
  /** The Claude Code conversation it is bound to; "" for none. */
  conversation_id: string;
  last_call_at: string | null;
  last_call: string;
  /** It is the live lead conversation, who shares the seat with the user. */
  holds_seat: boolean;
  /** A lead's away grant; null for the others. */
  away: AwayGrant | null;
};

/** `station_hours`: a station session's default life, the most it may be: how long its PC may be off with no re-pair. */
export type AgentSessions = { sessions: AgentSession[]; default_hours: number; station_hours: number; code_minutes: number };

export type NewAgentSession = {
  role: CreatableRole;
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

/** End it now (a lead conversation too): its token gets 401 from then on. */
export const revokeAgentSession = (id: number) =>
  apiRequest<{ session: AgentSession }>(`/agent/sessions/${id}/revoke/`, post({}));
