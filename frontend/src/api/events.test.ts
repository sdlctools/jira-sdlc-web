import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EVENTS_STREAM_URL, EventHub, IDLE_CLOSE_MS, REOPEN_MS } from "./events";
import { appEvent, FakeEventSource, sources } from "../test/eventSource";

describe("the tab's event hub (JSW-42)", () => {
  let hub: EventHub;
  beforeEach(() => {
    vi.useFakeTimers();
    sources.length = 0;
    hub = new EventHub((url) => new FakeEventSource(url, { withCredentials: true }));
  });
  afterEach(() => {
    hub.close();
    vi.useRealTimers();
  });

  it("opens one stream for every subscriber, from now, and is up once it opens", () => {
    const a = vi.fn();
    const b = vi.fn();
    hub.subscribe(a);
    hub.subscribe(b);
    expect(sources).toHaveLength(1);
    expect(sources[0].url).toBe(EVENTS_STREAM_URL);
    const status = vi.fn();
    hub.onStatus(status);
    expect(hub.up).toBe(false);
    sources[0].open();
    expect(hub.up).toBe(true);
    expect(status).toHaveBeenCalledTimes(1);
    const event = appEvent({ type: "run.finished" });
    sources[0].send(event, { id: event.id });
    expect(a).toHaveBeenCalledWith(event);
    expect(b).toHaveBeenCalledWith(event);
  });

  it("drops an event it has seen, and one subscriber's failure isn't the others'", () => {
    const failing = vi.fn(() => {
      throw new Error("boom");
    });
    const other = vi.fn();
    hub.subscribe(failing);
    hub.subscribe(other);
    sources[0].open();
    const event = appEvent({ type: "run.started" });
    sources[0].send(event);
    sources[0].send(event);
    sources[0].send("not an event at all");
    expect(other).toHaveBeenCalledTimes(1);
  });

  it("is down while the browser reconnects, and opens a new stream after the last id when the browser gives up", () => {
    hub.subscribe(vi.fn());
    sources[0].open();
    const event = appEvent({ type: "run.started", id: 42 });
    sources[0].send(event);
    sources[0].fail();  // the browser reconnects itself, with Last-Event-ID
    expect(hub.up).toBe(false);
    expect(sources).toHaveLength(1);
    sources[0].open();
    expect(hub.up).toBe(true);
    sources[0].fail({ closed: true });
    expect(sources[0].closed).toBe(true);
    vi.advanceTimersByTime(REOPEN_MS);
    expect(sources).toHaveLength(2);
    expect(sources[1].url).toBe(`${EVENTS_STREAM_URL}?after=42`);
  });

  it("closes the stream once nobody has listened for a while", () => {
    const off = hub.subscribe(vi.fn());
    sources[0].open();
    off();
    vi.advanceTimersByTime(IDLE_CLOSE_MS - 1);
    const again = hub.subscribe(vi.fn());  // the next screen mounted in time: the same stream
    expect(sources).toHaveLength(1);
    again();
    vi.advanceTimersByTime(IDLE_CLOSE_MS);
    expect(sources[0].closed).toBe(true);
    expect(hub.up).toBe(false);
  });

  it("is never up without EventSource", () => {
    const bare = new EventHub(() => null);
    bare.subscribe(vi.fn());
    expect(bare.up).toBe(false);
  });
});
