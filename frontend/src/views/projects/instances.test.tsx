import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import i18n from "../../i18n";
import type { Instance, InstanceOp, Instances, KeptInstanceSummary, KeptState, Landing, MergeCheck, Project } from "../../api/types";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  requestExecutorRun: vi.fn(),
  requestAssignerRun: vi.fn(),
  getRunStream: vi.fn(),
  cancelRun: vi.fn(),
  reviseRun: vi.fn(),
  answerAsk: vi.fn(),
}));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getProject: vi.fn(),
  listProjects: vi.fn(),
  getInstances: vi.fn(),
  getInstance: vi.fn(),
  refreshInstances: vi.fn(),
  requestInstanceOp: vi.fn(),
  getInstanceOpLog: vi.fn(),
  getMergeCheck: vi.fn(),
  requestLanding: vi.fn(),
  cancelLanding: vi.fn(),
  refreshConflicts: vi.fn(),
  requestResolution: vi.fn(),
}));
vi.mock("../../api/profiles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/profiles")>()),
  getProfiles: vi.fn(),
}));
vi.mock("../../api/qa", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/qa")>()),
  getQaEvidence: vi.fn(),
  getQaText: vi.fn(),
}));
vi.mock("../../api/review", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/review")>()),
  getIssueReview: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as profilesApi from "../../api/profiles";
import * as qaApi from "../../api/qa";
import * as reviewApi from "../../api/review";
import * as setupApi from "../../api/setup";
import type { RunAsk, SetupRun } from "../../api/setup";
import * as workspace from "../../api/workspace";
import { baseRow, grant, mergeConflicts, NO_MERGE, resolution } from "../../test/mergeConflicts";
import { PROFILES } from "../../test/profiles";
import { appEvent, installEventSource, openEventStream, openStreams, setTabHidden } from "../../test/eventSource";
import { LIVE_POLL_MS } from "../shared/pollPeriods";
import { REFRESH_NOTE } from "./landingState";
import { ASK_DEFAULTS, RUN_DEFAULTS, served } from "../../test/runs";

const PROJECT = {
  id: 1, slug: "cta", name: "Chess trainer", repo_path: "/p/cta", jira_key: "CTA", jira_url: "", statuses: [], kind: "single",
  members: [], remote: "", default_base_branch: "development", production_branch: "main", current_branch: "development",
  tip_sha: "", commit_count: 1, collects_conversations: false, imported_at: null, synced_at: null, jira_synced_at: null,
  jira_full_synced_at: null, conversations_synced_at: null,
  counts: { commits: 1, issues: 0, conversations: null, branches: 1, worktrees: 3 },
} as unknown as Project;

const instance = (over: Partial<Instance>): Instance => ({
  id: 1, kind: "issue", worktree_path: "/w/worktree-CTA-1", branch: "feature/CTA-1-a", issue_key: "CTA-1", n: 47,
  state: "running", owner: "/w/worktree-CTA-1", home: "/h/.local/state/cta/i47", status_exit: 0,
  status_text: "web  running on http://127.0.0.1:20460/", conflicts: [], urls: {}, checked_at: "2026-11-26T08:00:00Z",
  last_op: null, refusals: { start: "", stop: "", teardown: "", wipe: "" }, last_run: null, last_review: null, issue: null,
  last_landing: null, landing_refusal: "the reviewer hasn't run in this worktree", behind: [], machine: null, created: "2026-11-26T07:00:00Z",
  retired_at: null, retired_by: "", ops: null, read_only: "", merge: NO_MERGE, ...over,
});

const executorRun = (over: Partial<SetupRun>): SetupRun => served({
  id: 8, kind: "executor", status: "done", requested_by: "s", note: "", created: "2026-11-26T08:00:00Z",
  started: "2026-11-26T08:00:05Z", finished: "2026-11-26T08:20:00Z", session_id: "5e1d", exit_code: 0, outcome: "", marker: "",
  pr_url: "", cost_usd: 1.2, error: "", waiting: 0, revises: null, revisable: false, issue_key: "CTA-1",
  checkout_path: "/w/worktree-CTA-1", instance: 1, issue_keys: [], landing_review: null, profile: null, model: "", effort: "", ...RUN_DEFAULTS, ...over,
});

const op = (over: Partial<InstanceOp>): InstanceOp => ({
  id: 7, action: "start", status: "done", requested_by: "s", prior_state: "absent", created: "2026-11-26T08:00:00Z",
  started: "2026-11-26T08:00:05Z", finished: "2026-11-26T08:01:00Z", exit_code: 0, failed_step: "", error: "", urls: {},
  left: [], has_log: true, ...over,
});

/** A kept row as the list sends it (JSW-26): its own fields and what its wipe left. */
const summary = (i: Instance, left: string[] | null): KeptInstanceSummary => ({
  id: i.id, kind: i.kind, worktree_path: i.worktree_path, branch: i.branch, issue_key: i.issue_key, n: i.n, home: i.home,
  created: i.created, retired_at: i.retired_at, retired_by: i.retired_by, state: i.state as KeptState, left,
});

const INSTANCES: Instances = {
  has_stack: true,
  synced_at: "2026-11-26T08:00:00Z",
  requested_at: null,
  refreshing: false,
  resource_clashes: [],
  assigner: null,
  reviewable: [],
  kept: [],
  instances: [
    instance({}),
    instance({ id: 2, issue_key: "CTA-271", worktree_path: "/w/worktree-CTA-271", branch: "feature/CTA-271-library", n: 12, state: "no_stack", status_exit: null, status_text: "", owner: "" }),
    instance({ id: 3, issue_key: "CTA-9", worktree_path: "/w/worktree-CTA-9", branch: "feature/CTA-9-x", n: null, state: "absent", status_exit: null, owner: "", home: "" }),
  ],
};

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

const setUp = (staff: boolean, data: Instances = INSTANCES) => {
  signIn(staff);
  vi.mocked(workspace.getProject).mockResolvedValue(PROJECT);
  vi.mocked(workspace.listProjects).mockResolvedValue([PROJECT]);
  vi.mocked(workspace.getInstances).mockResolvedValue(data);
  vi.mocked(profilesApi.getProfiles).mockResolvedValue({ profiles: PROFILES });
};

// The module mocks keep their calls across tests unless cleared.
beforeEach(() => vi.clearAllMocks());
afterEach(() => vi.useRealTimers());

describe("the Instances tab", () => {
  it("lists each issue worktree's instance with its N, state and conflicts, and opens one to its report", async () => {
    setUp(false);
    renderApp("/projects/cta/instances");
    const tab = await screen.findByTestId("instances");
    expect(screen.getByRole("tab", { name: "Instances", selected: true })).toBeInTheDocument();
    expect(within(tab).getByRole("heading", { name: "Instances" })).toBeInTheDocument();
    expect(screen.queryByTestId("instances-refresh")).not.toBeInTheDocument(); // read only without staff
    // Signed out, the stack's actions show disabled, with a sign-in that names this page's address (JSW-25).
    expect(screen.getByTestId("instance-CTA-1-start")).toBeDisabled(); // its row is closed: not by role
    expect(screen.getByTestId("instance-CTA-1-sign-in-hint-sign-in")).toHaveTextContent("Sign in to start, stop, tear down or wipe.");
    expect(screen.getByTestId("instance-CTA-1-sign-in-hint-sign-in")).toHaveAttribute("href", "/login?next=%2Fprojects%2Fcta%2Finstances");
    expect(screen.getByTestId("instance-CTA-1-sign-in-hint-host")).toHaveTextContent(window.location.host);

    const one = screen.getByTestId("instance-CTA-1");
    expect(one).toHaveTextContent("47");
    expect(within(one).getByTestId("instance-CTA-1-state")).toHaveTextContent("Running");
    expect(screen.getByTestId("instance-CTA-271-state")).toHaveTextContent("No stack");
    // A worktree holding no N has none shown (JSW-31, JSW-133): never the key's hash, which another issue can share.
    expect(screen.getByTestId("instance-CTA-9")).toHaveTextContent("No instance yet");

    await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
    expect(await screen.findByTestId("instance-CTA-1-report")).toHaveTextContent("running on http://127.0.0.1:20460/");
    expect(screen.getByText("./stack status (exit 0)")).toBeInTheDocument();
    expect(screen.getByTestId("instance-CTA-1-facts-urls")).toHaveTextContent("shown once the app starts it");

    await userEvent.click(screen.getByTestId("instance-CTA-271-summary"));
    expect(await screen.findByTestId("instance-CTA-271-explain")).toHaveTextContent("its branch predates the project's stack");

    await userEvent.click(screen.getByTestId("instance-CTA-9-summary"));
    expect(await screen.findByTestId("instance-CTA-9-explain")).toHaveTextContent("This worktree has no instance yet. Start has ./stack give it the lowest free N");
    await expectNoAxeViolations(tab);
  });

  it("shows a job's environment as its job's: a link to the job, and no issue run or merge panel (JSW-101)", async () => {
    const job = instance({ id: 9, kind: "job", issue_key: "", worktree_path: "/e/cta/job-12", branch: "job/12", n: 30,
                           job: { id: 12, title: "Pen test", state: "done" } });
    setUp(true, { ...INSTANCES, instances: [job] });
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByTestId("instance-9-summary"));
    const line = await screen.findByTestId("instance-9-job");
    expect(line).toHaveTextContent("A job's environment: Pen test. Its runs are its job's: open the job.");
    expect(within(line).getByRole("link")).toHaveAttribute("href", "/projects/cta/jobs/12");
    expect(screen.queryByTestId("instance-9-run")).not.toBeInTheDocument();
    expect(screen.queryByTestId("instance-9-merge")).not.toBeInTheDocument();
  });

  it("says when the project has no stack and when there is nothing to list", async () => {
    setUp(false, { ...INSTANCES, has_stack: false, synced_at: null, instances: [] });
    renderApp("/projects/cta/instances");
    expect(await screen.findByTestId("instances-no-stack")).toHaveTextContent("has no ./stack yet");
    expect(screen.getByTestId("instances-empty")).toHaveTextContent("No issue worktrees.");
    expect(screen.getByTestId("instances-read")).toHaveTextContent("Not read yet.");
  });

  it("lets staff ask for a read now, and follows it until it is done", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    setUp(true);
    vi.mocked(workspace.refreshInstances).mockResolvedValue({ ...INSTANCES, refreshing: true });
    renderApp("/projects/cta/instances");
    const button = await screen.findByRole("button", { name: "Read them now" });
    await userEvent.click(button);
    expect(workspace.refreshInstances).toHaveBeenCalledWith("cta");
    expect(await screen.findByTestId("instances-refreshing")).toHaveTextContent("Reading…");
    expect(button).toBeDisabled();

    vi.mocked(workspace.getInstances).mockResolvedValue({ ...INSTANCES, synced_at: "2026-11-26T09:00:00Z" });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    await waitFor(() => expect(screen.queryByTestId("instances-refreshing")).not.toBeInTheDocument());
    expect(button).toBeEnabled();
  });

  it("doesn't poll while the event stream is up: the project's events make it read again (JSW-42)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installEventSource();
    const running = instance({ last_op: op({ status: "running", finished: null }) });
    setUp(true, { ...INSTANCES, instances: [running] });
    renderApp("/projects/cta/instances");
    await screen.findByTestId("instance-CTA-1-summary");
    const stream = openEventStream();
    const reads = vi.mocked(workspace.getInstances).mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS * 10);  // an op is going, yet nothing is asked
    });
    expect(workspace.getInstances).toHaveBeenCalledTimes(reads);
    // Another project's event, and a family the tab doesn't show, are not read for.
    stream.send(appEvent({ type: "instance_op.finished", project_slug: "other" }));
    stream.send(appEvent({ type: "backlog_item.added", project_slug: "cta" }));
    await act(async () => undefined);
    expect(workspace.getInstances).toHaveBeenCalledTimes(reads);
    // The op's end: read once, and the row shows it.
    vi.mocked(workspace.getInstances).mockResolvedValue({ ...INSTANCES, instances: [instance({ last_op: op({}) })] });
    stream.send(appEvent({ type: "instance_op.finished", project_slug: "cta", subject_type: "InstanceOp" }));
    stream.send(appEvent({ type: "instance.state", project_slug: "cta", subject_type: "Instance" }));
    await waitFor(() => expect(workspace.getInstances).toHaveBeenCalledTimes(reads + 1));
    // The stream goes down: the fallback poll, only then.
    stream.fail();
    vi.mocked(workspace.getInstances).mockResolvedValue({ ...INSTANCES, instances: [running] });
    stream.send(appEvent({ type: "instance_op.queued", project_slug: "cta" }));
    await waitFor(() => expect(workspace.getInstances).toHaveBeenCalledTimes(reads + 2));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    expect(vi.mocked(workspace.getInstances).mock.calls.length).toBeGreaterThan(reads + 2);
  });

  it("neither streams nor polls while the tab is hidden, and reads what changed once it is visible (JSW-42)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installEventSource();
    const running = instance({ last_op: op({ status: "running", finished: null }) });
    setUp(true, { ...INSTANCES, instances: [running] });
    renderApp("/projects/cta/instances");
    await screen.findByTestId("instance-CTA-1-summary");
    const stream = openEventStream();
    stream.send(appEvent({ id: 700, type: "project.registered", project_slug: "other" }));
    setTabHidden(true);
    expect(stream.closed).toBe(true);
    const reads = vi.mocked(workspace.getInstances).mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS * 20);  // an op is going: down, it would poll; hidden, not
    });
    expect(workspace.getInstances).toHaveBeenCalledTimes(reads);
    expect(openStreams()).toHaveLength(0);
    setTabHidden(false);
    const again = openStreams()[0];
    expect(again.url).toContain("after=700");
    again.open();
    await waitFor(() => expect(workspace.getInstances).toHaveBeenCalledTimes(reads + 1));  // what changed meanwhile
  });

  it("starts an instance, follows the op, and links its URLs", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const stopped = instance({ state: "absent", status_exit: 1, refusals: { start: "", stop: "", teardown: "", wipe: "" } });
    setUp(true, { ...INSTANCES, instances: [stopped] });
    vi.mocked(workspace.requestInstanceOp).mockResolvedValue(op({ status: "queued" }));
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
    vi.mocked(workspace.getInstances).mockResolvedValue({ ...INSTANCES, instances: [{ ...stopped, last_op: op({ status: "running", finished: null }) }] });
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(workspace.requestInstanceOp).toHaveBeenCalledWith("cta", 1, "start");
    expect(await screen.findByTestId("instance-CTA-1-op-live")).toHaveTextContent("Starting…");
    expect(screen.getByRole("button", { name: "Stop" })).toBeDisabled(); // one op at a time

    const up = instance({ urls: { web: "http://127.0.0.1:20460/chess-trainer-app/" }, last_op: op({}) });
    vi.mocked(workspace.getInstances).mockResolvedValue({ ...INSTANCES, instances: [up] });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    await waitFor(() => expect(screen.queryByTestId("instance-CTA-1-op-live")).not.toBeInTheDocument());
    expect(screen.getByRole("link", { name: "http://127.0.0.1:20460/chess-trainer-app/" })).toHaveAttribute("rel", "noreferrer");
    expect(screen.getByTestId("instance-CTA-1-op-line")).toHaveTextContent("Start done");
  });

  it("asks before a teardown, and says why an action can't be asked for", async () => {
    const stopped = instance({ state: "stopped", status_exit: 1, refusals: { start: "", stop: "", teardown: "", wipe: "" } });
    const running = instance({ id: 2, issue_key: "CTA-2", refusals: { start: "", stop: "", teardown: "stop it first: teardown refuses while a service runs", wipe: "stop it first: a wipe tears the instance down" } });
    setUp(true, { ...INSTANCES, instances: [stopped, running] });
    vi.mocked(workspace.requestInstanceOp).mockResolvedValue(op({ action: "teardown", status: "queued" }));
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByTestId("instance-CTA-2-summary"));
    const blocked = screen.getByTestId("instance-CTA-2-teardown");
    expect(blocked).toBeDisabled();
    expect(blocked.parentElement).toHaveAttribute("title", "stop it first: teardown refuses while a service runs");

    await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
    await userEvent.click(screen.getByTestId("instance-CTA-1-teardown"));
    const dialog = await screen.findByRole("dialog", { name: "Tear down instance 47 (CTA-1)?" });
    expect(dialog).toHaveTextContent("It can't be undone.");
    expect(workspace.requestInstanceOp).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Tear down" }));
    expect(workspace.requestInstanceOp).toHaveBeenCalledWith("cta", 1, "teardown");
  });

  it("asks before a wipe, says what goes, and warns when the issue isn't Done", async () => {
    const review = instance({ state: "stopped", status_exit: 1, issue: { status: "In Review", done: false } });
    const done = instance({ id: 2, issue_key: "CTA-2", worktree_path: "/w/worktree-CTA-2", branch: "feature/CTA-2-b", n: 48, home: "/h/.local/state/cta/i48", state: "absent", issue: { status: "Done", done: true } });
    setUp(true, { ...INSTANCES, instances: [review, done] });
    vi.mocked(workspace.requestInstanceOp).mockResolvedValue(op({ action: "wipe", status: "queued" }));
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
    await userEvent.click(screen.getByTestId("instance-CTA-1-wipe"));
    const dialog = await screen.findByRole("dialog", { name: "Wipe instance 47 (CTA-1)?" });
    const list = within(dialog).getByTestId("instance-CTA-1-wipe-list");
    expect(list).toHaveTextContent("./stack teardown --instance 47");
    expect(list).toHaveTextContent("the worktree /w/worktree-CTA-1");
    expect(list).toHaveTextContent("the local branch (the remote one stays) feature/CTA-1-a");
    expect(list).toHaveTextContent("the instance home and its logs /h/.local/state/cta/i47");
    expect(within(dialog).getByTestId("instance-CTA-1-wipe-not-done")).toHaveTextContent("CTA-1 is In Review in Jira, not Done.");
    await expectNoAxeViolations(dialog);
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(workspace.requestInstanceOp).not.toHaveBeenCalled();

    await userEvent.click(screen.getByTestId("instance-CTA-2-summary"));
    await userEvent.click(screen.getByTestId("instance-CTA-2-wipe"));
    const second = await screen.findByRole("dialog", { name: "Wipe instance 48 (CTA-2)?" });
    expect(within(second).queryByTestId("instance-CTA-2-wipe-not-done")).not.toBeInTheDocument();
    await userEvent.click(within(second).getByRole("button", { name: "Wipe" }));
    expect(workspace.requestInstanceOp).toHaveBeenCalledWith("cta", 2, "wipe");
  });

  it("says why a wipe can't be asked for", async () => {
    const running = instance({ refusals: { start: "", stop: "", teardown: "stop it first: teardown refuses while a service runs", wipe: "stop it first: a wipe tears the instance down" } });
    setUp(true, { ...INSTANCES, instances: [running] });
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
    const wipe = screen.getByTestId("instance-CTA-1-wipe");
    expect(wipe).toBeDisabled();
    expect(wipe.parentElement).toHaveAttribute("title", "stop it first: a wipe tears the instance down");
  });

  it("shows a failed op's reason and its log on request, and a refusal as the server said it", async () => {
    const failed = instance({ state: "stopped", last_op: op({ status: "failed", exit_code: 1, failed_step: "Start the web", error: "./stack start exited 1 at “Start the web”" }) });
    setUp(true, { ...INSTANCES, instances: [failed] });
    vi.mocked(workspace.getInstanceOpLog).mockResolvedValue({ text: "::step::Start the web\nboom", truncated: false });
    vi.mocked(workspace.requestInstanceOp).mockRejectedValue(new ApiError(409, "a start is already queued", { error: "a start is already queued" }));
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
    expect(screen.getByTestId("instance-CTA-1-op-failed")).toHaveTextContent("./stack start exited 1 at “Start the web”");
    await userEvent.click(screen.getByRole("button", { name: "Show the log" }));
    expect(await screen.findByTestId("instance-CTA-1-op-log")).toHaveTextContent("boom");
    expect(workspace.getInstanceOpLog).toHaveBeenCalledWith("cta", 1, 7);

    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(await screen.findByTestId("instance-CTA-1-op-refused")).toHaveTextContent("a start is already queued");
    await expectNoAxeViolations(screen.getByTestId("instances"));
  });

  it.each([
    ["en", "Stopped: its work landed", "because the issue's work is merged and landed"],
    ["he", "נעצר: העבודה על המשימה נחתה", "כי העבודה על המשימה מוזגה ונחתה"],
  ])("says why the app stopped a landed issue's instance, on its row and in it (%s)", async (language, short, why) => {
    await i18n.changeLanguage(language);
    const landed = (over: Partial<InstanceOp>) => op({ action: "stop", requested_by: "app: landed", reason: "landed", ...over });
    setUp(true, { ...INSTANCES, instances: [
      instance({ state: "stopped", status_exit: 1, last_op: landed({}) }),
      instance({ id: 2, issue_key: "CTA-2", state: "stopped", status_exit: 1, last_op: op({ action: "stop" }) }),
      // Started again in a terminal since: it runs, and its row says nothing of a stop.
      instance({ id: 3, issue_key: "CTA-3", last_op: landed({ id: 8 }) }),
    ] });
    renderApp("/projects/cta/instances");
    expect(await screen.findByTestId("instance-CTA-1-landed")).toHaveTextContent(short);
    expect(screen.queryByTestId("instance-CTA-2-landed")).toBeNull();
    expect(screen.queryByTestId("instance-CTA-3-landed")).toBeNull();
    await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
    expect(screen.getByTestId("instance-CTA-1-op-line")).toHaveTextContent(why);
    await expectNoAxeViolations(screen.getByTestId("instances"));
  });

  it("shows a landed issue's stop that failed on the row, with its reason inside", async () => {
    const failed = op({ action: "stop", requested_by: "app: landed", reason: "landed", status: "failed", exit_code: 1, error: "./stack stop exited 1" });
    setUp(true, { ...INSTANCES, instances: [instance({ last_op: failed })] });
    renderApp("/projects/cta/instances");
    expect(await screen.findByTestId("instance-CTA-1-landed-failed")).toHaveTextContent("Landed, not stopped");
    await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
    expect(screen.getByTestId("instance-CTA-1-op-failed")).toHaveTextContent("the app couldn't stop its instance");
    expect(screen.getByTestId("instance-CTA-1-op-failed")).toHaveTextContent("./stack stop exited 1");
  });

  it("runs the executor in the worktree for staff, with a note, and follows it", async () => {
    setUp(true, { ...INSTANCES, instances: [instance({ state: "absent", status_exit: 1 })] });
    const queued = executorRun({ status: "queued", started: null, note: "keep the old API" });
    vi.mocked(setupApi.requestExecutorRun).mockResolvedValue(queued);
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "queued", run: queued, asks: [] });
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
    expect(screen.getByTestId("instance-CTA-1-run-none")).toHaveTextContent("The executor hasn't run here from the app.");
    await userEvent.click(screen.getByRole("button", { name: "Run the executor…" }));
    const dialog = await screen.findByRole("dialog", { name: "Run the executor on CTA-1?" });
    await userEvent.type(within(dialog).getByRole("textbox"), "keep the old API");
    // Its team's profile for the executor applies (JSW-61): no profile is sent.
    expect(await within(dialog).findByRole("combobox", { name: "Worker profile" })).toHaveTextContent("Its team's profile");
    await userEvent.click(within(dialog).getByRole("button", { name: "Run it" }));
    expect(setupApi.requestExecutorRun).toHaveBeenCalledWith("cta", 1, "keep the old API", "executor", null);
    expect(await screen.findByTestId("instance-CTA-1-run-status")).toHaveTextContent("Queued");
    expect(screen.getByTestId("instance-CTA-1-run-note")).toHaveTextContent("keep the old API");
    expect(await screen.findByRole("button", { name: "Stop the run" })).toBeInTheDocument(); // once the dialog has gone
    expect(workspace.getInstances).toHaveBeenCalledTimes(2); // the tab read again: its header shows the run
  });

  it("shows a finished run's pull request and transcript, and an executor running in the row's header", async () => {
    const done = executorRun({ pr_url: "https://github.com/pgntools/chess-trainer-app/pull/280", revisable: true });
    const running = executorRun({ id: 9, status: "running", finished: null });
    setUp(false, { ...INSTANCES, instances: [instance({ last_run: done }), instance({ id: 2, issue_key: "CTA-2", last_run: running })] });
    vi.mocked(setupApi.getRunStream).mockResolvedValue({
      entries: [{ kind: "text", text: "Implemented the board." }], offset: 10, status: "done", run: done, asks: [],
    });
    renderApp("/projects/cta/instances");
    expect(await screen.findByTestId("instance-CTA-2-run-live")).toHaveTextContent("Executor running");
    expect(screen.queryByTestId("instance-CTA-1-run-live")).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
    expect(await screen.findByTestId("instance-CTA-1-run-pr")).toHaveTextContent("https://github.com/pgntools/chess-trainer-app/pull/280");
    expect(await screen.findByText("Implemented the board.")).toBeInTheDocument();
    // Not staff: offered, disabled, the hint saying why.
    expect(screen.getByRole("button", { name: "Run the executor…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Ask for changes…" })).toBeDisabled();
    expect(screen.getByTestId("instance-CTA-1-run-sign-in-hint")).toHaveTextContent("Sign in to run, follow up, stop or answer.");
    await expectNoAxeViolations(screen.getByTestId("instances"));
  });

  it("plans work with the assigner for staff: a request is needed, and the run is followed", async () => {
    setUp(true);
    const queued = executorRun({ id: 20, kind: "assigner", status: "queued", started: null, finished: null, issue_key: "", checkout_path: "", instance: null, note: "Add a blunder filter." });
    vi.mocked(setupApi.requestAssignerRun).mockResolvedValue(queued);
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "queued", run: queued, asks: [] });
    renderApp("/projects/cta/instances");
    expect(await screen.findByTestId("assigner-run-none")).toHaveTextContent("Nothing planned from here yet.");
    await userEvent.click(screen.getByRole("button", { name: "Plan work…" }));
    const dialog = await screen.findByRole("dialog", { name: "Plan work with the assigner?" });
    const submit = within(dialog).getByRole("button", { name: "Plan it" });
    expect(submit).toBeDisabled(); // the request is what it plans
    await userEvent.type(within(dialog).getByRole("textbox"), "Add a blunder filter.");
    await userEvent.click(submit);
    expect(setupApi.requestAssignerRun).toHaveBeenCalledWith("cta", "Add a blunder filter.", null);
    expect(await screen.findByTestId("assigner-run-status")).toHaveTextContent("Queued");
    expect(screen.getByTestId("assigner-run-note")).toHaveTextContent(/^Request/);
    expect(screen.getByTestId("assigner-run-note-text")).toHaveTextContent("Add a blunder filter.");
  });

  it("offers a reply when the assigner stopped to ask", async () => {
    const asked = executorRun({ id: 21, kind: "assigner", issue_key: "", checkout_path: "", instance: null, revisable: true, note: "Add a filter." });
    setUp(true, { ...INSTANCES, assigner: asked });
    vi.mocked(setupApi.getRunStream).mockResolvedValue({
      entries: [{ kind: "result", text: "Which board should it go on?", is_error: false, cost_usd: 0.2, turns: 3 }], offset: 5, status: "done", run: asked, asks: [],
    });
    renderApp("/projects/cta/instances");
    expect(await screen.findByRole("button", { name: "Reply…" })).toBeInTheDocument();
    expect(screen.queryByTestId("assigner-run-issues")).not.toBeInTheDocument();
  });

  it("names the issues the assigner planned", async () => {
    const planned = executorRun({ id: 22, kind: "assigner", issue_key: "", checkout_path: "", instance: null, issue_keys: ["CTA-300", "CTA-301"] });
    setUp(false, { ...INSTANCES, assigner: planned });
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "done", run: planned, asks: [] });
    renderApp("/projects/cta/instances");
    expect(await screen.findByTestId("assigner-run-issues")).toHaveTextContent("Planned: CTA-300, CTA-301");
    // Each one opens its review screen (JSW-17).
    expect(screen.getByRole("link", { name: "CTA-301" })).toHaveAttribute("href", "/projects/cta/issues/CTA-301");
    await expectNoAxeViolations(screen.getByTestId("assigner-run"));
  });

  it("says when the assigner's report had no line, its issues read from Jira", async () => {
    // JSW-128: run 665's shape, its issue kept, the missing line said on the run.
    const unmarked = executorRun({ id: 23, kind: "assigner", issue_key: "", checkout_path: "", instance: null, issue_keys: ["CTA-302"], outcome: "unmarked" });
    setUp(false, { ...INSTANCES, assigner: unmarked });
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "done", run: unmarked, asks: [] });
    renderApp("/projects/cta/instances");
    expect(await screen.findByTestId("assigner-run-issues")).toHaveTextContent("Planned: CTA-302");
    expect(screen.getByTestId("assigner-run-unmarked")).toHaveTextContent("no “Assignment report” line");
    await expectNoAxeViolations(screen.getByTestId("assigner-run"));
  });

  it("links an issue an assigner run created to its review, and says whether it is approved when its row opens", async () => {
    setUp(false, { ...INSTANCES, reviewable: ["CTA-1"] });
    vi.mocked(reviewApi.getIssueReview).mockResolvedValue({
      key: "CTA-1", url: "", summary: "A", description: "", kept: [], status: "To Do", type: "Story", updated: "",
      approval: { by: "ada", at: "2026-11-26T09:30:00Z", author: "Assigner", comment_id: "1" }, roles: { read: "executor", write: "assigner" }, read_only: "",
    });
    renderApp("/projects/cta/instances");
    await screen.findByTestId("instances");
    expect(screen.queryByTestId("instance-CTA-1-issue-review")).not.toBeInTheDocument();
    expect(reviewApi.getIssueReview).not.toHaveBeenCalled(); // nothing is read from Jira until the row opens
    await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
    expect(await screen.findByTestId("instance-CTA-1-issue-review-state")).toHaveTextContent("Approved by ada,");
    expect(screen.getByRole("link", { name: "Review the issue" })).toHaveAttribute("href", "/projects/cta/issues/CTA-1");
    expect(reviewApi.getIssueReview).toHaveBeenCalledWith("cta", "CTA-1");
    // An approval by the lead conversation (JSW-55) reads under the lead's name, spaces included.
    vi.mocked(reviewApi.getIssueReview).mockResolvedValue({
      key: "CTA-1", url: "", summary: "A", description: "", kept: [], status: "To Do", type: "Story", updated: "",
      approval: { by: "lead-3 for admin", at: "2026-11-26T09:30:00Z", author: "Assigner", comment_id: "1" }, roles: { read: "executor", write: "assigner" }, read_only: "",
    });
    await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
    await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
    expect(await screen.findByTestId("instance-CTA-1-issue-review-state")).toHaveTextContent("Approved by lead-3 for admin,");
    // An issue no assigner run created here has none.
    await userEvent.click(screen.getByTestId("instance-CTA-271-summary"));
    await screen.findByTestId("instance-CTA-271-explain");
    expect(screen.queryByTestId("instance-CTA-271-issue-review")).not.toBeInTheDocument();
  });

  it("runs the reviewer in the worktree for staff, and shows its verdict and a running review in the header", async () => {
    const verdict = executorRun({ id: 30, kind: "reviewer", outcome: "changes_requested", marker: "CHANGES REQUESTED — the header still claims parity", pr_url: "https://github.com/pgntools/chess-trainer-app/pull/280", revisable: true });
    const reviewing = executorRun({ id: 31, kind: "reviewer", status: "running", finished: null });
    setUp(true, { ...INSTANCES, instances: [instance({ last_review: verdict }), instance({ id: 2, issue_key: "CTA-2", last_review: reviewing })] });
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "done", run: verdict, asks: [] });
    const queued = executorRun({ id: 32, kind: "reviewer", status: "queued", started: null, finished: null });
    vi.mocked(setupApi.requestExecutorRun).mockResolvedValue(queued);
    renderApp("/projects/cta/instances");
    expect(await screen.findByTestId("instance-CTA-2-review-live")).toHaveTextContent("Reviewer running");
    await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
    expect(await screen.findByTestId("instance-CTA-1-review-verdict")).toHaveTextContent("Changes requested");
    expect(screen.getByTestId("instance-CTA-1-review-verdict")).toHaveTextContent("CHANGES REQUESTED — the header still claims parity");
    expect(screen.getByRole("button", { name: "Ask the reviewer…" })).toBeInTheDocument();

    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "queued", run: queued, asks: [] });
    await userEvent.click(screen.getByRole("button", { name: "Run the reviewer…" }));
    const dialog = await screen.findByRole("dialog", { name: "Review CTA-1's pull request?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Review it" }));
    expect(setupApi.requestExecutorRun).toHaveBeenCalledWith("cta", 1, "", "reviewer", null);
    await expectNoAxeViolations(screen.getByTestId("instance-CTA-1-review"));
  });

  it("shows the worktree's latest QA run between the executor's and the reviewer's, and a running one in the header (JSW-51)", async () => {
    const passed = executorRun({ id: 40, kind: "qa", outcome: "qa_passed", marker: "QA PASSED 3/3" });
    const checking = executorRun({ id: 41, kind: "qa", status: "running", finished: null });
    setUp(true, { ...INSTANCES, instances: [instance({ last_qa: passed }), instance({ id: 2, issue_key: "CTA-2", last_qa: checking })] });
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "done", run: passed, asks: [] });
    vi.mocked(qaApi.getQaEvidence).mockResolvedValue({ run: 40, folder: "/h/runs/40/qa", files: [], report: null, outcome: "qa_passed", marker: "QA PASSED 3/3" });
    renderApp("/projects/cta/instances");
    expect(await screen.findByTestId("instance-CTA-2-qa-live")).toHaveTextContent("QA running");
    await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
    const panel = await screen.findByTestId("instance-CTA-1-qa");
    expect(within(panel).getByTestId("instance-CTA-1-qa-outcome")).toHaveTextContent("QA passed");
    expect(within(panel).getByTestId("instance-CTA-1-qa-outcome")).toHaveTextContent("QA PASSED 3/3");
    expect(await within(panel).findByTestId("instance-CTA-1-qa-evidence-empty")).toHaveTextContent("This run kept no evidence.");
    const order = [screen.getByTestId("instance-CTA-1-run"), panel, screen.getByTestId("instance-CTA-1-review")];
    expect(order[0].compareDocumentPosition(order[1]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(order[1].compareDocumentPosition(order[2]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await expectNoAxeViolations(panel);
  });

  it("shows a row's new QA, executor and reviewer runs in the open row, with their transcript, cards and Stop (JSW-67)", async () => {
    installEventSource();
    const passed = executorRun({ id: 40, kind: "qa", outcome: "qa_passed", marker: "QA PASSED 3/3" });
    const ran = executorRun({ id: 30 });
    setUp(true, { ...INSTANCES, instances: [instance({ last_qa: passed, last_run: ran })] });
    const qa = executorRun({ id: 41, kind: "qa", status: "running", finished: null, waiting: 1 });
    const fix = executorRun({ id: 31, status: "running", finished: null });
    const review = executorRun({ id: 50, kind: "reviewer", status: "running", finished: null });
    const card: RunAsk = {
      id: 5, kind: "question", status: "pending", tool_use_id: "toolu_q", tool_name: "AskUserQuestion", input: {}, answers: [],
      reply: "", note: "", decided_by: "", decided_at: null, expires_at: "2026-11-26T10:00:00Z", created: "2026-11-26T09:00:00Z",
      ...ASK_DEFAULTS,
      questions: [{ id: "q1", header: "Login", question: "Which account logs in?", multi: false, options: [{ label: "staff", description: "" }] }],
    };
    const runs: Record<number, SetupRun> = { 40: passed, 30: ran, 41: qa, 31: fix, 50: review };
    vi.mocked(setupApi.getRunStream).mockImplementation(async (_slug, id) => ({
      entries: [{ kind: "text", text: `Run ${id} at work.` }], offset: 10, status: runs[id].status, run: runs[id], asks: id === 41 ? [card] : [],
    }));
    vi.mocked(qaApi.getQaEvidence).mockResolvedValue({ run: 40, folder: "/h/runs/40/qa", files: [], report: null, outcome: "qa_passed", marker: "QA PASSED 3/3" });
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
    const qaPanel = await screen.findByTestId("instance-CTA-1-qa");
    expect(within(qaPanel).getByTestId("instance-CTA-1-qa-outcome")).toHaveTextContent("QA passed");
    const stream = openEventStream();
    // Runs started elsewhere (the issue's view, jsw, a landing): the row reads again on their events, and its panels follow.
    vi.mocked(workspace.getInstances).mockResolvedValue({ ...INSTANCES, instances: [instance({ last_qa: qa, last_run: fix, last_review: review })] });
    stream.send(appEvent({ type: "run.queued", project_slug: "cta", subject_type: "Run", subject_id: 41 }));
    // The panel is the new run's (a remount: query it again).
    await waitFor(() => expect(within(screen.getByTestId("instance-CTA-1-qa")).getByText("Run 41 at work.")).toBeInTheDocument());
    const now = screen.getByTestId("instance-CTA-1-qa");
    expect(within(now).getByText("Which account logs in?")).toBeInTheDocument();
    expect(within(now).getByTestId("instance-CTA-1-qa-cancel")).toBeInTheDocument();
    expect(within(now).queryByTestId("instance-CTA-1-qa-outcome")).not.toBeInTheDocument();
    await waitFor(() => expect(within(screen.getByTestId("instance-CTA-1-run")).getByText("Run 31 at work.")).toBeInTheDocument());
    const executor = screen.getByTestId("instance-CTA-1-run");
    expect(within(executor).getByTestId("instance-CTA-1-run-cancel")).toBeInTheDocument();
    await waitFor(() => expect(within(screen.getByTestId("instance-CTA-1-review")).getByText("Run 50 at work.")).toBeInTheDocument());
    const reviewer = screen.getByTestId("instance-CTA-1-review");
    expect(within(reviewer).getByTestId("instance-CTA-1-review-cancel")).toBeInTheDocument();
  });

  describe("merging through the landing queue (JSW-21)", () => {
    const approved = executorRun({ id: 40, kind: "reviewer", outcome: "approved", marker: "APPROVED — ready to merge" });
    const landing = (over: Partial<Landing>): Landing => ({
      id: 5, issue_key: "CTA-1", status: "queued", requested_by: "s", created: "2026-11-26T09:00:00Z", started: null, finished: null,
      steps: [], merged: [], tips: [], error: "", after: [], resumes: null, resumed_by: null, ...over,
    });
    const CHECK: MergeCheck = {
      refusal: "", review: approved, phase: "review", reason: "PR #11 open", error: "",
      prs: [{
        repo: ".", slug: "o/cta", number: 11, url: "https://github.com/o/cta/pull/11", base: "development", error: "",
        checks: { error: "", counts: { pass: 3, fail: 1, pending: 0, skipping: 0, cancel: 0 }, total: 4,
          failing: [{ name: "tests", workflow: "ci", link: "https://ci/1" }] },
        additions: 2134, deletions: 10, changed_files: 18, sensitive: ["stack.d/resources.conf"], files_listed: 18, files_complete: true,
        mergeable: "MERGEABLE", merge_state: "UNSTABLE",
      }],
    };
    const withRow = (over: Partial<Instance>) => ({ ...INSTANCES, instances: [instance(over), ...INSTANCES.instances.slice(1)] });

    it("shows what the merge will check before a merge, and queues the landing once confirmed", async () => {
      setUp(true, withRow({ last_review: approved, landing_refusal: "" }));
      vi.mocked(workspace.getMergeCheck).mockResolvedValue(CHECK);
      vi.mocked(workspace.requestLanding).mockResolvedValue(landing({}));
      renderApp("/projects/cta/instances");
      await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
      const check = await screen.findByTestId("instance-CTA-1-merge-check");
      expect(workspace.getMergeCheck).toHaveBeenCalledWith("cta", 1);
      expect(within(check).getByTestId("instance-CTA-1-merge-check-verdict")).toHaveTextContent("APPROVED — ready to merge");
      expect(within(check).getByTestId("instance-CTA-1-merge-check-pr-11-checks")).toHaveTextContent("Checks: 3 passed, 1 failed, 0 pending");
      expect(within(check).getByTestId("instance-CTA-1-merge-check-pr-11-red")).toHaveTextContent("ci / tests");
      expect(within(check).getByTestId("instance-CTA-1-merge-check-pr-11-sensitive")).toHaveTextContent("stack.d/resources.conf");
      expect(within(check).getByTestId("instance-CTA-1-merge-check-pr-11-size")).toHaveTextContent("+2,134 −10 · 18 files");
      await expectNoAxeViolations(screen.getByTestId("instance-CTA-1-merge"));

      await userEvent.click(screen.getByRole("button", { name: "Merge…" }));
      const dialog = await screen.findByRole("dialog", { name: "Merge CTA-1?" });
      await userEvent.click(within(dialog).getByRole("button", { name: "Merge…" }));
      expect(workspace.requestLanding).toHaveBeenCalledWith("cta", 1);
    });

    it("says which red check is judged once the members have merged, never among the failing ones (JSW-178)", async () => {
      setUp(true, withRow({ last_review: approved, landing_refusal: "" }));
      vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "done", run: approved, asks: [] });
      const contracts = { name: "pair", workflow: "Contracts", link: "https://ci/2", after_land: true };
      const prs = (failing: MergeCheck["prs"][0]["checks"]["failing"]) => [{ ...CHECK.prs[0], after_land: ["contracts.yml"],
        checks: { error: "", counts: { pass: 0, fail: failing.length, pending: 0, skipping: 0, cancel: 0 }, total: failing.length, failing } }];
      vi.mocked(workspace.getMergeCheck).mockResolvedValue({ ...CHECK, phase: "approved", prs: prs([contracts]) });
      const { unmount } = renderApp("/projects/cta/instances");
      await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
      const later = await screen.findByTestId("instance-CTA-1-merge-check-pr-11-after-land");
      expect(later).toHaveTextContent("Judged once the members have merged");
      expect(later).toHaveTextContent("contracts.yml · It tests the member commits this pull request records");
      expect(screen.queryByTestId("instance-CTA-1-merge-check-pr-11-red")).not.toBeInTheDocument();
      expect(screen.getByTestId("instance-CTA-1-merge-check-pr-11-checks")).toHaveTextContent("Checks: 0 passed, 1 failed, 0 pending");
      await expectNoAxeViolations(screen.getByTestId("instance-CTA-1-merge"));
      unmount();

      // Another red one beside it is still a failing check.
      vi.mocked(workspace.getMergeCheck).mockResolvedValue({ ...CHECK, phase: "in-progress", prs: prs([contracts, CHECK.prs[0].checks.failing[0]]) });
      renderApp("/projects/cta/instances");
      await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
      expect(await screen.findByTestId("instance-CTA-1-merge-check-pr-11-red")).toHaveTextContent(/^Failing checksci \/ tests$/);
    });

    it("doesn't offer Merge on an issue merged by hand, once the check's machine read says merged (JSW-25)", async () => {
      const machine = { state: "merged", known: "merged", reason: "PR merged", read_at: "2026-11-27T16:00:00Z", error: "", merged: true };
      // The row as the server gives it before the machine read merged: approved, Merge offered.
      setUp(true, withRow({ last_review: approved, landing_refusal: "" }));
      vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "done", run: approved, asks: [] });
      vi.mocked(workspace.getMergeCheck).mockResolvedValue({ ...CHECK, phase: "merged", reason: "PR merged", prs: [],
        refusal: "already merged: repos.sh next reads merged (PR merged)" });
      renderApp("/projects/cta/instances");
      const summary = await screen.findByTestId("instance-CTA-1-summary");
      // Once the check reads merged, the server kept it on the instance: the tab reads again and Merge goes.
      vi.mocked(workspace.getInstances).mockResolvedValue(withRow({ last_review: approved, machine,
        landing_refusal: "already merged: repos.sh next reads merged (PR merged)" }));
      await userEvent.click(summary);
      const merged = await screen.findByTestId("instance-CTA-1-merge-merged-by-machine");
      expect(merged).toHaveTextContent("Merged");
      expect(merged).toHaveTextContent("Its pull requests are merged (repos.sh next, read");
      expect(merged).toHaveTextContent("PR merged");
      expect(screen.queryByRole("button", { name: "Merge…" })).not.toBeInTheDocument();
      expect(screen.queryByTestId("instance-CTA-1-merge-not-approved")).not.toBeInTheDocument();
      expect(screen.queryByTestId("instance-CTA-1-merge-check")).not.toBeInTheDocument();
      expect(workspace.getMergeCheck).toHaveBeenCalledTimes(1);
      await expectNoAxeViolations(screen.getByTestId("instance-CTA-1-merge"));
    });

    it("says why Merge waits, without a verdict to merge on", async () => {
      setUp(true);
      renderApp("/projects/cta/instances");
      await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
      expect(await screen.findByTestId("instance-CTA-1-merge-not-approved")).toHaveTextContent("APPROVED");
      expect(screen.queryByRole("button", { name: "Merge…" })).not.toBeInTheDocument();
      expect(workspace.getMergeCheck).not.toHaveBeenCalled();
    });

    it("shows a queued landing waiting for the ones before it, and cancels it", async () => {
      setUp(true, withRow({ last_review: approved, last_landing: landing({ after: ["CTA-9"] }) }));
      vi.mocked(workspace.cancelLanding).mockResolvedValue(landing({ status: "cancelled" }));
      renderApp("/projects/cta/instances");
      expect(await screen.findByTestId("instance-CTA-1-landing-live")).toHaveTextContent("Landing queued");
      expect(screen.getByTestId("instance-CTA-1-merge-landing-line")).toHaveTextContent("Lands after CTA-9");
      await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
      await userEvent.click(await screen.findByRole("button", { name: "Cancel the landing" }));
      expect(workspace.cancelLanding).toHaveBeenCalledWith("cta", 5);
    });

    it("shows where a landing stopped, and what it merged", async () => {
      setUp(false, withRow({ last_review: approved, last_landing: landing({
        status: "failed", finished: "2026-11-26T09:05:00Z", merged: ["https://github.com/o/web/pull/5"],
        error: "the reviewer didn't approve the landing (run 41): CHANGES REQUESTED — web isn't on development",
        steps: [{ step: "gate", ok: true, detail: "review: member PRs open", at: "" }, { step: "merge", ok: true, detail: "o/web#5 merged into development", at: "" }],
      }) }));
      renderApp("/projects/cta/instances");
      expect(await screen.findByTestId("instance-CTA-1-merge-landing-error")).toHaveTextContent("CHANGES REQUESTED — web isn't on development");
      expect(screen.getByTestId("instance-CTA-1-merge-landing-merged")).toHaveTextContent("o/web/pull/5");
      expect(screen.getByTestId("instance-CTA-1-merge-landing-steps")).toHaveTextContent("merge: o/web#5 merged into development");
    });

    it("says that a running landing waits for an answer, at what time it asks again, which try it is, and what is known", async () => {
      setUp(false, withRow({ last_review: approved, last_landing: landing({
        status: "running", finished: null,
        steps: [{
          step: "again", ok: true, at: "2026-12-31T08:59:00Z", next_at: "2026-12-31T08:59:15Z", begun: true,
          detail: "waited 15 s, try 2 of 6 has begun: Jira: no answer. So far: o/web#9 merged",
        }, {
          step: "again", ok: true, at: "2026-12-31T09:00:00Z", next_at: "2026-12-31T09:00:30Z",
          detail: "asking again in 30 s, try 3 of 6: fetch failed: no answer from GitHub in 30 s (o/web). So far: o/web#9 merged",
        }],
      }) }));
      renderApp("/projects/cta/instances");
      const steps = await screen.findByTestId("instance-CTA-1-merge-landing-steps");
      // By the reader's own clock, whatever its zone: the same instant as this machine writes it
      const time = (at: string) => new Intl.DateTimeFormat("en", { timeStyle: "medium" }).format(new Date(at));
      expect(steps).toHaveTextContent(`waiting for an answer: waited 15 s, try 2 of 6 has begun: Jira: no answer. So far: o/web#9 merged (that try began at ${time("2026-12-31T08:59:15Z")})`);
      expect(steps).toHaveTextContent(`waiting for an answer: asking again in 30 s, try 3 of 6: fetch failed: no answer from GitHub in 30 s (o/web). So far: o/web#9 merged (next try at ${time("2026-12-31T09:00:30Z")})`);
      expect(screen.getByTestId("instance-CTA-1-merge-landing-line")).toHaveTextContent(`So far: o/web#9 merged (next try at ${time("2026-12-31T09:00:30Z")})`);
    });

    it("shows a landing whose pull requests all merged as landed, with what failed after it", async () => {
      setUp(false, withRow({ last_review: approved, last_landing: landing({
        status: "done", finished: "2026-11-26T09:05:00Z", merged: ["https://github.com/o/web/pull/5"],
        steps: [{ step: "merged", ok: true, detail: "repos.sh merge reads merged", at: "" },
          { step: "notice", ok: false, detail: "every PR has merged, no new merge is needed", at: "" }],
      }) }));
      renderApp("/projects/cta/instances");
      const steps = await screen.findByTestId("instance-CTA-1-merge-landing-steps");
      expect(steps).toHaveTextContent("all merged: repos.sh merge reads merged");
      expect(steps).toHaveTextContent("after the merge: every PR has merged, no new merge is needed (failed)");
      expect(screen.queryByTestId("instance-CTA-1-merge-landing-error")).not.toBeInTheDocument();
    });

    it("says a worktree is behind once another issue landed, and refreshes it with an executor run", async () => {
      setUp(true, withRow({ behind: [{ repo: ".", base: "development", key: "CTA-9", sha: "abcdef0123456789abcdef0123456789abcdef01" }] }));
      vi.mocked(setupApi.requestExecutorRun).mockResolvedValue(executorRun({ status: "queued" }));
      renderApp("/projects/cta/instances");
      expect(await screen.findByTestId("instance-CTA-1-behind-badge")).toHaveTextContent("Behind its base");
      const alert = screen.getByTestId("instance-CTA-1-merge-behind");
      expect(alert).toHaveTextContent("doesn't contain development since CTA-9 landed: abcdef0");
      await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
      await userEvent.click(await within(alert).findByRole("button", { name: "Refresh it with an executor run" }));
      expect(setupApi.requestExecutorRun).toHaveBeenCalledWith("cta", 1, REFRESH_NOTE);
    });

    it("says nothing of being behind once the issue is merged: by hand (the machine) or by its landing (JSW-27)", async () => {
      const tip = { repo: ".", base: "development", key: "CTA-9", sha: "abcdef0123456789abcdef0123456789abcdef01" };
      const machine = { state: "merged", known: "merged", reason: "PR merged", read_at: "2026-11-26T09:00:00Z", error: "", merged: true };
      setUp(true, withRow({ behind: [tip], last_review: approved, machine }));
      renderApp("/projects/cta/instances");
      await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
      expect(await screen.findByTestId("instance-CTA-1-merge-merged-by-machine")).toBeInTheDocument();
      expect(screen.queryByTestId("instance-CTA-1-merge-behind")).toBeNull();
      expect(screen.queryByRole("button", { name: "Refresh it with an executor run" })).toBeNull();
    });

    it("raises the card when its PRs were merged outside the app (JSW-44)", async () => {
      const machine = { state: "merged", known: "merged", reason: "PR merged", read_at: "2026-11-26T09:00:00Z", error: "", merged: true,
        outside_at: "2026-11-26T09:00:00Z" };
      setUp(true, withRow({ last_review: approved, machine }));
      renderApp("/projects/cta/instances");
      await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
      const card = await screen.findByTestId("instance-CTA-1-merge-merged-outside");
      expect(card).toHaveTextContent("Merged outside the app");
      expect(card).toHaveTextContent("merged on GitHub, not through the landing queue");
      expect(screen.queryByRole("button", { name: "Merge…" })).toBeNull();
      await expectNoAxeViolations(screen.getByTestId("instance-CTA-1-merge"));
    });

    it("raises no such card for a merge of the app's own", async () => {
      const machine = { state: "merged", known: "merged", reason: "PR merged", read_at: "2026-11-26T09:00:00Z", error: "", merged: true, outside_at: null };
      setUp(true, withRow({ last_review: approved, machine }));
      renderApp("/projects/cta/instances");
      await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
      expect(await screen.findByTestId("instance-CTA-1-merge-merged-by-machine")).toBeInTheDocument();
      expect(screen.queryByTestId("instance-CTA-1-merge-merged-outside")).toBeNull();
    });

    it("says nothing of being behind once its own landing is done", async () => {
      const tip = { repo: ".", base: "development", key: "CTA-9", sha: "abcdef0123456789abcdef0123456789abcdef01" };
      setUp(true, withRow({ behind: [tip], last_review: approved, last_landing: landing({ status: "done", finished: "2026-11-26T09:05:00Z" }) }));
      renderApp("/projects/cta/instances");
      await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
      expect(await screen.findByTestId("instance-CTA-1-merge-landing")).toBeInTheDocument();
      expect(screen.queryByTestId("instance-CTA-1-merge-behind")).toBeNull();
    });

    it("shows a paused issue's conflict, its files and worktree, refuses Merge, and refreshes the check (JSW-32)", async () => {
      const machine = { state: "conflict", known: "conflict", reason: "conflicts with origin/development in app: core/landing.py", read_at: "2026-11-26T09:00:00Z", error: "", merged: false };
      const merge = mergeConflicts({
        paused: true, conflict: true, reason: machine.reason, worktree: "/w/worktree-CTA-1", checked_at: "2026-11-26T09:00:00Z",
        base: [baseRow({ repo: "app", files: ["core/landing.py"] })],
      });
      setUp(true, withRow({ last_review: approved, machine, merge, landing_refusal: `paused by a merge conflict: ${machine.reason}` }));
      vi.mocked(workspace.refreshConflicts).mockResolvedValue({ merge: NO_MERGE, machine: { state: "in-review", known: "in-review", reason: "PR open", read_at: "2026-11-26T09:05:00Z", error: "", merged: false } });
      vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "done", run: approved, asks: [] });
      vi.mocked(workspace.getMergeCheck).mockResolvedValue({ ...CHECK, phase: "conflict", reason: machine.reason, refusal: `paused by a merge conflict: ${machine.reason}` });
      renderApp("/projects/cta/instances");
      expect(await screen.findByTestId("instance-CTA-1-conflict-merge-paused")).toHaveTextContent("Paused: merge conflict");
      await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
      const card = await screen.findByTestId("instance-CTA-1-merge-conflicts-paused");
      expect(card).toHaveTextContent("conflicts with origin/development in app: core/landing.py");
      expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-base-app")).toHaveTextContent("In app, against origin/development: core/landing.py");
      expect(screen.getByRole("button", { name: "Merge…" })).toBeDisabled();
      // "Resolve it myself" opens the three-way merge screen (JSW-34); the worktree, then Refresh, is still a way out.
      expect(within(card).getByRole("link", { name: "Resolve it myself" })).toHaveAttribute("href", "/projects/cta/instances/1/merge");
      expect(within(card).queryByTestId("instance-CTA-1-merge-conflicts-worktree")).toBeNull();
      await userEvent.click(within(card).getByRole("button", { name: "Or in its worktree" }));
      expect(within(card).getByRole("button", { name: "Or in its worktree" })).toHaveAttribute("aria-expanded", "true");
      expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-worktree")).toHaveTextContent("/w/worktree-CTA-1");
      await userEvent.click(within(card).getByRole("button", { name: "Refresh" }));
      expect(workspace.refreshConflicts).toHaveBeenCalledWith("cta", 1);
      await expectNoAxeViolations(card);
    });

    it("warns on both issues whose branches conflict, without pausing either (JSW-32)", async () => {
      const pairOf = (key: string) => mergeConflicts({ pairs: [{ repo: ".", key, branch: `feature/${key}-x`, files: ["stack"] }] });
      setUp(true, { ...INSTANCES, instances: [instance({ merge: pairOf("CTA-2") }), instance({ id: 2, issue_key: "CTA-2", worktree_path: "/w/worktree-CTA-2", merge: pairOf("CTA-1") })] });
      renderApp("/projects/cta/instances");
      expect(await screen.findByTestId("instance-CTA-1-conflict-merge-pair-CTA-2")).toHaveTextContent("Conflicts with CTA-2 in the root");
      expect(screen.getByTestId("instance-CTA-2-conflict-merge-pair-CTA-1")).toHaveTextContent("Conflicts with CTA-1 in the root");
      expect(screen.queryByTestId("instance-CTA-1-conflict-merge-paused")).toBeNull();
    });

    describe("the way out of a pause (JSW-33)", () => {
      const reason = "conflicts with origin/development in app: core/landing.py";
      const machine = { state: "conflict", known: "conflict", reason: reason, read_at: "2026-11-26T09:00:00Z", error: "", merged: false };
      const asking = (over: Parameters<typeof mergeConflicts>[0] = {}) => mergeConflicts({
        paused: true, conflict: true, reason, worktree: "/w/worktree-CTA-1", checked_at: "2026-11-26T09:00:00Z",
        base: [baseRow({ repo: "app", files: ["core/landing.py"] })], ...over,
      });
      /** The row open, its card shown: the paused alert. */
      const openCard = async (staff: boolean, merge: ReturnType<typeof mergeConflicts>, over: Partial<Instance> = {}) => {
        setUp(staff, withRow({ machine, merge, landing_refusal: `paused by a merge conflict: ${reason}`, ...over }));
        renderApp("/projects/cta/instances");
        await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
        return screen.findByTestId("instance-CTA-1-merge-conflicts-paused");
      };

      it("asks how to resolve it, and lets the agent resolve it: this time, or for the rest of the issue", async () => {
        vi.mocked(workspace.requestResolution).mockResolvedValue({ merge: asking() });
        const card = await openCard(true, asking());
        const question = within(card).getByTestId("instance-CTA-1-merge-conflicts-question");
        expect(question).toHaveTextContent("How should it be resolved?");
        await userEvent.click(within(question).getByRole("button", { name: "Let the agent resolve it" }));
        expect(workspace.requestResolution).toHaveBeenLastCalledWith("cta", 1, { action: "agent" });
        await userEvent.click(within(question).getByRole("button", { name: "…and for the rest of this issue" }));
        expect(workspace.requestResolution).toHaveBeenLastCalledWith("cta", 1, { action: "agent", for_issue: true });
        expect(workspace.getInstances).toHaveBeenCalledTimes(3); // read again after each answer
        expect(within(card).queryByTestId("instance-CTA-1-merge-conflicts-sensitive")).toBeNull();
        await expectNoAxeViolations(card);
      });

      it("shows a refused answer as Refresh's is shown", async () => {
        vi.mocked(workspace.requestResolution).mockRejectedValue(new ApiError(409, "a resolution of this conflict is resolving already", { error: "a resolution of this conflict is resolving already" }));
        const card = await openCard(true, asking());
        await userEvent.click(within(card).getByRole("button", { name: "Let the agent resolve it" }));
        expect(await screen.findByTestId("instance-CTA-1-merge-conflicts-refused")).toHaveTextContent("a resolution of this conflict is resolving already");
      });

      it("offers the answers disabled without staff, the way out by hand still readable", async () => {
        const card = await openCard(false, asking());
        expect(within(card).getByRole("button", { name: "Let the agent resolve it" })).toBeDisabled();
        expect(within(card).getByRole("button", { name: "…and for the rest of this issue" })).toBeDisabled();
        expect(within(card).getByRole("link", { name: "Resolve it myself" })).toHaveAttribute("href", "/projects/cta/instances/1/merge");
        await userEvent.click(within(card).getByRole("button", { name: "Or in its worktree" }));
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-worktree")).toHaveTextContent("/w/worktree-CTA-1");
        expect(within(card).getByRole("button", { name: "Refresh" })).toBeDisabled();
      });

      it("says it asks because of sensitive files a grant never covers, and tags each row's sensitive files and recipes", async () => {
        const merge = asking({
          sensitive: ["app:.github/workflows/ci.yml", ".:stack"],
          grant: grant({}),
          base: [baseRow({ repo: "app", files: [".github/workflows/ci.yml", "jira-sdlc-plugin", "core/migrations/0027_x.py"],
            sensitive: [".github/workflows/ci.yml"], recipes: ["gitlink:jira-sdlc-plugin", "migration-number:core/migrations/0027_x.py"] })],
        });
        const card = await openCard(true, merge);
        const sensitive = within(card).getByTestId("instance-CTA-1-merge-conflicts-sensitive");
        expect(sensitive).toHaveTextContent("It asks because these files are sensitive: a grant never covers them");
        expect(sensitive).toHaveTextContent("app: .github/workflows/ci.yml, stack");
        expect(sensitive.querySelector("[dir=ltr]")).not.toBeNull();
        // The project's grant allows it, but not for these: the question stays.
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-grant")).toHaveTextContent(
          "A grant allows it (set at the project level by ada,");
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-grant")).toHaveTextContent("a grant never covers sensitive files, so it asks");
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-question")).toBeInTheDocument();
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-base-app-sensitive-.github/workflows/ci.yml")).toHaveTextContent("sensitive: .github/workflows/ci.yml");
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-base-app-recipe-jira-sdlc-plugin")).toHaveTextContent("gitlink: jira-sdlc-plugin");
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-base-app-recipe-core/migrations/0027_x.py")).toHaveTextContent("migration number: core/migrations/0027_x.py");
        await expectNoAxeViolations(card);
      });

      it("says a deny grant answers nothing ahead of time: the card asks", async () => {
        const card = await openCard(true, asking({ grant: grant({ level: "issue", issue_key: "CTA-1", allow: false, set_by: "bo" }) }));
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-grant")).toHaveTextContent("A grant denies it (set at the issue level by bo,");
        expect(within(card).getByRole("button", { name: "Let the agent resolve it" })).toBeEnabled();
      });

      it("shows the agent resolving it, started by a grant without asking, and no question meanwhile", async () => {
        const g = grant({});
        const merge = mergeConflicts({ ...asking(), grant: g, resolution: resolution({ grant: g, started_by: "" }) });
        const card = await openCard(true, merge);
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-resolution-state")).toHaveTextContent("The agent is resolving it (run 60).");
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-resolution-by")).toHaveTextContent(
          "Started without asking, by the grant set at the project level by ada,");
        expect(within(card).queryByTestId("instance-CTA-1-merge-conflicts-question")).toBeNull();
        expect(within(card).queryByTestId("instance-CTA-1-merge-conflicts-grant")).toBeNull();
        expect(screen.getByTestId("instance-CTA-1-conflict-merge-paused")).toHaveTextContent("Paused: merge conflict");
      });

      it("shows who asked the agent to resolve it", async () => {
        const card = await openCard(true, mergeConflicts({ ...asking(), resolution: resolution({ started_by: "ada" }) }));
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-resolution-by")).toHaveTextContent("Asked for by ada.");
      });

      it("shows the resolution review waiting for the worktree, then queued and running, the issue still paused", async () => {
        const held = "the merge conflict's resolution waits for its review: nothing else starts until it approves";
        const reviewing = (review_run: ReturnType<typeof resolution>["review_run"], error = "") => mergeConflicts({
          ...asking(), conflict: false, reason: held, base: [], resolution: resolution({ status: "reviewing", review_run, error }),
        });
        const card = await openCard(true, reviewing(null, "its review couldn't start yet: a executor run is running in this worktree (run 61)"));
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-reason")).toHaveTextContent(held);
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-resolution-how")).toHaveTextContent("Resolved by the agent (run 60).");
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-resolution-state")).toHaveTextContent("The resolution review waits for the worktree.");
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-resolution-error")).toHaveTextContent("couldn't start yet");
        expect(within(card).queryByTestId("instance-CTA-1-merge-conflicts-question")).toBeNull();
        expect(screen.getByTestId("instance-CTA-1-conflict-merge-paused")).toHaveTextContent("Paused: merge conflict");
      });

      it("says the resolution review is queued, or running, with its run", async () => {
        const reviewing = (status: string, by: "agent" | "hand") => mergeConflicts({
          ...asking(), conflict: false, reason: "held", resolution: resolution({ status: "reviewing", by, resolver_run: by === "hand" ? null : resolution({}).resolver_run,
            review_run: { id: 70, status, outcome: "", marker: "", error: "" } }),
        });
        const card = await openCard(true, reviewing("queued", "hand"));
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-resolution-how")).toHaveTextContent("Resolved by hand");
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-resolution-state")).toHaveTextContent("The resolution review is queued (run 70).");
        cleanup();
        const running = await openCard(true, reviewing("running", "agent"));
        expect(within(running).getByTestId("instance-CTA-1-merge-conflicts-resolution-state")).toHaveTextContent("The resolution review is running (run 70).");
      });

      it("says who is resolving it on the merge screen, links there, and asks nothing meanwhile (JSW-34)", async () => {
        const onScreen = resolution({ status: "resolving", by: "hand", started_by: "ada", resolver_run: null, screen: true });
        const card = await openCard(true, asking({ resolution: onScreen }));
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-resolution-state")).toHaveTextContent("ada is resolving it on the merge screen.");
        expect(within(card).getByRole("link", { name: "Open the merge screen" })).toHaveAttribute("href", "/projects/cta/instances/1/merge");
        expect(within(card).queryByTestId("instance-CTA-1-merge-conflicts-question")).toBeNull();
        cleanup();
        const pushed = resolution({ status: "reviewing", by: "hand", started_by: "ada", resolver_run: null, screen: true, pushed: true });
        const reviewed = await openCard(true, mergeConflicts({ ...asking(), conflict: false, reason: "held", resolution: pushed }));
        expect(within(reviewed).getByTestId("instance-CTA-1-merge-conflicts-resolution-how")).toHaveTextContent("Resolved by ada on the merge screen.");
      });

      it("shows a resolution that wasn't approved, and reviews it again once the machine no longer reads conflict", async () => {
        vi.mocked(workspace.requestResolution).mockResolvedValue({ merge: NO_MERGE });
        const failed = resolution({ status: "failed", error: "CHANGES REQUESTED — the migration renumbering lost a column", finished: "2026-11-27T11:00:00Z" });
        const card = await openCard(true, mergeConflicts({ ...asking(), conflict: false, reason: "the merge conflict's resolution wasn't approved", resolution: failed }));
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-failed")).toHaveTextContent(
          "The resolution wasn't approved: CHANGES REQUESTED — the migration renumbering lost a column");
        expect(within(card).queryByTestId("instance-CTA-1-merge-conflicts-question")).toBeNull();
        await userEvent.click(within(card).getByRole("button", { name: "Review the resolution again" }));
        expect(workspace.requestResolution).toHaveBeenCalledWith("cta", 1, { action: "review" });
      });

      it("asks again after a resolution that failed while the machine still reads conflict", async () => {
        const failed = resolution({ status: "failed", error: "CONFLICT NOT RESOLVED: both sides changed the same schema" });
        const card = await openCard(true, mergeConflicts({ ...asking(), resolution: failed }));
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-failed")).toHaveTextContent("both sides changed the same schema");
        expect(within(card).getByTestId("instance-CTA-1-merge-conflicts-question")).toBeInTheDocument();
        expect(within(card).queryByRole("button", { name: "Review the resolution again" })).toBeNull();
      });

      it("notes the approved resolution once the pause lifted", async () => {
        const approvedRes = resolution({ status: "approved", review_run: { id: 70, status: "done", outcome: "approved", marker: "APPROVED", error: "" } });
        setUp(true, withRow({ merge: mergeConflicts({ resolution: approvedRes }) }));
        renderApp("/projects/cta/instances");
        await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
        expect(await screen.findByTestId("instance-CTA-1-merge-conflicts-approved")).toHaveTextContent(
          "The resolution review approved the merge conflict's resolution (run 70).");
        expect(screen.queryByTestId("instance-CTA-1-merge-conflicts-paused")).toBeNull();
        expect(screen.queryByTestId("instance-CTA-1-conflict-merge-paused")).toBeNull();
      });

      it("shows a landing paused on the conflict, with why, and cancels it as a queued one", async () => {
        const paused = landing({ status: "paused", started: "2026-11-26T09:00:01Z", error: "paused by a merge conflict: conflicts with origin/development",
          steps: [{ step: "paused", ok: false, detail: "conflicts with origin/development", at: "" }] });
        setUp(true, withRow({ last_review: approved, last_landing: paused, machine, merge: asking() }));
        vi.mocked(workspace.cancelLanding).mockResolvedValue(landing({ status: "cancelled" }));
        vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "done", run: approved, asks: [] });
        renderApp("/projects/cta/instances");
        expect(await screen.findByTestId("instance-CTA-1-landing-live")).toHaveTextContent("Landing paused");
        expect(screen.getByTestId("instance-CTA-1-merge-landing-line")).toHaveTextContent("Paused: waits for the merge conflict's resolution.");
        expect(screen.getByTestId("instance-CTA-1-merge-landing-error")).toHaveTextContent("paused by a merge conflict: conflicts with origin/development");
        expect(screen.getByTestId("instance-CTA-1-merge-landing-steps")).toHaveTextContent("paused: conflicts with origin/development");
        await userEvent.click(screen.getByTestId("instance-CTA-1-summary"));
        expect(screen.queryByRole("button", { name: "Merge…" })).toBeNull();
        expect(workspace.getMergeCheck).not.toHaveBeenCalled();
        await userEvent.click(await screen.findByRole("button", { name: "Cancel the landing" }));
        expect(workspace.cancelLanding).toHaveBeenCalledWith("cta", 5);
      });

      it("says a resumed landing was carried on by a new one, and the new one what it carries on", async () => {
        setUp(false, withRow({ last_review: approved, last_landing: landing({ status: "resumed", resumed_by: 6, finished: "2026-11-26T10:00:00Z" }) }));
        renderApp("/projects/cta/instances");
        expect(await screen.findByTestId("instance-CTA-1-merge-landing-badge")).toHaveTextContent("Landing resumed");
        expect(screen.getByTestId("instance-CTA-1-merge-landing-line")).toHaveTextContent("Resumed as landing 6.");
        expect(screen.queryByTestId("instance-CTA-1-landing-live")).toBeNull();
      });

      it("says what a resuming landing carries on", async () => {
        setUp(false, withRow({ last_review: approved, last_landing: landing({ id: 6, resumes: 5, after: [] }) }));
        renderApp("/projects/cta/instances");
        expect(await screen.findByTestId("instance-CTA-1-merge-landing-resumes")).toHaveTextContent("Carries on landing 5, which paused on a merge conflict.");
        expect(screen.getByTestId("instance-CTA-1-merge-landing-line")).toHaveTextContent("Lands next.");
      });
    });
  });

  it("shows each run's worker profile, the team it took it from, and its cost, and old runs on the default model (JSW-20, JSW-61)", async () => {
    const executed = executorRun({ profile: PROFILES[2], model: "claude-opus-5-5", effort: "high", cost_usd: 1.2, team: "acme" });
    const reviewed = executorRun({ id: 10, kind: "reviewer", profile: null, model: "sonnet", effort: "high", cost_usd: 0.31, team: "built-in" });
    const old = executorRun({ id: 11, cost_usd: null });
    setUp(false, { ...INSTANCES, instances: [instance({ last_run: executed, last_review: reviewed }), instance({ id: 2, issue_key: "CTA-2", last_run: old })] });
    vi.mocked(setupApi.getRunStream).mockImplementation(async (_slug, id) => {
      const run = [executed, reviewed, old].find((r) => r.id === id)!;
      return { entries: [], offset: 0, status: run.status, run, asks: [] };
    });
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
    expect(await screen.findByTestId("instance-CTA-1-run-profile")).toHaveTextContent("opus-high · claude-opus-5-5, high");
    expect(screen.getByTestId("instance-CTA-1-run-meta")).toHaveTextContent("$1.20 API-equivalent");
    expect(screen.getByTestId("instance-CTA-1-run-profile-team")).toHaveTextContent("team acme");
    expect(screen.getByTestId("instance-CTA-1-review-profile")).toHaveTextContent(/^sonnet, high$/);
    expect(screen.getByTestId("instance-CTA-1-review-profile-team")).toHaveTextContent("team built-in");
    await userEvent.click(screen.getByTestId("instance-CTA-2-summary"));
    expect(await screen.findByTestId("instance-CTA-2-run-profile")).toHaveTextContent("default model");
    expect(screen.queryByTestId("instance-CTA-2-run-profile-team")).toBeNull(); // a run from before teams
    expect(screen.getByTestId("instance-CTA-2-run-meta")).not.toHaveTextContent("API-equivalent"); // no cost read
    await expectNoAxeViolations(screen.getByTestId("instances"));
  });

  it("lets staff pick another profile for one run, among those not retired (JSW-20)", async () => {
    setUp(true, { ...INSTANCES, instances: [instance({})] });
    const queued = executorRun({ id: 12, kind: "reviewer", status: "queued", started: null, finished: null, profile: PROFILES[0], model: "claude-fable-5-2", effort: "high" });
    vi.mocked(setupApi.requestExecutorRun).mockResolvedValue(queued);
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "queued", run: queued, asks: [] });
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
    await userEvent.click(screen.getByRole("button", { name: "Run the reviewer…" }));
    const dialog = await screen.findByRole("dialog", { name: "Review CTA-1's pull request?" });
    const picker = within(dialog).getByRole("combobox", { name: "Worker profile" });
    await waitFor(() => expect(picker).toHaveTextContent("Its team's profile"));
    await userEvent.click(picker);
    const options = await screen.findAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual([
      "Its team's profile", "fable-high · claude-fable-5-2, high",
      "fable-medium · claude-fable-5-2, medium", "opus-high · claude-opus-5-5, high", "sonnet-high · claude-sonnet-5-5, high",
    ]); // haiku-old is retired
    await userEvent.click(screen.getByRole("option", { name: "fable-high · claude-fable-5-2, high" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Review it" }));
    expect(setupApi.requestExecutorRun).toHaveBeenCalledWith("cta", 1, "", "reviewer", 4);
    expect(await screen.findByTestId("instance-CTA-1-review-profile")).toHaveTextContent("fable-high · claude-fable-5-2, high");
  });

  it("folds wiped and gone instances under Wiped (n), newest first, each its record read only (JSW-26)", async () => {
    const wipe = op({ id: 30, action: "wipe", requested_by: "admin", finished: "2026-11-26T15:56:28Z", left: ["the branch feature/CTA-273-x: not the issue's own, kept"] });
    const start = op({ id: 29, action: "start", finished: "2026-11-26T12:00:00Z" });
    const wiped = instance({
      id: 20, issue_key: "CTA-273", worktree_path: "/w/worktree-CTA-273", branch: "feature/CTA-273-x", n: 78, state: "wiped",
      retired_at: "2026-11-26T15:56:28Z", retired_by: "admin", ops: [wipe, start], last_op: wipe, status_text: "", owner: "",
      refusals: { start: "this instance was wiped: it is kept read-only", stop: "this instance was wiped: it is kept read-only",
        teardown: "this instance was wiped: it is kept read-only", wipe: "this instance was wiped: it is kept read-only" },
      last_run: executorRun({ id: 40, issue_key: "CTA-273", checkout_path: "/w/worktree-CTA-273", instance: 20, revisable: true }),
    });
    const gone = instance({ id: 21, issue_key: "CTA-2", worktree_path: "/w/CTA-2", branch: "", n: 57, state: "gone", retired_at: "2026-11-26T08:13:42Z", ops: [], status_text: "" });
    // The list sends kept rows light; a row's record is read for it when it is opened.
    setUp(true, { ...INSTANCES, kept: [summary(gone, null), summary(wiped, wipe.left)] });
    vi.mocked(workspace.getInstance).mockImplementation(async (_slug, id) => (id === 20 ? wiped : gone));
    vi.mocked(workspace.getInstanceOpLog).mockImplementation(async (_slug, _id, opId) =>
      opId === 30 ? { text: "$ repos.sh remove-check\nsafe=yes\nwiped", truncated: false }
        : { text: "", truncated: false, error: "its log was removed with the instance home", removed: true });
    renderApp("/projects/cta/instances");
    const section = await screen.findByTestId("instances-kept");
    // The live rows as before; the kept ones only in the folded section, after them.
    expect(screen.getByTestId("instance-CTA-1")).toBeInTheDocument();
    expect(screen.queryByTestId("instance-CTA-273")).not.toBeInTheDocument();
    expect(within(section).getByRole("button", { name: /Wiped \(2\)/ })).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(screen.getByTestId("instances-kept-summary"));
    const rows = within(section).getAllByTestId(/^kept-\d+$/);
    expect(rows.map((r) => r.dataset.testid)).toEqual(["kept-20", "kept-21"]); // newest wipe first
    expect(screen.getByTestId("kept-20-state")).toHaveTextContent("Wiped");
    expect(screen.getByTestId("kept-21-state")).toHaveTextContent("Gone");
    expect(screen.getByTestId("kept-20-summary")).toHaveTextContent("left: 1");
    expect(workspace.getInstance).not.toHaveBeenCalled(); // nothing read until a row is opened

    await userEvent.click(screen.getByTestId("kept-20-summary"));
    const record = await screen.findByTestId("kept-20-record");
    expect(workspace.getInstance).toHaveBeenCalledWith("cta", 20);
    expect(within(record).getByTestId("kept-20-record-explain")).toHaveTextContent("Instance 78 was wiped from here");
    expect(within(record).getByTestId("kept-20-record-retired")).toHaveTextContent("by admin");
    expect(within(record).getByRole("link", { name: "Open the issue's view" })).toHaveAttribute("href", "/issues/CTA-273");
    expect(within(record).getByTestId("kept-20-record-facts-branch")).toHaveTextContent("feature/CTA-273-x");
    expect(within(record).getByTestId("kept-20-record-left")).toHaveTextContent("not the issue's own, kept");
    // Read only: no stack action, no run, follow-up or merge offered.
    for (const name of ["Start", "Stop", "Tear down", "Wipe…", "Run the executor…", "Run the reviewer…", "Merge…", "Ask for changes…"]) {
      expect(within(record).queryByRole("button", { name })).not.toBeInTheDocument();
    }
    // The wipe's log outlives the home; the start's says it went with it.
    await userEvent.click(within(screen.getByTestId("kept-20-record-op-30")).getByRole("button", { name: "Show the log" }));
    expect(await screen.findByTestId("kept-20-record-op-30-log")).toHaveTextContent("safe=yes");
    await userEvent.click(within(screen.getByTestId("kept-20-record-op-29")).getByRole("button", { name: "Show the log" }));
    expect(await screen.findByTestId("kept-20-record-op-29-log")).toHaveTextContent("Its log was removed with the instance home.");

    await userEvent.click(screen.getByTestId("kept-21-summary"));
    expect(await screen.findByTestId("kept-21-record-retired")).toHaveTextContent("Found gone");
    expect(screen.queryByTestId("kept-21-record-left")).not.toBeInTheDocument();
    expect(screen.getByTestId("kept-21-record-ops")).toHaveTextContent("No op of it is recorded.");
    await expectNoAxeViolations(screen.getByTestId("instances"));
  });

  it("names the kept section and its record in Hebrew", async () => {
    await i18n.changeLanguage("he");
    const wiped = instance({ id: 20, issue_key: "CTA-273", n: 78, state: "wiped", retired_at: "2026-11-26T15:56:28Z", retired_by: "admin", ops: [] });
    setUp(false, { ...INSTANCES, kept: [summary(wiped, ["the home /h: in use", "the branch b: kept"])] });
    vi.mocked(workspace.getInstance).mockResolvedValue(wiped);
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByTestId("instances-kept-summary"));
    expect(screen.getByTestId("instances-kept")).toHaveTextContent("נמחקו (1)");
    await userEvent.click(screen.getByTestId("kept-20-summary"));
    expect(await screen.findByTestId("kept-20-record-explain")).toHaveTextContent("מופע 78 נמחק מכאן");
    expect(screen.getByTestId("kept-20-state")).toHaveTextContent("נמחק");
    expect(screen.getByTestId("kept-20-summary")).toHaveTextContent("נשארו: 2");
  });

  it("says when a kept row's record can't be read", async () => {
    const wiped = instance({ id: 20, issue_key: "CTA-273", state: "wiped", retired_at: "2026-11-26T15:56:28Z", ops: [] });
    setUp(false, { ...INSTANCES, kept: [summary(wiped, [])] });
    vi.mocked(workspace.getInstance).mockRejectedValue(new ApiError(500, "boom", {}));
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByTestId("instances-kept-summary"));
    expect(screen.getByTestId("kept-20-summary")).not.toHaveTextContent("left:");
    await userEvent.click(screen.getByTestId("kept-20-summary"));
    expect(await screen.findByTestId("kept-20-record-error")).toHaveTextContent("Its record couldn't be read.");
  });

  it("shows a refused read as the server said it", async () => {
    setUp(true);
    vi.mocked(workspace.refreshInstances).mockRejectedValue(new ApiError(403, "staff session required", { error: "staff session required" }));
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByRole("button", { name: "Read them now" }));
    expect(await screen.findByTestId("instances-refused")).toHaveTextContent("staff session required");
  });

  it("warns when the project's resources clash with another stack, as the check said it", async () => {
    setUp(false, { ...INSTANCES, resource_clashes: [{ name: "port_block", status: "FAIL", detail: "20500-21499 overlaps ths (21000-21999)" }] });
    renderApp("/projects/cta/instances");
    const alert = await screen.findByTestId("instances-resource-clash");
    expect(alert).toHaveTextContent("port_block: 20500-21499 overlaps ths (21000-21999)");
    expect(within(alert).getByRole("link", { name: "See every project's resources" })).toHaveAttribute("href", "/resources");
  });

  it("says so when the instances can't be loaded", async () => {
    setUp(false);
    vi.mocked(workspace.getInstances).mockRejectedValue(new ApiError(500, "boom"));
    renderApp("/projects/cta/instances");
    expect(await screen.findByTestId("instances-error")).toHaveTextContent("The instances could not be loaded.");
  });
});

describe("on an instance (JSW-29)", () => {
  const COPY = "instance 121 on pc1 is a copy to look at and QA, and never writes to the real world, so it doesn't act on a worktree: do it in the main app (http://127.0.0.1:8790/projects/cta/instances)";
  const approved = executorRun({ id: 41, kind: "reviewer", outcome: "approved", marker: "APPROVED — ready to merge" });
  const DATA: Instances = {
    ...INSTANCES,
    instances: [
      // The worktree the instance runs from: refused too (JSW-126, no "is it my own?" exception left).
      instance({ state: "absent", status_exit: 1, read_only: COPY, refusals: { start: COPY, stop: COPY, teardown: COPY, wipe: COPY }, landing_refusal: COPY }),
      instance({
        id: 3, issue_key: "CTA-9", worktree_path: "/w/worktree-CTA-9", branch: "feature/CTA-9-x", n: 48, state: "absent", status_exit: 1,
        owner: "", read_only: COPY, refusals: { start: COPY, stop: COPY, teardown: COPY, wipe: COPY }, landing_refusal: COPY,
        last_review: approved,
      }),
    ],
  };
  const asInstance = () => {
    setUp(true, DATA);
    vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: true, username: "s", is_staff: true, instance: "121", station: "pc1", main_url: "http://127.0.0.1:8790" });
  };

  it("says it is an instance, and shows another worktree's actions disabled with the hint, not hidden", async () => {
    asInstance();
    renderApp("/projects/cta/instances");
    const banner = await screen.findByTestId("layout-instance-banner");
    expect(banner).toHaveTextContent("Instance 121 on pc1: a copy, not the real app");
    expect(banner).toHaveTextContent("It never writes to the real world");
    expect(screen.getByTestId("layout-instance-banner-main")).toHaveAttribute("href", "http://127.0.0.1:8790");

    // The assigner plans from the main checkout: never on an instance.
    expect(await screen.findByRole("button", { name: "Plan work…" })).toBeDisabled();
    expect(screen.getByTestId("assigner-run-copy-hint")).toHaveTextContent("An instance doesn't run the assigner");

    await userEvent.click(screen.getByTestId("instance-CTA-9-summary"));
    for (const action of ["start", "stop", "teardown", "wipe"]) expect(screen.getByTestId(`instance-CTA-9-${action}`)).toBeDisabled();
    expect(screen.getByTestId("instance-CTA-9-copy-hint")).toHaveTextContent("Instance 121 on pc1 is a copy: do this in the main app.");
    expect(screen.getByTestId("instance-CTA-9-copy-hint-main")).toHaveAttribute("href", "http://127.0.0.1:8790");
    expect(screen.getByTestId("instance-CTA-9-copy-hint")).toHaveAttribute("title", COPY);
    expect(within(screen.getByTestId("instance-CTA-9-run")).getByRole("button", { name: "Run the executor…" })).toBeDisabled();
    expect(screen.getByTestId("instance-CTA-9-run-copy-hint")).toBeInTheDocument();
    // Its reviewer run, still going here: its stop shows disabled too.
    expect(within(screen.getByTestId("instance-CTA-9-review")).getByRole("button", { name: "Stop the run" })).toBeDisabled();
    expect(within(screen.getByTestId("instance-CTA-9-merge")).getByRole("button", { name: "Merge…" })).toBeDisabled();
    expect(screen.getByTestId("instance-CTA-9-merge-copy-hint")).toBeInTheDocument();
    await expectNoAxeViolations(screen.getByTestId("instance-CTA-9"));
  });

  it("turns its own worktree's actions off too: an instance never writes to the real world (JSW-126)", async () => {
    asInstance();
    renderApp("/projects/cta/instances");
    await userEvent.click(await screen.findByTestId("instance-CTA-1-summary"));
    expect(screen.getByTestId("instance-CTA-1-start")).toBeDisabled();
    expect(within(screen.getByTestId("instance-CTA-1-run")).getByRole("button", { name: "Run the executor…" })).toBeDisabled();
    expect(screen.getByTestId("instance-CTA-1-copy-hint")).toHaveTextContent("Instance 121 on pc1 is a copy");
    expect(screen.getByTestId("instance-CTA-1-run-copy-hint")).toBeInTheDocument();
  });

  it("shows nothing of it on the main app", async () => {
    setUp(true);
    renderApp("/projects/cta/instances");
    await screen.findByTestId("instances");
    expect(screen.queryByTestId("layout-instance-banner")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Plan work…" })).toBeEnabled();
  });
});
