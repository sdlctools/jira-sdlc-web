import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { IssueWork, Project } from "../../api/types";
import type { TimelineEntry, TimelinePage, TimelineRun } from "../../api/timeline";
import { expectNoAxeViolations } from "../../test/axe";
import { appEvent, installEventSource, openEventStream, openStreams } from "../../test/eventSource";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getIssueWork: vi.fn(),
  getProject: vi.fn(),
  listProjects: vi.fn(),
}));
vi.mock("../../api/timeline", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/timeline")>()),
  getIssueTimeline: vi.fn(),
  getProjectTimeline: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as timelineApi from "../../api/timeline";
import * as workspace from "../../api/workspace";

const PROJECT = {
  id: 1, slug: "jsw", name: "jira-sdlc workspace", repo_path: "/p/jsw", jira_key: "JSW", jira_url: "", statuses: [], kind: "single",
  members: [], remote: "", default_base_branch: "development", production_branch: "main", current_branch: "development",
  tip_sha: "", commit_count: 1, collects_conversations: false, imported_at: null, synced_at: null, jira_synced_at: null,
  jira_full_synced_at: null, conversations_synced_at: null,
  counts: { commits: 1, issues: 0, conversations: null, branches: 1, worktrees: 3 },
} as unknown as Project;

const WORK = {
  key: "JSW-44", read_only: "", project: { slug: "jsw", name: "jira-sdlc workspace", jira_key: "JSW", jira_url: "" },
  issue: null, done_status: "Done", done: false, subtasks: [], story: false, parent_kind: "", instances: [], shown: null,
  runs: { assigner: [], executor: [], reviewer: [] }, landings: [], conversations: [], where: { branch: "", worktree: "" },
  prs: [], cost: { usd: null, measured: 0, runs: 0 }, live: "", waiting_on: "", running: false, station_runs: [],
} as IssueWork;

const run = (id: number, at: string, over: Partial<TimelineRun> = {}, cost: number | null = 1.25): TimelineEntry => ({
  id: `run:${id}`, at, kind: "run", groups: ["runs"], issue_keys: ["JSW-44"], who: { name: "manager-2 for admin", kind: "agent" },
  station: "hub", cost_usd: cost, source: { type: "Run", id },
  detail: {
    run: id, kind: "executor", role: "build", status: "done", outcome: "", marker: "", error: "", interrupted: "", cancelled_by: "",
    revises: null, limit_resume: false, not_before: null, limit: null, created: at, started: at, finished: at, issue_key: "JSW-44",
    pr_url: "", prs: [], session_cost_usd: cost, landing: null, resolution: null, activity: {}, last_line_at: null, waiting: 0,
    quiet_min: null, quiet_after_min: 10, ...over,
  },
});

/** JSW-44's steps, newest first as the server pages them. */
const STEPS: TimelineEntry[] = [
  { id: "jirastatuschange:9", at: "2026-11-28T21:46:23Z", kind: "status", groups: ["status"], issue_keys: ["JSW-44"], who: null,
    station: null, cost_usd: null, source: { type: "JiraStatusChange", id: 9 }, detail: { from: "In Progress", to: "Done", done: true } },
  { id: "landing:10", at: "2026-11-28T21:45:48Z", kind: "landing", groups: ["landings"], issue_keys: ["JSW-44"],
    who: { name: "admin", kind: "user" }, station: "hub", cost_usd: null, source: { type: "Landing", id: 10 },
    detail: { landing: 10, status: "done", steps: [{ step: "merge", ok: true, detail: "sdlctools/jira-sdlc-web#49 merged into development", at: "2026-11-28T21:46:15Z" }],
      merged: ["https://github.com/sdlctools/jira-sdlc-web/pull/49"], error: "", lost: false, resumes: null, policy: null,
      created: "2026-11-28T21:45:48Z", started: null, finished: null } },
  run(166, "2026-11-28T21:36:21Z", { kind: "reviewer", role: "review", outcome: "approved", marker: "APPROVED — both PRs", revises: 164 }),
  run(167, "2026-11-28T21:30:00Z", { continues: true, revises: 165 }),
  run(165, "2026-11-28T21:20:00Z", { status: "failed", outcome: "limit_stopped", interrupted: "limit",
    limit: { window: "five_hour", resets_at: "2026-11-28T23:00:00Z" } }, null),
  run(164, "2026-11-28T21:09:29Z", { kind: "reviewer", role: "review", outcome: "changes_requested", marker: "CHANGES REQUESTED — CI is red" }),
  { id: "event:17701", at: "2026-11-28T19:03:54Z", kind: "approved", groups: ["plan"], issue_keys: ["JSW-44"],
    who: { name: "admin", kind: "user" }, station: null, cost_usd: null, source: { type: "Event", id: 17701 }, detail: {} },
];

const page = (results: TimelineEntry[], over: Partial<TimelinePage> = {}): TimelinePage => ({
  count: results.length, next: null, previous: null, results, project: "jsw", issue: "JSW-44", issues: ["JSW-44", "JSW-45"],
  stations: ["hub"], groups: [...timelineApi.TIMELINE_GROUPS], ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: false, username: "", is_staff: false, instance: null, station: "pc1", main_url: "" });
  vi.mocked(workspace.getIssueWork).mockResolvedValue(WORK);
  vi.mocked(workspace.getProject).mockResolvedValue(PROJECT);
  vi.mocked(workspace.listProjects).mockResolvedValue([PROJECT]);
});

const items = (list: HTMLElement) => within(list).getAllByRole("listitem").filter((li) => li.parentElement === list);

describe("an issue's timeline (JSW-48)", () => {
  it("reads every recorded step from the request to Done, newest last, each with when, who, where and its cost", async () => {
    vi.mocked(timelineApi.getIssueTimeline).mockResolvedValue(page(STEPS));
    renderApp("/issues/JSW-44/timeline");
    const list = await screen.findByTestId("issue-timeline-list");
    expect(screen.getByRole("tab", { name: "Timeline", selected: true })).toBeInTheDocument();
    expect(timelineApi.getIssueTimeline).toHaveBeenCalledWith("JSW-44", { limit: 100 });
    expect(items(list).map((li) => li.querySelector("p")?.textContent)).toEqual([
      "Approved for work — done",
      "Review (run 164) · changes requested — needs a look",
      "Executor run 165 · Stopped: usage limit, resets Nov 28, 2026, 11:00 PM — needs a look",
      "Executor run 167 · carries on run 165 — done",
      "Review (run 166) · revises run 164 · approved — done",
      "Landing 10 · landed — done",
      "Done in Jira (In Progress → Done) — done",
    ]);
    const review = screen.getByTestId("issue-timeline-list-run-164-detail");
    expect(within(review).getByTestId("issue-timeline-list-run-164-detail-who")).toHaveTextContent("manager-2 for admin");
    expect(within(review).getByTestId("issue-timeline-list-run-164-detail-station")).toHaveTextContent("on the hub");
    expect(within(review).getByTestId("issue-timeline-list-run-164-detail-cost")).toHaveTextContent("$1.25");
    expect(within(review).getByTestId("issue-timeline-list-run-164-detail-said")).toHaveTextContent("CHANGES REQUESTED — CI is red");
    expect(within(review).getByRole("link", { name: "Open the run" })).toHaveAttribute("href", "/issues/JSW-44/reviewer");
    // A usage-limit stop isn't a failure, and an unknown cost isn't $0.
    expect(screen.getByTestId("issue-timeline-list-run-165")).toHaveAttribute("data-state", "warning");
    expect(screen.getByTestId("issue-timeline-list-run-165-detail-cost")).toHaveTextContent("cost unknown");
    expect(screen.getByTestId("issue-timeline-list-landing-10-detail-steps")).toHaveTextContent("merge — sdlctools/jira-sdlc-web#49 merged into development");
    expect(screen.getByTestId("issue-timeline-list-jirastatuschange-9-detail")).not.toHaveTextContent("on the hub");
    await expectNoAxeViolations(screen.getByTestId("issue-timeline"));
  });

  it("asks for earlier steps a page at a time, and says when nothing is recorded", async () => {
    vi.mocked(timelineApi.getIssueTimeline).mockResolvedValue(page(STEPS.slice(0, 2), { count: 102, next: "/api/v1/issues/JSW-44/timeline/?limit=100&offset=100" }));
    renderApp("/issues/JSW-44/timeline");
    await userEvent.setup().click(await screen.findByRole("button", { name: "Show earlier steps" }));
    await waitFor(() => expect(timelineApi.getIssueTimeline).toHaveBeenLastCalledWith("JSW-44", { limit: 200 }));
    vi.mocked(timelineApi.getIssueTimeline).mockResolvedValue(page([]));
    renderApp("/issues/JSW-45/timeline");
    expect(await screen.findByTestId("issue-timeline-empty")).toHaveTextContent("Nothing recorded yet.");
  });

  it("says a live run past its minutes, and one that reached its context limit as that, never a failure", async () => {
    installEventSource();
    const started = new Date(Date.now() - 71 * 60_000).toISOString();
    const live = run(171, started, {
      status: "running", finished: null, started, last_line_at: new Date().toISOString(), time_limit_min: 60,
      notice_at: new Date(Date.now() - 11 * 60_000).toISOString(),
    }, null);
    const full = run(172, started, { status: "failed", outcome: "context_limit", interrupted: "full", error: "reached its context limit" }, null);
    vi.mocked(timelineApi.getIssueTimeline).mockResolvedValue(page([live, full, ...STEPS]));
    renderApp("/issues/JSW-44/timeline");
    const activity = await screen.findByTestId("issue-timeline-list-run-171-detail-activity");
    expect(activity).toHaveTextContent("past 60 min");
    const stopped = screen.getByTestId("issue-timeline-list-run-172");
    expect(stopped).toHaveAttribute("data-state", "warning");
    expect(stopped).toHaveTextContent("Reached its context limit");
  });

  it("shows the live run's activity, quiet and waiting on you, a beat patched in and a change read again", async () => {
    installEventSource();
    const live = run(170, new Date(Date.now() - 3600_000).toISOString(), {
      status: "running", finished: null, started: new Date(Date.now() - 3600_000).toISOString(),
      last_line_at: new Date(Date.now() - 20 * 60_000).toISOString(),
      activity: { at: null, tool: "Bash: Run the suite", turns: 12, context: null, cost_usd: 0.4 },
    }, null);
    vi.mocked(timelineApi.getIssueTimeline).mockResolvedValue(page([live, ...STEPS]));
    renderApp("/issues/JSW-44/timeline");
    const activity = await screen.findByTestId("issue-timeline-list-run-170-detail-activity");
    expect(activity).toHaveTextContent("Quiet for 20 min");
    expect(activity).toHaveTextContent("Bash: Run the suite · 12 turns · context unknown · $0.40 so far");
    // It asked for the runs' activity; a beat is patched in, never read again for.
    await waitFor(() => expect(openStreams().at(-1)?.url).toContain("include=activity"));
    const stream = openEventStream();
    await waitFor(() => expect(timelineApi.getIssueTimeline).toHaveBeenCalledTimes(2));  // the stream came up: read once
    stream.send(appEvent({ type: "run.activity", issue_key: "JSW-44", project_slug: "jsw", subject_type: "Run", subject_id: 170,
      payload: { at: new Date().toISOString(), tool: "Edit: core/timeline.py", turns: 13, context: 120000, cost_usd: 0.5 } }));
    await waitFor(() => expect(screen.getByTestId("issue-timeline-list-run-170-detail-activity")).toHaveTextContent("Edit: core/timeline.py"));
    expect(screen.getByTestId("issue-timeline-list-run-170-detail-activity")).not.toHaveTextContent("Quiet for");
    expect(timelineApi.getIssueTimeline).toHaveBeenCalledTimes(2);
    // A card: a change of state, read again.
    vi.mocked(timelineApi.getIssueTimeline).mockResolvedValue(page([run(170, live.at, { ...(live.detail as TimelineRun), waiting: 1 }, null), ...STEPS]));
    stream.send(appEvent({ type: "ask.created", issue_key: "JSW-44", project_slug: "jsw", subject_type: "RunAsk", subject_id: 3 }));
    await waitFor(() => expect(screen.getByTestId("issue-timeline-list-run-170-detail-activity-waiting")).toHaveTextContent("Waiting on you"));
    expect(timelineApi.getIssueTimeline).toHaveBeenCalledTimes(3);
    // Another issue's event isn't this one's.
    stream.send(appEvent({ type: "run.finished", issue_key: "JSW-45", project_slug: "jsw" }));
    await new Promise((r) => setTimeout(r, 50));
    expect(timelineApi.getIssueTimeline).toHaveBeenCalledTimes(3);
  });
});

describe("an issue's timeline: QA runs (JSW-51)", () => {
  it("names a QA run and its outcome, a failure as needing a look, and opens it on the issue's QA tab", async () => {
    vi.mocked(timelineApi.getIssueTimeline).mockResolvedValue(page([
      run(171, "2026-11-29T10:30:00Z", { kind: "qa", role: "qa", outcome: "qa_passed", marker: "QA PASSED 3/3" }),
      run(170, "2026-11-29T10:00:00Z", { kind: "qa", role: "qa", outcome: "qa_failed", marker: "QA FAILED 1/3: the save button does nothing" }),
    ]));
    renderApp("/issues/JSW-44/timeline");
    const list = await screen.findByTestId("issue-timeline-list");
    expect(items(list).map((li) => li.querySelector("p")?.textContent)).toEqual([
      "QA (run 170) · QA failed — needs a look",
      "QA (run 171) · QA passed — done",
    ]);
    expect(screen.getByTestId("issue-timeline-list-run-170-detail-said")).toHaveTextContent("QA FAILED 1/3: the save button does nothing");
    expect(within(screen.getByTestId("issue-timeline-list-run-171-detail")).getByRole("link", { name: "Open the run" }))
      .toHaveAttribute("href", "/issues/JSW-44/qa");
  });
});

describe("an issue's timeline: a converted issue (JSW-123)", () => {
  it("opens the convert run that made the issue on its Assigner tab", async () => {
    vi.mocked(timelineApi.getIssueTimeline).mockResolvedValue(page([
      run(172, "2026-11-29T09:00:00Z", { kind: "convert", role: "plan", marker: "CONVERTED JSW-44 https://github.com/o/app/pull/4" }),
    ]));
    renderApp("/issues/JSW-44/timeline");
    await screen.findByTestId("issue-timeline-list-run-172");
    expect(within(screen.getByTestId("issue-timeline-list-run-172-detail")).getByRole("link", { name: "Open the run" }))
      .toHaveAttribute("href", "/issues/JSW-44/assigner");
  });

  it("reads again on its convert run's events, whose issue_key is blank while it runs", async () => {
    installEventSource();
    const made = run(173, "2026-11-29T09:00:00Z", { kind: "convert", role: "plan", issue_key: "", status: "queued", finished: null }, null);
    vi.mocked(timelineApi.getIssueTimeline).mockResolvedValue(page([made]));
    renderApp("/issues/JSW-44/timeline");
    await screen.findByTestId("issue-timeline-list-run-173");
    const stream = openEventStream();
    await waitFor(() => expect(timelineApi.getIssueTimeline).toHaveBeenCalledTimes(2));
    stream.send(appEvent({ type: "run.started", issue_key: "", project_slug: "jsw", subject_type: "Run", subject_id: 173 }));
    await waitFor(() => expect(timelineApi.getIssueTimeline).toHaveBeenCalledTimes(3));
  });
});

describe("an issue's timeline, after review run 178 (JSW-48)", () => {
  it("says a landing liveness found lost, and an unknown who, and its detail is a block", async () => {
    const lostLanding: TimelineEntry = { ...STEPS[1], id: "landing:11", source: { type: "Landing", id: 11 }, who: { name: "", kind: "unknown" },
      detail: { ...(STEPS[1].detail as Extract<TimelineEntry, { kind: "landing" }>["detail"]), landing: 11, status: "failed", lost: true,
        error: "never started within 10 min (is Dagster running?)", steps: [] } } as TimelineEntry;
    vi.mocked(timelineApi.getIssueTimeline).mockResolvedValue(page([lostLanding]));
    renderApp("/issues/JSW-44/timeline");
    const item = await screen.findByTestId("issue-timeline-list-landing-11");
    expect(item).toHaveTextContent("Landing 11 · lost: its worker stopped answering — failed");
    expect(screen.getByTestId("issue-timeline-list-landing-11-detail-who")).toHaveTextContent("unknown");
    expect(screen.getByTestId("issue-timeline-list-landing-11-detail").tagName).toBe("DIV");
  });

  it("reads again on its assigner run's events, whose issue_key is blank", async () => {
    installEventSource();
    const plan = run(169, "2026-11-28T21:00:00Z", { kind: "assigner", role: "plan", issue_key: "", status: "queued", finished: null }, null);
    vi.mocked(timelineApi.getIssueTimeline).mockResolvedValue(page([plan]));
    renderApp("/issues/JSW-44/timeline");
    await screen.findByTestId("issue-timeline-list-run-169");
    const stream = openEventStream();
    await waitFor(() => expect(timelineApi.getIssueTimeline).toHaveBeenCalledTimes(2));  // the stream came up: read once
    stream.send(appEvent({ type: "run.started", issue_key: "", project_slug: "jsw", subject_type: "Run", subject_id: 169 }));
    await waitFor(() => expect(timelineApi.getIssueTimeline).toHaveBeenCalledTimes(3));
    stream.send(appEvent({ type: "ask.created", issue_key: "", project_slug: "jsw", subject_type: "RunAsk", subject_id: 5, payload: { run: 169 } }));
    await waitFor(() => expect(timelineApi.getIssueTimeline).toHaveBeenCalledTimes(4));
    // Another assigner run's isn't this issue's.
    stream.send(appEvent({ type: "run.started", issue_key: "", project_slug: "jsw", subject_type: "Run", subject_id: 170 }));
    await new Promise((r) => setTimeout(r, 50));
    expect(timelineApi.getIssueTimeline).toHaveBeenCalledTimes(4);
  });
});

describe("a project's timeline (JSW-48)", () => {
  it("is newest first, names each step's issue, filters by issue, kind and station on the server, and pages", async () => {
    const results = STEPS.map((e) => ({ ...e }));
    vi.mocked(timelineApi.getProjectTimeline).mockResolvedValue(page(results, { count: 120, next: "x" }));
    renderApp("/projects/jsw/timeline");
    const list = await screen.findByTestId("project-timeline-list");
    expect(timelineApi.getProjectTimeline).toHaveBeenLastCalledWith("jsw", { issue: "", kinds: [], station: "", limit: 50, offset: 0 });
    expect(items(list)[0]).toHaveTextContent("Done in Jira");
    expect(within(list).getAllByRole("link", { name: "JSW-44" })[0]).toHaveAttribute("href", "/issues/JSW-44/timeline");
    const user = userEvent.setup();
    await user.click(screen.getByRole("checkbox", { name: "Stops" }));
    await waitFor(() => expect(timelineApi.getProjectTimeline).toHaveBeenLastCalledWith("jsw", expect.objectContaining({ kinds: ["stops"], offset: 0 })));
    await user.click(screen.getByRole("checkbox", { name: "Reviews" }));
    await waitFor(() => expect(timelineApi.getProjectTimeline).toHaveBeenLastCalledWith("jsw", expect.objectContaining({ kinds: ["reviews", "stops"] })));
    await user.click(screen.getByRole("combobox", { name: "Issue" }));
    await user.click(await screen.findByRole("option", { name: "JSW-45" }));
    await waitFor(() => expect(timelineApi.getProjectTimeline).toHaveBeenLastCalledWith("jsw", expect.objectContaining({ issue: "JSW-45" })));
    await user.click(screen.getByRole("combobox", { name: "Station" }));
    await user.click(await screen.findByRole("option", { name: "on the hub" }));
    await waitFor(() => expect(timelineApi.getProjectTimeline).toHaveBeenLastCalledWith("jsw", expect.objectContaining({ station: "hub" })));
    await user.click(screen.getByRole("button", { name: /next page/i }));
    await waitFor(() => expect(timelineApi.getProjectTimeline).toHaveBeenLastCalledWith("jsw", expect.objectContaining({ offset: 50, limit: 50 })));
    await expectNoAxeViolations(screen.getByTestId("project-timeline"));
  });

  it("reads again on the project's events", async () => {
    installEventSource();
    vi.mocked(timelineApi.getProjectTimeline).mockResolvedValue(page(STEPS));
    renderApp("/projects/jsw/timeline");
    await screen.findByTestId("project-timeline-list");
    const stream = openEventStream();
    stream.send(appEvent({ type: "landing.step", issue_key: "JSW-44", project_slug: "jsw" }));
    await waitFor(() => expect(timelineApi.getProjectTimeline).toHaveBeenCalledTimes(2));
    stream.send(appEvent({ type: "landing.step", issue_key: "X-1", project_slug: "other" }));
    await new Promise((r) => setTimeout(r, 50));
    expect(timelineApi.getProjectTimeline).toHaveBeenCalledTimes(2);
  });
});
