import { useEffect, useRef, useState } from "react";

import { refusalText } from "../../api/client";
import { eventHub, isActivity, type AppEvent } from "../../api/events";
import {
  answerAsk,
  cancelRun,
  getRun,
  getRunStream,
  requestRun,
  resumeRun,
  reviseRun,
  type AskDecision,
  type RunActivity,
  type RunAsk,
  type RunEntry,
  type SetupRun,
  type SetupRunKind,
} from "../../api/setup";
import { RUN_POLL_MS } from "../shared/pollPeriods";
import { useEventRefresh, useStreamState } from "../shared/useEventRefresh";

/** An event about run `runId`: its own (`run.*`, `setup_run.*`), or one of its asks'; never its activity (JSW-47),
 * which `useRun` patches in rather than reading the run again. */
export const aboutRun = (runId: number | null) => (event: AppEvent) =>
  runId !== null && !isActivity(event) &&
  ((event.subject_type === "Run" && event.subject_id === runId) || (event.type.startsWith("ask.") && event.payload.run === runId));

/** A `run.activity` event's payload as the run's `activity`, or null when it isn't one. */
export const activityOf = (event: AppEvent): RunActivity | null => {
  if (!isActivity(event)) return null;
  const p = event.payload;
  return {
    at: typeof p.at === "string" ? p.at : null,
    tool: typeof p.tool === "string" ? p.tool : "",
    turns: typeof p.turns === "number" ? p.turns : 0,
    context: typeof p.context === "number" ? p.context : null,
    cost_usd: typeof p.cost_usd === "number" ? p.cost_usd : null,
  };
};

/** The order a run's answers were asked in (`useRun`): the next number, and the newest applied. */
type Order = { next: number; applied: number };
const take = (order: Order) => order.next++;
/** Answer `n` applies unless one asked after it already did; applying it makes it the newest. */
const applies = (order: Order, n: number) => {
  if (n < order.applied) return false;
  order.applied = n;
  return true;
};

export const isLive = (run: SetupRun | null) => run !== null && (run.status === "queued" || run.status === "running");

/** How a run starts: with the profile picked for it, or null for the project's default. */
export type RunSource = { start: (note: string, profile: number | null) => Promise<SetupRun> };

/** A run of this project's Setup step `kind` queued after run `after` (`setup_run.queued`: its payload names the kind). */
export const newerSetupRun = (slug: string, kind: SetupRunKind, after: number | null) => (event: AppEvent) =>
  event.type === "setup_run.queued" && event.project_slug === slug && event.payload.kind === kind &&
  event.subject_type === "Run" && (after === null || event.subject_id > after);

/**
 * **One kind of setup run, followed** (docs/onboarding.md §6.1): the latest run of `kind`, followed by `useRun`. A run
 * of the same kind queued anywhere else (another tab, `jsw`, a terminal's app) is shown once its `setup_run.queued`
 * arrives: the step follows the newest (JSW-67).
 */
export function useSetupRun(slug: string, kind: SetupRunKind, initial: SetupRun | null) {
  const follow = useRun(slug, initial, { start: (note, profile) => requestRun(slug, kind, note, profile) });
  const { show } = follow;
  useEventRefresh(newerSetupRun(slug, kind, follow.run?.id ?? null), (events) => {
    const newest = Math.max(...events.map((e) => e.subject_id));
    getRun(newest).then(show, () => undefined);
  });
  return follow;
}

/**
 * **A run, followed** (any kind: a Setup step's, an executor's in an issue's worktree): its transcript read from the
 * server's stream file (so nothing is read twice and a reload loses nothing), what it asked (slice 4b),
 * `start(note, profile)`, `cancel()`, `answer(ask, …)` and `revise(note)` (ask for changes: a run that resumes this one's
 * session, slice 4c). First the transcript so far (the JSON follow, by byte offset); while the run is live, the rest
 * from the tab's one event stream, which carries the run's lines (`followRun`: the panel scrolls as the agent works),
 * and the run and its asks read again on its events (JSW-42). While the stream is down, all of it is asked again every
 * `RUN_POLL_MS`; while the tab is hidden, nothing (the stream resumes from the run's last line once it is visible);
 * once the run ends, the tail is read one last time. Its answers apply in the order they were asked (JSW-67): one asked
 * before an answer already shown is dropped, so a slow poll never undoes a newer state.
 */
export function useRun(slug: string, initial: SetupRun | null, source: RunSource) {
  const [run, setRun] = useState(initial);
  // The transcript belongs to one run: a new run starts with none (derived, not reset in an effect).
  const [log, setLog] = useState<{ runId: number | null; entries: RunEntry[] }>({ runId: null, entries: [] });
  const [asked, setAsked] = useState<{ runId: number | null; asks: RunAsk[] }>({ runId: null, asks: [] });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Where the last read of which run ended (a byte offset, and the line it is: null when a read didn't say), so a new
  // run's first read starts at byte 0, and the run's stream can take over from the JSON follow.
  const cursor = useRef<{ runId: number | null; offset: number; line: number | null }>({ runId: null, offset: 0, line: 0 });
  // The tab's stream follows this run's lines: while it is up, the transcript comes from it, and only the run's state is
  // read on its events.
  const [following, setFollowing] = useState<number | null>(null);
  const runId = run?.id ?? null;
  const live = isLive(run);
  const entries = log.runId === runId ? log.entries : [];
  const asks = asked.runId === runId ? asked.asks : [];
  const reads = useRef<{ all: () => void; state: () => void }>({ all: () => undefined, state: () => undefined });
  // Every answer that sets the run (a read, an action's) takes a number when it is asked; one asked before the newest
  // applied is dropped (JSW-67, F-15): a slow poll doesn't bring back a card already answered, or a cancelled run.
  const order = useRef<Order>({ next: 0, applied: -1 });

  useEffect(() => {
    if (runId === null) return;
    let stopped = false;
    if (cursor.current.runId !== runId) cursor.current = { runId, offset: 0, line: 0 };
    const at = cursor.current;
    const append = (more: RunEntry[]) =>
      setLog((before) => ({ runId, entries: before.runId === runId ? [...before.entries, ...more] : more }));
    // The transcript after the cursor, the run and its asks (the JSON follow).
    const readAll = () => {
      const from = at.offset;
      const n = take(order.current);
      return getRunStream(slug, runId, from).then(
        (stream) => {
          if (stopped) return;
          // The run's stream moved the cursor meanwhile: its entries are already in, only the state is new.
          if (at.offset === from) {
            at.offset = stream.offset;
            at.line = at.line === null || stream.lines === undefined ? null : at.line + stream.lines;
            append(stream.entries);
          }
          if (!applies(order.current, n)) return;
          setAsked({ runId, asks: stream.asks });
          setRun(stream.run);
        },
        () => undefined,
      );
    };
    // The run and its asks only: the transcript comes from the tab's stream.
    const readState = () => {
      const n = take(order.current);
      return getRun(runId).then(
        (detail) => {
          if (stopped || !applies(order.current, n)) return;
          setAsked({ runId, asks: detail.asks });
          setRun(detail);
        },
        () => undefined,
      );
    };
    reads.current = { all: () => void readAll(), state: () => void readState() };
    let unfollow: (() => void) | null = null;
    // On the tab's one stream (no connection of its own, F1): from the line the JSON follow ended at.
    const follow = () => {
      if (stopped || !live || at.line === null) return;
      unfollow = eventHub().followRun<RunEntry>(runId, at.line, {
        line: (line) => {
          if (at.line !== null && line.line <= at.line) return;
          at.line = line.line;
          at.offset = line.offset;
          append(line.entries);
        },
        end: () => {
          unfollow?.();
          unfollow = null;
          setFollowing(null);
          void readAll();  // the run as it ended, and anything after the stream's last line
        },
      });
      setFollowing(runId);
    };
    void readAll().then(follow);
    return () => {
      stopped = true;
      unfollow?.();
      setFollowing(null);
    };
  }, [slug, runId, live]);

  const streamUp = useStreamState() === "up";
  const ownLines = streamUp && following !== null && following === runId;
  useEventRefresh(aboutRun(runId), () => (ownLines ? reads.current.state() : reads.current.all()), {
    active: live,
    fallbackMs: RUN_POLL_MS,
    pollWhileUp: following !== runId,
  });

  // A running run's activity, live (JSW-47): asked for on the tab's stream, patched into the run as it arrives.
  const running = run?.status === "running";
  useEffect(() => {
    if (runId === null || !running) return;
    const hub = eventHub();
    const release = hub.wantActivity();
    const unsubscribe = hub.subscribe((event) => {
      if (event.subject_type !== "Run" || event.subject_id !== runId) return;
      const activity = activityOf(event);
      if (activity === null) return;
      setRun((before) => (before === null || before.id !== runId ? before : { ...before, activity, last_line_at: activity.at, quiet_min: null }));
    });
    return () => {
      unsubscribe();
      release();
    };
  }, [runId, running]);

  const start = async (note: string, profile: number | null = null) => {
    setBusy(true);
    setError(null);
    try {
      const was = run?.id;
      const n = take(order.current);
      const next = await source.start(note, profile);
      // A new run always shows (the order holds within one run: the old one's late reads are dropped with it).
      if (applies(order.current, n) || next.id !== was) setRun(next);
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const revise = async (note: string) => {
    if (run === null) return;
    setBusy(true);
    setError(null);
    try {
      const was = run?.id;
      const n = take(order.current);
      const next = await reviseRun(slug, run.id, note);
      // A new run always shows (the order holds within one run: the old one's late reads are dropped with it).
      if (applies(order.current, n) || next.id !== was) setRun(next);
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  /**
   * Resume after the reset (JSW-47): a run stopped on the usage limit, resumed at once or once its window resets.
   * `now` (JSW-65): Resume now; `of` the stopped run (a held resume's `revises`: it is released, not queued twice).
   */
  const resume = async (now = false, of?: number) => {
    if (run === null) return;
    setBusy(true);
    setError(null);
    try {
      const was = run?.id;
      const n = take(order.current);
      const next = await resumeRun(slug, of ?? run.id, now);
      // A new run always shows (the order holds within one run: the old one's late reads are dropped with it).
      if (applies(order.current, n) || next.id !== was) setRun(next);
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const cancel = async () => {
    if (run === null) return;
    setBusy(true);
    setError(null);
    try {
      const n = take(order.current);
      const next = await cancelRun(slug, run.id);
      if (applies(order.current, n)) setRun(next);
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  /** Answer one of the run's asks; a refusal is thrown for the card to show. */
  const answer = async (ask: RunAsk, decision: AskDecision) => {
    if (run === null) return;
    const n = take(order.current);
    const decided = await answerAsk(slug, run.id, ask.id, decision);
    // A read asked before the answer now answers with the card still pending: it is dropped (`applies`).
    applies(order.current, n);
    setAsked((before) => ({ runId: before.runId, asks: before.asks.map((a) => (a.id === decided.id ? decided : a)) }));
    setRun((before) => (before === null ? before : { ...before, waiting: Math.max(0, before.waiting - 1) }));
  };

  /** Show a newer run than this one (a run of its step queued elsewhere: `useSetupRun`); an older one is ignored. The
   * shown run's reads still in flight are dropped with it (`stopped`). */
  const show = (next: SetupRun) => setRun((before) => (before === null || next.id > before.id ? next : before));

  return { slug, run, entries, asks, live, error, busy, start, cancel, answer, revise, resume, show };
}
