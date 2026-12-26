/**
 * **The app's live feed** (JSW-42): the server's event outbox (`docs/events.md`) as **one `EventSource` per tab**, which
 * every screen subscribes to (`views/shared/useEventRefresh.ts`) to read again what an event names, instead of polling,
 * and which also carries the transcript lines of the runs the tab's panels follow (`followRun`). One connection per tab
 * and none while it is hidden: a browser opens about six per host over HTTP/1.1 (the Vite dev server), and every
 * request beyond them waits.
 *
 * The stream (`GET /api/v1/events/stream/`) starts from now; its first message (`ready`) says its cursor. The hub keeps
 * the last id it read: when the browser reconnects it sends `Last-Event-ID`; when it gives up (the server answered
 * something other than a stream), the hub asks why (the database down is said by the shell, also on a screen that reads
 * nothing just then) and opens a new one after `REOPEN_MS`, from that id. **While the tab is hidden**
 * (the Page Visibility API) the stream is closed and nothing polls; once it is visible again, a new one opens from the
 * last id (and each followed run's last line), so what happened meanwhile arrives with nothing lost. A run newly
 * followed opens a new stream too, from the same cursors. Without `EventSource` (jsdom, the tests) it is never up, and
 * every screen keeps its fallback poll.
 *
 * **A live run's activity** (`run.activity`, JSW-47: one per heartbeat per live run) is left out of the stream unless
 * a screen asks for it (`wantActivity`: a run panel following a live run, Active); `isActivity` tells it apart, and
 * the screens that read again on a run's events ignore it (`ofFamilies`, `aboutRun`): it patches what it names.
 */
import { API_BASE_URL, databaseAnswers } from "./client";

/** An event as the outbox gives it (`docs/events.md`, version 1). */
export type AppEvent = {
  id: number;
  type: string;
  project: number | null;
  project_slug: string | null;
  issue_key: string;
  subject_type: string;
  subject_id: number;
  payload: Record<string, unknown>;
  created: string;
};

export const EVENTS_STREAM_URL = `${API_BASE_URL}/api/v1/events/stream/`;

/** A live run's activity (`run.activity`, `setup_run.activity`): a heartbeat, not a change of state. */
export const isActivity = (event: Pick<AppEvent, "type">) => event.type === "run.activity" || event.type === "setup_run.activity";

/** A line of a followed run: the transcript's entries of line `line`, `offset` the byte after it. */
export type RunStreamLine<E> = { line: number; offset: number; entries: E[] };
/** A followed run's end: its status, and where its file ended. */
export type RunStreamEnd = { status: string; line: number; offset: number };
export type RunFollower<E> = { line: (line: RunStreamLine<E>) => void; end: (end: RunStreamEnd) => void };

/** How long the hub waits before it opens a stream the browser gave up on, and before it closes an unused one. */
export const REOPEN_MS = 5000;
export const IDLE_CLOSE_MS = 5000;

/** `up`: the stream is open; `down`: it isn't (the screens poll); `hidden`: the tab is hidden, closed on purpose (no
 * screen polls). */
export type StreamState = "up" | "down" | "hidden";

type Listener = (event: AppEvent) => void;
type StatusListener = () => void;
type Handler = (event: MessageEvent<string>) => void;
/** What the hub uses of an `EventSource`. */
export type Source = {
  readonly readyState: number;
  close(): void;
  onopen: ((event: Event) => void) | null;
  onmessage: Handler | null;
  onerror: ((event: Event) => void) | null;
  addEventListener(type: string, listener: Handler): void;
};
export type SourceFactory = (url: string) => Source | null;
/** What the hub uses of the document: whether the tab is visible, and when that changes. */
export type VisibilitySource = Pick<Document, "visibilityState" | "addEventListener" | "removeEventListener">;

const browserSource: SourceFactory = (url) =>
  typeof globalThis.EventSource === "function"
    ? (new globalThis.EventSource(url, { withCredentials: true }) as unknown as Source)
    : null;

const parse = <T>(message: MessageEvent<string>): T | null => {
  try {
    const value = JSON.parse(message.data) as unknown;
    return typeof value === "object" && value !== null ? (value as T) : null;
  } catch {
    return null;
  }
};

/** The tab's one stream of the outbox, shared by every subscriber and every followed run; open while anyone listens
 * and the tab is visible. */
export class EventHub {
  private readonly listeners = new Set<Listener>();
  private readonly statusListeners = new Set<StatusListener>();
  // The runs followed: each one's last line read, and its followers.
  private readonly runs = new Map<number, { line: number; followers: Set<RunFollower<unknown>> }>();
  private source: Source | null = null;
  // How many screens asked for the runs' activity (`include=activity`).
  private activity = 0;
  private lastId: number | null = null;
  private reopen: ReturnType<typeof setTimeout> | null = null;
  private idle: ReturnType<typeof setTimeout> | null = null;
  private restartQueued = false;
  private current: StreamState;
  private readonly make: SourceFactory;
  private readonly doc: VisibilitySource | undefined;
  private readonly onVisibility = () => this.visibilityChanged();

  constructor(make: SourceFactory = browserSource, doc: VisibilitySource | undefined = globalThis.document) {
    this.make = make;
    this.doc = doc;
    this.current = this.hidden ? "hidden" : "down";
    doc?.addEventListener("visibilitychange", this.onVisibility);
  }

  /** `up`, `down` or `hidden`. */
  get state(): StreamState {
    return this.current;
  }

  /** Whether the stream is open now: while it is, no screen polls. */
  get up(): boolean {
    return this.current === "up";
  }

  private get hidden(): boolean {
    return this.doc?.visibilityState === "hidden";
  }

  private get wanted(): boolean {
    return this.listeners.size > 0 || this.runs.size > 0;
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    this.keep();
    return () => {
      this.listeners.delete(listener);
      this.release();
    };
  }

  /** Follow run `runId`'s transcript from after line `after` on the tab's stream: `line` for each new line (each once),
   * `end` once the run has ended and its file is read. A run not followed yet opens a new stream (from the same
   * cursors), once for every run added in the same moment. */
  followRun<E>(runId: number, after: number, follower: RunFollower<E>): () => void {
    let entry = this.runs.get(runId);
    const added = entry === undefined;
    if (entry === undefined) {
      entry = { line: after, followers: new Set() };
      this.runs.set(runId, entry);
    }
    entry.followers.add(follower as RunFollower<unknown>);
    this.keep();
    if (added && this.source !== null) this.restartSoon();
    return () => {
      const now = this.runs.get(runId);
      now?.followers.delete(follower as RunFollower<unknown>);
      // Unfollowed: its lines aren't asked for at the next stream, but the open one isn't closed for it.
      if (now !== undefined && now.followers.size === 0) this.runs.delete(runId);
      this.release();
    };
  }

  /** Ask for the live runs' activity (`include=activity`) until the returned function is called: the open stream is
   * opened again with it (from the same cursors) when it is the first to ask. Its events reach `subscribe`'s listeners. */
  wantActivity(): () => void {
    this.activity += 1;
    if (this.activity === 1 && this.source !== null) this.restartSoon();
    let released = false;
    return () => {
      if (released) return;
      released = true;
      // The open stream keeps carrying them until it is opened again: harmless, every reader ignores what it didn't ask.
      this.activity = Math.max(0, this.activity - 1);
    };
  }

  /** `onChange` runs when the state changes (`useSyncExternalStore`'s subscribe). */
  onStatus = (onChange: StatusListener): (() => void) => {
    this.statusListeners.add(onChange);
    return () => this.statusListeners.delete(onChange);
  };

  private setState(state: StreamState) {
    if (state === this.current) return;
    this.current = state;
    for (const listener of [...this.statusListeners]) listener();
  }

  private keep() {
    if (this.idle !== null) {
      clearTimeout(this.idle);
      this.idle = null;
    }
    if (this.source === null && this.reopen === null && !this.hidden) this.open();
  }

  private release() {
    // A screen that unmounts as the next one mounts keeps the stream: it closes only once nobody listens for a while.
    if (!this.wanted && this.idle === null) this.idle = setTimeout(() => this.close(), IDLE_CLOSE_MS);
  }

  private restartSoon() {
    if (this.restartQueued) return;
    this.restartQueued = true;
    queueMicrotask(() => {
      this.restartQueued = false;
      if (this.source === null || this.hidden) return;
      this.drop();
      this.open();
    });
  }

  private url(): string {
    const query = new URLSearchParams();
    if (this.lastId !== null) query.set("after", String(this.lastId));
    if (this.activity > 0) query.set("include", "activity");
    if (this.runs.size > 0) query.set("runs", [...this.runs].map(([id, { line }]) => `${id}:${line}`).join(","));
    const text = query.toString().replace(/%3A/g, ":").replace(/%2C/g, ",");
    return text === "" ? EVENTS_STREAM_URL : `${EVENTS_STREAM_URL}?${text}`;
  }

  private open() {
    this.reopen = null;
    const source = this.make(this.url());
    this.source = source;
    if (source === null) return;
    source.onopen = () => this.setState("up");
    // The stream's cursor, before its first event: a drop before one resumes from there, not from now.
    source.addEventListener("ready", (message) => {
      const ready = parse<{ after?: unknown }>(message);
      if (this.lastId === null && typeof ready?.after === "number") this.lastId = ready.after;
    });
    source.onmessage = (message) => {
      const event = parse<AppEvent>(message);
      if (event === null || typeof event.id !== "number") return;
      if (this.lastId !== null && event.id <= this.lastId) return;  // already seen: a resumed stream starts after it
      this.lastId = event.id;
      for (const listener of [...this.listeners]) {
        try {
          listener(event);
        } catch {
          // One screen's failure is not the others'.
        }
      }
    };
    source.addEventListener("line", (message) => {
      const line = parse<RunStreamLine<unknown> & { run: number }>(message);
      const entry = line === null ? undefined : this.runs.get(line.run);
      if (line === null || entry === undefined || line.line <= entry.line) return;
      entry.line = line.line;
      for (const follower of [...entry.followers]) follower.line(line);
    });
    source.addEventListener("run_end", (message) => {
      const end = parse<RunStreamEnd & { run: number }>(message);
      const entry = end === null ? undefined : this.runs.get(end.run);
      if (end === null || entry === undefined) return;
      this.runs.delete(end.run);
      for (const follower of [...entry.followers]) follower.end(end);
    });
    source.onerror = () => {
      this.setState(this.hidden ? "hidden" : "down");
      // CONNECTING: the browser reconnects itself, with Last-Event-ID. CLOSED: it gave up; open a new one later.
      if (source.readyState === 2 && this.source === source) {
        source.close();
        this.source = null;
        void databaseAnswers();
        if (this.wanted && !this.hidden) this.reopen = setTimeout(() => this.open(), REOPEN_MS);
      }
    };
  }

  /** Close the stream, keeping the cursors: the next one resumes. */
  private drop() {
    if (this.reopen !== null) clearTimeout(this.reopen);
    this.reopen = null;
    this.source?.close();
    this.source = null;
  }

  private visibilityChanged() {
    if (this.hidden) {
      this.drop();
      this.setState("hidden");
      return;
    }
    this.setState("down");
    if (this.wanted) this.keep();
  }

  /** Close the stream (nobody listens), and forget the cursor: the next one starts from now. */
  close() {
    if (this.idle !== null) clearTimeout(this.idle);
    this.idle = null;
    this.drop();
    this.lastId = null;
    this.setState(this.hidden ? "hidden" : "down");
  }

  /** Close it for good, and stop watching the tab's visibility. */
  dispose() {
    this.close();
    this.doc?.removeEventListener("visibilitychange", this.onVisibility);
  }
}

let hub = new EventHub();

/** The tab's hub. */
export const eventHub = () => hub;

/** Tests: a new hub (with a fake `EventSource` factory, or the browser's), the old one disposed of. */
export function resetEventHub(make?: SourceFactory, doc?: VisibilitySource): EventHub {
  hub.dispose();
  hub = new EventHub(make, doc ?? globalThis.document);
  return hub;
}
