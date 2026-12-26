import { act, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ProjectJob } from "../../api/jobs";
import type { RunActivity } from "../../api/setup";
import type { ActiveIssue, PlaygroundBrief } from "../../api/types";
import i18n from "../../i18n";
import { expectNoAxeViolations } from "../../test/axe";
import { appEvent, installEventSource, openEventStream, openStreams } from "../../test/eventSource";
import { renderApp } from "../../test/renderApp";
import { MAIN_ENVIRONMENT } from "../../test/runs";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()), getActiveIssues: vi.fn(),
}));
vi.mock("../../api/jobs", async (importOriginal) => ({ ...(await importOriginal<typeof import("../../api/jobs")>()), listJobsIn: vi.fn() }));
import * as authApi from "../../api/auth";
import * as jobsApi from "../../api/jobs";
import * as workspaceApi from "../../api/workspace";

const NOW = new Date("2026-12-25T12:00:00Z");
const ago = (min: number) => new Date(NOW.getTime() - min * 60_000).toISOString();

type Latest = NonNullable<ActiveIssue["latest_run"]>;
const activityAt = (share: number): RunActivity => ({ at: ago(0), tool: "Bash: Run the suite", turns: 9, context: share * 1_000_000, model: "claude-opus-5-6", window: 1_000_000, share, limit: 900_000, cost_usd: 1 });
const run = (over: Partial<Latest>): Latest => ({
  id: 7, kind: "executor", status: "running", created: ago(80), started: ago(20), activity: activityAt(0.45), context_levels: { warn: 90, high: 97 }, context_limit: 900_000, ...over,
});
const row = (key: string, latest: Partial<Latest> | null, over: Partial<ActiveIssue> = {}): ActiveIssue => ({
  key, summary: "Worker profiles", project: { slug: "jsw", name: "jira-sdlc workspace", jira_key: "JSW" }, status: "In Progress", stack: { n: 17, state: "running" },
  latest_run: latest === null ? null : run(latest), group: "running", live: "running", waiting_on: "", running: true, read_only: "", merge: null, station: null, kind: "issue", ...over,
});
const show = (rows: ActiveIssue[], playgrounds: PlaygroundBrief[] = []) =>
  vi.mocked(workspaceApi.getActiveIssues).mockResolvedValue({ live: rows.some((r) => r.live !== ""), rows, playgrounds });

beforeEach(() => {
  vi.clearAllMocks();
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(NOW);
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: false, username: "", is_staff: false, instance: null, station: "pc1", main_url: "" });
  vi.mocked(jobsApi.listJobsIn).mockResolvedValue({ jobs: [] });
});
afterEach(() => vi.useRealTimers());

describe("a running row's context and time on Active (backlog 1096)", () => {
  it("shows each run's context in a column of its own, as its block does: out of its limit, neutral, amber from 90 % of it, red from 97 %", async () => {
    show([row("JSW-1", { id: 1 }), row("JSW-2", { id: 2, activity: activityAt(0.82) }), row("JSW-3", { id: 3, activity: activityAt(0.88) })]);
    renderApp("/active");
    const table = await screen.findByTestId("active-running-table");
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(
      ["Key", "Summary", "Jira status", "Stack", "Now", "Context", "Time", "Merge conflicts", "Latest run"]);
    const meters = within(table).getAllByRole("meter", { name: "Context" });
    expect(meters.map((m) => m.textContent)).toEqual(["450K / 900K", "820K / 900K", "880K / 900K"]);
    expect(meters.map((m) => m.getAttribute("data-tone"))).toEqual(["neutral", "warning", "error"]);
    expect(meters[0]).toHaveAttribute("title", "450,000 of the 900,000 tokens it may hold (50%). From 90% little room is left for another round, from 97% it is about to stop and report.");
    await expectNoAxeViolations(table);
  });

  it("colours it at the levels set on Settings, not at fixed ones", async () => {
    show([row("JSW-1", { context_levels: { warn: 40, high: 60 } })]);
    renderApp("/active");
    expect(await screen.findByTestId("active-running-context-JSW-1-meter")).toHaveAttribute("data-tone", "warning");
  });

  it("shows a dash for a run not measured yet, never 0, with its time counting already", async () => {
    show([row("JSW-1", { activity: {} })]);
    renderApp("/active");
    const cell = await screen.findByTestId("active-running-context-JSW-1");
    expect(within(cell).getByTitle("not measured")).toBeInTheDocument();
    expect(cell).not.toHaveTextContent("0");
    expect(screen.getByTestId("active-running-time-JSW-1")).toHaveTextContent("20m 0s");
  });

  it("shows a dash for the context and the time of a queued run, a finished one and no run", async () => {
    show([
      row("JSW-1", { status: "queued", started: null, activity: {} }),
      row("JSW-2", { status: "done" }, { group: "rest", live: "", running: false }),
      row("JSW-3", null, { group: "rest", live: "", running: false }),
    ]);
    renderApp("/active");
    await screen.findByTestId("active-running");
    for (const id of ["running-context-JSW-1", "running-time-JSW-1", "rest-context-JSW-2", "rest-time-JSW-2", "rest-context-JSW-3", "rest-time-JSW-3"]) {
      expect(screen.getByTestId(`active-${id}`)).toHaveTextContent(/^—$/);
    }
    expect(screen.getByTestId("active-running-run-JSW-1")).toHaveTextContent(/^Executor · Queued · Dec 25, 2026/);
  });

  it("counts the time on from the run's start, not its time in the queue, without reading the page again", async () => {
    installEventSource();
    show([row("JSW-1", {})]);
    renderApp("/active");
    const time = await screen.findByTestId("active-running-time-JSW-1");
    openEventStream();
    await waitFor(() => expect(workspaceApi.getActiveIssues).toHaveBeenCalledTimes(2));  // the stream came up: read once
    expect(time).toHaveTextContent(/^20m \ds$/);  // created 80 min ago, started 20
    await act(async () => {
      vi.setSystemTime(new Date(NOW.getTime() + 55 * 60_000));
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(time).toHaveTextContent(/^1h 15m$/);
    expect(workspaceApi.getActiveIssues).toHaveBeenCalledTimes(2);
    // The start's date isn't said again beside it: its column has it, in the tooltip.
    expect(screen.getByTestId("active-running-run-JSW-1")).toHaveTextContent(/^Executor · Running · Bash: Run the suite/);
    expect(within(time).getByTitle(/^Dec 25, 2026/)).toBeInTheDocument();
  });

  it("patches the context in from the run's heartbeat, and never a station's row whose run has the same id", async () => {
    installEventSource();
    const station = { name: "pc2", url: "http://10.0.0.3:8590", web_url: "", stale: false, stopped: "", pulled_at: null, link: "" };
    show([row("JSW-1", { id: 7 }), row("JSW-2", { id: 7, context_levels: undefined, activity: activityAt(0.3) }, { station, stack: null })]);
    renderApp("/active");
    await screen.findByTestId("active-running-context-JSW-1-meter");
    await waitFor(() => expect(openStreams().at(-1)?.url).toContain("include=activity"));
    const stream = openEventStream();
    stream.send(appEvent({ type: "run.activity", subject_type: "Run", subject_id: 7, payload: { ...activityAt(0.9), tool: "Edit: the page" } }));
    await waitFor(() => expect(screen.getByTestId("active-running-context-JSW-1-meter")).toHaveTextContent("900K / 900K"));
    expect(screen.getByTestId("active-running-context-JSW-1-meter")).toHaveAttribute("data-tone", "error");
    expect(screen.getByTestId("active-running-context-JSW-2-meter")).toHaveTextContent("300K / 900K");
    expect(screen.getByTestId("active-running-run-JSW-2")).not.toHaveTextContent("Edit: the page");
  });

  it("shows a run that went quiet as quiet though a beat came before the page was read, and the later of the two as its context", async () => {
    installEventSource();
    show([row("JSW-1", { id: 7 })]);
    renderApp("/active");
    await screen.findByTestId("active-running-context-JSW-1-meter");
    const stream = openEventStream();
    stream.send(appEvent({ type: "run.activity", subject_type: "Run", subject_id: 7, payload: { ...activityAt(0.5), at: ago(-1), tool: "Edit: the page" } }));
    await waitFor(() => expect(screen.getByTestId("active-running-context-JSW-1-meter")).toHaveTextContent("500K / 900K"));
    // Read again: the same last line, 14 minutes old by now; then a page that saw a line the beats didn't bring.
    show([row("JSW-1", { id: 7, activity: { ...activityAt(0.5), at: ago(-1), tool: "Edit: the page" }, quiet_min: 14 })]);
    stream.send(appEvent({ type: "run.over_time", subject_type: "Run", subject_id: 7, payload: {} }));
    await waitFor(() => expect(screen.getByTestId("active-running-run-JSW-1")).toHaveTextContent("Edit: the page · quiet for 14 min"));
    show([row("JSW-1", { id: 7, activity: { ...activityAt(0.6), at: ago(-20) } })]);
    stream.send(appEvent({ type: "run.over_time", subject_type: "Run", subject_id: 7, payload: {} }));
    await waitFor(() => expect(screen.getByTestId("active-running-context-JSW-1-meter")).toHaveTextContent("600K / 900K"));
    expect(screen.getByTestId("active-running-run-JSW-1")).not.toHaveTextContent("quiet");
  });

  it("says a run past its minutes, one stopping at its context limit, and one that reached it, never as failed", async () => {
    show([
      row("JSW-1", { over_time: { limit_min: 120, worked_min: 131 } }),
      row("JSW-2", { context_stop: { at: ago(1), context: 905_000, limit: 900_000 } }),
      row("JSW-3", { status: "failed", outcome: "context_limit", context_stop: { at: ago(1), context: 905_000, limit: 900_000, by: "run" } }, { group: "rest", live: "", running: false }),
    ]);
    renderApp("/active");
    expect(await screen.findByTestId("active-running-run-JSW-1")).toHaveTextContent("Bash: Run the suite · past 120 min");
    expect(screen.getByTestId("active-running-run-JSW-2")).toHaveTextContent("at its context limit: stopping");
    expect(screen.getByTestId("active-rest-run-JSW-3")).toHaveTextContent("Executor · Reached its context limit");
    expect(screen.getByTestId("active-rest-run-JSW-3")).not.toHaveTextContent(/failed/i);
  });

  it("keeps the figures left to right in Hebrew", async () => {
    show([row("JSW-1", {})]);
    await i18n.changeLanguage("he");
    renderApp("/active");
    const meter = await screen.findByRole("meter", { name: "הקשר" });
    expect(within(meter).getByText("450K / 900K")).toHaveAttribute("dir", "ltr");
    expect(screen.getByTestId("active-running-time-JSW-1-elapsed")).toHaveAttribute("dir", "ltr");
    expect(screen.getByRole("columnheader", { name: "זמן" })).toBeInTheDocument();
  });
});

describe("Active without a Project column (backlog 1096)", () => {
  it("names the project of a row without a key, a playground or a job, after its name, and links it by both", async () => {
    vi.mocked(jobsApi.listJobsIn).mockResolvedValue({ jobs: [{
      id: 4, epic: null, project: "jsw", project_name: "jira-sdlc workspace", title: "Review 02", skill: "architecture-review", args: "", type: "skill",
      kind: null, manager_seat: "manager", agent_role: "reviewer", drive: "fresh", state: "running", team: null, by: "admin", driver: null, session_id: "",
      created: ago(9), updated: ago(9), finished: null, nodes: 9, runs: 4, live_runs: 3, agents: { total: 9, live: 3, done: 0 }, cost_usd: 2.5, seconds: 600,
      stop_reason: "", paused: null, report: null, environment: MAIN_ENVIRONMENT,
    } satisfies ProjectJob] });
    show([], [{ id: 5, name: "tab-layout", branch: "playground/tab-layout", project: { slug: "cta", name: "Chess trainer" }, worktree_path: "/w", n: 8, state: "running", urls: {}, created: ago(60), last_op: null }]);
    renderApp("/active");
    expect(await screen.findByRole("link", { name: "tab-layout · Chess trainer" })).toHaveAttribute("href", "/projects/cta/playgrounds/5");
    expect(await screen.findByRole("link", { name: "Review 02 · jira-sdlc workspace" })).toHaveAttribute("href", "/projects/jsw/jobs/4");
    expect(screen.queryByRole("columnheader", { name: "Project" })).not.toBeInTheDocument();
  });
});
