import { useCallback, useEffect, useRef, useState } from "react";

import { isActivity, type AppEvent } from "../../api/events";
import type { PlaygroundAgents, Subagent, SubagentConversation, TranscriptEntry, UnlinkedSubagent } from "../../api/types";
import { getPlaygroundAgent, getPlaygroundAgents } from "../../api/workspace";
import { SUBAGENTS_POLL_MS } from "../shared/pollPeriods";
import { useEventRefresh } from "../shared/useEventRefresh";

/** What may change a playground's subagents: a turn of its project's playgrounds, or one linked to this playground. */
const aboutAgents = (slug: string, instanceId: number, live: number | null) => (event: AppEvent) =>
  !isActivity(event) &&
  ((event.type === "instance.agent_linked" && event.subject_id === instanceId) ||
    (event.subject_type === "Run" && (event.subject_id === live || (event.project_slug === slug && event.payload.kind === "playground"))));

/**
 * **A playground's subagents**, read from the server: on opening, on its turns' events and a link's, and every few
 * seconds while something may change them that no event tells of: one works, or a chat's turn that may start some.
 */
export function usePlaygroundAgents(slug: string, instanceId: number) {
  const [held, setHeld] = useState<{ id: number; data?: PlaygroundAgents; error?: unknown }>({ id: instanceId });
  const order = useRef({ asked: 0, applied: 0 });
  const load = useCallback(() => {
    const n = ++order.current.asked;
    const applies = () => { const ok = n > order.current.applied; if (ok) order.current.applied = n; return ok; };
    return getPlaygroundAgents(instanceId).then(
      (data) => { if (applies()) setHeld({ id: instanceId, data }); },
      (error: unknown) => { if (applies()) setHeld((was) => ({ id: instanceId, data: was.id === instanceId ? was.data : undefined, error })); },
    );
  }, [instanceId]);
  useEffect(() => { void load(); }, [load]);
  const { data, error } = held.id === instanceId ? held : { data: undefined, error: undefined };
  const moving = data !== undefined && (data.live !== null || data.working > 0 || data.unlinked.some((a) => a.state === "working"));
  useEventRefresh(aboutAgents(slug, instanceId, data?.live ?? null), () => void load(), { active: moving, fallbackMs: SUBAGENTS_POLL_MS, pollWhileUp: true });
  return { data, error, load };
}

export type PlaygroundAgentsRead = ReturnType<typeof usePlaygroundAgents>;

/** **One subagent, opened**: its conversation so far, then what it adds while it works. Mounted per subagent (a `key`). */
export function useSubagent(instanceId: number, id: string, session: string) {
  const [agent, setAgent] = useState<Subagent | UnlinkedSubagent | null>(null);
  const [entries, setEntries] = useState<TranscriptEntry[]>([]);
  const [failed, setFailed] = useState(false);
  const at = useRef({ offset: 0, busy: false });
  const load = useCallback(() => {
    if (at.current.busy) return;  // the next asks from where this one ends
    at.current.busy = true;
    getPlaygroundAgent(instanceId, id, session, at.current.offset).then(
      (more: SubagentConversation) => {
        at.current = { offset: more.offset, busy: false };
        setAgent(more.agent);
        setFailed(false);
        if (more.entries.length > 0) setEntries((before) => [...before, ...more.entries]);
      },
      () => { at.current.busy = false; setFailed(true); },
    );
  }, [instanceId, id, session]);
  useEffect(() => load(), [load]);
  useEventRefresh((event) => event.type === "instance.agent_linked" && event.subject_id === instanceId, load,
    { active: agent?.state === "working", fallbackMs: SUBAGENTS_POLL_MS, pollWhileUp: true });
  return { agent, entries, failed: failed && agent === null, load };
}
