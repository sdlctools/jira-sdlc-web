import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, screen, within } from "@testing-library/react";

import type { ProjectJob } from "../../api/jobs";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import { MAIN_ENVIRONMENT } from "../../test/runs";
import { LIVE_POLL_MS } from "../shared/pollPeriods";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()), getActiveIssues: vi.fn(),
}));
vi.mock("../../api/jobs", async (importOriginal) => ({ ...(await importOriginal<typeof import("../../api/jobs")>()), listJobsIn: vi.fn() }));
import * as authApi from "../../api/auth";
import * as jobsApi from "../../api/jobs";
import * as workspaceApi from "../../api/workspace";

const row = (over: Partial<ProjectJob>): ProjectJob => ({
  id: 4, epic: null, project: "jsw", project_name: "jira-sdlc", title: "Review 02", skill: "architecture-review", args: "", type: "skill",
  kind: null, manager_seat: "manager", agent_role: "reviewer", drive: "fresh", state: "running", team: null, by: "admin",
  driver: null, session_id: "", created: "2026-11-30T10:00:00Z", updated: "2026-11-30T10:00:00Z", finished: null, nodes: 9,
  runs: 4, live_runs: 3, agents: { total: 9, live: 3, done: 0 }, cost_usd: 2.5, seconds: 600, stop_reason: "", paused: null,
  report: null, environment: MAIN_ENVIRONMENT, ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: false, username: "", is_staff: false, instance: null, station: "pc1", main_url: "" });
  vi.mocked(workspaceApi.getActiveIssues).mockResolvedValue({ live: false, rows: [] });
});
afterEach(() => vi.useRealTimers());

describe("Active's jobs (JSW-63)", () => {
  it("shows a row for each job in flight: its project, title, where it is, its cost so far, opening its page", async () => {
    vi.mocked(jobsApi.listJobsIn).mockResolvedValue({ jobs: [
      row({}),
      row({ id: 5, title: "Audit", state: "running", paused: { window: "five_hour", resumes_at: "2026-11-30T18:10:00Z" } }),
      row({ id: 6, title: "Spike", state: "plan_ready", cost_usd: null }),
    ] });
    renderApp("/active");
    const jobs = await screen.findByTestId("active-jobs");
    expect(jobs).toHaveAccessibleName("Jobs");
    expect(jobsApi.listJobsIn).toHaveBeenCalledWith(["planning", "plan_ready", "running", "reporting", "stopped"]);
    expect(within(jobs).getByTestId("active-jobs-state-4")).toHaveTextContent("Running 3 of 9 agents");
    expect(within(jobs).getByTestId("active-jobs-state-5")).toHaveTextContent(/^Paused, resumes at/);
    expect(within(jobs).getByTestId("active-jobs-state-6")).toHaveTextContent("Plan waits for you");
    expect(within(jobs).getAllByText("$2.50")).toHaveLength(2);
    expect(within(jobs).getByTestId("active-jobs-link-4")).toHaveAttribute("href", "/projects/jsw/jobs/4");
    expect(screen.queryByTestId("active-empty")).not.toBeInTheDocument();
    await expectNoAxeViolations(jobs);
  });

  it("asks again for its jobs while one of them moves and the stream is down, with no issue live (JSW-67)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(jobsApi.listJobsIn).mockResolvedValue({ jobs: [row({})] });
    renderApp("/active");
    await screen.findByTestId("active-jobs");
    const reads = vi.mocked(jobsApi.listJobsIn).mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    expect(vi.mocked(jobsApi.listJobsIn).mock.calls.length).toBeGreaterThan(reads);
    // Only a stopped job left: nothing moves, nothing is asked.
    vi.mocked(jobsApi.listJobsIn).mockResolvedValue({ jobs: [row({ state: "stopped", live_runs: 0 })] });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    expect(await screen.findByTestId("active-jobs-state-4")).not.toHaveTextContent("Running");
    const after = vi.mocked(jobsApi.listJobsIn).mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS * 5);
    });
    expect(jobsApi.listJobsIn).toHaveBeenCalledTimes(after);
  });
});
