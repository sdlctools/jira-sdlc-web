import { useEffect, useRef, useState } from "react";

import { refusalText } from "../../api/client";
import { eventHub, isActivity, type AppEvent } from "../../api/events";
import {
  answerAsk,
  cancelRun,
  getRun,
  getRunStream,
  getRuns,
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
import { useEventRefresh, useStreamState } from "../shared/useEventRefresh";

/** How often a live run's state and transcript are asked again, only while its streams are down. */
export const RUN_POLL_MS = 2500;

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

export const isLive = (run: SetupRun | null) => run !== null && (run.status === "queued" || run.status === "running");

/** How a run starts (with the profile picked for it, or null for the project's default), and where its latest is read
 * (another tab may have started one). */
export type RunSource = { start: (note: string, profile: number | null) => Promise<SetupRun>; latest: () => Promise<SetupRun | null> };

/**
 * **One kind of setup run, followed** (docs/onboarding.md §6.1): the latest run of `kind`, followed by `useRun`.
 */
export function useSetupRun(slug: string, kind: SetupRunKind, initial: SetupRun | null) {
  return useRun(slug, initial, {
    start: (note, profile) => requestRun(slug, kind, note, profile),
    latest: () => getRuns(slug).then((all) => all[kind]),
  });
}

/**
 * **A run, followed** (any kind: a Setup step's, an executor's in an issue's worktree): its transcript read from the
 * server's stream file (so nothing is read twice and a reload loses nothing), what it asked (slice 4b),
 * `start(note, profile)`, `cancel()`, `answer(ask, …)` and `revise(note)` (ask for changes: a run that resumes this one's
 * session, slice 4c). First the transcript so far (the JSON follow, by byte offset); while the run is live, the rest
 * from the tab's one event stream, which carries the run's lines (`followRun`: the panel scrolls as the agent works),
 * and the run and its asks read again on its events (JSW-42). While the stream is down, all of it is asked again every
 * `RUN_POLL_MS`; while the tab is hidden, nothing (the stream resumes from the run's last line once it is visible);
 * once the run ends, the tail is read one last time.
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
      return getRunStream(slug, runId, from).then(
        (stream) => {
          if (stopped) return;
          // The run's stream moved the cursor meanwhile: its entries are already in, only the state is new.
          if (at.offset === from) {
            at.offset = stream.offset;
            at.line = at.line === null || stream.lines === undefined ? null : at.line + stream.lines;
            append(stream.entries);
          }
          setAsked({ runId, asks: stream.asks });
          setRun(stream.run);
        },
        () => undefined,
      );
    };
    // The run and its asks only: the transcript comes from the tab's stream.
    const readState = () =>
      getRun(runId).then(
        (detail) => {
          if (stopped) return;
          setAsked({ runId, asks: detail.asks });
          setRun(detail);
        },
        () => undefined,
      );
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
      setRun(await source.start(note, profile));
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
      setRun(await reviseRun(slug, run.id, note));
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
      setRun(await resumeRun(slug, of ?? run.id, now));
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
      setRun(await cancelRun(slug, run.id));
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  /** Answer one of the run's asks; a refusal is thrown for the card to show. */
  const answer = async (ask: RunAsk, decision: AskDecision) => {
    if (run === null) return;
    const decided = await answerAsk(slug, run.id, ask.id, decision);
    setAsked((before) => ({ runId: before.runId, asks: before.asks.map((a) => (a.id === decided.id ? decided : a)) }));
    setRun((before) => (before === null ? before : { ...before, waiting: Math.max(0, before.waiting - 1) }));
  };

  /** Ask for the latest run again (another tab, or the other step, may have started one). */
  const refresh = () => source.latest().then(setRun, () => undefined);

  return { slug, run, entries, asks, live, error, busy, start, cancel, answer, revise, resume, refresh };
}
