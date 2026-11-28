/**
 * **The app's live feed** (JSW-42): the server's event outbox (`docs/events.md`) as one `EventSource` per tab, which
 * every screen subscribes to (`views/shared/useEventRefresh.ts`) to read again what an event names, instead of polling.
 *
 * The stream (`GET /api/v1/events/stream/`) starts from now; when the browser reconnects it sends `Last-Event-ID`, so
 * nothing is lost. When the browser gives up (the server answered something other than a stream), the hub opens a new
 * one after `REOPEN_MS`, from the last id it read. Without `EventSource` (jsdom, the tests) it is never up, and every
 * screen keeps its slow fallback poll.
 */
import { API_BASE_URL } from "./client";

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

/** A run's own stream (its transcript, line by line, after `line`): `runs/<id>/stream`. */
export const runStreamUrl = (runId: number, line: number) => `${API_BASE_URL}/api/v1/runs/${runId}/stream/?after=${line}`;

/** One message of a run's stream: the transcript's entries of line `line`, `offset` the byte after it. */
export type RunStreamLine<E> = { line: number; offset: number; entries: E[] };

/** How long the hub waits before it opens a stream the browser gave up on, and before it closes an unused one. */
export const REOPEN_MS = 5000;
export const IDLE_CLOSE_MS = 5000;

type Listener = (event: AppEvent) => void;
type StatusListener = () => void;
type Source = Pick<EventSource, "close" | "readyState" | "onopen" | "onmessage" | "onerror">;
export type SourceFactory = (url: string) => Source | null;

const browserSource: SourceFactory = (url) =>
  typeof globalThis.EventSource === "function" ? new globalThis.EventSource(url, { withCredentials: true }) : null;

/** The tab's one stream of the outbox, shared by every subscriber; open while anyone listens. */
export class EventHub {
  private readonly listeners = new Set<Listener>();
  private readonly statusListeners = new Set<StatusListener>();
  private source: Source | null = null;
  private lastId: number | null = null;
  private reopen: ReturnType<typeof setTimeout> | null = null;
  private idle: ReturnType<typeof setTimeout> | null = null;
  private isUp = false;

  private readonly make: SourceFactory;

  constructor(make: SourceFactory = browserSource) {
    this.make = make;
  }

  /** Whether the stream is open now: while it is, no screen polls. */
  get up(): boolean {
    return this.isUp;
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    if (this.idle !== null) {
      clearTimeout(this.idle);
      this.idle = null;
    }
    if (this.source === null && this.reopen === null) this.open();
    return () => {
      this.listeners.delete(listener);
      // A screen that unmounts as the next one mounts keeps the stream: it closes only once nobody listens for a while.
      if (this.listeners.size === 0 && this.idle === null) this.idle = setTimeout(() => this.close(), IDLE_CLOSE_MS);
    };
  }

  /** `onChange` runs when the stream goes up or down (`useSyncExternalStore`'s subscribe). */
  onStatus = (onChange: StatusListener): (() => void) => {
    this.statusListeners.add(onChange);
    return () => this.statusListeners.delete(onChange);
  };

  private setUp(up: boolean) {
    if (up === this.isUp) return;
    this.isUp = up;
    for (const listener of [...this.statusListeners]) listener();
  }

  private open() {
    this.reopen = null;
    const source = this.make(this.lastId === null ? EVENTS_STREAM_URL : `${EVENTS_STREAM_URL}?after=${this.lastId}`);
    this.source = source;
    if (source === null) return;
    source.onopen = () => this.setUp(true);
    source.onmessage = (message: MessageEvent<string>) => {
      let event: AppEvent;
      try {
        event = JSON.parse(message.data) as AppEvent;
      } catch {
        return;
      }
      if (typeof event !== "object" || event === null || typeof event.id !== "number") return;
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
    source.onerror = () => {
      this.setUp(false);
      // CONNECTING: the browser reconnects itself, with Last-Event-ID. CLOSED: it gave up; open a new one later.
      if (source.readyState === 2 && this.source === source) {
        source.close();
        this.source = null;
        if (this.listeners.size > 0) this.reopen = setTimeout(() => this.open(), REOPEN_MS);
      }
    };
  }

  /** Close the stream (nobody listens), and forget the cursor: the next one starts from now. */
  close() {
    if (this.idle !== null) clearTimeout(this.idle);
    if (this.reopen !== null) clearTimeout(this.reopen);
    this.idle = this.reopen = null;
    this.source?.close();
    this.source = null;
    this.lastId = null;
    this.setUp(false);
  }
}

let hub = new EventHub();

/** The tab's hub. */
export const eventHub = () => hub;

/** Tests: a new hub (with a fake `EventSource` factory, or the browser's), the old one closed. */
export function resetEventHub(make?: SourceFactory): EventHub {
  hub.close();
  hub = new EventHub(make);
  return hub;
}
