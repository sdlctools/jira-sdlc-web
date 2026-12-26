/** A timeline's live read (JSW-48): its page, read again on its events, a live run's activity patched in. */
import { useEffect, useState } from "react";

import { eventHub, isActivity, type AppEvent } from "../../api/events";
import type { RunActivity } from "../../api/setup";
import type { TimelineEntry, TimelinePage } from "../../api/timeline";
import { TIMELINE_POLL_MS } from "../shared/pollPeriods";
import { useEventRefresh } from "../shared/useEventRefresh";

/** How many steps an issue's timeline reads at a time (newest first; "Show earlier steps" reads more). */
export const ISSUE_TIMELINE_PAGE = 100;

/** Beats of `run.activity` (JSW-47) patched into the running runs they name: what each stream last showed, without a
 * read. Another station's run is left out: its id there may be one of this hub's runs. */
export function patchActivity(page: TimelinePage, beats: AppEvent[]): TimelinePage {
  const latest = new Map<number, RunActivity>();
  for (const beat of beats) if (beat.subject_type === "Run") latest.set(beat.subject_id, beat.payload as unknown as RunActivity);
  if (latest.size === 0) return page;
  return {
    ...page,
    results: page.results.map((entry) => {
      const activity = entry.kind === "run" && entry.detail.station_run === undefined ? latest.get(entry.detail.run) : undefined;
      if (entry.kind !== "run" || activity === undefined || entry.detail.status !== "running") return entry;
      return { ...entry, detail: { ...entry.detail, activity, last_line_at: activity.at ?? entry.detail.last_line_at } };
    }),
  };
}

const isRun = (entry: TimelineEntry): entry is Extract<TimelineEntry, { kind: "run" }> => entry.kind === "run";

/**
 * **A timeline, live**: `load` read once per `key` (the last page stays on screen until the new one answers), then
 * again on each burst of events `match` accepts, given the page shown (`useEventRefresh`). While a run runs its activity is asked for
 * (`wantActivity`) and patched in as it comes, never read again for it; while one is going and the stream is down, it
 * polls.
 */
export function useTimelineFeed(
  load: () => Promise<TimelinePage>,
  key: string,
  match: (event: AppEvent, shown: TimelinePage | undefined) => boolean,
) {
  const [read, setRead] = useState<{ key: string; page: TimelinePage } | null>(null);
  const [failed, setFailed] = useState<{ key: string; error: unknown } | null>(null);
  useEffect(() => {
    let live = true;
    load().then(
      (page) => live && setRead({ key, page }),
      (error: unknown) => live && setFailed({ key, error }),
    );
    return () => {
      live = false;
    };
    // `load` is a fresh closure every render; `key` says when it asks for something else.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const page = read?.page;
  const current = read?.key === key;
  const runs = page?.results.filter(isRun) ?? [];
  const running = runs.some((e) => e.detail.status === "running");
  const going = running || runs.some((e) => e.detail.status === "queued");

  useEffect(() => (running ? eventHub().wantActivity() : undefined), [running]);

  useEventRefresh(
    (event) => match(event, page),
    (events) => {
      const beats = events.filter(isActivity);
      if (beats.length > 0 && page !== undefined && current) setRead({ key, page: patchActivity(page, beats) });
      if (events.length === 0 || beats.length < events.length) {
        load().then((next) => setRead({ key, page: next }), () => undefined);
      }
    },
    { active: going, fallbackMs: TIMELINE_POLL_MS },
  );
  const error = !current && failed?.key === key ? failed.error : undefined;
  return { page: error === undefined ? page : undefined, loading: !current, error };
}
