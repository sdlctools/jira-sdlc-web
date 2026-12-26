import { describe, expect, it } from "vitest";

import type { TimelineEntry, TimelinePage } from "../../api/timeline";
import { appEvent } from "../../test/eventSource";
import { patchActivity } from "./timelineFeed";

const entry = (id: number, status: "running" | "done"): TimelineEntry => ({
  id: `run:${id}`, at: "2026-11-28T21:00:00Z", kind: "run", groups: ["runs"], issue_keys: ["JSW-1"], who: null, station: "hub",
  cost_usd: null, source: { type: "Run", id },
  detail: {
    run: id, kind: "executor", role: "build", status, outcome: "", marker: "", error: "", interrupted: "", cancelled_by: "",
    revises: null, limit_resume: false, not_before: null, limit: null, created: "", started: null, finished: null, issue_key: "JSW-1",
    pr_url: "", prs: [], session_cost_usd: null, landing: null, resolution: null, activity: {}, last_line_at: null, waiting: 0,
    quiet_min: null, quiet_after_min: 10,
  },
});

const page = (results: TimelineEntry[]): TimelinePage => ({
  count: results.length, next: null, previous: null, results, project: "p", issue: null, issues: [], stations: [], groups: [],
});

describe("patchActivity (JSW-48)", () => {
  it("patches each running run's last beat in, and leaves the rest as they were", () => {
    const before = page([entry(1, "running"), entry(2, "done")]);
    const beat = (id: number, tool: string) => appEvent({ type: "run.activity", subject_type: "Run", subject_id: id,
      payload: { at: "2026-11-28T21:05:00Z", tool, turns: 3, context: null, cost_usd: null } });
    const after = patchActivity(before, [beat(1, "Read"), beat(1, "Edit"), beat(2, "Bash")]);
    const [live, done] = after.results;
    expect(live.kind === "run" && live.detail.activity).toMatchObject({ tool: "Edit" });
    expect(live.kind === "run" && live.detail.last_line_at).toBe("2026-11-28T21:05:00Z");
    expect(done).toBe(before.results[1]);
    expect(patchActivity(before, [])).toBe(before);
  });

  it("leaves another station's run alone, whose id there is a run of this hub's here", () => {
    const theirs = entry(1, "running");
    if (theirs.kind === "run") theirs.detail.station_run = "pc2:1";
    const before = page([theirs]);
    const after = patchActivity(before, [appEvent({ type: "run.activity", subject_type: "Run", subject_id: 1, payload: { at: null, tool: "Edit" } })]);
    expect(after.results[0]).toBe(theirs);
  });
});
