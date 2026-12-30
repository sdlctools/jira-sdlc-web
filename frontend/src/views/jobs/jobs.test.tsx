import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import type { JobDetail, JobEnvironment, JobKind, JobKinds, JobRun, PlanNode, SkillCheck } from "../../api/jobs";
import type { RunAsk } from "../../api/setup";
import { expectNoAxeViolations } from "../../test/axe";
import { appEvent, installEventSource, openEventStream } from "../../test/eventSource";
import { renderApp } from "../../test/renderApp";
import { ASK_DEFAULTS, MAIN_ENVIRONMENT, RUN_DEFAULTS, served } from "../../test/runs";
import { TEAMS } from "../../test/profiles";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/jobs", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/jobs")>()),
  listJobs: vi.fn(), startJob: vi.fn(), getJob: vi.fn(), runPlan: vi.fn(), revisePlan: vi.fn(), cancelJob: vi.fn(),
  retryJob: vi.fn(), takeOverJob: vi.fn(), resumeJob: vi.fn(), listJobsIn: vi.fn(), listKinds: vi.fn(), addKind: vi.fn(), editKind: vi.fn(),
  removeKind: vi.fn(), checkSkill: vi.fn(), wipeJobEnvironment: vi.fn(),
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

const run = (id: number, over: Partial<JobRun>): JobRun => served({
  ...RUN_DEFAULTS, id, kind: "agent", status: "done", requested_by: "job", note: "", created: "2026-11-30T10:00:00Z",
  started: "2026-11-30T10:00:00Z", finished: "2026-11-30T10:04:00Z", session_id: `s-${id}`, exit_code: 0, outcome: "",
  marker: "", pr_url: "", cost_usd: 0.4, error: "", waiting: 0, revises: null, revisable: false, issue_key: "",
  checkout_path: "", instance: null, issue_keys: [], landing_review: null, profile: null, model: "sonnet", effort: "high",
  job_node: "backend", role: "reviewer", lost_resume: false, ...over,
});

const job = (over: Partial<JobDetail> = {}): JobDetail => ({
  id: 4, epic: null, project: "jsw", title: "Review 02", skill: "architecture-review", args: "--since 2026-11-01", drive: "fresh",
  type: "skill", kind: { id: 1, name: "architecture-review", title: "Architecture review" }, manager_seat: "manager",
  agent_role: "reviewer", agents: { total: 3, live: 0, done: 0 }, prompt: "",
  state: "plan_ready", team: null, by: "admin", driver: null, session_id: "", created: "2026-11-30T10:00:00Z",
  updated: "2026-11-30T10:00:00Z", finished: null, nodes: 3, runs: 1, live_runs: 0, cost_usd: 1.2, seconds: 300,
  stop_reason: "", paused: null, report: null, plan_proposed: PROPOSED, plan: [], plan_edits: [], plan_notes: [],
  plan_run_by: "", plan_run_at: null, node_runs: [], steps: [], report_path: "", report_at: null, report_text: null,
  stopped_from: "", stop_run: null, error: "", cwd: "", notes_dir: "backlog", can_take_over: false, environment: MAIN_ENVIRONMENT,
  run_details: [run(10, { kind: "manager", job_node: "plan", role: "manager", own_cost_usd: 1.2 })], ...over,
});

const CHECK: SkillCheck = {
  skill: "architecture-review", found: true, where: "user", path: "/home/u/.claude/skills/architecture-review", looked: [],
  name: "architecture-review", description: "Runs a read-only review.", contract: true, invoke: "/architecture-review", problems: [],
};

const KIND: JobKind = {
  id: 1, name: "architecture-review", title: "Architecture review", purpose: "Review the last weeks' work.",
  skill: "architecture-review", manager_seat: "manager", agent_role: "reviewer",
  defaults: { team: { id: 8, name: "beta" }, drive: "continue", args: "--since 2026-11-01", environment: "worktree" }, by: "admin",
  created: "2026-11-30T09:00:00Z", updated: "2026-11-30T09:00:00Z", jobs: 2, check: CHECK,
};

const KINDS: JobKinds = {
  kinds: [KIND], seats: ["assigner", "executor", "reviewer", "qa", "manager"], agent_roles: ["reviewer", "executor", "assigner", "qa"],
  drives: ["fresh", "continue"], environments: ["main", "worktree", "instance"], tools: ["shell", "web", "write"],
  contract: { key: "jsw-job", version: "1" },
};

const setUp = (staff = true) => {
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "admin" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });
  vi.mocked(teamsApi.getTeams).mockResolvedValue(TEAMS);
  vi.mocked(jobsApi.listKinds).mockResolvedValue(KINDS);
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

  it("a terminal job's plan is run here: the conversation that proposed it can't (JSW-100)", async () => {
    setUp();
    vi.mocked(jobsApi.getJob).mockResolvedValue(job({ drive: "terminal", driver: "lead-9" }));
    vi.mocked(jobsApi.runPlan).mockResolvedValue(job({ drive: "terminal", driver: "lead-9", state: "running" }));
    renderApp("/projects/jsw/jobs/4");
    const card = await screen.findByRole("group", { name: "The plan waits for you" });
    expect(card).toHaveTextContent("Proposed in its terminal conversation (lead-9), which can't run or revise its own plan");
    expect(screen.getByTestId("job-terminal")).toHaveTextContent("lead-9");
    await userEvent.click(within(card).getByRole("button", { name: "Run" }));
    await waitFor(() => expect(jobsApi.runPlan).toHaveBeenCalledWith(4, []));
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

  it("a paused job offers Resume now (JSW-65)", async () => {
    setUp();
    const paused = job({ state: "running", plan: PROPOSED.slice(0, 2), paused: { window: "five_hour", resumes_at: "2026-12-01T00:50:00Z" },
      run_details: [] });
    vi.mocked(jobsApi.getJob).mockResolvedValue(paused);
    vi.mocked(jobsApi.resumeJob).mockResolvedValue(job({ state: "running", plan: PROPOSED.slice(0, 2), paused: null, run_details: [] }));
    renderApp("/projects/jsw/jobs/4");
    const alert = await screen.findByTestId("job-paused");
    expect(alert).toHaveTextContent("Paused: the 5-hour usage window.");
    await userEvent.click(within(alert).getByRole("button", { name: "Resume now" }));
    await waitFor(() => expect(jobsApi.resumeJob).toHaveBeenCalledWith(4));
    expect(await screen.findByText("Job 4 resumes now.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByTestId("job-paused")).toBeNull());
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

  describe("a run that waits on an ask (JSW-66)", () => {
    const pendingAsk = (id: number, over: Partial<RunAsk>): RunAsk => ({
      ...ASK_DEFAULTS, id, kind: "permission", status: "pending", tool_use_id: `t${id}`, tool_name: "Bash", input: {}, questions: [],
      answers: [], reply: "", note: "", decided_by: "", decided_at: null, expires_at: null, created: "2026-11-30T10:02:00Z", ...over,
    });
    const question = pendingAsk(71, { kind: "question", tool_name: "AskUserQuestion",
      questions: [{ id: "q1", header: "Scope", question: "Review the plugin too?", multi: false, options: [{ label: "Yes", description: "" }, { label: "No", description: "" }] }] });
    const permission = pendingAsk(72, { input: { command: "yarn test:run", description: "Run the frontend's tests" } });
    const waitingJob = (waiting: number) => job({
      state: "running", plan: PROPOSED.slice(0, 2),
      node_runs: [{ ...PROPOSED[0], runs: [11], run: 11, status: "running", outcome: "", cost_usd: null, seconds: null },
                  { ...PROPOSED[1], runs: [12], run: 12, status: "running", outcome: "", cost_usd: null, seconds: null }],
      run_details: [run(11, { job_node: "backend", status: "running", finished: null }),
                    run(12, { job_node: "frontend", status: "running", finished: null, waiting })],
    });

    it("marks its plan row and its tile, with the ask's first line, a link to its cards, and the header's count", async () => {
      setUp();
      vi.mocked(jobsApi.getJob).mockResolvedValue(waitingJob(2));
      vi.mocked(setupApi.getRunStream).mockImplementation((_slug, id) => Promise.resolve({
        entries: [], offset: 0, lines: 0, status: "running", run: run(id, {}), asks: id === 12 ? [question, permission] : [],
      }));
      renderApp("/projects/jsw/jobs/4");
      const row = await screen.findByTestId("job-nodes-row-frontend");
      expect(screen.getByTestId("job-runs-waiting")).toHaveTextContent("1 run waits on an ask");
      expect(row).toHaveAttribute("data-attention", "true");
      expect(screen.getByTestId("job-nodes-row-backend")).not.toHaveAttribute("data-attention");
      expect(within(row).getByRole("img", { name: "Waits on an ask" })).toBeInTheDocument();
      expect(screen.getByTestId("job-node-frontend-state")).toHaveTextContent("Waiting for you");
      expect(screen.getByTestId("job-node-backend-state")).toHaveTextContent("Running");
      // The first ask's line, and how many more.
      await waitFor(() => expect(screen.getByTestId("job-node-frontend-ask-line")).toHaveTextContent("Review the plugin too? +1 more"));
      // Its tile: the same mark, the same line.
      const tile = screen.getByTestId("job-grid-12");
      expect(tile).toHaveAttribute("data-attention", "true");
      expect(screen.getByTestId("job-grid-12-attention-line")).toHaveTextContent("Review the plugin too? +1 more");
      expect(screen.getByTestId("job-grid-11")).not.toHaveAttribute("data-attention");
      // The link leads to the tile's cards and moves the focus there.
      const link = within(row).getByRole("link", { name: "Answer Frontend's ask" });
      expect(link).toHaveAttribute("href", "#job-run-12-asks-region");
      await userEvent.click(link);
      const region = screen.getByTestId("job-grid-12-cards");
      expect(region).toHaveAttribute("id", "job-run-12-asks-region");
      expect(region).toHaveFocus();
      expect(within(region).getByTestId("job-run-12-asks-71")).toBeInTheDocument();
      await expectNoAxeViolations(screen.getByTestId("job-nodes"));
    });

    it("says a permission by its tool and description; before the run's log is read, the job's count marks it", async () => {
      setUp();
      vi.mocked(jobsApi.getJob).mockResolvedValue(waitingJob(1));
      let release: (asks: RunAsk[]) => void = () => undefined;
      vi.mocked(setupApi.getRunStream).mockImplementation((_slug, id) => (id === 12
        ? new Promise((resolve) => { release = (asks) => resolve({ entries: [], offset: 0, lines: 0, status: "running", run: run(id, {}), asks }); })
        : Promise.resolve({ entries: [], offset: 0, lines: 0, status: "running", run: run(id, {}), asks: [] })));
      renderApp("/projects/jsw/jobs/4");
      // Not read yet: marked from the job's count, no line yet.
      expect(await screen.findByTestId("job-runs-waiting")).toHaveTextContent("1 run waits on an ask");
      expect(screen.getByTestId("job-nodes-row-frontend")).toHaveAttribute("data-attention", "true");
      expect(screen.queryByTestId("job-node-frontend-ask-line")).toBeNull();
      await act(async () => release([permission]));
      await waitFor(() => expect(screen.getByTestId("job-node-frontend-ask-line")).toHaveTextContent("Bash: Run the frontend's tests"));
    });

    it("the header counts the waiting runs beside a live job's Cancel (JSW-66 with JSW-67's isJobLive)", async () => {
      setUp();
      vi.mocked(jobsApi.getJob).mockResolvedValue(waitingJob(1));
      vi.mocked(setupApi.getRunStream).mockImplementation((_slug, id) => Promise.resolve({
        entries: [], offset: 0, lines: 0, status: "running", run: run(id, {}), asks: id === 12 ? [permission] : [],
      }));
      renderApp("/projects/jsw/jobs/4");
      expect(await screen.findByTestId("job-runs-waiting")).toHaveTextContent("1 run waits on an ask");
      expect(screen.getByTestId("job-cancel")).toBeInTheDocument();
    });

    it("takes the mark away once the ask is answered", async () => {
      setUp();
      vi.mocked(jobsApi.getJob).mockResolvedValue(waitingJob(1));
      vi.mocked(setupApi.getRunStream).mockImplementation((_slug, id) => Promise.resolve({
        entries: [], offset: 0, lines: 0, status: "running", run: run(id, {}), asks: id === 12 ? [permission] : [],
      }));
      vi.mocked(setupApi.answerAsk).mockResolvedValue({ ...permission, status: "allowed", decided_by: "human:admin" });
      renderApp("/projects/jsw/jobs/4");
      const cards = await screen.findByTestId("job-run-12-asks");
      expect(screen.getByTestId("job-nodes-row-frontend")).toHaveAttribute("data-attention", "true");
      await userEvent.click(within(cards).getByRole("button", { name: /^Allow/ }));
      await waitFor(() => expect(screen.getByTestId("job-nodes-row-frontend")).not.toHaveAttribute("data-attention"));
      expect(screen.queryByTestId("job-runs-waiting")).toBeNull();
      expect(screen.queryByTestId("job-node-frontend-ask")).toBeNull();
      expect(screen.getByTestId("job-grid-12")).not.toHaveAttribute("data-attention");
      expect(screen.getByTestId("job-node-frontend-state")).toHaveTextContent("Running");
    });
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
  it("lists the project's jobs, and New job starts one from a kind, its defaults filled in", async () => {
    setUp();
    vi.mocked(workspaceApi.getProject).mockResolvedValue({ slug: "jsw", name: "jira-sdlc", repo_path: "/src/jsw", jira_key: "JSW" } as never);
    vi.mocked(workspaceApi.listProjects).mockResolvedValue([{ slug: "jsw" }] as never);
    vi.mocked(jobsApi.listJobs).mockResolvedValue({ jobs: [job({ state: "running" })] });
    vi.mocked(jobsApi.startJob).mockResolvedValue(job({ id: 5, state: "planning" }));
    vi.mocked(jobsApi.getJob).mockResolvedValue(job({ id: 5, state: "planning", run_details: [] }));
    const { router } = renderApp("/projects/jsw/jobs");
    expect(await screen.findByRole("link", { name: "Review 02" })).toHaveAttribute("href", "/projects/jsw/jobs/4");
    expect(screen.getByTestId("jobs-4-state")).toHaveTextContent("Running");
    expect(screen.getByRole("cell", { name: "Architecture review" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "New job…" }));
    const dialog = await screen.findByRole("dialog", { name: "New job" });
    expect(within(dialog).queryByRole("textbox", { name: "Skill" })).not.toBeInTheDocument();  // the free-text field went
    expect(within(dialog).queryByRole("combobox", { name: "Project" })).not.toBeInTheDocument();  // this project's
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Kind" }));
    await userEvent.click(await screen.findByRole("option", { name: "Architecture review" }));
    expect(within(dialog).getByRole("textbox", { name: "Arguments" })).toHaveValue("--since 2026-11-01");
    await userEvent.click(within(dialog).getByRole("button", { name: "Start the job" }));
    await waitFor(() => expect(jobsApi.startJob).toHaveBeenCalledWith("jsw", { kind: 1, args: "--since 2026-11-01", title: "", drive: "continue", team: 8, environment: "worktree", tools: [] }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/projects/jsw/jobs/5"));
  });
});

describe("the Jobs section", () => {
  it("groups every project's jobs by state, and New job picks the project, then a prompt", async () => {
    setUp();
    vi.mocked(workspaceApi.listProjects).mockResolvedValue([{ slug: "jsw", name: "jira-sdlc" }, { slug: "web", name: "web" }] as never);
    vi.mocked(jobsApi.listJobsIn).mockResolvedValue({ jobs: [
      { ...job({ id: 4, state: "running", agents: { total: 9, live: 3, done: 2 } }), project_name: "jira-sdlc" },
      { ...job({ id: 6, state: "plan_ready", title: "Audit" }), project_name: "jira-sdlc" },
      { ...job({ id: 7, state: "stopped", title: "Spike", type: "prompt", kind: null, skill: "" }), project_name: "web" },
    ] });
    vi.mocked(jobsApi.startJob).mockResolvedValue(job({ id: 8, project: "web", state: "planning" }));
    vi.mocked(jobsApi.getJob).mockResolvedValue(job({ id: 8, project: "web", state: "planning", run_details: [] }));
    const { router } = renderApp("/jobs");
    await waitFor(() => expect(router.state.location.pathname).toBe("/jobs/list"));
    expect(await screen.findByRole("heading", { level: 2, name: "Active (1)" })).toBeInTheDocument();
    expect(screen.getByTestId("jobs-all-active-4-state")).toHaveTextContent("Running 3 of 9 agents");
    expect(screen.queryByTestId("jobs-all-active-4-state-resume-now")).toBeNull();  // not paused: nothing to resume
    expect(within(screen.getByTestId("jobs-all-waiting")).getByRole("link", { name: "Audit" })).toHaveAttribute("href", "/projects/jsw/jobs/6");
    expect(within(screen.getByTestId("jobs-all-failed")).getByText("Prompt")).toBeInTheDocument();
    expect(jobsApi.listJobsIn).toHaveBeenCalledWith([]);
    await expectNoAxeViolations(screen.getByTestId("jobs-all-active"));
    await userEvent.click(screen.getByRole("button", { name: "New job…" }));
    const dialog = await screen.findByRole("dialog", { name: "New job" });
    const start = within(dialog).getByRole("button", { name: "Start the job" });
    expect(start).toBeDisabled();
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Project" }));
    await userEvent.click(await screen.findByRole("option", { name: "web" }));
    await userEvent.click(within(dialog).getByRole("radio", { name: "A prompt" }));
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Prompt" }), "Find why the sync stalls.");
    await userEvent.click(start);
    await waitFor(() => expect(jobsApi.startJob).toHaveBeenCalledWith("web", { prompt: "Find why the sync stalls.", title: "", drive: "fresh", team: null, environment: "main" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/projects/web/jobs/8"));
  });

  it("shows each kind's card, adds a kind after checking its skill, and removes one", async () => {
    setUp();
    vi.mocked(jobsApi.checkSkill).mockResolvedValue({ ...CHECK, skill: "audit", name: "audit", contract: false, invoke: "/audit", path: "/home/u/.claude/skills/audit" });
    vi.mocked(jobsApi.addKind).mockResolvedValue({ ...KIND, id: 2, name: "audit" });
    vi.mocked(jobsApi.removeKind).mockResolvedValue(undefined);
    renderApp("/jobs/kinds");
    const card = await screen.findByRole("region", { name: "Architecture review" });
    expect(within(card).getByText("Review the last weeks' work.")).toBeInTheDocument();
    expect(within(card).getByText("/architecture-review")).toBeInTheDocument();
    expect(within(card).getByText("Declares the jsw job contract.")).toBeInTheDocument();
    expect(within(card).getByText("manager: Manager · agents: Reviewer")).toBeInTheDocument();
    await expectNoAxeViolations(card);
    await userEvent.click(screen.getByRole("button", { name: "Add kind…" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a job kind" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Skill" }), "audit");
    await userEvent.click(within(dialog).getByRole("button", { name: "Check" }));
    expect(await within(dialog).findByTestId("kinds-dialog-checked")).toHaveTextContent("Doesn't declare the jsw job contract");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add it" }));
    await waitFor(() => expect(jobsApi.addKind).toHaveBeenCalledWith({
      skill: "audit", name: undefined, title: undefined, purpose: undefined, manager_seat: "manager", agent_role: "reviewer",
      team: null, drive: "fresh", args: "", environment: "main" }));
    await userEvent.click(within(card).getByRole("button", { name: "Remove architecture-review" }));
    const confirm = await screen.findByRole("dialog", { name: "Remove architecture-review?" });
    expect(confirm).toHaveTextContent("Its 2 job(s) stay readable");
    await userEvent.click(within(confirm).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(jobsApi.removeKind).toHaveBeenCalledWith(1));
  });

  it("a kind whose skill went missing says so on its card and in New job", async () => {
    setUp();
    vi.mocked(jobsApi.listKinds).mockResolvedValue({ ...KINDS, kinds: [{ ...KIND, check: { ...CHECK, found: false, problems: ["no SKILL.md at /gone"] } }] });
    renderApp("/jobs/kinds");
    expect(await screen.findByTestId("kinds-architecture-review-missing")).toHaveTextContent("no SKILL.md at /gone");
  });
});

describe("a paused job's row (JSW-65)", () => {
  it("offers Resume now where paused shows", async () => {
    setUp();
    vi.mocked(jobsApi.listJobsIn).mockResolvedValue({ jobs: [
      { ...job({ id: 5, state: "running", paused: { window: "five_hour", resumes_at: "2026-12-01T00:50:00Z" } }), project_name: "jira-sdlc" },
    ] });
    vi.mocked(jobsApi.resumeJob).mockResolvedValue(job({ id: 5, state: "running" }));
    renderApp("/jobs/list");
    const state = await screen.findByTestId("jobs-all-active-5-state");
    expect(state).toHaveTextContent("Paused, resumes at");
    await userEvent.click(screen.getByTestId("jobs-all-active-5-state-resume-now"));
    await waitFor(() => expect(jobsApi.resumeJob).toHaveBeenCalledWith(5));
    expect(await screen.findByText("Job 5 resumes now.")).toBeInTheDocument();
  });
});

describe("a prompt job's page", () => {
  it("shows its instruction in full in the skill's place", async () => {
    setUp(false);
    vi.mocked(jobsApi.getJob).mockResolvedValue(job({ type: "prompt", kind: null, skill: "", args: "", prompt: "Find why the sync stalls.\nRead the logs." }));
    renderApp("/projects/jsw/jobs/4");
    expect(await screen.findByTestId("job-prompt")).toHaveTextContent("Find why the sync stalls. Read the logs.");
    expect(screen.getByText("A prompt job: its instruction is below.")).toBeInTheDocument();
  });
});

describe("a job's environment (JSW-101)", () => {
  const INSTANCE: JobEnvironment = {
    kind: "instance", tools: ["shell", "write"], path: "/data/job-envs/jsw/job-4", branch: "job/4", state: "released", error: "",
    instance: { id: 31, n: 7, state: "stopped", urls: { frontend: "http://localhost:8797" } },
    op: { id: 90, action: "stop", status: "done", requested_by: "job", prior_state: "ready", created: "2026-11-30T11:00:00Z",
      started: "2026-11-30T11:00:01Z", finished: "2026-11-30T11:00:05Z", exit_code: 0, failed_step: "", error: "", urls: {}, left: null, has_log: false },
    can_wipe: true,
  };

  it("New job fills in the kind's environment; the extended boxes are offered only in a dedicated one and sent only there", async () => {
    setUp();
    vi.mocked(workspaceApi.getProject).mockResolvedValue({ slug: "jsw", name: "jira-sdlc", repo_path: "/src/jsw", jira_key: "JSW" } as never);
    vi.mocked(jobsApi.listJobs).mockResolvedValue({ jobs: [] });
    vi.mocked(jobsApi.startJob).mockResolvedValue(job({ id: 5, state: "planning" }));
    vi.mocked(jobsApi.getJob).mockResolvedValue(job({ id: 5, state: "planning", run_details: [] }));
    renderApp("/projects/jsw/jobs");
    await userEvent.click(await screen.findByRole("button", { name: "New job…" }));
    const dialog = await screen.findByRole("dialog", { name: "New job" });
    const shell = () => within(dialog).getByRole("checkbox", { name: "Read-only shell" });
    // Before a kind: the main checkout, the extended boxes disabled; every run's own boxes ticked and disabled.
    expect(within(dialog).getByRole("combobox", { name: "Environment" })).toHaveTextContent("The main checkout (notes only)");
    expect(shell()).toBeDisabled();
    expect(within(dialog).getByRole("checkbox", { name: "Read · always" })).toBeChecked();
    expect(within(dialog).getByRole("checkbox", { name: "Read · always" })).toBeDisabled();
    expect(within(dialog).getByRole("checkbox", { name: "jsw · always" })).toBeChecked();
    expect(within(dialog).getByText(/The manager stays read-only/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Kind" }));
    await userEvent.click(await screen.findByRole("option", { name: "Architecture review" }));
    // The kind's default: a worktree; the boxes are offered, unticked.
    expect(within(dialog).getByRole("combobox", { name: "Environment" })).toHaveTextContent("A worktree of its own");
    expect(shell()).toBeEnabled();
    expect(shell()).not.toBeChecked();
    await userEvent.click(shell());
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "Writing (Write, Edit, full Bash)" }));
    // Back to the main checkout clears them.
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Environment" }));
    await userEvent.click(await screen.findByRole("option", { name: "The main checkout (notes only)" }));
    expect(shell()).toBeDisabled();
    expect(shell()).not.toBeChecked();
    // An instance, the web ticked.
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Environment" }));
    await userEvent.click(await screen.findByRole("option", { name: "A worktree and an instance" }));
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "The web (WebFetch, WebSearch)" }));
    await expectNoAxeViolations(within(dialog).getByTestId("jobs-new-permissions"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Start the job" }));
    await waitFor(() => expect(jobsApi.startJob).toHaveBeenCalledWith("jsw", {
      kind: 1, args: "--since 2026-11-01", title: "", drive: "continue", team: 8, environment: "instance", tools: ["web"] }));
  });

  it("a kind's card shows its default environment, and Edit sends the one picked", async () => {
    setUp();
    vi.mocked(jobsApi.editKind).mockResolvedValue({ ...KIND, defaults: { ...KIND.defaults, environment: "instance" } });
    renderApp("/jobs/kinds");
    const card = await screen.findByRole("region", { name: "Architecture review" });
    expect(screen.getByTestId("kinds-architecture-review-card-environment")).toHaveTextContent("A worktree of its own");
    await userEvent.click(within(card).getByRole("button", { name: "Edit architecture-review" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit architecture-review" });
    expect(within(dialog).getByRole("combobox", { name: "Environment" })).toHaveTextContent("A worktree of its own");
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Environment" }));
    await userEvent.click(await screen.findByRole("option", { name: "A worktree and an instance" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(jobsApi.editKind).toHaveBeenCalledWith(1, expect.objectContaining({ environment: "instance" })));
  });

  it("the job page shows the environment, and Wipe calls the endpoint once confirmed", async () => {
    setUp();
    const ended = job({ state: "done", environment: INSTANCE });
    vi.mocked(jobsApi.getJob).mockResolvedValue(ended);
    vi.mocked(jobsApi.wipeJobEnvironment).mockResolvedValue(job({ state: "done", environment: { ...INSTANCE, state: "wiped", can_wipe: false,
      op: { ...INSTANCE.op!, id: 91, action: "wipe", status: "queued" } } }));
    renderApp("/projects/jsw/jobs/4");
    const section = await screen.findByRole("region", { name: "Environment" });
    expect(screen.getByTestId("job-environment-state")).toHaveTextContent("Released");
    expect(screen.getByTestId("job-environment-facts-path")).toHaveTextContent("/data/job-envs/jsw/job-4");
    expect(screen.getByTestId("job-environment-facts-path")).toHaveAttribute("dir", "ltr");
    expect(screen.getByTestId("job-environment-facts-branch")).toHaveTextContent("job/4");
    expect(screen.getByTestId("job-environment-facts-instance")).toHaveTextContent("N 7 · Stopped");
    expect(within(section).getByRole("link", { name: "http://localhost:8797" })).toHaveAttribute("href", "http://localhost:8797");
    expect(screen.getByTestId("job-environment-facts-op")).toHaveTextContent("Stop: done");
    expect(screen.getByTestId("job-environment-facts-tools")).toHaveTextContent("Read-only shell, Writing (Write, Edit, full Bash)");
    await expectNoAxeViolations(section);
    await userEvent.click(within(section).getByRole("button", { name: "Wipe the environment" }));
    const confirm = await screen.findByRole("dialog", { name: "Wipe job 4's environment?" });
    expect(confirm).toHaveTextContent("This tears the instance down and removes the worktree and its branch job/4. The plugin's repos.sh remove-check runs first");
    expect(jobsApi.wipeJobEnvironment).not.toHaveBeenCalled();
    await userEvent.click(within(confirm).getByRole("button", { name: "Wipe the environment" }));
    await waitFor(() => expect(jobsApi.wipeJobEnvironment).toHaveBeenCalledWith(4));
    expect(await screen.findByText("Job 4's environment is being wiped.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("job-environment-state")).toHaveTextContent("Wiped"));
    expect(screen.getByTestId("job-environment-wipe")).toBeDisabled();
  });

  it("Wipe is disabled while the job can't be wiped", async () => {
    setUp();
    vi.mocked(jobsApi.getJob).mockResolvedValue(job({ state: "running", environment: { ...INSTANCE, state: "ready", can_wipe: false } }));
    renderApp("/projects/jsw/jobs/4");
    expect(await screen.findByTestId("job-environment-wipe")).toBeDisabled();
    expect(screen.getByTestId("job-environment-state")).toHaveTextContent("Ready");
  });

  it("a refused Wipe shows the server's reason", async () => {
    setUp();
    vi.mocked(jobsApi.getJob).mockResolvedValue(job({ state: "done", environment: { ...INSTANCE, kind: "worktree", instance: null } }));
    vi.mocked(jobsApi.wipeJobEnvironment).mockRejectedValue(new ApiError(409, "409", { error: "job 4 is still running" }));
    renderApp("/projects/jsw/jobs/4");
    await userEvent.click(await screen.findByTestId("job-environment-wipe"));
    const confirm = await screen.findByRole("dialog", { name: "Wipe job 4's environment?" });
    expect(confirm).not.toHaveTextContent("the instance is torn down");
    await userEvent.click(within(confirm).getByRole("button", { name: "Wipe the environment" }));
    expect(await screen.findByText("job 4 is still running")).toBeInTheDocument();
  });

  it("the main checkout says it is notes-only, with no Wipe", async () => {
    setUp();
    vi.mocked(jobsApi.getJob).mockResolvedValue(job());
    renderApp("/projects/jsw/jobs/4");
    expect(await screen.findByTestId("job-environment-main")).toHaveTextContent("Main checkout, notes-only.");
    expect(screen.queryByTestId("job-environment-wipe")).toBeNull();
  });

  it("a report handed as text through jsw is shown, at the job's own path", async () => {
    setUp(false);
    vi.mocked(jobsApi.getJob).mockResolvedValue(job({ state: "done", report: "jobs/4/report.md", report_path: "", report_at: "2026-11-30T11:00:00Z", report_text: "# Review 02\n\nHanded as text." }));
    renderApp("/projects/jsw/jobs/4");
    expect(await screen.findByTestId("job-report")).toHaveTextContent("Handed as text.");
    expect(screen.getByTestId("job-report-path")).toHaveTextContent("jobs/4/report.md");
  });
});
