import { act } from "@testing-library/react";

import type { AppEvent } from "../api/events";

/**
 * **A fake `EventSource`** (jsdom has none): `installEventSource()` puts it on `globalThis` for one test (`setup.ts`
 * takes it away after each), and every one the app opens is in `sources`. Without it the app's event stream is never
 * up, and every screen keeps its fallback poll: the tests from before the stream (JSW-42) read that way. A run panel's
 * lines come on the same stream (`runs=` in its URL, `send(line, { event: "line" })`).
 */
export class FakeEventSource {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;
  readonly url: string;
  readonly withCredentials: boolean;
  readyState = FakeEventSource.CONNECTING;
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent<string>) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  private readonly named = new Map<string, ((event: MessageEvent<string>) => void)[]>();

  constructor(url: string, init?: EventSourceInit) {
    this.url = url;
    this.withCredentials = init?.withCredentials ?? false;
    sources.push(this);
  }

  addEventListener(type: string, listener: (event: MessageEvent<string>) => void) {
    this.named.set(type, [...(this.named.get(type) ?? []), listener]);
  }

  removeEventListener(type: string, listener: (event: MessageEvent<string>) => void) {
    this.named.set(type, (this.named.get(type) ?? []).filter((l) => l !== listener));
  }

  close() {
    this.readyState = FakeEventSource.CLOSED;
  }

  /** The server answered: the stream is open. */
  open() {
    act(() => {
      this.readyState = FakeEventSource.OPEN;
      this.onopen?.(new Event("open"));
    });
  }

  /** A message: `event` set → a named one (`end`), else the default `message`. */
  send(data: unknown, { id, event }: { id?: number; event?: string } = {}) {
    const message = new MessageEvent<string>(event ?? "message", { data: JSON.stringify(data), lastEventId: id === undefined ? "" : String(id) });
    act(() => {
      if (event === undefined) this.onmessage?.(message);
      else for (const listener of this.named.get(event) ?? []) listener(message);
    });
  }

  /** The connection broke: `closed` when the browser gives up (else it reconnects by itself). */
  fail({ closed = false }: { closed?: boolean } = {}) {
    act(() => {
      this.readyState = closed ? FakeEventSource.CLOSED : FakeEventSource.CONNECTING;
      this.onerror?.(new Event("error"));
    });
  }

  get closed() {
    return this.readyState === FakeEventSource.CLOSED;
  }
}

export const sources: FakeEventSource[] = [];

/** Every stream of the outbox the app opened (`events/stream`), oldest first; the open ones. */
export const eventStreams = () => sources.filter((s) => s.url.includes("/events/stream/"));
export const openStreams = () => eventStreams().filter((s) => !s.closed);

/** Hide or show the tab (the Page Visibility API): `visibilityState` and its `visibilitychange`. `setup.ts` shows it
 * again after each test. */
export function setTabHidden(hidden: boolean) {
  act(() => {
    Object.defineProperty(document, "visibilityState", { value: hidden ? "hidden" : "visible", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
}

/** Back to jsdom's own `visibilityState` (visible), without an event. */
export function resetTabVisibility() {
  delete (document as { visibilityState?: unknown }).visibilityState;
}

export function installEventSource() {
  sources.length = 0;
  (globalThis as { EventSource?: unknown }).EventSource = FakeEventSource;
}

export function uninstallEventSource() {
  delete (globalThis as { EventSource?: unknown }).EventSource;
  sources.length = 0;
}

let nextId = 1000;

/** An outbox event (`docs/events.md`), its fields defaulted. */
export const appEvent = (over: Partial<AppEvent> & { type: string }): AppEvent => ({
  id: nextId++,
  project: 1,
  project_slug: "demo",
  issue_key: "",
  subject_type: "Project",
  subject_id: 1,
  payload: {},
  created: "2026-11-28T12:00:00Z",
  ...over,
});

/** The outbox stream the app opened (the newest), opened. */
export function openEventStream(): FakeEventSource {
  const stream = eventStreams().at(-1);
  if (stream === undefined) throw new Error("the app opened no event stream");
  stream.open();
  return stream;
}
