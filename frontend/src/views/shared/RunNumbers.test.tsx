import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";

import type { SetupRun } from "../../api/setup";
import type { StationRun } from "../../api/types";
import { expectNoAxeViolations } from "../../test/axe";
import { RUN_DEFAULTS, served } from "../../test/runs";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import RunNumbers from "./RunNumbers";
import { fromSetupRun, fromStationRun, tokensOf } from "./runNumbers";

const NOW = new Date("2026-11-30T10:20:00Z");
const wrap = (node: ReactNode) => render(<AppThemeWithLang>{node}</AppThemeWithLang>);

const run = (over: Partial<SetupRun> = {}): SetupRun => served({
  id: 223, kind: "executor", status: "running", requested_by: "s", note: "", created: "2026-11-30T10:00:00Z",
  started: "2026-11-30T10:00:00Z", finished: null, session_id: "s1", exit_code: null, outcome: "", marker: "", pr_url: "",
  cost_usd: null, error: "", waiting: 0, revises: null, revisable: false, issue_key: "JSW-56", checkout_path: "/w", instance: 1,
  issue_keys: [], landing_review: null, model: "opus", effort: "high", ...RUN_DEFAULTS,
  profile: { id: 2, name: "opus-high", model: "opus", effort: "high" } as SetupRun["profile"],
  activity: { at: "2026-11-30T10:19:40Z", tool: "Read: the row", turns: 42, context: 275_000, model: "claude-opus-5-5", window: 1_000_000, share: 0.275, cost_usd: 3.1 },
  last_line_at: "2026-11-30T10:19:40Z", quiet_after_min: 10, context_levels: { warn: 70, high: 85 }, station: "pc2",
  ...over,
});

const totals = { "claude-opus-5-5": { input: 50, cache_read: 960_000, cache_write_5m: 0, cache_write_1h: 39_950, output: 34_000 } };

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
});
afterEach(() => vi.useRealTimers());

describe("a run's numbers on its row (JSW-58)", () => {
  it("shows a live run's profile, time, turns, context meter, cost, last activity and station", async () => {
    wrap(<RunNumbers run={fromSetupRun(run())} testId="n" />);
    const group = screen.getByRole("group", { name: "The run's numbers" });
    expect(screen.getByTestId("n-profile")).toHaveTextContent("Profile opus-high");
    expect(screen.getByTestId("n-elapsed")).toHaveTextContent("Running 20m 0s");
    expect(screen.getByTestId("n-turns")).toHaveTextContent("Turns 42");
    const meter = within(group).getByRole("meter", { name: "Context" });
    expect(meter).toHaveTextContent("Context275K / 1M");
    expect(meter).toHaveAttribute("title", "275,000 of the 1,000,000 tokens its model can hold (28%).");
    expect(meter).toHaveAttribute("data-tone", "neutral");
    expect(screen.getByTestId("n-cost")).toHaveTextContent("Cost so far $3.10");
    expect(screen.getByTestId("n-last")).toHaveTextContent(/^Last Read · 20s ago$/);
    expect(screen.getByTestId("n-station")).toHaveTextContent("Station pc2");
    await expectNoAxeViolations(group.parentElement!);
  });

  it("colours the meter from the warning and the high mark, and says when the window is unknown", () => {
    const { rerender } = wrap(<RunNumbers run={fromSetupRun(run({ activity: { ...run().activity!, context: 720_000, share: 0.72 } as SetupRun["activity"] }))} testId="n" />);
    expect(screen.getByRole("meter", { name: "Context" })).toHaveAttribute("data-tone", "warning");
    rerender(<AppThemeWithLang><RunNumbers run={fromSetupRun(run({ activity: { ...run().activity!, context: 900_000, share: 0.9 } as SetupRun["activity"] }))} testId="n" /></AppThemeWithLang>);
    expect(screen.getByRole("meter", { name: "Context" })).toHaveAttribute("data-tone", "error");
    rerender(<AppThemeWithLang><RunNumbers run={fromSetupRun(run({ activity: { ...run().activity!, window: null, share: null } as SetupRun["activity"] }))} testId="n" /></AppThemeWithLang>);
    expect(screen.queryByRole("meter")).toBeNull();
    expect(screen.getByTestId("n-context")).toHaveTextContent("275K · window unknown");
    expect(screen.getByTestId("n-context")).not.toHaveTextContent("%");
  });

  it("says waiting on you, or quiet, in place of the last tool", () => {
    const { rerender } = wrap(<RunNumbers run={fromSetupRun(run({ waiting: 1 }))} testId="n" />);
    expect(screen.getByTestId("n-last")).toHaveTextContent("Last waiting on you");
    rerender(<AppThemeWithLang><RunNumbers run={fromSetupRun(run({ last_line_at: "2026-11-30T10:05:00Z" }))} testId="n" /></AppThemeWithLang>);
    expect(screen.getByTestId("n-last")).toHaveTextContent("Last quiet 15 min");
  });

  it("shows an ended run's outcome, duration, turns, tokens with the cache's share, own cost and PRs", async () => {
    const ended = run({
      status: "done", outcome: "approved", finished: "2026-11-30T10:45:30Z", revises: 220, own_cost_usd: 2.47, session_cost_usd: 12.16,
      summary: { turns: 61, context: 338_000, window: 1_000_000, window_source: "reported", share: 0.338, totals },
      prs: [{ url: "https://github.com/sdlctools/jira-sdlc-web/pull/62", slug: "sdlctools/jira-sdlc-web", number: 62 }],
      pr_url: "https://github.com/sdlctools/jira-sdlc-web/pull/62",
    });
    wrap(<RunNumbers run={fromSetupRun(ended)} testId="n" />);
    expect(screen.getByTestId("n-outcome")).toHaveTextContent("Approved");
    expect(screen.getByTestId("n-duration")).toHaveTextContent("Took 45m 30s");
    expect(screen.getByTestId("n-turns")).toHaveTextContent("Turns 61");
    expect(screen.getByTestId("n-tokens")).toHaveTextContent("Tokens 1M in · 34K out · 96% cached");
    expect(screen.getByTestId("n-tokens")).toHaveAttribute("title", "1,000,000 input tokens (960,000 read from the cache), 34,000 output tokens.");
    expect(screen.getByTestId("n-own")).toHaveTextContent("Cost $2.47 (session $12.16)");
    expect(screen.getByRole("link", { name: "sdlctools/jira-sdlc-web#62" })).toHaveAttribute("href", "https://github.com/sdlctools/jira-sdlc-web/pull/62");
    expect(screen.queryByTestId("n-last")).toBeNull();
    await expectNoAxeViolations(screen.getByTestId("n").parentElement!);
  });

  it("says a live run is past its minutes, never before, nor once it ended; a card holds its time still", () => {
    const live = run({ time_limit_min: 120, notice_at: "2026-11-30T10:09:00Z" });
    const { rerender } = wrap(<RunNumbers run={fromSetupRun(live)} testId="n" />);
    const show = (over: Partial<SetupRun>) => rerender(<AppThemeWithLang><RunNumbers run={fromSetupRun({ ...live, ...over })} testId="n" /></AppThemeWithLang>);
    expect(screen.getByTestId("n-over-time")).toHaveTextContent("past 120 min");
    expect(screen.getByTestId("n-over-time")).toHaveAttribute("title", expect.stringContaining("It has worked for 131 minutes, longer than the 120 set for its kind"));
    show({ notice_at: "2026-11-30T10:21:00Z" });
    expect(screen.queryByTestId("n-over-time")).toBeNull();
    show({ waiting: 1 });
    expect(screen.queryByTestId("n-over-time")).toBeNull();  // the server hadn't said it: a card holds it
    show({ waiting: 1, over_time: { limit_min: 120, worked_min: 125 } });
    expect(screen.getByTestId("n-over-time")).toBeInTheDocument();
    show({ time_limit_min: null, notice_at: null });
    expect(screen.queryByTestId("n-over-time")).toBeNull();
    show({ status: "failed", outcome: "context_limit", finished: "2026-11-30T12:00:00Z" });
    expect(screen.queryByTestId("n-over-time")).toBeNull();
    expect(screen.queryByTestId("n-outcome")).toBeNull();  // its badge says it
  });

  it("keeps its hidden words in the row: the page gets no scrollbars from them", () => {
    wrap(<RunNumbers run={fromSetupRun(run({ activity: {} }))} testId="n" />);
    expect(getComputedStyle(within(screen.getByTestId("n-context")).getByTitle("not measured")).position).toBe("relative");
  });

  it("shows what wasn't measured as a dash titled not measured, never 0", () => {
    wrap(<RunNumbers run={fromSetupRun(run({ status: "failed", finished: "2026-11-30T10:05:00Z", started: null, summary: null, own_cost_usd: null }))} testId="n" />);
    for (const id of ["n-duration", "n-turns", "n-tokens", "n-own"]) {
      const chip = screen.getByTestId(id);
      expect(chip).toHaveTextContent("—not measured");
      expect(within(chip).getByTitle("not measured")).toBeInTheDocument();
      expect(chip).not.toHaveTextContent(/\b0\b|\$0/);
    }
  });

  it("shows a live run without activity yet as unmeasured, and a queued resume's time", () => {
    const { rerender } = wrap(<RunNumbers run={fromSetupRun(run({ activity: {}, last_line_at: null, started: "2026-11-30T10:19:30Z" }))} testId="n" />);
    expect(screen.getByTestId("n-turns")).toHaveTextContent("Turns —not measured");
    expect(screen.getByTestId("n-context")).toHaveTextContent("Context —not measured");
    expect(screen.getByTestId("n-cost")).toHaveTextContent("Cost so far —not measured");
    expect(screen.getByTestId("n-last")).toHaveTextContent("Last no line yet");
    rerender(<AppThemeWithLang><RunNumbers run={fromSetupRun(run({ status: "queued", started: null, profile: null, model: "", effort: "", not_before: "2026-11-30T12:10:00Z" }))} testId="n" /></AppThemeWithLang>);
    expect(screen.getByTestId("n-profile")).toHaveTextContent("Profile default model");
    expect(screen.getByTestId("n-scheduled")).toHaveTextContent(/^Starts after Nov 30, 2026/);
    expect(screen.queryByTestId("n-turns")).toBeNull();
  });

  it("reads another station's copy, and leaves what it doesn't carry unmeasured", () => {
    const copy = {
      station: { name: "pc2", stale: false }, id: 9, global_id: "pc2:9", kind: "executor", status: "done", outcome: "", issue_key: "JSW-56",
      issue_keys: [], project_slug: "jsw", requested_by: "s", profile: "", model: "sonnet", effort: "medium", cost_usd: 4, own_cost_usd: 1.5,
      pr_url: "https://github.com/o/r/pull/3", prs: [], report: "", error: "", asks: [], waiting: 0, created: "2026-11-30T10:00:00Z",
      started: "2026-11-30T10:00:00Z", finished: "2026-11-30T10:10:00Z", last_line_at: null, copied_at: "2026-11-30T10:11:00Z", link: "",
      read_only: true, activity: {},
    } as unknown as StationRun;
    wrap(<RunNumbers run={fromStationRun(copy)} testId="n" />);
    expect(screen.getByTestId("n-profile")).toHaveTextContent("Profile sonnet · medium");
    expect(screen.getByTestId("n-tokens")).toHaveTextContent("Tokens —not measured");  // a copy from before: no summary
    expect(screen.getByTestId("n-own")).toHaveTextContent("Cost $1.50 (session $4.00)");
    expect(screen.getByRole("link", { name: "o/r#3" })).toBeInTheDocument();
    expect(screen.queryByTestId("n-station")).toBeNull();  // the row's own badge names it
  });

  it("counts tokens over every model, and none as unmeasured", () => {
    expect(tokensOf(null)).toBeNull();
    expect(tokensOf({ turns: 1, context: 1, window: null, window_source: "", share: null, totals: {} })).toBeNull();
    const two = tokensOf({ turns: 2, context: 1, window: null, window_source: "", share: null, totals: {
      a: { input: 10, cache_read: 80, cache_write_5m: 5, cache_write_1h: 5, output: 7 },
      b: { input: 0, cache_read: 0, cache_write_5m: 0, cache_write_1h: 0, output: 3 } } });
    expect(two).toEqual({ input: 100, cacheRead: 80, output: 10, cached: 0.8 });
  });
});
