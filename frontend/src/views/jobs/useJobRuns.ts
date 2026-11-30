import { useEffect, useRef, useState } from "react";

import { eventHub, isActivity, type AppEvent } from "../../api/events";
import { answerAsk, getRun, getRunStream, type AskDecision, type RunAsk, type RunEntry } from "../../api/setup";
import type { JobRun } from "../../api/jobs";
import { useEventRefresh } from "../shared/useEventRefresh";

/** How many of a run's entries the page keeps: the tile shows the last few, the transcript the rest. */
export const KEEP_ENTRIES = 2000;

export type RunLog = { entries: RunEntry[]; asks: RunAsk[] };

type Cursor = { offset: number; line: number | null; unfollow: (() => void) | null };

const isLiveRun = (run: JobRun) => run.status === "queued" || run.status === "running";

/**
 * **A job's runs, followed together** (JSW-62): each run's transcript read once from its stream file (the JSON follow,
 * by byte offset), then, while it runs, its lines from the tab's one event stream (`followRun`: every run of the job on
 * the same connection), and its asks read again on its `ask.*` events. A run that ends is read one last time.
 * `answer` answers one of a run's cards in place.
 */
export function useJobRuns(slug: string, runs: readonly JobRun[]) {
  const [logs, setLogs] = useState<Record<number, RunLog>>({});
  const cursors = useRef(new Map<number, Cursor>());
  const key = runs.map((r) => `${r.id}:${r.status}`).join(",");

  useEffect(() => {
    let stopped = false;
    const append = (id: number, more: RunEntry[], asks?: RunAsk[]) =>
      setLogs((before) => {
        const had = before[id] ?? { entries: [], asks: [] };
        const entries = more.length === 0 ? had.entries : [...had.entries, ...more].slice(-KEEP_ENTRIES);
        return { ...before, [id]: { entries, asks: asks ?? had.asks } };
      });
    const read = (id: number) => {
      const at = cursors.current.get(id);
      if (at === undefined) return Promise.resolve();
      const from = at.offset;
      return getRunStream(slug, id, from).then(
        (stream) => {
          if (stopped || at.offset !== from) return;
          at.offset = stream.offset;
          at.line = at.line === null || stream.lines === undefined ? null : at.line + stream.lines;
          append(id, stream.entries, stream.asks);
        },
        () => undefined,
      );
    };
    const follow = (id: number) => {
      const at = cursors.current.get(id);
      if (at === undefined || at.unfollow !== null || at.line === null || stopped) return;
      at.unfollow = eventHub().followRun<RunEntry>(id, at.line, {
        line: (line) => {
          if (at.line !== null && line.line <= at.line) return;
          at.line = line.line;
          at.offset = line.offset;
          append(id, line.entries);
        },
        end: () => {
          at.unfollow?.();
          at.unfollow = null;
          void read(id);
        },
      });
    };
    for (const run of runs) {
      let at = cursors.current.get(run.id);
      if (at === undefined) {
        at = { offset: 0, line: 0, unfollow: null };
        cursors.current.set(run.id, at);
        void read(run.id).then(() => (run.status === "running" ? follow(run.id) : undefined));
      } else if (run.status === "running" && at.unfollow === null) {
        void read(run.id).then(() => follow(run.id));
      } else if (!isLiveRun(run) && at.unfollow !== null) {
        at.unfollow();
        at.unfollow = null;
        void read(run.id);
      }
    }
    return () => {
      stopped = true;
    };
    // `key` says when a run starts, ends or appears; `runs` is read through it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug, key]);

  // Unfollow every run when the page goes.
  useEffect(() => {
    const all = cursors.current;
    return () => {
      for (const at of all.values()) at.unfollow?.();
      all.clear();
    };
  }, []);

  // A run's cards, read again when one is filed or answered.
  const ids = new Set(runs.map((r) => r.id));
  useEventRefresh(
    (event: AppEvent) => !isActivity(event) && event.type.startsWith("ask.") && ids.has(Number(event.payload.run)),
    (events) => {
      for (const id of new Set(events.map((e) => Number(e.payload.run)))) {
        void getRun(id).then((detail) => setLogs((before) => ({ ...before, [id]: { entries: before[id]?.entries ?? [], asks: detail.asks } })), () => undefined);
      }
    },
    { active: runs.some(isLiveRun), fallbackMs: 5000 },
  );

  const answer = async (runId: number, ask: RunAsk, decision: AskDecision) => {
    const decided = await answerAsk(slug, runId, ask.id, decision);
    setLogs((before) => {
      const had = before[runId] ?? { entries: [], asks: [] };
      return { ...before, [runId]: { ...had, asks: had.asks.map((a) => (a.id === decided.id ? decided : a)) } };
    });
  };

  return { logs, answer };
}
