import { useEffect, useRef, useState } from "react";

import { refusalText } from "../../api/client";
import { runStreamUrl, type AppEvent, type RunStreamLine } from "../../api/events";
import {
  answerAsk,
  cancelRun,
  getRun,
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
import { useEventRefresh } from "../shared/useEventRefresh";

/** How often a live run's state and transcript are asked again, only while its streams are down. */
export const RUN_POLL_MS = 2500;

/** An event about run `runId`: its own (`run.*`, `setup_run.*`), or one of its asks'. */
export const aboutRun = (runId: number | null) => (event: AppEvent) =>
  runId !== null && ((event.subject_type === "Run" && event.subject_id === runId) || (event.type.startsWith("ask.") && event.payload.run === runId));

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
 * from the run's own stream (`runs/<id>/stream`, line by line: the panel scrolls as the agent works), and the run and
 * its asks read again on its events (JSW-42). While a stream is down, all of it is asked again every `RUN_POLL_MS`;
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
  // The run's own stream is open: the transcript comes from it, and only the run's state is read on its events.
  const [streaming, setStreaming] = useState<number | null>(null);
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
    // The run and its asks only: the transcript comes from the run's stream.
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
    let source: EventSource | null = null;
    const follow = () => {
      if (stopped || !live || at.line === null || typeof globalThis.EventSource !== "function") return;
      source = new globalThis.EventSource(runStreamUrl(runId, at.line), { withCredentials: true });
      source.onopen = () => setStreaming(runId);
      source.onerror = () => setStreaming(null);  // the browser reconnects (Last-Event-ID); meanwhile, the poll
      source.onmessage = (message: MessageEvent<string>) => {
        const line = JSON.parse(message.data) as RunStreamLine<RunEntry>;
        if (at.line !== null && line.line <= at.line) return;
        at.line = line.line;
        at.offset = line.offset;
        append(line.entries);
      };
      source.addEventListener("end", () => {
        source?.close();
        source = null;
        setStreaming(null);
        void readAll();  // the run as it ended, and anything after the stream's last line
      });
    };
    void readAll().then(follow);
    return () => {
      stopped = true;
      source?.close();
      setStreaming(null);
    };
  }, [slug, runId, live]);

  const ownStream = streaming !== null && streaming === runId;
  useEventRefresh(aboutRun(runId), () => (ownStream ? reads.current.state() : reads.current.all()), {
    active: live,
    fallbackMs: RUN_POLL_MS,
    pollWhileUp: !ownStream,
  });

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
