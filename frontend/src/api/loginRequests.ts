/**
 * Signing in by a link (backlog item 49, `backend/server/core/login_requests.py`): a session asks (`jsw login
 * --request`), the user allows or denies it here, and the session gets its token by itself. Staff only; the session's
 * own calls (asking, waiting, collecting) are `jsw`'s, never this app's.
 */
import type { AgentScope } from "./agents";
import { apiRequest } from "./client";

/** `allowed`: its token isn't collected yet; `ended`: nobody answered in time, or the session asked again. */
export type LoginRequestState = "pending" | "allowed" | "denied" | "ended" | "collected";

export type LoginRequest = {
  id: string;
  state: LoginRequestState;
  /** The session showed the same one: the user compares them. */
  check: string;
  /** What it calls itself, as the app cut it; "" for no name. */
  label: string;
  scopes: AgentScope[];
  /** The issues it asks for; [] = any issue. */
  lane: string[];
  hours: number;
  created: string;
  expires_at: string;
  /** Seconds until it ends, by the server's clock. */
  ends_in_s: number;
  /** The conversation it says it comes from; "" for none. */
  conversation_id: string;
  /** That conversation in the app, once synced. */
  conversation: { id: number; project: string } | null;
  address: string;
  /** The session this conversation is signed in with now, which allowing ends. */
  replaces: { label: string; expires_at: string } | null;
  allowed_scopes: AgentScope[];
  allowed_hours: number | null;
  answered_by: string;
  answered_at: string | null;
  /** Once collected: who it is now. */
  session: { id: number; label: string; expires_at: string } | null;
};

const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const at = (id: string) => `/agent/requests/${encodeURIComponent(id)}/`;

/** The requests waiting for an answer, oldest first. */
export const listLoginRequests = () => apiRequest<{ requests: LoginRequest[] }>("/agent/requests/");

export const getLoginRequest = (id: string) => apiRequest<LoginRequest>(at(id));

/** Allow it, with what it asked for or less. */
export const allowLoginRequest = (id: string, allowed: { scopes: AgentScope[]; hours: number }) =>
  apiRequest<LoginRequest>(`${at(id)}allow/`, post(allowed));

export const denyLoginRequest = (id: string) => apiRequest<LoginRequest>(`${at(id)}deny/`, post({}));
