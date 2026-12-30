import { describe, expect, it } from "vitest";

import i18n from "../../i18n";
import type { IssueStage } from "../../api/types";
import { actionText, clip, reasonText, tabOf, visualState } from "./stageText";

const t = i18n.t.bind(i18n);

const stage = (over: Partial<IssueStage>): IssueStage => ({
  id: "executor", state: "next", tone: "", at: null, who: null, count: 0, run: null, landing: null, prs: [], doing: "",
  action: "", ask: null, station: null, reason: "", note: "", ...over,
});

const RUN = {
  id: 12, kind: "reviewer" as const, role: "landing_review" as const, status: "running" as const, outcome: "", marker: "",
  station: "hub", link: "", cost_usd: null, created: "2026-11-29T10:00:00Z", finished: null, limit_resume: false, not_before: null,
};

describe("the stage strip's words (JSW-57)", () => {
  it("names the user's next step after the thing it is about", () => {
    expect(actionText(stage({ id: "approved", action: "approve" }), t)).toBe("Approve the issue");
    expect(actionText(stage({ action: "answer", ask: 53 }), t)).toBe("Answer card 53");
    expect(actionText(stage({ action: "station", station: "pc2" }), t)).toBe("Answer on pc2");
    expect(actionText(stage({ action: "revise" }), t)).toBe("Review the changes requested");
    expect(actionText(stage({ id: "resolution", action: "resolve" }), t)).toBe("Resolve the merge conflict");
    expect(actionText(stage({ id: "landing_pr", action: "merge", prs: [{ url: "u", slug: "o/ws", number: 50 }] }), t)).toBe("Merge #50");
    expect(actionText(stage({ id: "pr_merged", action: "merge", prs: [{ url: "a", slug: "o/a", number: 4 }, { url: "b", slug: "o/b", number: 5 }] }), t)).toBe("Merge #4, #5");
    expect(actionText(stage({ id: "pr_merged", action: "merge" }), t)).toBe("Merge");
    expect(actionText(stage({ id: "reviewer", action: "start" }), t)).toBe("Start the reviewer");
    expect(actionText(stage({ action: "resume" }), t)).toBe("Resume it after the reset");
    expect(actionText(stage({ id: "done", action: "done" }), t)).toBe("Move it to Done in Jira");
    expect(actionText(stage({}), t)).toBe("");
  });

  it("draws a stopped run with nothing to press as waiting once its process has ended, never as at work (JSW-177)", () => {
    const stopped = { why: "cancelled" as const, by: "ada", resets_at: null };
    const at = (finished: string | null) => visualState(stage({ state: "now", stopped, run: { ...RUN, status: "cancelled", finished } }));
    expect([at("2026-11-29T10:20:00Z"), at(null)]).toEqual(["warning", "running"]);
  });

  it("says why a stage was skipped, or that the app has no record of it", () => {
    expect(reasonText(stage({ id: "qa", reason: "qa_none" }), t)).toBe("The executor said QA: none");
    expect(reasonText(stage({ id: "qa", reason: "qa_off" }), t)).toBe("QA is off");
    expect(reasonText(stage({ id: "qa", reason: "qa_no_browser", note: "pc2" }), t)).toBe("No browser on pc2");
    expect(reasonText(stage({ id: "qa", reason: "qa_no_browser" }), t)).toBe("No browser on this station");
    expect(reasonText(stage({ reason: "not_recorded" }), t)).toBe("The app has no record of it");
    expect(reasonText(stage({ id: "pr_merged", reason: "outside" }), t)).toBe("Merged outside the app");
    expect(reasonText(stage({ id: "approved", reason: "converted" }), t)).toBe("Converted from a playground: the work came before the issue");
    expect(reasonText(stage({}), t)).toBe("");
  });

  it("draws the now stage running while something goes, waiting on the user for an action, red when it failed", () => {
    expect(visualState(stage({ state: "done" }))).toBe("done");
    expect(visualState(stage({ state: "done", tone: "warning" }))).toBe("warning");
    expect(visualState(stage({ state: "now", doing: "running" }))).toBe("running");
    expect(visualState(stage({ state: "now", doing: "running", action: "answer", ask: 3 }))).toBe("warning");
    expect(visualState(stage({ state: "now", action: "merge" }))).toBe("warning");
    expect(visualState(stage({ state: "now", action: "start", tone: "failed" }))).toBe("failed");
    expect(visualState(stage({ state: "next" }))).toBe("waiting");
    expect(visualState(stage({ state: "skipped" }))).toBe("skipped");
    expect(visualState(stage({ state: "unknown" }))).toBe("unknown");
  });

  it("sends a stage to its run's role's tab, else its own", () => {
    expect(tabOf(stage({ id: "landing_review", run: RUN }))).toBe("reviewer");
    expect(tabOf(stage({ id: "resolution", run: { ...RUN, kind: "executor", role: "resolve" } }))).toBe("executor");
    expect(tabOf(stage({ id: "planned", run: { ...RUN, kind: "assigner", role: "plan" } }))).toBe("assigner");
    expect(tabOf(stage({ id: "qa", run: { ...RUN, kind: "qa", role: "qa" } }))).toBe("qa");
    expect(tabOf(stage({ id: "approved" }))).toBe("description");
    expect(tabOf(stage({ id: "reviewer", action: "start" }))).toBe("reviewer");  // no run yet: its own tab
    expect(tabOf(stage({ id: "executor", action: "start" }))).toBe("executor");
    expect(tabOf(stage({ id: "qa" }))).toBe("qa");
    expect(tabOf(stage({ id: "resolution", action: "resolve" }))).toBe("landing");
    expect(tabOf(stage({ id: "member_prs" }))).toBe("landing");
    expect(tabOf(stage({ id: "done" }))).toBe("");
  });

  it("clips a long note", () => {
    expect(clip("short")).toBe("short");
    expect(clip("x".repeat(200))).toHaveLength(160);
  });
});
