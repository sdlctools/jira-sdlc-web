import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { isActivity } from "../../api/events";
import { getConvertRuns, type SetupRun } from "../../api/setup";
import type { ChatTurn } from "../../api/types";
import { getPlaygroundTurns } from "../../api/workspace";
import { LIVE_POLL_MS } from "../shared/pollPeriods";
import { useEventRefresh } from "../shared/useEventRefresh";
import { isLive } from "./useSetupRun";

export type PlaygroundRun = ChatTurn | SetupRun;
type Held = { runs: PlaygroundRun[]; older: number };

/** A turn of a chat, not a conversion: it has its chat and its message. */
export const isTurn = (run: SetupRun): run is ChatTurn => run.kind === "playground";

/**
 * **Every run of a playground**, the newest first: its chats' turns and its conversions, whoever started them. Read on
 * opening, on their events, and every few seconds while one is under way (its row's figures move). `older`: the turns
 * the server left out.
 */
export function usePlaygroundRuns(slug: string, instanceId: number) {
  const [held, setHeld] = useState<Held | null>(null);
  const [failed, setFailed] = useState(false);
  const order = useRef({ asked: 0, applied: 0 });
  const load = useCallback(() => {
    const n = ++order.current.asked;
    Promise.all([getPlaygroundTurns(instanceId), getConvertRuns(slug, instanceId)]).then(
      ([chat, converts]) => {
        if (n < order.current.applied) return;
        order.current.applied = n;
        const runs = [...chat.turns, ...converts.history].toSorted((a, b) => b.created.localeCompare(a.created) || b.id - a.id);
        setHeld({ runs, older: chat.count - chat.turns.length });
        setFailed(false);
      },
      () => { if (n > order.current.applied) setFailed(true); },
    );
  }, [slug, instanceId]);
  useEffect(() => load(), [load]);
  const ids = useMemo(() => new Set(held?.runs.map((run) => run.id)), [held]);
  useEventRefresh(
    (event) => !isActivity(event) && ((event.type.startsWith("ask.") && ids.has(Number(event.payload.run))) || (event.subject_type === "Run"
      && (ids.has(event.subject_id) || (event.project_slug === slug && (event.payload.kind === "playground" || event.payload.kind === "convert"))))),
    load,
    { active: held?.runs.some(isLive) ?? false, fallbackMs: LIVE_POLL_MS, pollWhileUp: true },
  );
  return { runs: held?.runs, older: held?.older ?? 0, failed: failed && held === null };
}
