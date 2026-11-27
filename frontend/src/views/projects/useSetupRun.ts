import { useEffect, useRef, useState } from "react";

import { refusalText } from "../../api/client";
import {
  answerAsk,
  cancelRun,
  getRunStream,
  getRuns,
  requestRun,
  reviseRun,
  type AskDecision,
  type RunAsk,
  type RunEntry,
  type SetupRun,
  type SetupRunKind,
} from "../../api/setup";

/** How often a live run's state and transcript are asked again. */
export const RUN_POLL_MS = 2500;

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
 * server's stream file by byte offset (so nothing is read twice and a reload loses nothing), what it asked (slice 4b),
 * `start(note, profile)`, `cancel()`, `answer(ask, …)` and `revise(note)` (ask for changes: a run that resumes this one's
 * session, slice 4c). While the run is live all of it is asked again; once it ends, the tail is read one last time.
 */
export function useRun(slug: string, initial: SetupRun | null, source: RunSource) {
  const [run, setRun] = useState(initial);
  // The transcript belongs to one run: a new run starts with none (derived, not reset in an effect).
  const [log, setLog] = useState<{ runId: number | null; entries: RunEntry[] }>({ runId: null, entries: [] });
  const [asked, setAsked] = useState<{ runId: number | null; asks: RunAsk[] }>({ runId: null, asks: [] });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Where the last read of which run ended: a new run's first read starts at byte 0.
  const cursor = useRef<{ runId: number | null; offset: number }>({ runId: null, offset: 0 });
  const runId = run?.id ?? null;
  const live = isLive(run);
  const entries = log.runId === runId ? log.entries : [];
  const asks = asked.runId === runId ? asked.asks : [];

  useEffect(() => {
    if (runId === null) return;
    let stopped = false;
    let read0 = cursor.current.runId === runId ? cursor.current.offset : 0;
    const read = () =>
      getRunStream(slug, runId, read0).then(
        (stream) => {
          if (stopped) return;
          read0 = stream.offset;
          cursor.current = { runId, offset: stream.offset };
          setLog((before) => ({ runId, entries: before.runId === runId ? [...before.entries, ...stream.entries] : stream.entries }));
          setAsked({ runId, asks: stream.asks });
          setRun(stream.run);
        },
        () => undefined,
      );
    void read();
    if (!live) return () => { stopped = true; };
    const timer = setInterval(() => void read(), RUN_POLL_MS);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [slug, runId, live]);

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

  return { slug, run, entries, asks, live, error, busy, start, cancel, answer, revise, refresh };
}
