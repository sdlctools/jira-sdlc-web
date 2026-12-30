import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import i18n from "../../i18n";
import type { ActiveIssue, ActiveIssues, IssueInstance, IssueWork, Landing, Project, StationRun } from "../../api/types";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  requestExecutorRun: vi.fn(),
  getRunStream: vi.fn(),
  reviseRun: vi.fn(),
  resumeRun: vi.fn(), getRun: vi.fn(),
}));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getIssueWork: vi.fn(),
  getActiveIssues: vi.fn(),
  listIssues: vi.fn(),
  listProjects: vi.fn(),
  requestInstanceOp: vi.fn(),
  getMergeCheck: vi.fn(),
  requestResolution: vi.fn(),
  getPlaygroundChat: vi.fn(),
  getPlaygroundAgents: vi.fn(),
}));
vi.mock("../../api/grants", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/grants")>()),
  getGrants: vi.fn(),
  setGrant: vi.fn(),
  clearGrant: vi.fn(),
}));
vi.mock("../../api/profiles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/profiles")>()),
  getProfiles: vi.fn(),
}));
vi.mock("../../api/review", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/review")>()),
  getIssueReview: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as grantsApi from "../../api/grants";
import * as profilesApi from "../../api/profiles";
import * as reviewApi from "../../api/review";
import * as setupApi from "../../api/setup";
import type { SetupRun } from "../../api/setup";
import * as workspace from "../../api/workspace";
import { baseRow, grant, grantsPayload, mergeConflicts, mergeGrant, NO_MERGE } from "../../test/mergeConflicts";
import { PROFILES } from "../../test/profiles";
import { appEvent, installEventSource, openEventStream, openStreams } from "../../test/eventSource";
import { LIVE_POLL_MS } from "../shared/pollPeriods";
import { RUN_DEFAULTS, served } from "../../test/runs";
import { batch, leadCaller, playgroundAgents, subagent } from "../../test/subagents";

const run = (over: Partial<SetupRun>): SetupRun => served({
  id: 8, kind: "executor", status: "done", requested_by: "s", note: "", created: "2026-11-26T08:00:00Z",
  started: "2026-11-26T08:00:05Z", finished: "2026-11-26T08:20:00Z", session_id: "5e1d", exit_code: 0, outcome: "", marker: "",
  pr_url: "", cost_usd: 1.2, error: "", waiting: 0, revises: null, revisable: false, issue_key: "JSW-18",
  checkout_path: "/w/worktree-JSW-18", instance: null, issue_keys: [], landing_review: null, profile: null, model: "", effort: "", ...RUN_DEFAULTS, ...over,
});

const instance = (over: Partial<IssueInstance>): IssueInstance => ({
  id: 4, kind: "issue", worktree_path: "/w/worktree-JSW-20", branch: "feature/JSW-20-profiles", issue_key: "JSW-20", n: 58,
  state: "running", owner: "/w/worktree-JSW-20", home: "/h/.local/state/jsw/i58", status_exit: 0, status_text: "api answers",
  conflicts: [], urls: { "web app": "http://i58.localhost:23173" }, checked_at: "2026-11-26T08:00:00Z", last_op: null,
  refusals: { start: "", stop: "", teardown: "stop it first: teardown refuses while a service runs", wipe: "stop it first: a wipe tears the instance down" },
  last_run: null, last_review: null, issue: { status: "In Review", done: false }, last_landing: null,
  landing_refusal: "", behind: [], machine: null, created: "2026-11-26T07:00:00Z", retired_at: null, retired_by: "", ops: null, read_only: "", merge: NO_MERGE, ...over,
});

const landing = (over: Partial<Landing>): Landing => ({
  id: 3, issue_key: "JSW-18", status: "done", requested_by: "s", created: "2026-11-26T09:00:00Z", started: "2026-11-26T09:00:01Z",
  finished: "2026-11-26T09:02:00Z", steps: [{ step: "merge", ok: true, detail: "merged sdlctools/jira-sdlc-web#22", at: "2026-11-26T09:01:00Z" }],
  merged: ["https://github.com/sdlctools/jira-sdlc-web/pull/22"], tips: [], error: "", after: [], resumes: null, resumed_by: null, ...over,
});

/** JSW-18: planned, executed, reviewed and merged; its worktree since wiped. */
const WIPED: IssueWork = {
  key: "JSW-18",
  read_only: "",
  project: { slug: "jsw", name: "jira-sdlc workspace", jira_key: "JSW", jira_url: "coolapp-dev.atlassian.net" },
  issue: {
    key: "JSW-18", project: "jsw", summary: "Ops survive a Dagster restart", type: "Story", status: "Done", assignee: "Executor",
    priority: "Medium", parent_key: "", kind: "issue", created: "2026-11-24T10:00:00.000+0200", updated: "2026-11-25T10:00:00.000+0200",
    status_changes: [
      { at: "2026-11-24T10:00:00.000+0200", from_status: "", to_status: "To Do" },
      { at: "2026-11-24T11:00:00.000+0200", from_status: "To Do", to_status: "In Progress" },
    ],
  },
  done_status: "Done",
  done: true,
  subtasks: [{ key: "JSW-31", summary: "A follow-up", status: "To Do" }],
  story: false,
  parent_kind: "",
  instances: [],
  shown: null,
  runs: {
    assigner: [run({ id: 2, kind: "assigner", issue_key: "", checkout_path: "", issue_keys: ["JSW-17", "JSW-18"], note: "Plan the ops' recovery." })],
    executor: [run({ id: 8, pr_url: "https://github.com/sdlctools/jira-sdlc-web/pull/22" }), run({ id: 5, status: "failed", error: "boom" })],
    reviewer: [run({ id: 9, kind: "reviewer", outcome: "approved", marker: "APPROVED — ops recover" })],
  },
  landings: [landing({}), landing({ id: 1, status: "failed", error: "checks red", merged: [], steps: [] })],
  conversations: [],
  where: { branch: "feature/JSW-18-x", worktree: "/w/worktree-JSW-18" },
  prs: ["https://github.com/sdlctools/jira-sdlc-web/pull/22"],
  cost: { usd: 2.4, measured: 2, runs: 3 },
  live: "",
  waiting_on: "",
  running: false,
  station_runs: [],
};

/** JSW-20: in flight, its instance running. */
const LIVE: IssueWork = {
  ...WIPED,
  key: "JSW-20",
  issue: { ...WIPED.issue!, key: "JSW-20", summary: "Worker profiles", status: "In Review", status_changes: [] },
  done: false,
  subtasks: [],
  instances: [instance({}), instance({ id: 2, n: 58, state: "stale", worktree_path: "/w/old-JSW-20", behind: null, landing_refusal: null, created: "2026-11-20T07:00:00Z" })],
  shown: 4,
  runs: { assigner: [], executor: [run({ id: 11, issue_key: "JSW-20", instance: 4 })], reviewer: [] },
  landings: [],
  where: { branch: "feature/JSW-20-profiles", worktree: "/w/worktree-JSW-20" },
  prs: [],
  cost: { usd: null, measured: 0, runs: 1 },
};

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

const setUp = (staff: boolean, work: IssueWork) => {
  signIn(staff);
  vi.mocked(workspace.getIssueWork).mockResolvedValue(work);
  vi.mocked(profilesApi.getProfiles).mockResolvedValue({ profiles: PROFILES });
  vi.mocked(grantsApi.getGrants).mockResolvedValue(grantsPayload());
  vi.mocked(setupApi.getRunStream).mockImplementation(async (_slug, id) => {
    const all = [...work.runs.assigner, ...work.runs.executor, ...work.runs.reviewer];
    const found = all.find((r) => r.id === id)!;
    return { entries: [{ kind: "text", text: `transcript of run ${id}` }], offset: 10, status: found.status, run: found, asks: [] };
  });
};

beforeEach(() => vi.clearAllMocks());
afterEach(() => vi.useRealTimers());

describe("the issue view", () => {
  it("shows the issue's header and its overview: Jira fields, history, sub-tasks, PRs and cost", async () => {
    setUp(false, WIPED);
    renderApp("/issues/JSW-18");
    const overview = await screen.findByTestId("issue-overview");
    expect(screen.getByRole("heading", { level: 1, name: "JSW-18" })).toBeInTheDocument();
    expect(screen.getByTestId("issue-summary")).toHaveTextContent("Ops survive a Dagster restart");
    await waitFor(() => expect(document.title).toMatch(/^JSW-18 — Issue/));
    expect(screen.getByTestId("issue-jira")).toHaveAttribute("href", "https://coolapp-dev.atlassian.net/browse/JSW-18");
    expect(screen.getByTestId("issue-project-link")).toHaveAttribute("href", "/projects/jsw");
    expect(screen.getByRole("tab", { name: "Overview", selected: true })).toBeInTheDocument();
    expect(within(overview).getByTestId("issue-fields-assignee")).toHaveTextContent("Executor");
    expect(within(overview).getByTestId("issue-subtask-JSW-31")).toHaveAttribute("href", "/issues/JSW-31");
    expect(within(overview).getByTestId("issue-history")).toHaveTextContent("Created as To Do");
    expect(within(overview).getByTestId("issue-history")).toHaveTextContent("To Do → In Progress");
    expect(within(overview).getByRole("link", { name: "sdlctools/jira-sdlc-web/pull/22" })).toBeInTheDocument();
    expect(within(overview).getByTestId("issue-cost")).toHaveTextContent("$2.40 (API-equivalent) over 2 of its 3 executor and reviewer runs");
    await expectNoAxeViolations(overview);
  });

  it("links a story to its page only when the server says it is one, never from its Jira type (JSW-73)", async () => {
    // A single-issue Jira Story (no features): an ordinary issue, no story page.
    setUp(false, { ...WIPED, subtasks: [], story: false });
    const { unmount } = renderApp("/issues/JSW-18");
    expect(await screen.findByTestId("issue-overview")).toBeInTheDocument();
    expect(screen.queryByTestId("issue-story-link")).toBeNull();
    unmount();
    setUp(false, { ...WIPED, story: true });
    renderApp("/issues/JSW-18");
    expect(await screen.findByTestId("issue-story-link")).toHaveAttribute("href", "/stories/JSW-18");
  });

  it("opens an Epic's page in its place, whatever the tab: no stages, no Approve (JSW-96)", async () => {
    setUp(false, { ...WIPED, issue: { ...WIPED.issue!, type: "Epic", kind: "epic" } });
    const { router } = renderApp("/issues/JSW-18/executor");
    await waitFor(() => expect(router.state.location.pathname).toBe("/epics/JSW-18"));
    expect(screen.queryByTestId("issue-stages")).toBeNull();
  });

  it("links the parent to its own page by its kind (JSW-96)", async () => {
    setUp(false, { ...WIPED, issue: { ...WIPED.issue!, parent_key: "JSW-84" }, parent_kind: "epic" });
    const { unmount } = renderApp("/issues/JSW-18");
    expect(await screen.findByTestId("issue-parent")).toHaveAttribute("href", "/epics/JSW-84");
    unmount();
    setUp(false, { ...WIPED, issue: { ...WIPED.issue!, parent_key: "JSW-70" }, parent_kind: "story" });
    renderApp("/issues/JSW-18");
    expect(await screen.findByTestId("issue-parent")).toHaveAttribute("href", "/stories/JSW-70");
  });

  it("names the backlog request it was planned from, its team and the team's changes, and each run's team (JSW-61)", async () => {
    setUp(false, {
      ...LIVE,
      runs: { ...LIVE.runs, executor: [run({ id: 11, issue_key: "JSW-20", instance: 4, profile: PROFILES[2], model: "claude-opus-5-5", effort: "high", team: "beta" })] },
      request: {
        id: 9, title: "Queue fixes", status: "planned", project: "jsw", team: { id: 8, name: "beta" },
        team_changes: [{ by: "s", at: "2026-11-28T12:00:00Z", from: "acme", to: "beta" }],
      },
    });
    renderApp("/issues/JSW-20");
    const overview = await screen.findByTestId("issue-overview");
    expect(within(overview).getByRole("link", { name: "Queue fixes" })).toHaveAttribute("href", "/projects/jsw/backlog?request=9");
    expect(within(overview).getByTestId("issue-request-team-name")).toHaveTextContent("beta");
    expect(within(overview).getByTestId("issue-request-team-changes")).toHaveTextContent("acme → beta, by s");
    await expectNoAxeViolations(overview);
    await userEvent.click(screen.getByRole("tab", { name: /Executor/ }));
    expect(await screen.findByTestId(/-numbers-team$/)).toHaveTextContent("beta");
  });

  it.each([["en", "The app stopped this instance"], ["he", "האפליקציה עצרה את המופע הזה"]])(
    "says where the page opens that the app stopped the landed issue's instance (%s)", async (language, said) => {
      await i18n.changeLanguage(language);
      const stop = {
        id: 7, action: "stop" as const, status: "done" as const, requested_by: "app: landed", reason: "landed", prior_state: "running",
        created: "2026-11-26T08:00:00Z", started: "2026-11-26T08:00:05Z", finished: "2026-11-26T08:01:00Z", exit_code: 0,
        failed_step: "", error: "", urls: {}, left: [], has_log: true,
      };
      setUp(false, { ...LIVE, instances: [instance({ state: "stopped", status_exit: 1, last_op: stop }), ...LIVE.instances.slice(1)] });
      renderApp("/issues/JSW-20");
      expect(await screen.findByTestId("issue-instance-landed")).toHaveTextContent(said);
    });

  it("shows no request where the issue wasn't planned from one (JSW-61)", async () => {
    setUp(false, { ...LIVE, request: null });
    renderApp("/issues/JSW-20");
    const overview = await screen.findByTestId("issue-overview");
    expect(within(overview).queryByTestId("issue-request-link")).toBeNull();
    expect(within(overview).queryByTestId("issue-request-team")).toBeNull();
  });

  it("shows its stages under the title and above the tabs, on every tab (JSW-57)", async () => {
    const stages: IssueWork["stages"] = [
      { id: "planned", state: "done", tone: "", at: "2026-11-24T08:00:00Z", who: { name: "s", kind: "user" }, count: 1, run: null,
        landing: null, prs: [], doing: "", action: "", ask: null, station: null, reason: "", note: "" },
      { id: "pr_merged", state: "now", tone: "", at: null, who: null, count: 0, run: null, landing: null,
        prs: [{ url: "https://github.com/sdlctools/jira-sdlc-web/pull/22", slug: "sdlctools/jira-sdlc-web", number: 22 }],
        doing: "", action: "merge", ask: null, station: null, reason: "", note: "" },
    ];
    setUp(false, { ...WIPED, stages });
    renderApp("/issues/JSW-18/conversations");
    const strip = await screen.findByRole("list", { name: "The issue's stages" });
    const tabs = screen.getByRole("tablist", { name: "The issue's work" });
    const title = screen.getByRole("heading", { level: 1, name: "JSW-18" });
    // In the page's order: the title, then the strip, then the tabs.
    expect(title.compareDocumentPosition(strip) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(strip.compareDocumentPosition(tabs) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(strip).getByRole("link", { name: "Merge #22" })).toHaveAttribute("href", "/issues/JSW-18/landing");
  });

  it("moves its stages on the issue's events, as the rest of the view (JSW-57)", async () => {
    installEventSource();
    const base = { tone: "" as const, at: null, who: null, count: 0, run: null, landing: null, prs: [], doing: "" as const, ask: null,
      station: null, reason: "" as const, note: "" };
    setUp(false, { ...WIPED, done: false, stages: [
      { ...base, id: "executor", state: "now", doing: "running", action: "" },
      { ...base, id: "reviewer", state: "next", action: "" },
    ] });
    renderApp("/issues/JSW-18");
    await waitFor(() => expect(screen.getByTestId("issue-stages-executor")).toHaveAttribute("aria-current", "step"));
    const stream = openEventStream();
    vi.mocked(workspace.getIssueWork).mockResolvedValue({ ...WIPED, done: false, stages: [
      { ...base, id: "executor", state: "done", action: "", count: 1 },
      { ...base, id: "reviewer", state: "now", action: "start" },
    ] });
    stream.send(appEvent({ type: "run.finished", issue_key: "JSW-18", project_slug: "jsw", subject_type: "Run" }));
    await waitFor(() => expect(screen.getByTestId("issue-stages-reviewer")).toHaveAttribute("aria-current", "step"));
    expect(screen.getByTestId("issue-stages-executor")).toHaveAttribute("data-state", "done");
    expect(within(screen.getByTestId("issue-stages-reviewer")).getByRole("link", { name: "Start the reviewer" })).toHaveAttribute("href", "/issues/JSW-18/reviewer");
  });

  it("redirects an unknown tab to the overview, and says when nothing names the key", async () => {
    setUp(false, WIPED);
    const { router } = renderApp("/issues/JSW-18/nope");
    await screen.findByTestId("issue-overview");
    expect(router.state.location.pathname).toBe("/issues/JSW-18");

    vi.mocked(workspace.getIssueWork).mockRejectedValue(new ApiError(404, "nothing here names JSW-99", { error: "nothing here names JSW-99" }));
    renderApp("/issues/JSW-99");
    expect(await screen.findByTestId("issue-error")).toHaveTextContent("Nothing here names JSW-99");
  });

  it("shows an executor run that reached its context limit as that, and starts the next round fresh with its report", async () => {
    const full = run({ id: 11, issue_key: "JSW-20", instance: 4, status: "failed", exit_code: 0, outcome: "context_limit", revisable: true,
      error: "reached its context limit (905,000 tokens): its report says what is left to do",
      context_stop: { at: "2026-12-26T10:00:00Z", context: 905_000, limit: 900_000, by: "run" }, room: { context: 905_000, limit: 900_000, state: "none" } });
    setUp(true, { ...LIVE, runs: { ...LIVE.runs, executor: [full] } });
    vi.mocked(setupApi.getRun).mockResolvedValue({ ...full, report: "The parser is done.\n\nLeft to do: the export's rows." } as never);
    renderApp("/issues/JSW-20/executor");
    const tab = await screen.findByTestId("issue-executor");
    const box = await within(tab).findByTestId("issue-executor-run-context-limit");
    expect(box).toHaveTextContent("It didn't fail: the next round is a fresh run that starts with this report.");
    expect(await within(box).findByTestId("issue-executor-run-context-limit-report")).toHaveTextContent("Left to do: the export's rows.");
    expect(within(tab).getByTestId("issue-executor-row-11-status")).toHaveTextContent("Reached its context limit");
    for (const id of ["error", "revise", "fresh"]) expect(within(tab).queryByTestId(`issue-executor-run-${id}`)).toBeNull();
    await userEvent.click(within(box).getByRole("button", { name: "Start fresh with its report…" }));
    expect((await screen.findByTestId("issue-executor-run-note-input") as HTMLTextAreaElement).value).toBe(
      "Run 11 did this until it reached its context limit; go on from there. Its work is in this place already. Its report:\n\n> The parser is done.\n> \n> Left to do: the export's rows.");
  });

  it("shows an executor run stopped on the usage limit as such, and resumes it after the reset (JSW-47)", async () => {
    const stopped = run({ id: 11, issue_key: "JSW-20", instance: 4, status: "failed", exit_code: 1, outcome: "limit_stopped", revisable: true,
      resumable: true, error: "stopped on the usage limit (seven_day), resets …",
      limit: { window: "seven_day", resets_at: new Date(Date.now() + 5 * 3600_000).toISOString() } });
    setUp(true, { ...LIVE, runs: { ...LIVE.runs, executor: [stopped] } });
    const waiting = run({ id: 12, issue_key: "JSW-20", instance: 4, status: "queued", finished: null, started: null, revises: 11,
      limit_resume: true, not_before: stopped.limit!.resets_at });
    vi.mocked(setupApi.resumeRun).mockResolvedValue(waiting);
    renderApp("/issues/JSW-20/executor");
    const tab = await screen.findByTestId("issue-executor");
    const notice = await within(tab).findByTestId("issue-executor-run-limit");
    expect(notice).toHaveTextContent("7-day limit stopped this run; it didn't crash");
    expect(within(tab).getByTestId("issue-executor-row-11-status")).toHaveTextContent("Stopped: usage limit");
    expect(within(tab).queryByTestId("issue-executor-run-error")).not.toBeInTheDocument();
    await userEvent.click(within(notice).getByRole("button", { name: "Resume after the reset" }));  // before the reset
    expect(setupApi.resumeRun).toHaveBeenCalledWith("jsw", 11, false);
  });

  it("offers Resume now beside Resume after the reset, and on the resume waiting for it (JSW-65)", async () => {
    const resets = new Date(Date.now() + 5 * 3600_000).toISOString();
    const stopped = run({ id: 11, issue_key: "JSW-20", instance: 4, status: "failed", exit_code: 1, outcome: "limit_stopped", revisable: true,
      resumable: true, error: "stopped on the usage limit (five_hour), resets …", limit: { window: "five_hour", resets_at: resets } });
    setUp(true, { ...LIVE, runs: { ...LIVE.runs, executor: [stopped] } });
    const held = run({ id: 12, issue_key: "JSW-20", instance: 4, status: "queued", finished: null, started: null, revises: 11,
      limit_resume: true, not_before: resets });
    vi.mocked(setupApi.resumeRun).mockResolvedValue(held);
    renderApp("/issues/JSW-20/executor");
    const tab = await screen.findByTestId("issue-executor");
    const notice = await within(tab).findByTestId("issue-executor-run-limit");
    const now = within(notice).getByRole("button", { name: "Resume now" });
    expect(now.parentElement).toHaveAttribute("title", expect.stringContaining("your word that the usage window is open"));
    await userEvent.click(now);
    expect(setupApi.resumeRun).toHaveBeenCalledWith("jsw", 11, true);
    // The resume waits for the reset: Resume now on it releases it (the stopped run's resume, now).
    const scheduled = await within(tab).findByTestId("issue-executor-run-scheduled");
    expect(scheduled).toHaveTextContent("Resumes after the reset: starts at");
    vi.mocked(setupApi.resumeRun).mockClear();
    await userEvent.click(within(tab).getByTestId("issue-executor-run-scheduled-resume-now"));
    expect(setupApi.resumeRun).toHaveBeenCalledWith("jsw", 11, true);
  });

  it("shows a wiped issue's executor runs and transcripts read only, and says why runs aren't offered", async () => {
    // Its runs ended with a session, so they could be revised, but not without a worktree: nothing is offered.
    const revisable = { ...WIPED.runs, executor: WIPED.runs.executor.map((r) => ({ ...r, revisable: true })) };
    setUp(true, { ...WIPED, runs: revisable });
    renderApp("/issues/JSW-18/executor");
    const tab = await screen.findByTestId("issue-executor");
    expect(within(tab).getByTestId("issue-executor-no-instance")).toHaveTextContent("never planned with one, or its worktree was wiped");
    expect(await within(tab).findByText("transcript of run 8")).toBeInTheDocument();
    expect(within(tab).getByTestId("issue-executor-run-pr")).toHaveTextContent("pull/22");
    // Staff, but no worktree: no run, no follow-up, no stop (the notice above says why).
    expect(within(tab).queryByRole("button", { name: "Run the executor…" })).not.toBeInTheDocument();
    expect(within(tab).queryByRole("button", { name: "Ask for changes…" })).not.toBeInTheDocument();
    expect(within(tab).queryByRole("button", { name: "Stop the run" })).not.toBeInTheDocument();
    // Every run is the same row, newest first, with its order; the latest open, an earlier one opening to its transcript.
    expect(within(tab).getByTestId("issue-executor-row-8-order")).toHaveTextContent("2 of 2 · latest");
    expect(within(tab).getByTestId("issue-executor-row-5-order")).toHaveTextContent("1 of 2");
    expect(within(tab).getByTestId("issue-executor-row-8-summary")).toHaveAttribute("aria-expanded", "true");
    expect(within(tab).getByTestId("issue-executor-row-5-summary")).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(within(tab).getByTestId("issue-executor-row-5-summary"));
    expect(await within(tab).findByText("transcript of run 5")).toBeInTheDocument();
    expect(within(tab).getByTestId("issue-executor-row-5-panel-error")).toHaveTextContent("boom");
    await expectNoAxeViolations(tab);
  });

  it("shows a wiped issue's reviewer verdict read only, and its stack and landing without an instance", async () => {
    setUp(true, { ...WIPED, runs: { ...WIPED.runs, reviewer: WIPED.runs.reviewer.map((r) => ({ ...r, revisable: true })) } });
    renderApp("/issues/JSW-18/reviewer");
    expect(await screen.findByTestId("issue-reviewer-run-verdict")).toHaveTextContent("APPROVED — ops recover");
    expect(screen.getByTestId("issue-reviewer-no-instance")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ask the reviewer…" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Run the reviewer…" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Stack" }));
    expect(await screen.findByTestId("issue-stack-none")).toHaveTextContent("never planned with one");
    await userEvent.click(screen.getByRole("tab", { name: "Landing" }));
    expect(await screen.findByTestId("issue-merge-landing-line")).toHaveTextContent("Landed");
    expect(screen.getByTestId("issue-merge-no-instance")).toHaveTextContent("No worktree to merge from");
    expect(screen.queryByTestId("issue-merge-merge")).not.toBeInTheDocument(); // landed: nothing to merge
    // An earlier landing is a closed row: its state on the plate, its error inside.
    expect(screen.getByTestId("issue-landing-1-status")).toHaveTextContent("Landing failed");
    expect(screen.queryByTestId("issue-landing-1-line-error")).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId("issue-landing-1-summary"));
    expect(await screen.findByTestId("issue-landing-1-line-error")).toHaveTextContent("checks red");
    expect(workspace.getMergeCheck).not.toHaveBeenCalled();
  });

  it("follows the assigner run that created the issue: no new plan from here, its issues linking to their views", async () => {
    setUp(true, WIPED);
    renderApp("/issues/JSW-18/assigner");
    expect(await screen.findByTestId("issue-assigner-run-note-text")).toHaveTextContent("Plan the ops' recovery.");
    expect(screen.getByTestId("issue-assigner-row-2-order")).toHaveTextContent("1 of 1 · latest");
    expect(screen.getByTestId("issue-assigner-run-review-JSW-17")).toHaveAttribute("href", "/issues/JSW-17");
    expect(screen.queryByRole("button", { name: "Plan work…" })).not.toBeInTheDocument();
  });

  it("says of a run that goes on with one that stopped that it carries it on, not that it revises it (JSW-177)", async () => {
    const executor = [
      run({ id: 61, issue_key: "JSW-20", instance: 4, revises: 60, continues: true, note: "Keep the old links.", revisable: true }),
      run({ id: 60, issue_key: "JSW-20", instance: 4, status: "cancelled", cancelled_by: "ada", error: "cancelled by ada", exit_code: null }),
    ];
    setUp(true, { ...LIVE, runs: { ...LIVE.runs, executor } });
    renderApp("/issues/JSW-20/executor");
    const tab = await screen.findByTestId("issue-executor");
    expect(within(tab).getByTestId("issue-executor-row-61-revises")).toHaveTextContent("carries on run 60");
    expect(await within(tab).findByTestId("issue-executor-run-revises")).toHaveTextContent("Carries on run 60");
    expect(within(tab).getByTestId("issue-executor-run-note")).toHaveTextContent("Said with it: Keep the old links.");
  });

  it("shows every reviewer run as the same row, in order, the landing's own review and a revision said", async () => {
    // JSW-23's: 50 asked for changes, 52 approved, 57 reviewed the landing PR during landing 2.
    const reviewer = [
      run({ id: 57, kind: "reviewer", outcome: "approved", marker: "APPROVED — the landing PR", landing_review: 2, created: "2026-11-27T15:43:49Z" }),
      run({ id: 52, kind: "reviewer", outcome: "approved", marker: "APPROVED", revises: 50, created: "2026-11-27T14:58:17Z" }),
      run({ id: 50, kind: "reviewer", outcome: "changes_requested", marker: "CHANGES REQUESTED — x", created: "2026-11-27T14:51:21Z" }),
    ];
    setUp(true, { ...LIVE, runs: { ...LIVE.runs, reviewer } });
    renderApp("/issues/JSW-20/reviewer");
    const tab = await screen.findByTestId("issue-reviewer");
    const rows = within(tab).getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(rows.map((r) => r?.match(/^Run \d+/)?.[0])).toEqual(["Run 57", "Run 52", "Run 50"]);
    expect(within(tab).getByTestId("issue-reviewer-row-57-order")).toHaveTextContent("3 of 3 · latest");
    expect(within(tab).getByTestId("issue-reviewer-row-52-order")).toHaveTextContent("2 of 3");
    expect(within(tab).getByTestId("issue-reviewer-row-50-order")).toHaveTextContent("1 of 3");
    expect(within(tab).getByTestId("issue-reviewer-row-57-landing-review")).toHaveTextContent("landing review");
    expect(within(tab).getByTestId("issue-reviewer-row-52-revises")).toHaveTextContent("revision of run 50");
    expect(within(tab).queryByTestId("issue-reviewer-row-50-landing-review")).not.toBeInTheDocument();
    // The latest is open, and its actions are inside it.
    expect(await within(tab).findByTestId("issue-reviewer-run-verdict")).toHaveTextContent("APPROVED — the landing PR");
    expect(within(screen.getByTestId("issue-reviewer-row-57")).getByRole("button", { name: "Run the reviewer…" })).toBeEnabled();
    await expectNoAxeViolations(tab);
  });

  it("shows the actions disabled when signed out, with a sign-in that says which address the page is on", async () => {
    setUp(false, { ...LIVE, runs: { ...LIVE.runs, reviewer: [run({ id: 9, kind: "reviewer", outcome: "approved", marker: "APPROVED", issue_key: "JSW-20" })] } });
    vi.mocked(workspace.getMergeCheck).mockResolvedValue({ refusal: "", review: null, phase: "review", reason: "", prs: [], error: "" });
    renderApp("/issues/JSW-20/stack");
    const stack = await screen.findByTestId("issue-stack");
    for (const name of ["Start", "Stop", "Tear down", "Wipe"]) expect(within(stack).getByRole("button", { name })).toBeDisabled();
    const hint = within(stack).getByTestId("issue-stack-instance-sign-in-hint-sign-in");
    expect(hint).toHaveTextContent("Sign in to start, stop, tear down or wipe.");
    expect(hint).toHaveAttribute("href", "/login?next=%2Fissues%2FJSW-20%2Fstack");
    expect(within(stack).getByTestId("issue-stack-instance-sign-in-hint")).toHaveTextContent(`A sign-in holds for one address; this page is on ${window.location.host}`);

    await userEvent.click(screen.getByRole("tab", { name: "Executor" }));
    expect(await screen.findByRole("button", { name: "Run the executor…" })).toBeDisabled();
    expect(screen.getByTestId("issue-executor-run-sign-in-hint")).toHaveTextContent("Sign in to run, follow up, stop or answer.");

    await userEvent.click(screen.getByRole("tab", { name: "Landing" }));
    expect(await screen.findByRole("button", { name: "Merge…" })).toBeDisabled();
    expect(screen.getByTestId("issue-merge-sign-in-hint")).toHaveTextContent("Sign in to merge.");
    await expectNoAxeViolations(screen.getByTestId("issue-landing"));
  });

  it("says a signed-in user who isn't staff can't act, without a sign-in link", async () => {
    setUp(false, LIVE);
    vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: true, username: "viewer", is_staff: false, instance: null, station: "pc1", main_url: "" });
    renderApp("/issues/JSW-20/stack");
    expect(await screen.findByTestId("issue-stack-instance-sign-in-hint")).toHaveTextContent("Signed in as viewer, who isn't staff");
    expect(screen.queryByTestId("issue-stack-instance-sign-in-hint-sign-in")).not.toBeInTheDocument();
  });

  it("shows a converted playground's run as the run that made the issue, read only (JSW-123)", async () => {
    const converted = run({ id: 40, kind: "convert", note: "mode=playground-to-issue\nasked: tabs", outcome: "converted",
      marker: "CONVERTED JSW-18 https://github.com/o/app/pull/31", issue_key: "JSW-18", issue_keys: ["JSW-18"], instance: 4,
      prs: [{ url: "https://github.com/o/app/pull/31", slug: "o/app", number: 31 }] });
    setUp(true, { ...WIPED, runs: { ...WIPED.runs, assigner: [converted] } });
    renderApp("/issues/JSW-18/assigner");
    expect(await screen.findByTestId("issue-assigner-run-result-issue")).toHaveAttribute("href", "/issues/JSW-18");
    expect(screen.getByTestId("issue-assigner-run-result-prs")).toHaveTextContent("o/app#31");
    expect(screen.getByTestId("issue-assigner-run-note-text")).toHaveTextContent(/^Asked: asked: tabs$/);
    expect(screen.queryByRole("button", { name: "Convert to issue" })).not.toBeInTheDocument();
  });

  it("draws the assigner's request as Markdown", async () => {
    const note = "Plan the ops' recovery.\n\n**Why.** Ops were lost.\n\n# Scope\n\n- the executor";
    setUp(false, { ...WIPED, runs: { ...WIPED.runs, assigner: [{ ...WIPED.runs.assigner[0], note }] } });
    renderApp("/issues/JSW-18/assigner");
    const text = await screen.findByTestId("issue-assigner-run-note-text");
    expect(text.querySelector("strong")).toHaveTextContent("Why.");
    expect(within(text).getByRole("heading", { level: 3, name: "Scope" })).toBeInTheDocument();
    expect(within(text).getByRole("listitem")).toHaveTextContent("the executor");
    expect(text).not.toHaveTextContent("**");
  });

  it("reads its run rows right to left in Hebrew, the dates left to right", async () => {
    setUp(false, WIPED);
    await i18n.changeLanguage("he");
    renderApp("/issues/JSW-18/executor");
    expect(await screen.findByTestId("issue-executor-row-8-order")).toHaveTextContent("2 מתוך 2 · האחרונה");
    expect(document.documentElement).toHaveAttribute("dir", "rtl");
    expect(screen.getByRole("heading", { level: 2, name: /הרצה 8/ })).toBeInTheDocument();
    expect(screen.getByTestId("issue-executor-row-5-summary").querySelector('[dir="ltr"]')).not.toBeNull();
  });

  it("says an issue merged by hand is merged, and offers no Merge, from the machine's last answer (JSW-25)", async () => {
    const machine = { state: "merged", known: "merged", reason: "PR merged", read_at: "2026-11-27T16:00:00Z", error: "", merged: true };
    const reviewer = [run({ id: 9, kind: "reviewer", outcome: "approved", marker: "APPROVED", issue_key: "JSW-20", instance: 4 })];
    setUp(true, { ...LIVE, instances: [instance({ machine, landing_refusal: "already merged: repos.sh next reads merged (PR merged)" })],
      runs: { ...LIVE.runs, reviewer } });
    renderApp("/issues/JSW-20/landing");
    expect(await screen.findByTestId("issue-merge-merged-by-machine")).toHaveTextContent("Its pull requests are merged");
    expect(screen.queryByRole("button", { name: "Merge…" })).not.toBeInTheDocument();
    expect(screen.queryByTestId("issue-live")).not.toBeInTheDocument();
    expect(workspace.getMergeCheck).not.toHaveBeenCalled(); // known merged: GitHub isn't asked again
  });

  describe("a merge-conflict pause and the issue's grant (JSW-33)", () => {
    const projectAllows = grant({ id: 3, set_by: "ada" });
    const reason = "conflicts with origin/development in jira-sdlc-web: core/landing.py";
    const paused = (over: Parameters<typeof mergeConflicts>[0] = {}) => mergeConflicts({
      paused: true, conflict: true, reason, worktree: "/w/worktree-JSW-20", base: [baseRow({ repo: "jira-sdlc-web", files: ["core/landing.py"] })], ...over,
    });

    it("shows the issue's own grant beside the project's in force, and overrides it with a deny", async () => {
      const deny = grant({ id: 7, level: "issue", issue_key: "JSW-20", allow: false, set_by: "s" });
      setUp(true, LIVE);
      vi.mocked(grantsApi.getGrants).mockResolvedValue(grantsPayload({ project: projectAllows }));
      vi.mocked(grantsApi.setGrant).mockResolvedValue({ grant: deny, ...grantsPayload({ project: projectAllows, issue: deny }) });
      renderApp("/issues/JSW-20/landing");
      const panel = await screen.findByTestId("issue-grants");
      expect(grantsApi.getGrants).toHaveBeenCalledWith("jsw", "JSW-20");
      expect(within(panel).getByText(/overrides the project's grant either way/)).toBeInTheDocument();
      expect(within(panel).getByTestId("issue-grants-here-state")).toHaveTextContent("Not set");
      expect(within(panel).getByTestId("issue-grants-here-line")).toHaveTextContent("No grant of its own: the project's answers.");
      expect(within(panel).getByTestId("issue-grants-effective")).toHaveTextContent("In force for this issue: Allowed, by the project's grant.");
      await userEvent.click(within(panel).getByRole("radio", { name: "Deny: always ask" }));
      await userEvent.click(within(panel).getByRole("button", { name: "Set the grant" }));
      expect(grantsApi.setGrant).toHaveBeenLastCalledWith("jsw", { scope: "resolve-conflicts", level: "issue", issue_key: "JSW-20", allow: false });
      await waitFor(() => expect(within(panel).getByTestId("issue-grants-effective")).toHaveTextContent("In force for this issue: Denied, by this issue's grant."));
      expect(within(panel).getByTestId("issue-grants-here-state")).toHaveTextContent("Denied");
      await waitFor(() => expect(workspace.getIssueWork).toHaveBeenCalledTimes(2)); // the card's grant may have changed
      await expectNoAxeViolations(panel);
    });

    it("lets the agent resolve the pause for the rest of the issue, and reads the issue's new grant", async () => {
      const issueAllows = grant({ id: 9, level: "issue", issue_key: "JSW-20", set_by: "s" });
      const work = (merge: ReturnType<typeof mergeConflicts>): IssueWork => ({ ...LIVE, instances: [instance({ merge }), LIVE.instances[1]] });
      setUp(true, work(paused()));
      vi.mocked(workspace.requestResolution).mockResolvedValue({ merge: paused({ grant: issueAllows }) });
      renderApp("/issues/JSW-20/landing");
      const card = await screen.findByTestId("issue-merge-conflicts-paused");
      await screen.findByTestId("issue-grants");
      await screen.findByTestId("issue-merge-policy");
      await screen.findByTestId("issue-qa-policy");
      expect(grantsApi.getGrants).toHaveBeenCalledTimes(3);  // this panel's, the merge setting's (JSW-44) and the QA setting's (JSW-51)
      vi.mocked(workspace.getIssueWork).mockResolvedValue(work(paused({ grant: issueAllows })));
      vi.mocked(grantsApi.getGrants).mockResolvedValue(grantsPayload({ issue: issueAllows }));
      await userEvent.click(within(card).getByRole("button", { name: "…and for the rest of this issue" }));
      expect(workspace.requestResolution).toHaveBeenCalledWith("jsw", 4, { action: "agent", for_issue: true });
      await waitFor(() => expect(grantsApi.getGrants).toHaveBeenCalledTimes(4));  // only the grant's panel reads again
      expect(await screen.findByTestId("issue-grants-effective")).toHaveTextContent("Allowed, by this issue's grant.");
    });

    it("shows the issue's own merge setting over the project's (JSW-44)", async () => {
      setUp(true, LIVE);
      const own = mergeGrant({ id: 30, level: "issue", issue_key: "JSW-20", allow: false, value: "", set_by: "s" });
      vi.mocked(grantsApi.getGrants).mockResolvedValue(grantsPayload({ merge: { project: mergeGrant({}), issue: own } }));
      vi.mocked(grantsApi.setGrant).mockResolvedValue({ grant: own, ...grantsPayload({ merge: { project: mergeGrant({}), issue: own } }) });
      renderApp("/issues/JSW-20/landing");
      const panel = await screen.findByTestId("issue-merge-policy");
      expect(grantsApi.getGrants).toHaveBeenCalledWith("jsw", "JSW-20");
      expect(within(panel).getByTestId("issue-merge-policy-here-state")).toHaveTextContent("You merge");
      expect(within(panel).getByTestId("issue-merge-policy-effective")).toHaveTextContent("In force for this issue: You merge, by this issue's setting.");
      await userEvent.click(within(panel).getByRole("radio", { name: "Agents, when approved (projects without CI)" }));
      await userEvent.click(within(panel).getByRole("button", { name: "Save" }));
      expect(grantsApi.setGrant).toHaveBeenLastCalledWith("jsw", { scope: "merge", level: "issue", issue_key: "JSW-20", allow: true, value: "approved" });
      expect(within(panel).getByRole("button", { name: "Clear (use the project's)" })).toBeEnabled();
      await expectNoAxeViolations(panel);
    });

    it("is read only without staff", async () => {
      setUp(false, LIVE);
      renderApp("/issues/JSW-20/landing");
      const panel = await screen.findByTestId("issue-grants");
      expect(within(panel).queryByRole("button", { name: "Set the grant" })).toBeNull();
      expect(within(panel).getByTestId("issue-grants-effective")).toHaveTextContent("No grant answers: the card asks.");
    });

    it("labels a paused and a resumed landing among the issue's landings", async () => {
      setUp(false, { ...LIVE, landings: [
        landing({ id: 6, status: "queued", finished: null, resumes: 5, merged: [], steps: [] }),
        landing({ id: 5, status: "resumed", resumed_by: 6, merged: [], steps: [] }),
        landing({ id: 4, status: "paused", finished: null, error: "paused by a merge conflict", merged: [], steps: [] }),
      ] });
      renderApp("/issues/JSW-20/landing");
      expect(await screen.findByTestId("issue-merge-landing-resumes")).toHaveTextContent("Carries on landing 5");
      expect(screen.getByTestId("issue-landing-5-status")).toHaveTextContent("Landing resumed");
      expect(screen.getByTestId("issue-landing-4-status")).toHaveTextContent("Landing paused");
      await userEvent.click(screen.getByTestId("issue-landing-5-summary"));
      expect(await screen.findByTestId("issue-landing-5-line-line")).toHaveTextContent("Resumed as landing 6.");
      await userEvent.click(screen.getByTestId("issue-landing-4-summary"));
      expect(await screen.findByTestId("issue-landing-4-line-line")).toHaveTextContent("Paused: waits for the merge conflict's resolution.");
      expect(screen.getByTestId("issue-landing-4-line-error")).toHaveTextContent("paused by a merge conflict");
    });
  });

  it("drives a live issue's stack from its Stack tab, with the instance picked between its two", async () => {
    setUp(true, LIVE);
    vi.mocked(workspace.requestInstanceOp).mockResolvedValue({
      id: 7, action: "stop", status: "queued", requested_by: "s", prior_state: "running", created: "2026-11-26T08:00:00Z", started: null,
      finished: null, exit_code: null, failed_step: "", error: "", urls: {}, left: [], has_log: false,
    });
    renderApp("/issues/JSW-20/stack");
    const stack = await screen.findByTestId("issue-stack");
    expect(within(stack).getByTestId("issue-stack-instance-explain")).toBeInTheDocument();
    expect(within(stack).getByTestId("issue-stack-instance-report")).toHaveTextContent("api answers");
    expect(within(stack).getByRole("link", { name: "http://i58.localhost:23173" })).toBeInTheDocument();
    expect(within(stack).getByTestId("issue-stack-instance-teardown")).toBeDisabled();
    await userEvent.click(within(stack).getByRole("button", { name: "Stop" }));
    expect(workspace.requestInstanceOp).toHaveBeenCalledWith("jsw", 4, "stop");
    expect(workspace.getIssueWork).toHaveBeenLastCalledWith("JSW-20", undefined); // read again after the op

    vi.mocked(workspace.getIssueWork).mockResolvedValue({ ...LIVE, shown: 2 });
    await userEvent.click(within(stack).getByRole("combobox", { name: "Instance" }));
    await userEvent.click(await screen.findByRole("option", { name: /\/w\/old-JSW-20/ }));
    expect(workspace.getIssueWork).toHaveBeenLastCalledWith("JSW-20", 2);
    expect(await within(stack).findByTestId("issue-stack-instance-explain")).toHaveTextContent("held by a worktree that is gone");
  });

  it("keeps a converted playground's chat on its Stack tab, read only (JSW-124)", async () => {
    setUp(true, { ...LIVE, instances: [instance({ chat_turns: 1 }), LIVE.instances[1]] });
    vi.mocked(workspace.getPlaygroundAgents).mockResolvedValue(playgroundAgents());
    const reply = run({ id: 60, kind: "playground", issue_key: "", note: "Move the tabs.", instance: 4 });
    vi.mocked(workspace.getPlaygroundChat).mockResolvedValue({
      playground: { id: 4, kind: "issue", name: "feature/JSW-20-profiles", branch: "feature/JSW-20-profiles", issue_key: "JSW-20",
        state: "running", urls: {}, worktree_path: "/w/worktree-JSW-20", project: { slug: "jsw", name: "JSW" } },
      chat: 60, chats: [], default_profile: { profile: null, model: "opus", effort: "high" }, session_id: "5e1d", count: 1, live: null, held_by: null,
      refusal: "this playground was converted to an issue: its chat is kept, read only, and its work is the issue's now",
      turns: [{ ...reply, chat: 60, message: "Move the tabs.", reply: "Moved them." }],
    });
    renderApp("/issues/JSW-20/stack");
    const section = await screen.findByRole("region", { name: "Chat" });
    expect(workspace.getPlaygroundChat).toHaveBeenCalledWith(4, "latest");
    expect(await within(section).findByTestId("issue-stack-chat-turn-60-message")).toHaveTextContent("Move the tabs.");
    expect(section).toHaveTextContent("kept read only");
    expect(within(section).queryByRole("button", { name: "Send" })).not.toBeInTheDocument();
    await expectNoAxeViolations(section);
  });

  it("keeps the subagents a lead worked with there too, read only, chat or none", async () => {
    setUp(true, { ...LIVE, instances: [instance({ chat_turns: 0, linked_agents: 1 }), LIVE.instances[1]] });
    vi.mocked(workspace.getPlaygroundChat).mockReturnValue(new Promise(() => undefined));
    vi.mocked(workspace.getPlaygroundAgents).mockResolvedValue(playgroundAgents([leadCaller([batch("m1", [subagent("a1")])])], { chats: 0 }));
    renderApp("/issues/JSW-20/stack");
    const group = await screen.findByRole("region", { name: "lead-56" });
    expect(workspace.getPlaygroundAgents).toHaveBeenCalledWith(4);
    expect(group).toHaveTextContent("1 subagent: 1.2M tokens · $1.90 added to the total");
  });

  it("shows no chat on an issue's Stack tab when its instance never was a playground", async () => {
    setUp(true, LIVE);
    renderApp("/issues/JSW-20/stack");
    await screen.findByTestId("issue-stack-instance-explain");
    expect(screen.queryByRole("region", { name: "Chat" })).not.toBeInTheDocument();
    expect(workspace.getPlaygroundChat).not.toHaveBeenCalled();
  });

  it("shows a wiped instance's record on its Stack tab, and acts through none (JSW-26)", async () => {
    const kept = instance({
      id: 6, issue_key: "JSW-18", worktree_path: "/w/worktree-JSW-18", branch: "feature/JSW-18-x", n: 141, state: "wiped", urls: {},
      retired_at: "2026-11-27T00:00:52Z", retired_by: "admin", status_text: "", behind: [], landing_refusal: "this instance was wiped: it is kept read-only",
      ops: [{ id: 23, action: "wipe", status: "done", requested_by: "admin", prior_state: "", created: "2026-11-27T00:00:27Z",
        started: "2026-11-27T00:00:45Z", finished: "2026-11-27T00:00:52Z", exit_code: null, failed_step: "", error: "", urls: {}, left: [], has_log: true }],
    });
    setUp(true, { ...WIPED, instances: [kept], shown: 6 });
    renderApp("/issues/JSW-18/stack");
    const record = await screen.findByTestId("issue-stack-kept");
    expect(within(record).getByTestId("issue-stack-kept-retired")).toHaveTextContent("by admin");
    expect(within(record).getByTestId("issue-stack-kept-left-nothing")).toBeInTheDocument();
    expect(within(record).getByTestId("issue-stack-kept-op-23")).toBeInTheDocument();
    expect(screen.queryByTestId("issue-stack-instance-actions")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start" })).not.toBeInTheDocument();
    // The executor's tab: its runs read only, no worktree to run in.
    await userEvent.click(screen.getByRole("tab", { name: "Executor" }));
    expect(await screen.findByTestId("issue-executor-no-instance")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Run the executor…" })).not.toBeInTheDocument();
    await expectNoAxeViolations(screen.getByTestId("issue-executor"));
  });

  it("puts a re-planned issue's live instance first, its wiped one in the picker after it", async () => {
    const kept = instance({ id: 6, n: 58, state: "wiped", worktree_path: "/w/worktree-JSW-20", retired_at: "2026-11-25T10:00:00Z", retired_by: "admin", ops: [], behind: null, landing_refusal: null });
    setUp(true, { ...LIVE, instances: [instance({}), kept] });
    renderApp("/issues/JSW-20/stack");
    const stack = await screen.findByTestId("issue-stack");
    expect(within(stack).getByTestId("issue-stack-instance-explain")).toBeInTheDocument(); // the live one
    vi.mocked(workspace.getIssueWork).mockResolvedValue({ ...LIVE, instances: [instance({}), kept], shown: 6 });
    await userEvent.click(within(stack).getByRole("combobox", { name: "Instance" }));
    await userEvent.click(await screen.findByRole("option", { name: /Wiped/ }));
    expect(await within(stack).findByTestId("issue-stack-kept-explain")).toHaveTextContent("Instance 58 was wiped");
  });

  it("runs the executor in the issue's instance, and asks again while it runs", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    setUp(true, LIVE);
    const queued = run({ id: 12, status: "queued", started: null, finished: null, issue_key: "JSW-20", instance: 4 });
    vi.mocked(setupApi.requestExecutorRun).mockResolvedValue(queued);
    renderApp("/issues/JSW-20/executor");
    await userEvent.click(await screen.findByRole("button", { name: "Run the executor…" }));
    const dialog = await screen.findByRole("dialog", { name: "Run the executor on JSW-20?" });
    // Once it is queued, the view's read says so.
    vi.mocked(workspace.getIssueWork).mockResolvedValue({ ...LIVE, runs: { ...LIVE.runs, executor: [queued, ...LIVE.runs.executor] }, live: "running", running: true });
    await userEvent.click(within(dialog).getByRole("button", { name: "Run it" }));
    expect(setupApi.requestExecutorRun).toHaveBeenCalledWith("jsw", 4, "", "executor", null);
    await waitFor(() => expect(screen.getByTestId("issue-live")).toHaveTextContent("Running"));
    const calls = vi.mocked(workspace.getIssueWork).mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    expect(vi.mocked(workspace.getIssueWork).mock.calls.length).toBeGreaterThan(calls);
  });

  it("reads again on the issue's events, and doesn't poll while the event stream is up (JSW-42)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installEventSource();
    // Counted below: the earlier tests' calls don't count.
    vi.mocked(workspace.getIssueWork).mockClear();
    vi.mocked(workspace.getActiveIssues).mockClear();
    setUp(true, { ...LIVE, live: "running", running: true });
    renderApp("/issues/JSW-20");
    await waitFor(() => expect(screen.getByTestId("issue-live")).toHaveTextContent("Running"));
    const stream = openEventStream();
    await waitFor(() => expect(workspace.getIssueWork).toHaveBeenCalledTimes(2));  // the stream came up: read once
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS * 10);
    });
    expect(workspace.getIssueWork).toHaveBeenCalledTimes(2);
    stream.send(appEvent({ type: "run.finished", issue_key: "JSW-21", project_slug: "jsw" }));  // another issue's
    await act(async () => undefined);
    expect(workspace.getIssueWork).toHaveBeenCalledTimes(2);
    vi.mocked(workspace.getIssueWork).mockResolvedValue({ ...LIVE, live: "", running: false });
    stream.send(appEvent({ type: "run.finished", issue_key: "JSW-20", project_slug: "jsw", subject_type: "Run" }));
    await waitFor(() => expect(workspace.getIssueWork).toHaveBeenCalledTimes(3));
    await waitFor(() => expect(screen.queryByText("Running")).not.toBeInTheDocument());
  });

  it("reads nothing again on a run's activity, or on a pull of a station none of its runs is from (JSW-67)", async () => {
    installEventSource();
    vi.mocked(workspace.getIssueWork).mockClear();
    const theirs = stationRun({});
    setUp(true, { ...LIVE, live: "running", running: true, station_runs: [theirs] });
    renderApp("/issues/JSW-20");
    await waitFor(() => expect(screen.getByTestId("issue-live")).toHaveTextContent("Running"));
    const stream = openEventStream();
    await waitFor(() => expect(workspace.getIssueWork).toHaveBeenCalledTimes(2));  // the stream came up: read once
    // A run's heartbeat of this issue: its panel patches it in, the issue isn't read again.
    stream.send(appEvent({ type: "run.activity", issue_key: "JSW-20", project_slug: "jsw", subject_type: "Run", subject_id: 8, payload: { tool: "Bash", turns: 3 } }));
    // Another station's pull: none of this issue's runs is from it.
    stream.send(appEvent({ type: "station.pull_state", subject_type: "Station", payload: { name: "pc9", state: "stale" } }));
    await act(async () => undefined);
    expect(workspace.getIssueWork).toHaveBeenCalledTimes(2);
    // The station one of its runs is from goes stale: its badge says so, so the issue is read again.
    stream.send(appEvent({ type: "station.pull_state", subject_type: "Station", payload: { name: theirs.station.name, state: "stale" } }));
    await waitFor(() => expect(workspace.getIssueWork).toHaveBeenCalledTimes(3));
  });

  it("shows the description as the review screen does", async () => {
    setUp(false, WIPED);
    vi.mocked(reviewApi.getIssueReview).mockResolvedValue({
      key: "JSW-18", url: "", summary: "Ops survive a Dagster restart", description: "## Why\n\nOps were lost.", kept: [],
      status: "Done", type: "Story", updated: "", approval: null, roles: { read: "assigner", write: "assigner" }, read_only: "",
    });
    renderApp("/issues/JSW-18/description");
    expect(await screen.findByTestId("issue-review-preview-text")).toHaveTextContent("Ops were lost.");
    expect(reviewApi.getIssueReview).toHaveBeenCalledWith("jsw", "JSW-18");
  });
});

const active = (over: Partial<ActiveIssue>): ActiveIssue => ({
  key: "JSW-20", summary: "Worker profiles", project: { slug: "jsw", name: "jira-sdlc workspace", jira_key: "JSW" }, status: "In Review",
  stack: { n: 58, state: "running" }, latest_run: { kind: "executor", status: "done", created: "2026-11-26T08:00:00Z" },
  group: "rest", live: "", waiting_on: "", running: false, read_only: "", merge: null, station: null, kind: "issue", ...over,
});


const stationRun = (over: Partial<StationRun>): StationRun => ({
  station: { name: "pc2", url: "http://10.0.0.3:8590", web_url: "", stale: false, stopped: "", pulled_at: "2026-11-29T10:00:00Z" },
  id: 12, global_id: "pc2:12", kind: "executor", status: "done", outcome: "completed", issue_key: "JSW-20", issue_keys: [],
  project_slug: "jsw", requested_by: "s", profile: "opus-high", model: "claude-opus-5-5", effort: "high", cost_usd: 1.25,
  own_cost_usd: 0.75, pr_url: "", prs: [{ url: "https://github.com/sdlctools/jira-sdlc-web/pull/60" }], report: "Implemented N1.",
  error: "", asks: [], waiting: 0, created: "2026-11-29T09:00:00Z", started: "2026-11-29T09:00:05Z", finished: "2026-11-29T09:40:00Z",
  last_line_at: null, copied_at: "2026-11-29T09:40:02Z", link: "", read_only: true, ...over,
});

describe("another station's runs (JSW-46)", () => {
  it("shows a station's run under the hub's own, read only: its outcome, cost and report, and a link when it has one", async () => {
    setUp(true, { ...LIVE, station_runs: [stationRun({ station: { ...stationRun({}).station, web_url: "http://10.0.0.3:8790" }, link: "http://10.0.0.3:8790/issues/JSW-20" })] });
    renderApp("/issues/JSW-20/executor");
    const section = await screen.findByTestId("issue-executor-stations");
    expect(within(section).getByRole("heading", { name: "On other stations" })).toBeInTheDocument();
    const row = within(section).getByTestId("issue-executor-stations-pc2-12");
    expect(within(row).getByTestId("issue-executor-stations-pc2-12-station")).toHaveTextContent("pc2");
    expect(within(row).getByTestId("issue-executor-stations-pc2-12-cost")).toHaveTextContent("$1.25");
    expect(within(row).getByTestId("issue-executor-stations-pc2-12-report")).toHaveTextContent("Implemented N1.");
    expect(within(row).getByRole("link", { name: /Open on pc2/ })).toHaveAttribute("href", "http://10.0.0.3:8790/issues/JSW-20");
    // Nothing on it acts here.
    expect(within(row).queryByRole("button", { name: /Stop|Ask for changes|Resume/ })).not.toBeInTheDocument();
    await expectNoAxeViolations(section);
  });

  it("shows the team a station's run took its profile from, and none where its profile was picked (JSW-61)", async () => {
    setUp(true, { ...LIVE, station_runs: [stationRun({ team: "built-in" }), stationRun({ id: 13, global_id: "pc2:13", team: "" })] });
    renderApp("/issues/JSW-20/executor");
    const section = await screen.findByTestId("issue-executor-stations");
    expect(within(section).getByTestId("issue-executor-stations-pc2-12-numbers-team")).toHaveTextContent("built-in");
    expect(within(section).getByTestId("issue-executor-stations-pc2-12-team")).toHaveTextContent("built-in");
    expect(within(section).queryByTestId("issue-executor-stations-pc2-13-numbers-team")).toBeNull();
  });

  it("says a station's open card is answered there, and a stale station's copy may be behind", async () => {
    const waiting = stationRun({ status: "running", outcome: "", finished: null, waiting: 1,
      station: { ...stationRun({}).station, stale: true },
      asks: [{ id: 4, kind: "question", status: "pending", tool_name: "AskUserQuestion", questions: ["Which base?"], created: null }] });
    setUp(false, { ...LIVE, station_runs: [waiting] });
    renderApp("/issues/JSW-20/executor");
    expect(await screen.findByTestId("issue-station-waiting")).toHaveTextContent("Answer on pc2");
    const row = screen.getByTestId("issue-executor-stations-pc2-12");
    expect(within(row).getByTestId("issue-executor-stations-pc2-12-status")).toHaveTextContent("Answer on pc2");
    expect(within(row).getByTestId("issue-executor-stations-pc2-12-station")).toHaveTextContent("pc2 · stale");
    expect(within(row).getByTestId("issue-executor-stations-pc2-12-cards")).toHaveTextContent("Which base? — waiting: answer on pc2");
    expect(within(row).getByTestId("issue-executor-stations-pc2-12-no-link")).toHaveTextContent("its web address isn't set");
  });
});

describe("the Active page", () => {
  it("opens a story's row on its story page, an issue's on its view (JSW-96)", async () => {
    signIn(false);
    vi.mocked(workspace.getActiveIssues).mockResolvedValue({ live: false, rows: [active({ key: "JSW-70", kind: "story" }), active({ key: "JSW-71" })] });
    renderApp("/active");
    expect(await screen.findByTestId("active-rest-link-JSW-70")).toHaveAttribute("href", "/stories/JSW-70");
    expect(screen.getByTestId("active-rest-link-JSW-71")).toHaveAttribute("href", "/issues/JSW-71");
  });

  it("says what a running run is doing, live, a limit stop and its reset, and a resume's wait (JSW-47)", async () => {
    signIn(false);
    installEventSource();
    const soon = new Date(Date.now() + 2 * 3600_000).toISOString();
    vi.mocked(workspace.getActiveIssues).mockResolvedValue({
      live: true,
      rows: [
        active({ key: "JSW-30", group: "running", live: "running", running: true, latest_run: { id: 7, kind: "executor", status: "running",
          created: new Date(Date.now() - 3600_000).toISOString(), last_line_at: new Date(Date.now() - 15 * 60_000).toISOString(), quiet_min: 15,
          activity: { at: null, tool: "Bash: Run the full web backend suite", turns: 4, context: 900, cost_usd: 0.1 } } }),
        active({ key: "JSW-31", latest_run: { id: 8, kind: "reviewer", status: "failed", outcome: "limit_stopped", created: "2026-11-28T19:00:00Z",
          limit: { window: "five_hour", resets_at: "2026-11-28T20:10:00Z" } } }),
        active({ key: "JSW-34", latest_run: { id: 11, kind: "executor", status: "cancelled", created: "2026-11-28T19:00:00Z", cancelled_by: "ada" } }),
        // Queued two hours ago, started a minute ago: the backend says it isn't quiet, whatever its time in the queue.
        active({ key: "JSW-33", group: "running", live: "running", running: true, latest_run: { id: 10, kind: "executor", status: "running",
          created: new Date(Date.now() - 2 * 3600_000).toISOString(), last_line_at: null, quiet_min: null,
          activity: { at: null, tool: "Read", turns: 1, context: null, cost_usd: null } } }),
        active({ key: "JSW-32", group: "running", live: "running", running: true,
          latest_run: { id: 9, kind: "reviewer", status: "queued", created: "2026-11-28T19:00:00Z", not_before: soon } }),
      ],
    });
    renderApp("/active");
    const running = await screen.findByTestId("active-running-run-JSW-30");
    expect(running).toHaveTextContent("Executor · Running · ");
    expect(running).toHaveTextContent("Bash: Run the full web backend suite · quiet for 15 min");
    expect(screen.getByTestId("active-rest-run-JSW-31")).toHaveTextContent(/^Reviewer · stopped: usage limit, resets /);
    expect(screen.getByTestId("active-rest-run-JSW-31")).not.toHaveTextContent("Failed");
    expect(screen.getByTestId("active-rest-run-JSW-34")).toHaveTextContent(/^Executor · Cancelled by ada/);
    expect(screen.getByTestId("active-running-run-JSW-32")).toHaveTextContent("resumes at");
    expect(screen.getByTestId("active-running-run-JSW-33")).toHaveTextContent("Executor · Running · ");
    expect(screen.getByTestId("active-running-run-JSW-33")).not.toHaveTextContent("quiet for");
    // Live: its activity patched in from the tab's stream, which asked for it.
    // The page asks for it once its data says something is live: the hub reopens its stream with include=activity.
    await waitFor(() => expect(openStreams().at(-1)?.url).toContain("include=activity"));
    const stream = openEventStream();
    stream.send(appEvent({ type: "run.activity", subject_type: "Run", subject_id: 7,
      payload: { at: new Date().toISOString(), tool: "Monitor: waiting on CI", turns: 5, context: 1000, cost_usd: 0.2 } }));
    await waitFor(() => expect(screen.getByTestId("active-running-run-JSW-30")).toHaveTextContent("Monitor: waiting on CI"));
    expect(screen.getByTestId("active-running-run-JSW-30")).not.toHaveTextContent("quiet for");
  });

  it("groups the issues in flight, what waits on you first, each row opening its issue view", async () => {
    signIn(false);
    const data: ActiveIssues = {
      live: true,
      rows: [
        active({ key: "JSW-21", group: "waiting", live: "waiting", waiting_on: "approved", latest_run: { kind: "reviewer", status: "done", created: "2026-11-26T09:00:00Z" } }),
        active({ key: "JSW-22", group: "running", live: "running", running: true, stack: null }),
        active({ key: "JSW-20" }),
      ],
    };
    vi.mocked(workspace.getActiveIssues).mockResolvedValue(data);
    const { router } = renderApp("/active");
    const waiting = await screen.findByTestId("active-waiting");
    expect(screen.getByRole("heading", { level: 1, name: "Active" })).toBeInTheDocument();
    const sections = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(sections).toEqual(["Waiting on you", "Running", "In flight"]);
    expect(within(waiting).getByTestId("active-waiting-live-JSW-21")).toHaveTextContent("Approved, not merged yet");
    expect(within(waiting).getByText(/Reviewer · Finished/)).toBeInTheDocument();
    expect(within(screen.getByTestId("active-running")).getByText("No instance")).toBeInTheDocument();
    expect(screen.getByTestId("active-waiting-stack-JSW-21")).toHaveTextContent("N=58 · Running");
    expect(within(screen.getByTestId("active-rest")).getByTestId("active-rest-stack-JSW-20")).toHaveTextContent("N=58 · Running");
    await expectNoAxeViolations(screen.getByTestId("active-waiting"));

    vi.mocked(workspace.getIssueWork).mockResolvedValue({ ...LIVE, key: "JSW-21" });
    signIn(false);
    await userEvent.click(within(waiting).getByTestId("active-waiting-link-JSW-21"));
    expect(router.state.location.pathname).toBe("/issues/JSW-21");
  });

  it("lists a paused issue as waiting on you, and the conflicting pair on both rows (JSW-32)", async () => {
    signIn(false);
    const reason = "conflicts with origin/development in jira-sdlc-web: core/landing.py";
    const pairOf = (key: string) => mergeConflicts({ pairs: [{ repo: "stack", key, branch: `feature/${key}-x`, files: ["stack"] }] });
    vi.mocked(workspace.getActiveIssues).mockResolvedValue({
      live: true,
      rows: [
        active({ key: "JSW-32", group: "waiting", live: "waiting", waiting_on: "conflict", merge: mergeConflicts({ paused: true, reason }) }),
        active({ key: "JSW-29", merge: pairOf("JSW-30") }),
        active({ key: "JSW-30", merge: pairOf("JSW-29") }),
      ],
    });
    renderApp("/active");
    const waiting = await screen.findByTestId("active-waiting");
    expect(within(waiting).getByTestId("active-waiting-live-JSW-32")).toHaveTextContent("Paused: merge conflict");
    expect(within(waiting).getByTestId("active-waiting-merge-JSW-32-paused")).toHaveTextContent("Paused: merge conflict");
    const rest = screen.getByTestId("active-rest");
    expect(within(rest).getByTestId("active-rest-merge-JSW-29-pair-JSW-30")).toHaveTextContent("Conflicts with JSW-30 in stack");
    expect(within(rest).getByTestId("active-rest-merge-JSW-30-pair-JSW-29")).toHaveTextContent("Conflicts with JSW-29 in stack");
    await expectNoAxeViolations(waiting);
  });

  it("reads again when work in flight moves, and doesn't poll while the event stream is up (JSW-42)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installEventSource();
    // Counted below: the earlier tests' calls don't count.
    vi.mocked(workspace.getIssueWork).mockClear();
    vi.mocked(workspace.getActiveIssues).mockClear();
    signIn(false);
    vi.mocked(workspace.getActiveIssues).mockResolvedValue({ live: true, rows: [active({})] });
    renderApp("/active");
    await screen.findByTestId("active-rest-link-JSW-20");
    const stream = openEventStream();
    await waitFor(() => expect(workspace.getActiveIssues).toHaveBeenCalledTimes(2));  // the stream came up: read once
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS * 10);
    });
    expect(workspace.getActiveIssues).toHaveBeenCalledTimes(2);
    stream.send(appEvent({ type: "backlog_item.added", project_slug: "jsw" }));  // not work in flight
    await act(async () => undefined);
    expect(workspace.getActiveIssues).toHaveBeenCalledTimes(2);
    stream.send(appEvent({ type: "landing.finished", project_slug: "pgn", issue_key: "PGN-4" }));  // any project's
    await waitFor(() => expect(workspace.getActiveIssues).toHaveBeenCalledTimes(3));
  });

  it("reads right to left in Hebrew, the keys left to right", async () => {
    signIn(false);
    vi.mocked(workspace.getActiveIssues).mockResolvedValue({ live: false, rows: [active({})] });
    await i18n.changeLanguage("he");
    renderApp("/active");
    expect(await screen.findByRole("heading", { level: 1, name: "פעילות" })).toBeInTheDocument();
    expect(document.documentElement).toHaveAttribute("dir", "rtl");
    expect(screen.getByRole("heading", { level: 2, name: "בעבודה" })).toBeInTheDocument();
    expect(screen.getByTestId("active-rest-link-JSW-20").closest("td")).toHaveAttribute("dir", "ltr");
  });

  it("folds the quiet issues (no stack, no run) into one closed row with their count", async () => {
    signIn(false);
    const quietRow = (key: string) => active({ key, group: "quiet", stack: { n: null, state: "no_stack" }, latest_run: null });
    vi.mocked(workspace.getActiveIssues).mockResolvedValue({ live: false, rows: [active({}), quietRow("PGN-4"), quietRow("PGN-5")] });
    renderApp("/active");
    const quiet = await screen.findByTestId("active-quiet");
    expect(within(quiet).getByRole("heading", { level: 2, name: /Quiet \(2\)/ })).toBeInTheDocument();
    expect(screen.queryByTestId("active-quiet-rows-link-PGN-4")).not.toBeInTheDocument();
    expect(screen.getByTestId("active-rest-link-JSW-20")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("active-quiet-summary"));
    expect(await screen.findByTestId("active-quiet-rows-link-PGN-4")).toHaveAttribute("href", "/issues/PGN-4");
    await expectNoAxeViolations(screen.getByTestId("active-quiet"));
  });

  it("lists a station's issue as its own row with its badge, its card answered there (JSW-46)", async () => {
    signIn(false);
    const badge = { name: "pc2", url: "http://10.0.0.3:8590", web_url: "", stale: false, stopped: "", pulled_at: null, link: "" };
    vi.mocked(workspace.getActiveIssues).mockResolvedValue({
      live: true,
      rows: [
        active({ key: "JSW-46", group: "waiting", live: "waiting", waiting_on: "station", running: true, stack: null, station: badge,
          latest_run: { id: 12, kind: "executor", status: "running", created: "2026-11-29T09:00:00Z" } }),
        active({ key: "JSW-46", group: "rest", stack: { n: 58, state: "running" } }),
        active({ key: "JSW-47", group: "rest", stack: null, station: { ...badge, stale: true },
          latest_run: { id: 13, kind: "executor", status: "done", created: "2026-11-29T08:00:00Z", cost_usd: 2 } }),
      ],
    });
    renderApp("/active");
    const waiting = await screen.findByTestId("active-waiting");
    expect(within(waiting).getByTestId("active-waiting-live-JSW-46")).toHaveTextContent("Answer on pc2");
    expect(within(waiting).getByTestId("active-waiting-station-pc2-JSW-46")).toHaveTextContent("pc2");
    const rest = screen.getByTestId("active-rest");
    // The hub's own row of the same key stays beside it.
    expect(within(rest).getByTestId("active-rest-stack-JSW-46")).toHaveTextContent("N=58");
    expect(within(rest).getByTestId("active-rest-station-pc2-JSW-47")).toHaveTextContent("pc2 · stale");
    expect(within(rest).getByTestId("active-rest-run-JSW-47")).toHaveTextContent("$2.00");
    await expectNoAxeViolations(waiting);
  });

  it("says when nothing is in flight", async () => {
    signIn(false);
    vi.mocked(workspace.getActiveIssues).mockResolvedValue({ live: false, rows: [] });
    renderApp("/active");
    expect(await screen.findByTestId("active-empty")).toHaveTextContent("Nothing in flight.");
  });
});

describe("the issues list", () => {
  it("links each key to its issue view, with its Jira page an icon beside it", async () => {
    signIn(false);
    const project = { slug: "jsw", name: "jira-sdlc workspace", jira_key: "JSW", jira_url: "coolapp-dev.atlassian.net" } as Project;
    vi.mocked(workspace.listProjects).mockResolvedValue([project]);
    vi.mocked(workspace.listIssues).mockResolvedValue({
      count: 1, next: null, previous: null,
      results: [{ ...WIPED.issue!, project: "jsw" }],
    });
    renderApp("/issues");
    expect(await screen.findByRole("link", { name: "JSW-18" })).toHaveAttribute("href", "/issues/JSW-18");
    expect(screen.getByRole("link", { name: "Open JSW-18 in Jira" })).toHaveAttribute("href", "https://coolapp-dev.atlassian.net/browse/JSW-18");
  });

  it("is a tree of epics, stories and issues, each opening its own page, the filters keeping a match's parents (JSW-96)", async () => {
    signIn(false);
    const project = { slug: "jsw", name: "jira-sdlc workspace", jira_key: "JSW", jira_url: "" } as Project;
    const base = { ...WIPED.issue!, project: "jsw", status: "To Do", status_changes: [] };
    vi.mocked(workspace.listProjects).mockResolvedValue([project]);
    vi.mocked(workspace.listIssues).mockResolvedValue({
      count: 5, next: null, previous: null,
      results: [
        { ...base, key: "JSW-84", summary: "Jobs", type: "Epic", kind: "epic" },
        { ...base, key: "JSW-62", summary: "Job runs", type: "Task", kind: "issue", parent_key: "JSW-84" },
        { ...base, key: "JSW-70", summary: "Job pages", type: "Story", kind: "story", parent_key: "JSW-84" },
        { ...base, key: "JSW-71", summary: "The tree view", type: "Subtask", kind: "issue", parent_key: "JSW-70" },
        { ...base, key: "JSW-90", summary: "On its own", type: "Bug", kind: "issue", status: "Done" },
      ],
    });
    const user = userEvent.setup();
    renderApp("/issues");
    const table = await screen.findByRole("table", { name: "Issues" });
    // Top level only, closed: the epic and the issue with no epic, each with its type's icon.
    expect(within(table).getAllByRole("row").slice(1).map((r) => r.getAttribute("data-testid"))).toEqual(
      expect.arrayContaining(["issues-table-row-JSW-84", "issues-table-row-JSW-90"]));
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    expect(screen.getByTestId("issues-table-type-JSW-84")).toHaveAttribute("data-look", "epic");
    expect(screen.getByRole("link", { name: "JSW-84" })).toHaveAttribute("href", "/epics/JSW-84");
    expect(screen.getByRole("link", { name: "JSW-90" })).toHaveAttribute("href", "/issues/JSW-90");
    expect(screen.getByTestId("issues-count")).toHaveTextContent("5 of 5 issues");
    // The epic opens to its issue and its story; the story to its feature.
    await user.click(screen.getByRole("button", { name: "Show what JSW-84 holds" }));
    expect(screen.getByRole("link", { name: "JSW-70" })).toHaveAttribute("href", "/stories/JSW-70");
    expect(screen.getByRole("link", { name: "JSW-62" })).toHaveAttribute("href", "/issues/JSW-62");
    expect(screen.queryByRole("link", { name: "JSW-71" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Show what JSW-70 holds" }));
    expect(screen.getByRole("link", { name: "JSW-71" })).toHaveAttribute("href", "/issues/JSW-71");
    expect(screen.getByRole("button", { name: "Hide what JSW-84 holds" })).toHaveAttribute("aria-expanded", "true");
    await expectNoAxeViolations(table);
    // A search keeps its match's story and epic above it, open, and the count says which rows only frame it.
    await user.type(screen.getByRole("searchbox", { name: "Search issues" }), "tree view");
    await waitFor(() => expect(within(table).getAllByRole("row")).toHaveLength(4));
    expect(screen.getByRole("link", { name: "JSW-71" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "JSW-62" })).toBeNull();
    expect(screen.getByTestId("issues-count")).toHaveTextContent("1 of 5 issues, and 2 more as a match's epic or story");
    await user.clear(screen.getByRole("searchbox", { name: "Search issues" }));
    await user.click(screen.getByRole("switch", { name: "Hide done" }));
    await waitFor(() => expect(screen.queryByRole("link", { name: "JSW-90" })).toBeNull());
    expect(screen.getByTestId("issues-count")).toHaveTextContent("4 of 5 issues");
  });
});
