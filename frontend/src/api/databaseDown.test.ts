import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiRequest } from "./client";
import { ASK_MS, databaseDown, resetDatabaseDown } from "./databaseDown";

const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const DOWN = { error: "the app's database is down", reason: "database_down", start: "cd /app && ./stack start" };

/** The app, its database up or down (or itself away): what it was asked, in order. */
function app() {
  const asked: string[] = [];
  const state = { now: "down" as "up" | "down" | "away" };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    asked.push(`${init?.method ?? "GET"} ${url.replace("/api/v1", "")}`);
    if (state.now === "away") throw new Error("offline");
    return state.now === "down" ? answer(DOWN, 503) : answer({ url });
  }));
  return { asked, state };
}

describe("the app's database is down", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    resetDatabaseDown();
  });

  it("holds the reads, each path once, and answers them when it is back", async () => {
    const { asked, state } = app();
    const reads = [apiRequest("/runs/1/"), apiRequest("/projects/")];
    await vi.advanceTimersByTimeAsync(0);
    expect(databaseDown()).toEqual({ start: DOWN.start });
    reads.push(apiRequest("/runs/1/"), apiRequest("/runs/1/")); // a poll, meanwhile
    await vi.advanceTimersByTimeAsync(ASK_MS);
    expect(asked).toEqual(["GET /runs/1/", "GET /projects/", "GET /events/?limit=1"]);
    state.now = "away"; // the app itself restarts: not back yet
    await vi.advanceTimersByTimeAsync(ASK_MS);
    expect(databaseDown()).not.toBeNull();
    state.now = "up";
    await vi.advanceTimersByTimeAsync(ASK_MS);
    expect(databaseDown()).toBeNull();
    expect(await Promise.all(reads)).toEqual(["runs/1", "projects", "runs/1", "runs/1"].map((path) => ({ url: `/api/v1/${path}/` })));
    expect(asked.filter((what) => what === "GET /runs/1/")).toHaveLength(2);
  });

  it("refuses a write at once and never sends it again", async () => {
    const { asked, state } = app();
    const init = { method: "POST", headers: { "X-CSRFToken": "t" } };
    await expect(apiRequest("/runs/", init)).rejects.toMatchObject({ status: 503, body: DOWN });
    await expect(apiRequest("/runs/", init)).rejects.toMatchObject({ status: 503 });
    state.now = "up";
    await vi.advanceTimersByTimeAsync(3 * ASK_MS);
    expect(asked).toEqual(["POST /runs/", "POST /runs/", "GET /events/?limit=1"]);
  });

  it("is nothing another error means", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => answer({ error: "busy" }, 503)));
    await expect(apiRequest("/runs/1/")).rejects.toMatchObject({ status: 503 });
    expect(databaseDown()).toBeNull();
  });
});
