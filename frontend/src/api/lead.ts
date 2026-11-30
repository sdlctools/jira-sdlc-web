/**
 * The lead conversation and away mode (JSW-55, `backend/server/core/agents.py`): the one Claude Code conversation the
 * user plans with. Staff make one here and get its start code once, with the line that starts it
 * (`claude --plugin-dir … --append-system-prompt '<instructions>' '/jira-sdlc:lead <code>` + newline + `<the recap>'`);
 * binding it ends the previous lead (the handover). Away mode is what the user lets the live lead do while they are
 * away: a switch, a box per action, an optional end. JSW-56 (`core/lead_start.py`, `core/recap.py`): the standing
 * instructions (versioned), each lead's handover brief (or none, and a late one made from its conversation), the recap.
 */
import type { AgentSession } from "./agents";
import { apiRequest } from "./client";

export type LeadRef = { id: number; label: string };

export type ConversationRef = { id: number; project: string; cost_usd: number | null };

/** A lead's handover brief (its latest version): `lead` written by the lead, `late` made from its conversation. */
export type Handover = { version: number; text: string; how: "lead" | "late"; by: string; at: string; run: number | null };

/** A late handover's run (a fork of the lead's conversation). */
export type HandoverRun = {
  id: number; status: string; outcome: string; by: string; created: string; finished: string | null;
  cost_usd: number | null; error: string; session_id: string; project: string;
};

export type LeadConversation = AgentSession & {
  /** The lead it took over from, and the one that took over from it. */
  previous: LeadRef | null;
  next: LeadRef | null;
  /** Its conversation in the app's transcript read model; null until it is synced. Its cost: null when unmeasured. */
  conversation: ConversationRef | null;
  /** The standing instructions' version its start line carried; null: none. */
  instructions_version: number | null;
  /** Its brief, with how many versions it has; null: no handover. */
  handover: (Handover & { versions: number }) | null;
  handover_run: HandoverRun | null;
  /** A late handover's own conversation (the fork). */
  handover_conversation: ConversationRef | null;
  /** The recap its line carried: whose, its size, what was cut; null: it had no predecessor. */
  start_recap: { of: LeadRef | null; chars: number; cut: string } | null;
};

export type Instructions = { version: number | null; text: string; by: string; at: string | null;
  versions?: { version: number; by: string; at: string; chars: number }[] };

/** One of away mode's boxes (`core.agents.AWAY_BOXES`); `available` false: designed, nothing to grant yet. */
export type AwayBox = { box: string; name: string; what: string; risky: boolean; available: boolean };

export type LeadView = {
  lead: LeadConversation | null;
  /** Made, their code not exchanged yet. */
  waiting: LeadConversation[];
  past: LeadConversation[];
  boxes: AwayBox[];
  code_minutes: number;
  instructions: Instructions;
  /** Whose recap a new lead would start with; the view asks for its handover first when it has none. */
  predecessor: { id: number; label: string; live: boolean; handover: boolean; handover_run: HandoverRun | null } | null;
};

export type LeadDetail = LeadConversation & { handovers: Handover[]; start_recap_text: string };

export type HandoverEstimate = {
  available: boolean; reason: string; context: number | null; model: string;
  /** Where the model came from, in words: the one it used, or its last turn's of several (the server's English). */
  model_from: string; cost_usd: number | null;
  project: string | null; cwd: string;
};

export type AwaySetting = { on: boolean; boxes: string[]; until: string | null };

const send = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const getLeadView = () => apiRequest<LeadView>("/agent/lead/");

/** A new lead conversation: its start code and the line to run, in this answer only. It ends nobody until bound. */
export const createLeadConversation = () =>
  apiRequest<{ session: AgentSession; code: string; command: string }>("/agent/lead/", send("POST", {}));

/** Set the live lead's away grant; the answer is the view again. */
export const setAway = (setting: AwaySetting) => apiRequest<LeadView>("/agent/lead/away/", send("PUT", setting));

export const getInstructions = () => apiRequest<Instructions>("/agent/lead/instructions/");

/** A new version of the standing instructions (409 when the text is the current one). */
export const saveInstructions = (text: string) => apiRequest<Instructions>("/agent/lead/instructions/", send("PUT", { text }));

/** One lead: every version of its brief and the recap its line carried. */
export const getLeadDetail = (id: number) => apiRequest<LeadDetail>(`/agent/lead/${id}/`);

/** What a late handover for this lead would cost, and whether it can be made on this station. */
export const getHandoverEstimate = (id: number) => apiRequest<HandoverEstimate>(`/agent/lead/${id}/handover-run/`);

/** Queue the late handover: a headless fork of the lead's conversation. */
export const queueHandoverRun = (id: number) => apiRequest<{ run: HandoverRun }>(`/agent/lead/${id}/handover-run/`, send("POST", {}));

/** A lead's window as the app's scripted recap, in Markdown. */
export const getLeadRecap = (id: number) =>
  apiRequest<{ markdown: string }>(`/recap/?session=${encodeURIComponent(String(id))}&as=markdown`);
