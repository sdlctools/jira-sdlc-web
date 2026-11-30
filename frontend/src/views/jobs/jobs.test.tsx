import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { JobDetail, JobRun, PlanNode } from "../../api/jobs";
import { expectNoAxeViolations } from "../../test/axe";
import { appEvent, installEventSource, openEventStream } from "../../test/eventSource";
import { renderApp } from "../../test/renderApp";
import { ASK_DEFAULTS, RUN_DEFAULTS } from "../../test/runs";
import { TEAMS } from "../../test/profiles";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/jobs", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/jobs")>()),
  listJobs: vi.fn(), startJob: vi.fn(), getJob: vi.fn(), runPlan: vi.fn(), revisePlan: vi.fn(), cancelJob: vi.fn(),
  retryJob: vi.fn(), takeOverJob: vi.fn(),
}));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  getRunStream: vi.fn(), getRun: vi.fn(), answerAsk: vi.fn(),
}));
vi.mock("../../api/teams", async (importOriginal) => ({ ...(await importOriginal<typeof import("../../api/teams")>()), getTeams: vi.fn() }));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()), getProject: vi.fn(), listProjects: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as jobsApi from "../../api/jobs";
import * as setupApi from "../../api/setup";
import * as teamsApi from "../../api/teams";
import * as workspaceApi from "../../api/workspace";

const PROPOSED: PlanNode[] = [
  { id: "backend", title: "Backend", size: 1200, brief: "Review **core/**.", role: "reviewer" },
  { id: "frontend", title: "Frontend", size: 800, brief: "Review frontend/.", role: "reviewer" },
  { id: "plugin", title: "Plugin", size: 300, brief: "Review jsw.", role: "reviewer" },
];

const run = (id: number, over: Partial<JobRun>): JobRun => ({
  ...RUN_DEFAULTS, id, kind: "agent", status: "done", requested_by: "job", note: "", created: "2026-11-30T10:00:00Z",
  started: "2026-11-30T10:00:00Z", finished: "2026-11-30T10:04:00Z", session_id: `s-${id}`, exit_code: 0, outcome: "",
  marker: "", pr_url: "", cost_usd: 0.4, error: "", waiting: 0, revises: null, revisable: false, issue_key: "",
  checkout_path: "", instance: null, issue_keys: [], landing_review: null, profile: null, model: "sonnet", effort: "high",
  job_node: "backend", role: "reviewer", lost_resume: false, ...over,
});

const job = (over: Partial<JobDetail> = {}): JobDetail => ({
  id: 4, project: "jsw", title: "Review 02", skill: "architecture-review", args: "--since 2026-11-01", drive: "fresh",
  state: "plan_ready", team: null, by: "admin", driver: null, session_id: "", created: "2026-11-30T10:00:00Z",
  updated: "2026-11-30T10:00:00Z", finished: null, nodes: 3, runs: 1, live_runs: 0, cost_usd: 1.2, seconds: 300,
  stop_reason: "", paused: null, report: null, plan_proposed: PROPOSED, plan: [], plan_edits: [], plan_notes: [],
  plan_run_by: "", plan_run_at: null, node_runs: [], steps: [], report_path: "", report_at: null, report_text: null,
  stopped_from: "", stop_run: null, error: "", cwd: "", notes_dir: "backlog", can_take_over: false,
  run_details: [run(10, { kind: "manager", job_node: "plan", role: "manager", own_cost_usd: 1.2 })], ...over,
});

const setUp = (staff = true) => {
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "admin" : "", is_staff: staff, instance: null, own: null });
  vi.mocked(teamsApi.getTeams).mockResolvedValue(TEAMS);
  vi.mocked(setupApi.getRunStream).mockImplementation((_slug, id) => Promise.resolve({
    entries: [{ kind: "text", text: `Run ${id} reads the code.` }, { kind: "tool", id: "t1", name: "Read", summary: "core/jobs.py" }],
    offset: 100, lines: 2, status: "done", run: run(id, {}), asks: [],
  }));
};

beforeEach(() => vi.clearAllMocks());

describe("a job's page", () => {
  it("shows the plan card: merge, drop, add, then Run sends the edits; nothing else runs before", async () => {
    setUp();
    vi.mocked(jobsApi.getJob).mockResolvedValue(job());
    vi.mocked(jobsApi.runPlan).mockResolvedValue(job({ state: "running" }));
    renderApp("/projects/jsw/jobs/4");
    expect(await screen.findByRole("heading", { level: 1, name: "Review 02" })).toBeInTheDocument();
    const card = await screen.findByRole("group", { name: "The plan waits for you" });
    expect(screen.getByTestId("job-state")).toHaveTextContent("Plan waits for you");
    // The brief, one click away.
    await userEvent.click(within(card).getByTestId("job-plan-card-node-backend-brief-toggle"));
    expect(within(card).getByTestId("job-plan-card-node-backend-brief")).toHaveTextContent("Review core/.");
    // Merge frontend and plugin, drop backend, add one.
    await userEvent.click(within(card).getByRole("checkbox", { name: "Frontend" }));
    await userEvent.click(within(card).getByRole("checkbox", { name: "Plugin" }));
    await userEvent.click(within(card).getByRole("button", { name: "Merge the selected (2)" }));
    await userEvent.click(within(card).getByRole("button", { name: "Drop Backend" }));
    await userEvent.click(within(card).getByRole("button", { name: "Add a node…" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a node" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Title" }), "Docs");
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Brief" }), "Read docs/.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add it" }));
    await waitFor(() => expect(within(card).getByTestId("job-plan-card-count")).toHaveTextContent("2 node(s) will run"));
    expect(within(card).getByTestId("job-plan-card-node-frontend")).toHaveTextContent("Frontend + Plugin");
    expect(within(card).getByTestId("job-plan-card-node-a1")).toHaveTextContent("Docs");
    await expectNoAxeViolations(card);
    await userEvent.click(within(card).getByRole("button", { name: "Run" }));
    await waitFor(() => expect(jobsApi.runPlan).toHaveBeenCalledWith(4, [
      { op: "merge", nodes: ["frontend", "plugin"] },
      { op: "drop", node: "backend" },
      { op: "add", title: "Docs", brief: "Read docs/.", role: "reviewer" },
    ]));
    expect(await screen.findByTestId("job-state")).toHaveTextContent("Running");
  });

  it("Undo takes the nodes it removes out of the selection, so no merge of a node that's gone is sent", async () => {
    setUp();
    vi.mocked(jobsApi.getJob).mockResolvedValue(job());
    vi.mocked(jobsApi.runPlan).mockResolvedValue(job({ state: "running" }));
    renderApp("/projects/jsw/jobs/4");
    const card = await screen.findByRole("group", { name: "The plan waits for you" });
    await userEvent.click(within(card).getByRole("button", { name: "Add a node…" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a node" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Title" }), "Docs");
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Brief" }), "Read docs/.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add it" }));
    await userEvent.click(await within(card).findByRole("checkbox", { name: "Docs" }));
    await userEvent.click(within(card).getByRole("checkbox", { name: "Frontend" }));
    await userEvent.click(within(card).getByTestId("job-plan-card-undo"));
    await waitFor(() => expect(within(card).queryByTestId("job-plan-card-node-a1")).toBeNull());
    expect(within(card).getByTestId("job-plan-card-merge")).toBeDisabled();
    await userEvent.click(within(card).getByRole("button", { name: "Run" }));
    await waitFor(() => expect(jobsApi.runPlan).toHaveBeenCalledWith(4, []));
  });

  it("sends the plan back to the manager with a note", async () => {
    setUp();
    vi.mocked(jobsApi.getJob).mockResolvedValue(job());
    vi.mocked(jobsApi.revisePlan).mockResolvedValue(job({ state: "planning" }));
    renderApp("/projects/jsw/jobs/4");
    const card = await screen.findByRole("group", { name: "The plan waits for you" });
    await userEvent.type(within(card).getByRole("textbox", { name: "A note for the manager" }), "Three reviewers.");
    await userEvent.click(within(card).getByRole("button", { name: "Revise with a note" }));
    await waitFor(() => expect(jobsApi.revisePlan).toHaveBeenCalledWith(4, "Three reviewers."));
  });

  it("a terminal job's plan is shown, answered in its conversation", async () => {
    setUp();
    vi.mocked(jobsApi.getJob).mockResolvedValue(job({ drive: "terminal", driver: "lead-9" }));
    renderApp("/projects/jsw/jobs/4");
    const card = await screen.findByRole("group", { name: "The plan waits for you" });
    expect(card).toHaveTextContent("answered in its terminal conversation");
    expect(within(card).queryByRole("button", { name: "Run" })).toBeNull();
    expect(screen.getByTestId("job-terminal")).toHaveTextContent("lead-9");
  });

  it("shows every run in the conversation grid, its cards in place, the nodes' costs, a stop and its Retry", async () => {
    setUp();
    const ask = {
      ...ASK_DEFAULTS, id: 70, kind: "permission" as const, status: "pending" as const, tool_use_id: "t9", tool_name: "Bash",
      input: { command: "npm test" }, questions: [], answers: [], reply: "", note: "", decided_by: "", decided_at: null,
      expires_at: null, created: "2026-11-30T10:02:00Z",
    };
    const running = job({
      state: "stopped", stop_reason: "node frontend's agent (run 12) failed: exit 1", plan: PROPOSED.slice(0, 2),
      node_runs: [{ ...PROPOSED[0], runs: [11], run: 11, status: "done", outcome: "", cost_usd: 0.42, seconds: 240 },
                  { ...PROPOSED[1], runs: [12], run: 12, status: "running", outcome: "", cost_usd: null, seconds: null }],
      run_details: [run(10, { kind: "manager", job_node: "plan", role: "manager" }), run(11, { job_node: "backend", own_cost_usd: 0.42 }),
                    run(12, { job_node: "frontend", status: "running", finished: null, waiting: 1 })],
    });
    vi.mocked(jobsApi.getJob).mockResolvedValue(running);
    vi.mocked(jobsApi.retryJob).mockResolvedValue(job({ state: "running", plan: PROPOSED.slice(0, 2) }));
    vi.mocked(setupApi.getRunStream).mockImplementation((_slug, id) => Promise.resolve({
      entries: [{ kind: "text", text: `Run ${id} reads the code.` }], offset: 50, lines: 1, status: "done", run: run(id, {}),
      asks: id === 12 ? [ask] : [],
    }));
    renderApp("/projects/jsw/jobs/4");
    const grid = await screen.findByRole("list", { name: "The job's conversations" });
    expect(within(grid).getAllByRole("listitem")).toHaveLength(3);
    expect(within(screen.getByTestId("job-grid-10")).getByRole("heading", { name: "Plan step" })).toBeInTheDocument();
    expect(screen.getByTestId("job-grid-11-figures")).toHaveTextContent("$0.42");
    await waitFor(() => expect(screen.getByTestId("job-grid-11-lines")).toHaveTextContent("Run 11 reads the code."));
    // The run's card, answerable in its tile.
    await waitFor(() => expect(within(screen.getByTestId("job-grid-12")).getByTestId("job-run-12-asks")).toBeInTheDocument());
    expect(screen.getByTestId("job-grid-12-state")).toHaveTextContent("Waiting for you");
    expect(screen.getByTestId("job-nodes")).toHaveTextContent("$0.42");
    expect(screen.getByTestId("job-stopped")).toHaveTextContent("run 12");
    // A tile opens into the full transcript.
    await userEvent.click(screen.getByRole("button", { name: "Open Backend's transcript" }));
    const transcript = await screen.findByRole("dialog", { name: "Backend: transcript" });
    await userEvent.click(within(transcript).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Backend: transcript" })).toBeNull());
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(jobsApi.retryJob).toHaveBeenCalledWith(4));
  });

  it("reads a run's transcript once it ended, though the page never saw it running", async () => {
    installEventSource();
    setUp();
    const queued = job({ state: "running", plan: PROPOSED.slice(0, 1),
      run_details: [run(10, { kind: "manager", job_node: "start", role: "manager", status: "running", finished: null }),
                    run(11, { job_node: "backend", status: "queued", started: null, finished: null })] });
    vi.mocked(jobsApi.getJob).mockResolvedValue(queued);
    // While queued, its transcript is empty.
    vi.mocked(setupApi.getRunStream).mockImplementation((_slug, id, from) => Promise.resolve(
      id === 11 && from === 0 && vi.mocked(jobsApi.getJob).mock.calls.length < 2
        ? { entries: [], offset: 0, lines: 0, status: "queued", run: run(id, {}), asks: [] }
        : { entries: [{ kind: "text", text: `Run ${id} reads the code.` }], offset: 50, lines: 1, status: "done", run: run(id, {}), asks: [] }));
    renderApp("/projects/jsw/jobs/4");
    const stream = openEventStream();
    await waitFor(() => expect(setupApi.getRunStream).toHaveBeenCalledWith("jsw", 11, 0));
    expect(screen.getByTestId("job-grid-11-state")).toHaveTextContent("Queued");
    // The next read of the job finds it ended: the page saw it queued, then done.
    vi.mocked(jobsApi.getJob).mockResolvedValue(job({ ...queued, run_details: [queued.run_details[0], run(11, { job_node: "backend" })] }));
    stream.send(appEvent({ type: "run.finished", subject_type: "Run", subject_id: 11, payload: { job: 4 } }));
    await waitFor(() => expect(screen.getByTestId("job-grid-11-lines")).toHaveTextContent("Run 11 reads the code."));
  });

  it("a card answered in its tile takes the tile out of Waiting for you, and an ask event reads the job again", async () => {
    installEventSource();
    setUp();
    const ask = {
      ...ASK_DEFAULTS, id: 70, kind: "permission" as const, status: "pending" as const, tool_use_id: "t9", tool_name: "Bash",
      input: { command: "npm test" }, questions: [], answers: [], reply: "", note: "", decided_by: "", decided_at: null,
      expires_at: null, created: "2026-11-30T10:02:00Z",
    };
    // The job's count says the run waits: answering in place must win over it.
    vi.mocked(jobsApi.getJob).mockResolvedValue(job({ state: "running", plan: PROPOSED.slice(0, 1),
      run_details: [run(12, { job_node: "backend", status: "running", finished: null, waiting: 1 })] }));
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, lines: 0, status: "running", run: run(12, {}), asks: [ask] });
    vi.mocked(setupApi.answerAsk).mockResolvedValue({ ...ask, status: "allowed", decided_by: "admin" });
    vi.mocked(setupApi.getRun).mockResolvedValue({ ...run(12, {}), asks: [{ ...ask, status: "allowed", decided_by: "admin" }] } as never);
    renderApp("/projects/jsw/jobs/4");
    const stream = openEventStream();
    const tile = await screen.findByTestId("job-run-12-asks");
    expect(screen.getByTestId("job-grid-12-state")).toHaveTextContent("Waiting for you");
    await userEvent.click(within(tile).getByRole("button", { name: /^Allow/ }));
    await waitFor(() => expect(setupApi.answerAsk).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByTestId("job-grid-12-state")).toHaveTextContent("Running"));
    // The answer's event (its subject the ask, its run in the payload) reads the job again.
    const reads = vi.mocked(jobsApi.getJob).mock.calls.length;
    stream.send(appEvent({ type: "ask.answered", subject_type: "Ask", subject_id: 70, payload: { run: 12, status: "allowed" } }));
    await waitFor(() => expect(vi.mocked(jobsApi.getJob).mock.calls.length).toBeGreaterThan(reads));
    await act(async () => undefined);
  });

  it("shows the report once handed", async () => {
    setUp(false);
    vi.mocked(jobsApi.getJob).mockResolvedValue(job({ state: "done", report_path: "backlog/review-02.md", report_at: "2026-11-30T11:00:00Z", report_text: "# Review 02\n\nTen findings." }));
    renderApp("/projects/jsw/jobs/4");
    expect(await screen.findByTestId("job-report")).toHaveTextContent("Ten findings.");
    expect(screen.getByTestId("job-report-path")).toHaveTextContent("backlog/review-02.md");
  });
});

describe("the Jobs tab", () => {
  it("lists the project's jobs, and New job starts one the app drives", async () => {
    setUp();
    vi.mocked(workspaceApi.getProject).mockResolvedValue({ slug: "jsw", name: "jira-sdlc", repo_path: "/src/jsw", jira_key: "JSW" } as never);
    vi.mocked(workspaceApi.listProjects).mockResolvedValue([{ slug: "jsw" }] as never);
    vi.mocked(jobsApi.listJobs).mockResolvedValue({ jobs: [job({ state: "running" })] });
    vi.mocked(jobsApi.startJob).mockResolvedValue(job({ id: 5, state: "planning" }));
    vi.mocked(jobsApi.getJob).mockResolvedValue(job({ id: 5, state: "planning", run_details: [] }));
    const { router } = renderApp("/projects/jsw/jobs");
    expect(await screen.findByRole("link", { name: "Review 02" })).toHaveAttribute("href", "/projects/jsw/jobs/4");
    expect(screen.getByTestId("jobs-4-state")).toHaveTextContent("Running");
    await userEvent.click(screen.getByRole("button", { name: "New job…" }));
    const dialog = await screen.findByRole("dialog", { name: "New job" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Skill" }), "architecture-review");
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Arguments" }), "--since 2026-11-01");
    await userEvent.click(within(dialog).getByRole("button", { name: "Start the job" }));
    await waitFor(() => expect(jobsApi.startJob).toHaveBeenCalledWith("jsw", { skill: "architecture-review", args: "--since 2026-11-01", title: "", drive: "fresh", team: null }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/projects/jsw/jobs/5"));
  });
});
