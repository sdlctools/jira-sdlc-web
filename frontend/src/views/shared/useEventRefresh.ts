import { useEffect, useRef, useSyncExternalStore } from "react";

import { eventHub, type AppEvent } from "../../api/events";

/** Whether the tab's event stream is open (`api/events.ts`): while it is, no screen polls. */
export function useStreamUp(): boolean {
  const hub = eventHub();
  return useSyncExternalStore(hub.onStatus, () => hub.up, () => false);
}

export type EventRefreshOptions = {
  /** Something the screen shows is going (a run, an op, a check): the fallback poll runs only then. */
  active: boolean;
  /** The fallback poll's period, only while the stream is down. */
  fallbackMs: number;
  /** Poll even while the stream is up (a run panel whose own stream isn't open). */
  pollWhileUp?: boolean;
};

/**
 * **Read again what an event names** (JSW-42): `refetch` runs once for every burst of events `match` accepts (the tab's
 * one stream, `api/events.ts`), with the burst's events (`[]` for a poll), whenever the screen is mounted: it updates
 * live without polling. While the stream is down and `active`, `refetch` runs every `fallbackMs` instead; when the
 * stream comes back, once more (what changed while it was down). `match` and `refetch` may be fresh closures.
 */
export function useEventRefresh(
  match: (event: AppEvent) => boolean,
  refetch: (events: AppEvent[]) => void,
  { active, fallbackMs, pollWhileUp = false }: EventRefreshOptions,
) {
  const up = useStreamUp();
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

  const polling = active && (!up || pollWhileUp);
  useEffect(() => {
    if (!polling) return;
    const timer = setInterval(() => latest.current.refetch([]), fallbackMs);
    return () => clearInterval(timer);
  }, [polling, fallbackMs]);
}

/** `match` helpers: an event of one of `families` (`"run."`, `"landing."`), of the project `slug` when given. */
export const ofFamilies = (families: readonly string[], slug?: string) => (event: AppEvent) =>
  (slug === undefined || event.project_slug === slug) && families.some((family) => event.type.startsWith(family));
