/**
 * The lead conversation and away mode (JSW-55, `backend/server/core/agents.py`): the one Claude Code conversation the
 * user plans with. Staff make one here and get its start code once, with the line that starts it
 * (`claude "/jira-sdlc:lead <code>"`); binding it ends the previous lead (the handover). Away mode is what the user
 * lets the live lead do while they are away: a switch, a box per action, an optional end. All of it is staff only.
 */
import type { AgentSession } from "./agents";
import { apiRequest } from "./client";

export type LeadRef = { id: number; label: string };

export type LeadConversation = AgentSession & {
  /** The lead it took over from, and the one that took over from it. */
  previous: LeadRef | null;
  next: LeadRef | null;
  /** Its conversation in the app's transcript read model; null until it is synced. Its cost: null when unmeasured. */
  conversation: { id: number; project: string; cost_usd: number | null } | null;
};

/** One of away mode's boxes (`core.agents.AWAY_BOXES`); `available` false: designed, nothing to grant yet. */
export type AwayBox = { box: string; name: string; what: string; risky: boolean; available: boolean };

export type LeadView = {
  lead: LeadConversation | null;
  /** Made, their code not exchanged yet. */
  waiting: LeadConversation[];
  past: LeadConversation[];
  boxes: AwayBox[];
  code_minutes: number;
  /** The line that starts a lead conversation, `{code}` for its code. */
  command: string;
};

export type AwaySetting = { on: boolean; boxes: string[]; until: string | null };

const send = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const getLeadView = () => apiRequest<LeadView>("/agent/lead/");

/** A new lead conversation: its start code and the line to run, in this answer only. It ends nobody until bound. */
export const createLeadConversation = () =>
  apiRequest<{ session: AgentSession; code: string; command: string }>("/agent/lead/", send("POST", {}));

/** Set the live lead's away grant; the answer is the view again. */
export const setAway = (setting: AwaySetting) => apiRequest<LeadView>("/agent/lead/away/", send("PUT", setting));
