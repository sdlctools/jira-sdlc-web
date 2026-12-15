import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EVENTS_STREAM_URL, EventHub, IDLE_CLOSE_MS, REOPEN_MS, isActivity, type VisibilitySource } from "./events";
import { appEvent, FakeEventSource, sources } from "../test/eventSource";

describe("the tab's event hub (JSW-42)", () => {
  let hub: EventHub;
  // A tab that can be hidden: the Page Visibility API's two parts the hub reads.
  let tab: EventTarget & { visibilityState: DocumentVisibilityState };
  const setHidden = (hidden: boolean) => {
    tab.visibilityState = hidden ? "hidden" : "visible";
    tab.dispatchEvent(new Event("visibilitychange"));
  };
  beforeEach(() => {
    vi.useFakeTimers();
    sources.length = 0;
    tab = Object.assign(new EventTarget(), { visibilityState: "visible" as DocumentVisibilityState });
    hub = new EventHub((url) => new FakeEventSource(url, { withCredentials: true }), tab as unknown as VisibilitySource);
  });
  afterEach(() => {
    hub.dispose();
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

  it("takes its cursor from the stream's ready message, so a drop before any event resumes from there (N1)", () => {
    hub.subscribe(vi.fn());
    sources[0].open();
    sources[0].send({ after: 77, version: 1 }, { event: "ready", id: 77 });
    sources[0].fail({ closed: true });
    vi.advanceTimersByTime(REOPEN_MS);
    expect(sources[1].url).toBe(`${EVENTS_STREAM_URL}?after=77`);
  });

  it("closes while the tab is hidden, opens nothing meanwhile, and resumes from the last id once visible (F1)", () => {
    const listener = vi.fn();
    hub.subscribe(listener);
    sources[0].open();
    sources[0].send(appEvent({ type: "run.started", id: 90 }));
    setHidden(true);
    expect(sources[0].closed).toBe(true);
    expect(hub.state).toBe("hidden");
    hub.subscribe(vi.fn());  // a screen mounting while hidden opens nothing
    vi.advanceTimersByTime(REOPEN_MS * 10 + IDLE_CLOSE_MS);
    expect(sources).toHaveLength(1);
    setHidden(false);
    expect(hub.state).toBe("down");
    expect(sources).toHaveLength(2);
    expect(sources[1].url).toBe(`${EVENTS_STREAM_URL}?after=90`);
    sources[1].open();
    expect(hub.up).toBe(true);
    // The server resends from after 90: the event emitted while hidden arrives, an old one doesn't twice.
    sources[1].send(appEvent({ type: "run.started", id: 90 }));
    sources[1].send(appEvent({ type: "run.finished", id: 91 }));
    expect(listener.mock.calls.map(([e]) => e.id)).toEqual([90, 91]);
  });

  it("starts hidden in a hidden tab, and doesn't reopen a stream the browser gave up on while hidden", () => {
    tab.visibilityState = "hidden";
    const hidden = new EventHub((url) => new FakeEventSource(url), tab as unknown as VisibilitySource);
    hidden.subscribe(vi.fn());
    expect(hidden.state).toBe("hidden");
    expect(sources).toHaveLength(0);
    hidden.dispose();
    tab.visibilityState = "visible";
    hub.subscribe(vi.fn());
    sources[0].open();
    sources[0].fail({ closed: true });
    setHidden(true);
    vi.advanceTimersByTime(REOPEN_MS * 3);
    expect(sources).toHaveLength(1);
  });

  it("carries a followed run's lines on the same stream: a new run reopens it once, from the same cursors (F1)", async () => {
    hub.subscribe(vi.fn());
    sources[0].open();
    sources[0].send(appEvent({ type: "run.started", id: 12 }));
    const lines = vi.fn();
    const end = vi.fn();
    hub.followRun(41, 2, { line: lines, end });
    hub.followRun(42, 0, { line: vi.fn(), end: vi.fn() });  // the same moment: one reopen
    await Promise.resolve();
    expect(sources).toHaveLength(2);
    expect(sources[0].closed).toBe(true);
    expect(sources[1].url).toBe(`${EVENTS_STREAM_URL}?after=12&runs=41:2,42:0`);
    sources[1].open();
    sources[1].send({ run: 41, line: 2, offset: 90, entries: [] }, { event: "line" });  // at or before its cursor
    sources[1].send({ run: 41, line: 3, offset: 120, entries: ["a"] }, { event: "line" });
    sources[1].send({ run: 41, line: 3, offset: 120, entries: ["a"] }, { event: "line" });
    expect(lines.mock.calls.map(([l]) => l.line)).toEqual([3]);
    // Hidden and back: the run's last line is its cursor.
    setHidden(true);
    setHidden(false);
    expect(sources.at(-1)!.url).toBe(`${EVENTS_STREAM_URL}?after=12&runs=41:3,42:0`);
    sources.at(-1)!.open();
    sources.at(-1)!.send({ run: 41, status: "done", line: 3, offset: 120 }, { event: "run_end" });
    expect(end).toHaveBeenCalledWith({ run: 41, status: "done", line: 3, offset: 120 });
    // Ended: no longer asked for, and following no run more doesn't reopen.
    sources.at(-1)!.fail({ closed: true });
    vi.advanceTimersByTime(REOPEN_MS);
    expect(sources.at(-1)!.url).toBe(`${EVENTS_STREAM_URL}?after=12&runs=42:0`);
  });

  it("asks for the runs' activity only while a screen wants it, reopening the stream once from the same cursor (JSW-47)", async () => {
    hub.subscribe(vi.fn());
    sources[0].open();
    sources[0].send(appEvent({ type: "run.started", id: 12 }));
    const release = hub.wantActivity();
    const again = hub.wantActivity();  // a second screen: no second reopen
    await Promise.resolve();
    expect(sources).toHaveLength(2);
    expect(sources[1].url).toBe(`${EVENTS_STREAM_URL}?after=12&include=activity`);
    release();
    release();  // twice: counted once
    sources[1].fail({ closed: true });
    vi.advanceTimersByTime(REOPEN_MS);
    expect(sources.at(-1)!.url).toBe(`${EVENTS_STREAM_URL}?after=12&include=activity`);  // the other still wants it
    again();
    sources.at(-1)!.fail({ closed: true });
    vi.advanceTimersByTime(REOPEN_MS);
    expect(sources.at(-1)!.url).toBe(`${EVENTS_STREAM_URL}?after=12`);
    expect(isActivity({ type: "run.activity" }) && isActivity({ type: "setup_run.activity" })).toBe(true);
    expect(isActivity({ type: "run.finished" })).toBe(false);
  });
});
