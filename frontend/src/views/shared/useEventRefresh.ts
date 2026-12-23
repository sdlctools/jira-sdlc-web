import { useEffect, useRef, useSyncExternalStore } from "react";

import { eventHub, isActivity, type AppEvent, type StreamState } from "../../api/events";

/** The tab's event stream (`api/events.ts`): `up` (no screen polls), `down` (they poll while something is going) or
 * `hidden` (the tab is hidden: closed, and nothing polls). */
export function useStreamState(): StreamState {
  const hub = eventHub();
  return useSyncExternalStore(hub.onStatus, () => hub.state, () => "down");
}

/** The fallback poll, for a screen that shows something going. Without it the screen reads on events only. */
export type EventRefreshPoll = {
  /** Something the screen shows is going (a run, an op, a check): the poll runs only then. */
  active: boolean;
  /** Its period (`pollPeriods.ts`), only while the stream is down (never while the tab is hidden). */
  fallbackMs: number;
  /** Poll even while the stream is up, for what the stream doesn't carry. `useRun`: a live run's lines come on it only
   * once the panel follows them (`followRun`, after its first read, and only when that read said which line it ended
   * on). A playground's subagents (`usePlaygroundAgents`, and the chat that waits for one): Claude Code writes their
   * files, and no event says so. */
  pollWhileUp?: boolean;
};

/**
 * **Read again what an event names** (JSW-42): `refetch` runs once for every burst of events `match` accepts (the tab's
 * one stream, `api/events.ts`), with the burst's events (`[]` for a poll), whenever the screen is mounted: it updates
 * live without polling. With `poll`, while the stream is down and `poll.active`, `refetch` runs every `poll.fallbackMs`
 * instead; while the tab is hidden, never (the stream is closed, and resumes from its last id once visible). When the
 * stream comes back up, `refetch` runs once more if `poll.active` (what changed meanwhile). Without `poll`, events
 * only. `match` and `refetch` may be fresh closures.
 */
export function useEventRefresh(
  match: (event: AppEvent) => boolean,
  refetch: (events: AppEvent[]) => void,
  poll?: EventRefreshPoll,
) {
  const active = poll?.active ?? false;
  const fallbackMs = poll?.fallbackMs ?? 0;
  const pollWhileUp = poll?.pollWhileUp ?? false;
  const state = useStreamState();
  const up = state === "up";
  const latest = useRef({ match, refetch });
  useEffect(() => {
    latest.current = { match, refetch };
  });

  useEffect(() => {
    let burst: AppEvent[] | null = null;
    return eventHub().subscribe((event) => {
      if (!latest.current.match(event)) return;
      if (burst !== null) {
        burst.push(event);
        return;
      }
      // A burst of events (a run's end and its sync's) is read once.
      burst = [event];
      queueMicrotask(() => {
        const events = burst ?? [];
        burst = null;
        latest.current.refetch(events);
      });
    });
  }, []);

  const wasUp = useRef(up);
  useEffect(() => {
    if (up && !wasUp.current && active) latest.current.refetch([]);
    wasUp.current = up;
  }, [up, active]);

  const polling = active && (state === "down" || (up && pollWhileUp));
  useEffect(() => {
    if (!polling) return;
    const timer = setInterval(() => latest.current.refetch([]), fallbackMs);
    return () => clearInterval(timer);
  }, [polling, fallbackMs]);
}

/** `match` helpers: an event of one of `families` (`"run."`, `"landing."`), of the project `slug` when given. A live
 * run's activity (`run.activity`, JSW-47) isn't one: it is a heartbeat, which a screen that asked for it patches in. */
export const ofFamilies = (families: readonly string[], slug?: string) => (event: AppEvent) =>
  !isActivity(event) && (slug === undefined || event.project_slug === slug) && families.some((family) => event.type.startsWith(family));
