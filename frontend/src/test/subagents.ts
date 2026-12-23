import type { PlaygroundAgents, Subagent, SubagentBatch, SubagentCaller, UnlinkedSubagent } from "../api/types";

const AT = "2026-12-23T18:40:00Z";

/** A subagent that finished, unless said otherwise. */
export const subagent = (id: string, over: Partial<Subagent> = {}): Subagent => ({
  id, session: "conv-1", parent: "", description: `Do ${id}`, type: "general-purpose", model: "claude-opus-5-6", effort: "high",
  started: AT, ended: "2026-12-23T18:44:02Z", idle_s: 0, cost_usd: 1.9, state: "finished", error: "", doing: null, transcript: true, ...over,
});

export const batch = (id: string, agents: Subagent[], over: Partial<SubagentBatch> = {}): SubagentBatch => ({ id, at: AT, text: `Message ${id}`, run: null, agents, ...over });

const costs = (agents: Subagent[]) => {
  const known = agents.flatMap((a) => (a.cost_usd === null ? [] : [a.cost_usd]));
  return { agents: agents.length, cost_usd: known.length === 0 ? null : known.reduce((a, b) => a + b, 0), unknown: agents.length - known.length };
};
export const leadCaller = (batches: SubagentBatch[], over: Partial<SubagentCaller> = {}): SubagentCaller =>
  ({ kind: "lead", id: "conv-1", label: "lead-56", number: null, chat_cost_usd: null, batches, ...costs(batches.flatMap((b) => b.agents)), ...over });
export const chatCaller = (batches: SubagentBatch[], over: Partial<SubagentCaller> = {}): SubagentCaller =>
  ({ kind: "chat", id: "60", label: "", number: 1, chat_cost_usd: 7.6, batches, ...costs(batches.flatMap((b) => b.agents)), ...over });
export const unlinked = (id: string, over: Partial<UnlinkedSubagent> = {}): UnlinkedSubagent =>
  ({ ...subagent(id), session: "conv-old", lead: { label: "lead-55", session: "conv-old" }, ...over });

/** What `GET playgrounds/5/agents/` answers. */
export const playgroundAgents = (callers: SubagentCaller[] = [], over: Partial<PlaygroundAgents> = {}): PlaygroundAgents => ({
  callers, unlinked: [], agents: callers.reduce((n, c) => n + c.agents, 0), chats: 1, live: null,
  working: callers.flatMap((c) => c.batches.flatMap((b) => b.agents)).filter((a) => a.state === "working").length,
  holding: [], refusal: "", cost: { cost_usd: 7.6, unknown: 0 }, ...over,
});
