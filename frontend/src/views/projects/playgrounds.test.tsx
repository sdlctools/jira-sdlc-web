import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, createEvent, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { SetupRun } from "../../api/setup";
import type { ChatTurn, Instance, InstanceChanges, InstanceOp, Instances, PlaygroundBrief, Project } from "../../api/types";
import { ApiError } from "../../api/client";
import i18n from "../../i18n";
import { expectNoAxeViolations } from "../../test/axe";
import { chatTurn, playgroundChat } from "../../test/chats";
import { appEvent, installEventSource, openEventStream } from "../../test/eventSource";
import { NO_MERGE } from "../../test/mergeConflicts";
import { PROFILES } from "../../test/profiles";
import { renderApp } from "../../test/renderApp";
import { RUN_DEFAULTS, served } from "../../test/runs";
import { playgroundAgents } from "../../test/subagents";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getProject: vi.fn(),
  listProjects: vi.fn(),
  getInstances: vi.fn(),
  getInstance: vi.fn(),
  getInstanceChanges: vi.fn(),
  newPlayground: vi.fn(),
  requestInstanceOp: vi.fn(),
  getActiveIssues: vi.fn(),
  refreshInstances: vi.fn(),
  getPlaygroundChat: vi.fn(),
  getPlaygroundAgents: vi.fn(),
  sayToPlayground: vi.fn(),
}));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  getRunStream: vi.fn(),
  getRun: vi.fn(),
  cancelRun: vi.fn(),
  getConvertRuns: vi.fn(),
  requestConvertRun: vi.fn(),
  reviseRun: vi.fn(),
  continueRun: vi.fn(),
}));
vi.mock("../../api/jobs", async (importOriginal) => ({ ...(await importOriginal<typeof import("../../api/jobs")>()), listJobsIn: vi.fn() }));
vi.mock("../../api/profiles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/profiles")>()),
  getProfiles: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as jobsApi from "../../api/jobs";
import * as profilesApi from "../../api/profiles";
import * as setupApi from "../../api/setup";
import * as workspace from "../../api/workspace";

const PROJECT = {
  id: 1, slug: "cta", name: "Chess trainer", repo_path: "/p/cta", jira_key: "CTA", jira_url: "", statuses: [], kind: "single",
  members: [], remote: "", default_base_branch: "development", production_branch: "main", current_branch: "development",
  tip_sha: "", commit_count: 1, collects_conversations: false, imported_at: null, synced_at: null, jira_synced_at: null,
  jira_full_synced_at: null, conversations_synced_at: null,
  counts: { commits: 1, issues: 0, conversations: null, branches: 1, worktrees: 3 },
} as unknown as Project;

const CREATED = new Date(Date.now() - 3 * 3600 * 1000).toISOString();

const op = (over: Partial<InstanceOp>): InstanceOp => ({
  id: 7, action: "make", status: "done", requested_by: "s", prior_state: "absent", created: CREATED, started: CREATED,
  finished: CREATED, exit_code: 0, failed_step: "", error: "", urls: {}, left: [], has_log: true, ...over,
});

const playground = (over: Partial<Instance>): Instance => ({
  id: 5, kind: "playground", playground: { name: "tab-layout", made: true }, job: null,
  worktree_path: "/w/worktree-playground-tab-layout", branch: "playground/tab-layout", issue_key: "", n: 31,
  state: "running", owner: "/w/worktree-playground-tab-layout", home: "/h/.local/state/cta/i31", status_exit: 0,
  status_text: "web up", conflicts: [], urls: { "web app": "http://i31.localhost:2031/" }, checked_at: CREATED,
  last_op: op({}), refusals: { start: "", stop: "", teardown: "stop it first: teardown refuses while a service runs", wipe: "" },
  last_run: null, last_review: null, issue: null, last_landing: null, landing_refusal: "this worktree isn't on an issue branch",
  behind: [], machine: null, created: CREATED, retired_at: null, retired_by: "", ops: null, read_only: "", merge: NO_MERGE,
  services: [
    { name: "postgres", state: "running", url: "", health_url: "", port: 5431, pid: null, primary: false },
    { name: "web", state: "answering", url: "http://i31.localhost:2031/", health_url: "http://i31.localhost:2031/health", port: 2031, pid: null, primary: true },
    { name: "worker", state: "down", url: "", health_url: "", port: null, pid: 42, primary: false },
  ],
  ...over,
});

const CHANGES: InstanceChanges = {
  error: "",
  lost: "its worktree and branch playground/tab-layout in every repo: nothing of a playground is pushed",
  repos: [
    { repo: ".", branch: "playground/tab-layout", base: "development", changed: false, ahead: 0, behind: 0, commits: [], files: [], uncommitted: [], error: "" },
    {
      repo: "app", branch: "playground/tab-layout", base: "development", changed: true, ahead: 1, behind: 0,
      commits: [{ sha: "0123456789abcdef", subject: "tab layout" }], files: [{ status: "A", path: "tabs.txt" }],
      uncommitted: [{ status: "??", path: "notes.txt" }], error: "",
    },
  ],
};

const INSTANCES = (rows: Instance[]): Instances => ({
  has_stack: true, synced_at: CREATED, requested_at: null, refreshing: false, resource_clashes: [], assigner: null,
  reviewable: [], kept: [], instances: rows,
});

const brief = (over: Partial<PlaygroundBrief>): PlaygroundBrief => ({
  id: 5, name: "tab-layout", branch: "playground/tab-layout", project: { slug: "cta", name: "Chess trainer" },
  worktree_path: "/w/worktree-playground-tab-layout", n: 31, state: "running", urls: {}, created: CREATED, last_op: op({}), ...over,
});

const turn = (over: Partial<ChatTurn>) => chatTurn({ created: CREATED, started: CREATED, finished: CREATED, ...over });
const chat = playgroundChat;

/** A lead's linked subagent at work in it. */
const HELD = playgroundAgents([], { holding: [{ id: "a1", description: "Sketch the job page", lead: "lead-56" }] });

const convertRun = (over: Partial<SetupRun> = {}): SetupRun => served({
  id: 40, kind: "convert", status: "done", requested_by: "s", note: "mode=playground-to-issue", created: CREATED,
  started: CREATED, finished: CREATED, session_id: "5e1d", exit_code: 0, outcome: "", marker: "", pr_url: "", cost_usd: 1.5,
  error: "", waiting: 0, revises: null, revisable: true, issue_key: "", checkout_path: "/w/worktree-playground-tab-layout",
  instance: 5, issue_keys: [], landing_review: null, profile: null, model: "", effort: "", ...RUN_DEFAULTS, ...over,
});

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

beforeEach(() => {
  vi.clearAllMocks();
  signIn(true);
  vi.mocked(workspace.getProject).mockResolvedValue(PROJECT);
  vi.mocked(workspace.listProjects).mockResolvedValue([PROJECT]);
  vi.mocked(workspace.getInstances).mockResolvedValue(INSTANCES([playground({})]));
  vi.mocked(workspace.getInstance).mockResolvedValue(playground({}));
  vi.mocked(workspace.getInstanceChanges).mockResolvedValue(CHANGES);
  vi.mocked(profilesApi.getProfiles).mockResolvedValue({ profiles: PROFILES });
  vi.mocked(jobsApi.listJobsIn).mockResolvedValue({ jobs: [] });
  vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(chat([]));
  vi.mocked(workspace.getPlaygroundAgents).mockResolvedValue(playgroundAgents());
  vi.mocked(setupApi.getRunStream).mockImplementation(async (_slug, id) => ({
    entries: [{ kind: "text", text: `transcript of turn ${id}` }], offset: 10, status: "done",
    run: turn({ id }) as SetupRun, asks: [],
  }));
  vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: null, history: [] });
});

describe("playgrounds (JSW-122)", () => {
  it("makes a new one from the Instances tab and opens its page", async () => {
    vi.mocked(workspace.newPlayground).mockResolvedValue(playground({ id: 9, playground: { name: "tab-layout", made: false }, state: "absent" }));
    const user = userEvent.setup();
    const { router } = renderApp("/projects/cta/instances");
    await user.click(await screen.findByTestId("instances-new-playground"));
    const dialog = await screen.findByRole("dialog", { name: "New playground" });
    const submit = within(dialog).getByRole("button", { name: "Make it" });
    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "Tab_Layout");
    expect(submit).toBeDisabled();
    expect(dialog).toHaveTextContent("Lowercase letters, digits and single hyphens only");
    await user.clear(within(dialog).getByRole("textbox", { name: "Name" }));
    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "tab-layout");
    await user.click(submit);
    expect(workspace.newPlayground).toHaveBeenCalledWith("cta", "tab-layout");
    await waitFor(() => expect(router.state.location.pathname).toBe("/projects/cta/playgrounds/9"));
  });

  it("says why the server refused a name", async () => {
    const { ApiError } = await import("../../api/client");
    vi.mocked(workspace.newPlayground).mockRejectedValue(new ApiError(409, "a playground named tab-layout is already here", { error: "a playground named tab-layout is already here" }));
    const user = userEvent.setup();
    renderApp("/projects/cta/instances");
    await user.click(await screen.findByTestId("instances-new-playground"));
    const dialog = await screen.findByRole("dialog", { name: "New playground" });
    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "tab-layout");
    await user.click(within(dialog).getByRole("button", { name: "Make it" }));
    expect(await within(dialog).findByTestId("instances-new-playground-dialog-refused")).toHaveTextContent("already here");
  });

  it("shows a playground's row on the Instances tab: its name, age, state and page, and Discard for Wipe", async () => {
    renderApp("/projects/cta/instances");
    const row = await screen.findByTestId("playground-tab-layout");
    expect(row).toHaveTextContent("tab-layout");
    expect(within(row).getByTestId("playground-tab-layout-age")).toHaveTextContent(/^made 3 hr\. ago$/);
    expect(within(row).getByTestId("playground-tab-layout-state")).toHaveTextContent("Running");
    expect(screen.getByTestId("playground-tab-layout-wipe")).toHaveTextContent("Discard");
    expect(screen.getByTestId("playground-tab-layout-link")).toHaveAttribute("href", "/projects/cta/playgrounds/5");
    expect(screen.queryByTestId("playground-tab-layout-merge")).not.toBeInTheDocument(); // no landing, no runs
  });

  it("shows its page: its stack, its URLs and its changes per repo", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/projects/cta/playgrounds/5");
    expect(await screen.findByRole("heading", { level: 1, name: "tab-layout" })).toBeInTheDocument();
    await waitFor(() => expect(document.title).toMatch(/^tab-layout — Playground/));
    expect(screen.getByTestId("playground-state")).toHaveTextContent("Running");
    // The side panel's tabs: Stack first, its URLs as buttons named for their service.
    const tabs = screen.getByRole("tablist", { name: "The playground's panels" });
    expect(within(tabs).getByRole("tab", { name: "Stack", selected: true })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open web: http://i31.localhost:2031/" })).toHaveAttribute("href", "http://i31.localhost:2031/");
    // ./stack status is folded.
    expect(screen.queryByTestId("playground-stack-report")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "./stack status (exit 0)" }));
    expect(screen.getByTestId("playground-stack-report")).toHaveTextContent("web up");
    // Changes: read once, its count on the tab, the files by folder.
    expect(workspace.getInstanceChanges).toHaveBeenCalledWith("cta", 5);
    await user.click(await within(tabs).findByRole("tab", { name: "Changes (2)" }));
    expect(router.state.location.search).toBe("?tab=changes");
    const changes = await screen.findByTestId("playground-changes-repo-app");
    expect(changes).toHaveTextContent("1 ahead, 0 behind origin/development");
    expect(within(changes).queryByText("tab layout")).not.toBeInTheDocument(); // commits folded
    await user.click(within(changes).getByRole("button", { name: "Commits (1)" }));
    expect(within(changes).getByTestId("playground-changes-repo-app-commits")).toHaveTextContent(/0123456789\s*tab layout/);
    // One folder (the top level): open; uncommitted work, when short: open.
    expect(within(changes).getByTestId("playground-changes-repo-app-files")).toHaveTextContent("tabs.txt");
    expect(within(changes).getByTestId("playground-changes-repo-app-uncommitted")).toHaveTextContent("notes.txt");
    expect(screen.getByTestId("playground-changes-repo-root")).toHaveTextContent("No changes.");
    expect(workspace.getInstanceChanges).toHaveBeenCalledTimes(1);
    await expectNoAxeViolations(screen.getByTestId("playground"));
  });

  it("keeps its services in view above every tab: health, page, health check, port or pid, and Read again", async () => {
    vi.mocked(workspace.refreshInstances).mockResolvedValue(INSTANCES([playground({})]));
    const user = userEvent.setup();
    renderApp("/projects/cta/playgrounds/5?tab=github");
    const block = await screen.findByRole("region", { name: "Services" });
    const rows = within(block).getAllByRole("listitem");
    expect(rows.map((r) => r.getAttribute("data-state"))).toEqual(["running", "answering", "down"]);
    expect(rows[0]).toHaveTextContent(/^Runningpostgres:5431$/);
    expect(rows[1]).toHaveTextContent("Running, answering");
    expect(rows[1]).toHaveTextContent("App"); // the instance's app, marked
    expect(within(rows[1]).getByRole("link", { name: "Health check of web: http://i31.localhost:2031/health" })).toHaveAttribute("target", "_blank");
    expect(rows[2]).toHaveTextContent(/^Not runningworkerpid 42$/);
    expect(within(block).getByTestId("playground-services-read-at")).toHaveTextContent(/^read /);
    // Whatever tab is open.
    await user.click(screen.getByRole("tab", { name: "Convert" }));
    expect(screen.getByRole("region", { name: "Services" })).toBeInTheDocument();
    await user.click(within(block).getByRole("button", { name: "Read the status again" }));
    expect(workspace.refreshInstances).toHaveBeenCalledWith("cta");
    await expectNoAxeViolations(block);
  });

  it("says when its services aren't read yet, or its instance isn't running", async () => {
    vi.mocked(workspace.getInstance).mockResolvedValue(playground({ state: "stopped", urls: {}, services: [] }));
    renderApp("/projects/cta/playgrounds/5");
    const block = await screen.findByRole("region", { name: "Services" });
    expect(within(block).getByTestId("playground-services-not-running")).toHaveTextContent("isn't running");
    expect(within(block).getByTestId("playground-services-none")).toHaveTextContent("No service read yet");
  });

  it("groups a repo's files by top-level folder, each folded with its count and kinds", async () => {
    vi.mocked(workspace.getInstanceChanges).mockResolvedValue({
      ...CHANGES,
      repos: [{
        ...CHANGES.repos[1], uncommitted: [],
        files: [{ status: "M", path: "README.md" }, { status: "A", path: "web/src/a-very/long/path/to/a/file.tsx" }, { status: "D", path: "web/old.ts" }, { status: "M", path: "api/views.py" }],
      }],
    });
    const user = userEvent.setup();
    renderApp("/projects/cta/playgrounds/5?tab=changes");
    const files = await screen.findByTestId("playground-changes-repo-app-files");
    expect(files).toHaveTextContent("Files changed (4)");
    const groups = within(files).getAllByRole("button");
    expect(groups.map((g) => g.textContent)).toEqual(["Top level1 fileMModified1", "api/1 fileMModified1", "web/2 filesAAdded1DDeleted1"]);
    expect(groups.every((g) => g.getAttribute("aria-expanded") === "false")).toBe(true);
    expect(within(files).queryByText("old.ts")).not.toBeInTheDocument();
    await user.click(groups[2]);
    // Under its folder, each path without it; its kind read by name.
    expect(within(files).getByText("old.ts")).toBeInTheDocument();
    expect(within(files).getByText("src/a-very/long/path/to/a/file.tsx")).toBeInTheDocument();
    expect(within(files).getAllByTitle("Deleted").length).toBeGreaterThan(0);
  });

  it("shows on its GitHub tab each repo's branch against its base, its commits and what landed on the base", async () => {
    const commits = Array.from({ length: 10 }, (_, i) => ({ sha: `${i}`.repeat(12), subject: `change ${i}` }));
    vi.mocked(workspace.getInstanceChanges).mockResolvedValue({ ...CHANGES, repos: [CHANGES.repos[0], { ...CHANGES.repos[1], ahead: 10, behind: 3, commits }] });
    const user = userEvent.setup();
    renderApp("/projects/cta/playgrounds/5?tab=github");
    const panel = await screen.findByRole("tabpanel", { name: "GitHub" });
    expect(panel).toHaveTextContent("nothing of a playground is pushed");
    expect(panel).not.toHaveTextContent(/pull request/i); // after Convert the page is the issue's
    const app = await within(panel).findByTestId("playground-github-repo-app");
    expect(within(app).getByTestId("playground-github-repo-app-facts")).toHaveTextContent("playground/tab-layout");
    expect(within(app).getByTestId("playground-github-repo-app-facts-ahead")).toHaveTextContent("10 commits");
    expect(within(app).getByTestId("playground-github-repo-app-facts-behind")).toHaveTextContent("3 commits since it was cut: it is behind");
    expect(within(panel).getByTestId("playground-github-repo-root-facts-behind")).toHaveTextContent("nothing since it was cut");
    expect(app).toHaveTextContent("Commits not on development (10)");
    expect(within(app).getAllByRole("listitem")).toHaveLength(8);
    await user.click(within(app).getByRole("button", { name: "Show the other 2 commits" }));
    expect(within(app).getAllByRole("listitem")).toHaveLength(10);
    expect(within(panel).getByTestId("playground-github-repo-root")).toHaveTextContent("No commits ahead of development.");
    await expectNoAxeViolations(panel);
  });

  it("says at a Discard that a linked subagent still works there, and discards beside it when confirmed", async () => {
    vi.mocked(workspace.getPlaygroundAgents).mockResolvedValue(HELD);
    vi.mocked(workspace.requestInstanceOp).mockResolvedValue(op({ id: 8, action: "wipe", status: "queued", finished: null }));
    renderApp("/projects/cta/playgrounds/5");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Discard" }));
    const dialog = await screen.findByRole("dialog", { name: "Discard playground tab-layout?" });
    expect(await within(dialog).findByTestId("playground-stack-discard-confirm-holding")).toHaveTextContent("still working here (Sketch the job page)");
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Discard" })).toBeEnabled());
    await user.click(within(dialog).getByRole("button", { name: "Discard" }));
    expect(workspace.requestInstanceOp).toHaveBeenCalledWith("cta", 5, "wipe", true, true);
  });

  it("asks before a Discard, names what goes, and asks with confirm", async () => {
    vi.mocked(workspace.requestInstanceOp).mockResolvedValue(op({ id: 8, action: "wipe", status: "queued" }));
    const user = userEvent.setup();
    renderApp("/projects/cta/playgrounds/5");
    await user.click(await screen.findByRole("button", { name: "Discard" }));
    const dialog = await screen.findByRole("dialog", { name: "Discard playground tab-layout?" });
    const app = await within(dialog).findByTestId("playground-stack-discard-confirm-summary-repo-app");
    expect(app).toHaveTextContent("app (playground/tab-layout): 1 commit, 1 uncommitted path");
    expect(app).toHaveTextContent("0123456789 tab layout");
    expect(within(dialog).queryByTestId("playground-stack-discard-confirm-summary-repo-root")).not.toBeInTheDocument();
    expect(within(dialog).getByTestId("playground-stack-discard-confirm-summary-lost")).toHaveTextContent("nothing of a playground is pushed");
    await expectNoAxeViolations(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Discard" }));
    expect(workspace.requestInstanceOp).toHaveBeenCalledWith("cta", 5, "wipe", true);
  });

  it("says a discarded playground is kept read only, with no actions", async () => {
    vi.mocked(workspace.getInstance).mockResolvedValue(playground({ state: "wiped", retired_at: CREATED, retired_by: "s", urls: {} }));
    renderApp("/projects/cta/playgrounds/5");
    expect(await screen.findByTestId("playground-kept")).toHaveTextContent("This playground was discarded");
    expect(screen.queryByRole("button", { name: "Discard" })).not.toBeInTheDocument();
    expect(workspace.getInstanceChanges).not.toHaveBeenCalled();
  });

  it("says when the page isn't a playground's", async () => {
    vi.mocked(workspace.getInstance).mockResolvedValue(playground({ kind: "job", playground: null }));
    renderApp("/projects/cta/playgrounds/5");
    expect(await screen.findByTestId("playground-error")).toHaveTextContent("There is no such playground in this project.");
  });

  it("lists every project's playgrounds on /active, and makes one there in a project picked", async () => {
    vi.mocked(workspace.getActiveIssues).mockResolvedValue({
      live: false, rows: [], playgrounds: [brief({}), brief({ id: 6, name: "fresh", state: "absent", last_op: op({ status: "running" }) })],
    });
    vi.mocked(workspace.newPlayground).mockResolvedValue(playground({ id: 9 }));
    const user = userEvent.setup();
    const { router } = renderApp("/active");
    const section = await screen.findByTestId("active-playgrounds");
    expect(section).toHaveAccessibleName("Playgrounds");
    expect(within(section).getByTestId("active-playgrounds-link-5")).toHaveAttribute("href", "/projects/cta/playgrounds/5");
    expect(within(section).getByTestId("active-playgrounds-state-5")).toHaveTextContent("Running");
    expect(within(section).getByTestId("active-playgrounds-state-6")).toHaveTextContent("Being made…");
    expect(within(section).getByTestId("active-playgrounds-age-5")).toHaveTextContent("made 3 hr. ago");
    expect(screen.queryByTestId("active-empty")).not.toBeInTheDocument();
    await expectNoAxeViolations(section);
    await user.click(screen.getByTestId("active-new-playground"));
    const dialog = await screen.findByRole("dialog", { name: "New playground" });
    await waitFor(() => expect(within(dialog).getByRole("combobox", { name: "Project" })).toHaveTextContent("Chess trainer"));
    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "scratch");
    await user.click(within(dialog).getByRole("button", { name: "Make it" }));
    expect(workspace.newPlayground).toHaveBeenCalledWith("cta", "scratch");
    await waitFor(() => expect(router.state.location.pathname).toBe("/projects/cta/playgrounds/9"));
  });

  it("offers New playground to staff only", async () => {
    signIn(false);
    vi.mocked(workspace.getActiveIssues).mockResolvedValue({ live: false, rows: [] });
    renderApp("/active");
    await screen.findByTestId("active-empty");
    expect(screen.queryByTestId("active-new-playground")).not.toBeInTheDocument();
  });

  describe("its chat (JSW-124)", () => {
    it("sends the first message, beside the instance's URLs", async () => {
      vi.mocked(workspace.sayToPlayground).mockResolvedValue(turn({ status: "queued", finished: null, reply: "" }));
      const user = userEvent.setup();
      renderApp("/projects/cta/playgrounds/5");
      const section = await screen.findByRole("region", { name: "Chat" });
      expect(await within(section).findByTestId("playground-chat-empty")).toHaveTextContent("the first one starts the chat");
      expect(screen.getByRole("link", { name: "Open web: http://i31.localhost:2031/" })).toBeInTheDocument(); // the stack beside it
      const send = within(section).getByRole("button", { name: "Send" });
      expect(send).toBeDisabled();
      await user.type(within(section).getByRole("textbox", { name: "Message" }), "Move the tabs to the left.");
      vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(chat([turn({ status: "queued", finished: null, reply: "" })]));
      await user.click(send);
      expect(workspace.sayToPlayground).toHaveBeenCalledWith(5, "Move the tabs to the left.", { fresh: true, images: [] });
      expect(await within(section).findByTestId("playground-chat-turn-60-message")).toHaveTextContent("Move the tabs to the left.");
      expect(within(section).getByRole("textbox", { name: "Message" })).toHaveValue("");
      await expectNoAxeViolations(section);
    });

    it("reads earlier turns as message and reply, follows the latest, and waits for it before the next", async () => {
      const first = turn({});
      const live = turn({ id: 61, status: "running", finished: null, reply: "", message: "And make them blue.", revises: 60 });
      vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(chat([first, live], { refusal: "turn 61 is running: wait for its reply, or stop it" }));
      vi.mocked(setupApi.getRunStream).mockImplementation(async (_slug, id) => ({
        entries: [{ kind: "text", text: `transcript of turn ${id}` }], offset: 10, status: id === 61 ? "running" : "done",
        run: (id === 61 ? live : first) as SetupRun, asks: [],
      }));
      const user = userEvent.setup();
      renderApp("/projects/cta/playgrounds/5");
      const section = await screen.findByRole("region", { name: "Chat" });
      const earlier = await within(section).findByTestId("playground-chat-turn-60");
      expect(within(earlier).getByTestId("playground-chat-turn-60-reply")).toHaveTextContent("Moved them; committed abc123 on playground/tab-layout.");
      const latest = within(section).getByTestId("playground-chat-turn-61");
      expect(latest).toHaveTextContent("And make them blue.");
      expect(await within(latest).findByText("transcript of turn 61")).toBeInTheDocument();
      expect(within(latest).getByRole("button", { name: "Stop the turn" })).toBeEnabled();
      // The next message waits for this turn: the server's reason, and Send off.
      expect(within(section).getByText("turn 61 is running: wait for its reply, or stop it")).toBeInTheDocument();
      expect(within(section).getByRole("button", { name: "Send" })).toBeDisabled();
      // An earlier turn's whole transcript, on request.
      await user.click(within(earlier).getByRole("button", { name: "Show the whole turn" }));
      expect(await within(earlier).findByText("transcript of turn 60")).toBeInTheDocument();
      expect(setupApi.getRunStream).toHaveBeenCalledWith("cta", 60, 0);
    });

    it("clamps earlier turns, keeps the latest reply open, and says what each turn cost and ran on", async () => {
      // jsdom lays nothing out: every message and reply is as tall as this.
      vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(1000);
      vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(chat([
        turn({ id: 60, session_id: "aaaa1111-0c34", model: "claude-opus-5-5", effort: "high", profile: PROFILES[2] }),
        turn({ id: 61, session_id: "aaaa1111-0c34", revises: 60, cost_usd: 0.65, own_cost_usd: 0.25, session_cost_usd: 0.65 }),
        turn({ id: 62, session_id: "aaaa1111-0c34", revises: 61 }),
      ]));
      const user = userEvent.setup();
      renderApp("/projects/cta/playgrounds/5");
      const section = await screen.findByRole("region", { name: "Chat" });
      const first = await within(section).findByTestId("playground-chat-turn-60");
      expect(within(first).getByTestId("playground-chat-turn-60-message-clamp")).toHaveAttribute("data-clamped", "true");
      const reply = within(first).getByTestId("playground-chat-turn-60-reply-clamp");
      expect(reply).toHaveAttribute("data-clamped", "true");
      await user.click(within(reply).getByRole("button", { name: "Show more" }));
      expect(reply).toHaveAttribute("data-clamped", "false");
      expect(within(reply).getByRole("button", { name: "Show less" })).toHaveAttribute("aria-expanded", "true");
      // The latest: its reply open (its message still clamped, later).
      const latest = within(section).getByTestId("playground-chat-turn-62");
      expect(await within(latest).findByTestId("playground-chat-turn-62-reply-clamp")).toHaveAttribute("data-clamped", "false");
      // A resumed turn's own cost, and the model each ran on, its profile's name on hover.
      expect(within(section).getByTestId("playground-chat-turn-61-cost")).toHaveTextContent("$0.25");
      const model = within(first).getByTestId("playground-chat-turn-60-model");
      expect(model).toHaveTextContent(/^Opus 5\.5, high$/);
      expect(model).toHaveAttribute("title", "opus-high");
      expect(within(section).queryByTestId("playground-chat-turn-61-model")).not.toBeInTheDocument();  // one of before profiles
      await expectNoAxeViolations(section);
    });

    it("shows a working turn's latest steps, the earlier ones on request", async () => {
      const live = turn({ id: 61, status: "running", finished: null, reply: "" });
      vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(chat([live]));
      vi.mocked(setupApi.getRunStream).mockResolvedValue({
        entries: Array.from({ length: 9 }, (_, i) => ({ kind: "text" as const, text: `step ${i + 1}` })), offset: 10, status: "running", run: live as SetupRun, asks: [],
      });
      const user = userEvent.setup();
      renderApp("/projects/cta/playgrounds/5");
      const latest = await screen.findByTestId("playground-chat-turn-61");
      expect(await within(latest).findByText("step 9")).toBeInTheDocument();
      expect(within(latest).queryByText("step 3")).not.toBeInTheDocument();
      await user.click(within(latest).getByRole("button", { name: "Show the 3 earlier steps" }));
      expect(within(latest).getByText("step 1")).toBeInTheDocument();
    });

    it("is read only without staff, and for a discarded playground", async () => {
      signIn(false);
      vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(chat([turn({})]));
      renderApp("/projects/cta/playgrounds/5");
      const section = await screen.findByRole("region", { name: "Chat" });
      expect(await within(section).findByRole("button", { name: "Send" })).toBeDisabled();
      expect(within(section).getByRole("textbox", { name: "Message" })).toBeDisabled();
    });

    it("takes no message while Convert to issue holds the worktree, and reads the chat again when it ends", async () => {
      vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(chat([turn({})], {
        held_by: 40, refusal: "a playground to issue run is running in this worktree (run 40): wait for it to end" }));
      renderApp("/projects/cta/playgrounds/5");
      const section = await screen.findByRole("region", { name: "Chat" });
      expect(await within(section).findByText("a playground to issue run is running in this worktree (run 40): wait for it to end")).toBeInTheDocument();
      expect(within(section).getByRole("button", { name: "Send" })).toBeDisabled();
      // Its fallback poll reads the chat again while the convert holds it (no event stream in jsdom): Send comes back.
      vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(chat([turn({})]));
      await waitFor(() => expect(within(section).queryByText("a playground to issue run is running in this worktree (run 40): wait for it to end")).not.toBeInTheDocument(), { timeout: 8000 });
      expect(within(section).getByRole("textbox", { name: "Message" })).toHaveAttribute("placeholder", "What to try next. The session keeps what was said before.");
    }, 20000);

    it("keeps a discarded playground's chat, with no composer", async () => {
      vi.mocked(workspace.getInstance).mockResolvedValue(playground({ state: "wiped", retired_at: CREATED, retired_by: "s", urls: {} }));
      vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(chat([turn({})], { refusal: "this instance was wiped: it is kept read only" }));
      renderApp("/projects/cta/playgrounds/5");
      const section = await screen.findByRole("region", { name: "Chat" });
      expect(await within(section).findByTestId("playground-chat-turn-60-message")).toBeInTheDocument();
      expect(within(section).queryByRole("button", { name: "Send" })).not.toBeInTheDocument();
      expect(section).toHaveTextContent("kept read only");
    });
  });
});

describe("pictures in its chat (backlog 917)", () => {
  const picture = (name = "shot.png", type = "image/png") => new File(["bytes"], name, { type });
  const revoked = vi.fn();
  beforeEach(() => {
    let n = 0;
    revoked.mockClear();
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => `blob:${++n}`, revokeObjectURL: revoked }));
  });
  const composer = async () => {
    const view = renderApp("/projects/cta/playgrounds/5");
    const section = await screen.findByRole("region", { name: "Chat" });
    return { ...view, section, box: await within(section).findByRole("textbox", { name: "Message" }) };
  };
  const paste = (at: HTMLElement, files: File[], text = "") => {
    const event = createEvent.paste(at, { clipboardData: { files, getData: () => text } });
    fireEvent(at, event);
    return event.defaultPrevented;
  };
  const names = (section: HTMLElement) => within(section).queryAllByRole("img", { name: /^Picture/ }).map((i) => i.getAttribute("alt"));

  it("pastes, picks and drops them, removes each, and sends them with the message", async () => {
    vi.mocked(workspace.sayToPlayground).mockResolvedValue(turn({ status: "queued", finished: null, reply: "" }));
    const user = userEvent.setup();
    const { section, box } = await composer();
    expect(paste(box, [picture()])).toBe(true);
    await user.upload(within(section).getByTestId("playground-chat-add-pictures-input"), [picture("b.gif", "image/gif")]);
    const dropped = picture("c.webp", "image/webp");
    fireEvent.drop(within(section).getByTestId("playground-chat-composer"), { dataTransfer: { types: ["Files"], files: [dropped] } });
    expect(names(section)).toEqual(["Picture 1: shot.png", "Picture 2: b.gif", "Picture 3: c.webp"]);
    await expectNoAxeViolations(section);
    // Removed: its preview's address goes, and focus moves on to the next one's Remove.
    await user.click(within(section).getByRole("button", { name: "Remove picture 1: shot.png" }));
    expect(revoked).toHaveBeenCalledWith("blob:1");
    expect(within(section).getByRole("button", { name: "Remove picture 1: b.gif" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(names(section)).toEqual(["Picture 1: c.webp"]);
    await user.type(box, "Like this.");
    await user.click(within(section).getByRole("button", { name: "Send" }));
    expect(workspace.sayToPlayground).toHaveBeenCalledWith(5, "Like this.", { fresh: true, images: [dropped] });
    await waitFor(() => expect(names(section)).toEqual([]));
    expect(box).toHaveValue("");
    expect(revoked.mock.calls.map(([url]) => url)).toEqual(["blob:1", "blob:2", "blob:3"]);
  });

  it("sends a picture with no words, and gives the message focus once the last is removed", async () => {
    const user = userEvent.setup();
    const { section, box, unmount } = await composer();
    const send = within(section).getByRole("button", { name: "Send" });
    expect(send).toBeDisabled();
    paste(box, [picture()]);
    expect(send).toBeEnabled();
    await user.click(within(section).getByRole("button", { name: "Remove picture 1: shot.png" }));
    expect(box).toHaveFocus();
    expect(send).toBeDisabled();
    paste(box, [picture()]);
    unmount();
    expect(revoked).toHaveBeenLastCalledWith("blob:2");  // what was never sent goes with the page
  });

  it("keeps the message and the pictures when the send is refused", async () => {
    vi.mocked(workspace.sayToPlayground).mockRejectedValue(new ApiError(403, "refused", { error: "instance 8 is a copy", reason: "instance" }));
    const user = userEvent.setup();
    const { section, box } = await composer();
    paste(box, [picture()]);
    await user.type(box, "Like this.");
    await user.click(within(section).getByRole("button", { name: "Send" }));
    expect(await within(section).findByTestId("playground-chat-refused")).toHaveTextContent("instance 8 is a copy");
    expect(names(section)).toEqual(["Picture 1: shot.png"]);
    expect(box).toHaveValue("Like this.");
    expect(revoked).not.toHaveBeenCalled();
  });

  it("leaves text pastes and drops alone, and says why a file isn't taken", async () => {
    const { section, box } = await composer();
    expect(paste(box, [picture()], "A1\tB1")).toBe(false);
    const form = within(section).getByTestId("playground-chat-composer");
    const words = createEvent.drop(form, { dataTransfer: { types: ["text/plain"], files: [] } });
    fireEvent(form, words);
    expect(words.defaultPrevented).toBe(false);
    fireEvent.drop(form, { dataTransfer: { types: ["Files"], files: [picture("notes.pdf", "application/pdf")] } });
    expect(within(section).getByTestId("playground-chat-pictures-refused")).toHaveTextContent("notes.pdf was not added: only PNG, JPEG, GIF and WebP pictures.");
    paste(box, Array.from({ length: 6 }, (_, i) => picture(`${i}.png`)));
    expect(names(section)).toHaveLength(5);
    expect(within(section).getByTestId("playground-chat-pictures-refused")).toHaveTextContent("5.png was not added: a message takes up to 5 pictures.");
  });

  it("takes none without staff", async () => {
    signIn(false);
    const { section, box } = await composer();
    paste(box, [picture()]);
    fireEvent.drop(within(section).getByTestId("playground-chat-composer"), { dataTransfer: { types: ["Files"], files: [picture()] } });
    expect(names(section)).toEqual([]);
    expect(within(section).getByTestId("playground-chat-add-pictures-input")).toBeDisabled();
  });

  it("shows a turn's pictures, opens one larger, and says which aren't on this machine", async () => {
    const sent = (id: number, missing = false) => ({ id, name: `p${id}.png`, type: "image/png", size: 5, url: `/api/v1/playgrounds/5/chat/files/${id}/`, missing });
    const only = turn({ message: "", files: [sent(1), sent(2, true), sent(3)] });
    vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(chat([only]));
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "done", run: only as SetupRun, asks: [] });
    const user = userEvent.setup();
    renderApp("/projects/cta/playgrounds/5");
    const list = await screen.findByRole("list", { name: "Pictures sent with the message" });
    expect(screen.queryByTestId("playground-chat-turn-60-message-text")).not.toBeInTheDocument();  // no words
    expect(within(list).getByTestId("playground-chat-turn-60-pictures-missing-2")).toHaveTextContent("p2.pngNot on this machine");
    fireEvent.error(within(within(list).getByRole("button", { name: "Open picture 3: p3.png" })).getByRole("presentation"));
    expect(within(list).getByTestId("playground-chat-turn-60-pictures-missing-3")).toBeInTheDocument();
    await expectNoAxeViolations(list);
    const open = within(list).getByRole("button", { name: "Open picture 1: p1.png" });
    await user.click(open);
    const dialog = await screen.findByRole("dialog", { name: "p1.png" });
    expect(within(dialog).getByRole("img", { name: "p1.png" })).toHaveAttribute("src", "/api/v1/playgrounds/5/chat/files/1/");
    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(open).toHaveFocus());
  });
});

describe("Convert to issue (JSW-123)", () => {
  // The convert run's own reads answer with that run, as the test's getConvertRuns has it (the chat's mocks, above,
  // answer every id with a chat turn).
  beforeEach(() => {
    const latest = async () => (await setupApi.getConvertRuns("cta", 5)).latest ?? convertRun();
    vi.mocked(setupApi.getRunStream).mockImplementation(async () => {
      const run = await latest();
      return { entries: [], offset: 0, status: run.status, run, asks: [] };
    });
    vi.mocked(setupApi.getRun).mockImplementation(async () => ({ report: "", prs: [], usage: {}, asks: [], ...(await latest()) }));
  });

  it("converts from the playground's page: the assigner's playground mode with what was asked", async () => {
    const queued = convertRun({ status: "queued", finished: null, exit_code: null, revisable: false, note: "mode=playground-to-issue\nasked: tabs" });
    vi.mocked(setupApi.requestConvertRun).mockResolvedValue(queued);
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "queued", run: queued, asks: [] });
    const user = userEvent.setup();
    renderApp("/projects/cta/playgrounds/5?tab=convert");
    const panel = await screen.findByTestId("playground-convert");
    expect(setupApi.getConvertRuns).toHaveBeenCalledWith("cta", 5);
    expect(panel).toHaveTextContent("Not converted yet.");
    await user.click(within(panel).getByRole("button", { name: "Convert to issue" }));
    const dialog = await screen.findByRole("dialog", { name: "Convert this playground to an issue?" });
    await user.type(within(dialog).getByRole("textbox", { name: "What the session was asked (optional)" }), "asked: tabs");
    await expectNoAxeViolations(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Convert" }));
    expect(setupApi.requestConvertRun).toHaveBeenCalledWith("cta", 5, "asked: tabs", null);
  });

  it("shows what was asked without the mode line, and nothing when the note is only that", async () => {
    vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: convertRun({ note: "mode=playground-to-issue\nasked: tabs" }), history: [] });
    renderApp("/projects/cta/playgrounds/5?tab=convert");
    expect(await screen.findByTestId("playground-convert-note-text")).toHaveTextContent(/^Asked: asked: tabs$/);
  });

  it("opens the issue view once the playground is converted", async () => {
    vi.mocked(workspace.getInstance).mockResolvedValue(playground({ issue_key: "CTA-9", branch: "feature/CTA-9-tab-layout", kind: "issue", playground: null }));
    const { router } = renderApp("/projects/cta/playgrounds/5");
    await waitFor(() => expect(router.state.location.pathname).toBe("/issues/CTA-9"));
  });

  it("shows the converted run's issue and PRs", async () => {
    vi.mocked(setupApi.getConvertRuns).mockResolvedValue({
      latest: convertRun({ outcome: "converted", issue_key: "CTA-9", issue_keys: ["CTA-9"], marker: "CONVERTED CTA-9 https://github.com/o/app/pull/31",
        prs: [{ url: "https://github.com/o/app/pull/31", slug: "o/app", number: 31 }] }), history: [],
    });
    renderApp("/projects/cta/playgrounds/5?tab=convert");
    const result = await screen.findByTestId("playground-convert-result");
    expect(within(result).getByTestId("playground-convert-result-issue")).toHaveAttribute("href", "/issues/CTA-9");
    expect(within(result).getByTestId("playground-convert-result-prs")).toHaveTextContent("o/app#31");
  });

  const ENDED = { outcome: "not_converted" as const, marker: "NOT CONVERTED: CTA-9 created, nothing renamed: the SSH key is locked" };
  /** The page's Convert tab on `latest`, once it says why it stopped. */
  const openStopped = async (latest: SetupRun) => {
    vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest, history: [] });
    renderApp("/projects/cta/playgrounds/5?tab=convert");
    return screen.findByTestId("playground-convert-stopped");
  };
  /** What a conversion queued from here (or a Continue) answers, and what is read from then on. */
  const queues = (mock: "requestConvertRun" | "reviseRun" | "continueRun", run: SetupRun) =>
    vi.mocked(setupApi[mock]).mockImplementation(async () => {
      vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: run, history: [] });
      return run;
    });
  const live = (over: Partial<SetupRun> = {}) => convertRun({ status: "running", finished: null, exit_code: null, revisable: false, ...over });

  it.each([
    [ENDED, "Not converted: this is still a playground.", "CTA-9 created, nothing renamed: the SSH key is locked"],
    [{ status: "failed" as const, error: "exit 3: boom" }, "The run ended without converting", "exit 3: boom"],
    [{}, "The run ended without saying whether it converted", null],
  ])("says why a run didn't convert, with Continue the main way on (%#)", async (over, says, detail) => {
    const box = await openStopped(convertRun(over));
    expect(box).toHaveTextContent(says);
    if (detail === null) expect(within(box).queryByTestId("playground-convert-why-detail")).not.toBeInTheDocument();
    else expect(within(box).getByTestId("playground-convert-why-detail")).toHaveTextContent(detail);
    expect(within(box).getByRole("textbox", { name: "A message for it (optional)" })).toHaveAttribute("placeholder", "For example: I fixed the GitHub login");
    // The two ways on are the only ones, and the error is said once.
    const panel = screen.getByTestId("playground-convert");
    expect(within(panel).getAllByRole("button").map((b) => b.textContent)).toEqual(["Continue", "Start over"]);
    expect(screen.queryByTestId("playground-convert-error")).not.toBeInTheDocument();
    await expectNoAxeViolations(panel);
  });

  it("waits while a linked subagent works there, and converts or goes on beside it when told to", async () => {
    vi.mocked(workspace.getPlaygroundAgents).mockResolvedValue(HELD);
    queues("reviseRun", live({ id: 41, revises: 40, note: "Fixed, go on" }));
    const box = await openStopped(convertRun(ENDED));
    const waits = await screen.findByTestId("playground-side-convert-waits");
    expect(waits).toHaveTextContent("A subagent is working in this playground (Sketch the job page), so Convert waits");
    expect(within(box).getByRole("button", { name: "Continue" })).toBeDisabled();
    const user = userEvent.setup();
    await user.click(within(waits).getByRole("button", { name: "Convert anyway" }));
    expect(screen.queryByTestId("playground-side-convert-waits")).not.toBeInTheDocument();
    await user.click(within(box).getByRole("button", { name: "Continue" }));
    expect(setupApi.reviseRun).toHaveBeenCalledWith("cta", 40, "Fixed, go on", { anyway: true });
  });

  it.each([
    ["", "Fixed, go on"],
    ["I fixed the GitHub login", "I fixed the GitHub login"],
  ])("continues the same conversion: written %j, claude reads %j", async (written, sent) => {
    queues("reviseRun", live({ id: 41, revises: 40, note: sent }));
    const box = await openStopped(convertRun(ENDED));
    const user = userEvent.setup();
    if (written !== "") await user.type(within(box).getByRole("textbox", { name: "A message for it (optional)" }), written);
    await user.click(within(box).getByRole("button", { name: "Continue" }));
    expect(setupApi.reviseRun).toHaveBeenCalledWith("cta", 40, sent);
    expect(setupApi.requestConvertRun).not.toHaveBeenCalled();
    // The run that goes on takes its place: Stop is the only action.
    expect(await screen.findByRole("button", { name: "Stop the run" })).toBeEnabled();
    expect(screen.queryByTestId("playground-convert-stopped")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Convert to issue" })).not.toBeInTheDocument();
  });

  it("keeps what was written when Continue is refused, and says why", async () => {
    vi.mocked(setupApi.reviseRun).mockRejectedValue(new ApiError(400, "busy", { error: "a playground chat run is running for this worktree (run 60)" }));
    const box = await openStopped(convertRun(ENDED));
    const user = userEvent.setup();
    const field = within(box).getByRole("textbox", { name: "A message for it (optional)" });
    await user.type(field, "Fixed{Control>}{Enter}{/Control}");
    expect(await screen.findByTestId("playground-convert-refused")).toHaveTextContent("run 60");
    expect(setupApi.reviseRun).toHaveBeenCalledWith("cta", 40, "Fixed");
    expect(field).toHaveValue("Fixed");
  });

  it("starts over only behind a confirmation that warns of a second Jira issue", async () => {
    queues("requestConvertRun", live({ id: 41 }));
    const box = await openStopped(convertRun(ENDED));
    const user = userEvent.setup();
    await user.click(within(box).getByRole("button", { name: "Start over" }));
    const dialog = await screen.findByRole("dialog", { name: "Start the conversion over?" });
    expect(within(dialog).getByRole("alert")).toHaveTextContent("this creates a second one: look in Jira first");
    expect(setupApi.requestConvertRun).not.toHaveBeenCalled();
    await expectNoAxeViolations(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Start over" }));
    expect(setupApi.requestConvertRun).toHaveBeenCalledWith("cta", 5, "", null);
    expect(setupApi.reviseRun).not.toHaveBeenCalled();
  });

  it.each(["", "I fixed the GitHub login"])("continues a conversion that somebody stopped, and says who: written %j (JSW-177)", async (written) => {
    queues("continueRun", live({ id: 41, revises: 40, continues: true, note: written }));
    const box = await openStopped(convertRun({ status: "cancelled", error: "cancelled by s", cancelled_by: "s" }));
    expect(box).toHaveTextContent("Cancelled by s.");
    expect(screen.queryByTestId("playground-convert-error")).not.toBeInTheDocument();
    const user = userEvent.setup();
    if (written !== "") await user.type(within(box).getByRole("textbox"), written);
    await user.click(within(box).getByRole("button", { name: "Continue" }));
    expect(setupApi.continueRun).toHaveBeenCalledWith("cta", 40, written);  // told how it stopped by the server, not from here
    expect(setupApi.reviseRun).not.toHaveBeenCalled();
    expect(await screen.findByRole("button", { name: "Stop the run" })).toBeEnabled();
  });

  it.each([
    [{ status: "failed" as const, session_id: "", error: "no claude on this station", go_on: { from: null, how: "start" as const, refused: "" } }, "It ended before Claude's session began"],
    [{ status: "cancelled" as const, cancelled_by: "s", go_on: { from: 40, how: "continue" as const, refused: "Claude Code has deleted the conversation of run 40 from the disk: start again" } },
      "Claude Code has deleted the conversation of run 40 from the disk: start again"],
  ])("offers only Start over, and says why, when the run can't be continued (%#)", async (over, says) => {
    const box = await openStopped(convertRun({ revisable: false, ...over }));
    expect(within(box).getByTestId("playground-convert-stopped-cant")).toHaveTextContent(says);
    expect(within(screen.getByTestId("playground-convert")).getAllByRole("button").map((b) => b.textContent)).toEqual(["Start over"]);
    expect(within(box).queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("leaves a run stopped on the usage limit its own resume, with Start over beside it", async () => {
    vi.mocked(setupApi.getConvertRuns).mockResolvedValue({
      latest: convertRun({ status: "failed", outcome: "limit_stopped", resumable: true, limit: { window: "five_hour", resets_at: new Date(Date.now() + 3600_000).toISOString() } }), history: [],
    });
    renderApp("/projects/cta/playgrounds/5?tab=convert");
    const panel = await screen.findByTestId("playground-convert");
    await within(panel).findByTestId("playground-convert-limit-resume");
    expect(within(panel).getAllByRole("button").map((b) => b.textContent)).toEqual(["Resume after the reset", "Resume now", "Start over"]);
    expect(screen.queryByTestId("playground-convert-stopped")).not.toBeInTheDocument();
  });

  it("shows Continue and Start over off, with the hint, signed out", async () => {
    signIn(false);
    const box = await openStopped(convertRun(ENDED));
    expect(within(box).getByRole("button", { name: "Continue" })).toBeDisabled();
    expect(within(box).getByRole("button", { name: "Start over" })).toBeDisabled();
    expect(within(box).getByRole("textbox")).toBeDisabled();
    expect(screen.getByTestId("playground-convert-sign-in-hint")).toBeInTheDocument();
  });

  it("shows them off on an instance's copy, which converts nothing", async () => {
    vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: true, username: "s", is_staff: true, instance: "10", station: "pc1", main_url: "" });
    const box = await openStopped(convertRun(ENDED));
    await waitFor(() => expect(within(box).getByRole("button", { name: "Continue" })).toBeDisabled());
    expect(within(box).getByRole("button", { name: "Start over" })).toBeDisabled();
    expect(screen.getByTestId("playground-convert-copy-hint")).toBeInTheDocument();
  });

  it("holds Continue while an op of the playground runs", async () => {
    vi.mocked(workspace.getInstance).mockResolvedValue(playground({ last_op: op({ action: "stop", status: "running", finished: null }) }));
    const box = await openStopped(convertRun(ENDED));
    expect(within(box).getByRole("button", { name: "Continue" })).toBeDisabled();
    expect(within(box).getByRole("button", { name: "Continue" }).parentElement).toHaveAttribute("title", expect.stringContaining("under way"));
  });

  it("speaks Hebrew, and still sends claude the same words", async () => {
    await i18n.changeLanguage("he");
    queues("reviseRun", live({ id: 41, revises: 40, note: "Fixed, go on" }));
    const box = await openStopped(convertRun(ENDED));
    expect(document.documentElement).toHaveAttribute("dir", "rtl");
    expect(within(box).getByRole("textbox", { name: "הודעה אליה (לא חובה)" })).not.toHaveAttribute("dir");  // empty: its placeholder reads the page's way
    await userEvent.setup().click(within(box).getByRole("button", { name: "המשך" }));
    expect(setupApi.reviseRun).toHaveBeenCalledWith("cta", 40, "Fixed, go on");
  });

  describe("the newest conversion, whoever started it (backlog 783)", () => {
    const tab = (name: string) => screen.getByRole("tab", { name });
    const buttons = () => within(screen.getByTestId("playground-convert")).getAllByRole("button").map((b) => b.textContent);

    it("still shows the conversion running after another tab and back", async () => {
      queues("requestConvertRun", live());
      const user = userEvent.setup();
      renderApp("/projects/cta/playgrounds/5?tab=convert");
      await user.click(await screen.findByRole("button", { name: "Convert to issue" }));
      await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Convert" }));
      await screen.findByRole("button", { name: "Stop the run" });
      await user.click(tab("Stack"));
      expect(screen.queryByTestId("playground-convert")).not.toBeInTheDocument();
      await user.click(tab("Convert"));
      expect(buttons()).toEqual(["Stop the run"]);
    });

    it("keeps what was written to go on with, on another tab and back, until a newer run takes its place", async () => {
      installEventSource();
      const box = await openStopped(convertRun(ENDED));
      const stream = await openEventStream();
      const user = userEvent.setup();
      await user.type(within(box).getByRole("textbox"), "I fixed the");
      await user.click(tab("Stack"));
      await user.click(tab("Convert"));
      const field = within(await screen.findByTestId("playground-convert-stopped")).getByRole("textbox");
      expect(field).toHaveValue("I fixed the");
      await user.type(field, " login");
      expect(field).toHaveValue("I fixed the login");
      vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: convertRun({ ...ENDED, id: 41 }), history: [] });
      stream.send(appEvent({ id: 900, type: "run.queued", subject_type: "Run", subject_id: 41, project_slug: "cta", payload: { kind: "convert" } }));
      await waitFor(() => expect(within(screen.getByTestId("playground-convert-stopped")).getByRole("textbox")).toHaveValue(""));
    });

    it("shows a newer one queued elsewhere, on the open tab and on coming back to it", async () => {
      installEventSource();
      await openStopped(convertRun(ENDED));
      const stream = await openEventStream();
      vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: live({ id: 41 }), history: [] });
      stream.send(appEvent({ id: 900, type: "run.queued", subject_type: "Run", subject_id: 41, project_slug: "cta", payload: { kind: "convert" } }));
      await screen.findByRole("button", { name: "Stop the run" });
      expect(buttons()).toEqual(["Stop the run"]);
      const user = userEvent.setup();
      await user.click(tab("Stack"));
      vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: live({ id: 42 }), history: [] });
      vi.mocked(setupApi.getRunStream).mockClear();
      stream.send(appEvent({ id: 901, type: "run.queued", subject_type: "Run", subject_id: 42, project_slug: "cta", payload: { kind: "convert" } }));
      await user.click(tab("Convert"));
      await waitFor(() => expect(setupApi.getRunStream).toHaveBeenCalledWith("cta", 42, 0));
      expect(buttons()).toEqual(["Stop the run"]);
    });

    it("finds a newer one without the event stream too, when a start is refused for it", async () => {
      const box = await openStopped(convertRun(ENDED));
      vi.mocked(setupApi.reviseRun).mockImplementation(async () => {
        vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: live({ id: 41 }), history: [] });
        throw new ApiError(400, "busy", { error: "a Convert to issue run is running for this worktree (run 41)" });
      });
      await userEvent.setup().click(within(box).getByRole("button", { name: "Continue" }));
      await screen.findByRole("button", { name: "Stop the run" });
      expect(screen.queryByTestId("playground-convert-refused")).not.toBeInTheDocument(); // it was about the older run
    });

    it("drops a late answer about an older run", async () => {
      let answer: (run: SetupRun) => void = () => undefined;
      vi.mocked(setupApi.cancelRun).mockImplementation(() => new Promise((resolve) => { answer = resolve; }));
      installEventSource();
      vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: live(), history: [] });
      renderApp("/projects/cta/playgrounds/5?tab=convert");
      const user = userEvent.setup();
      await user.click(await screen.findByRole("button", { name: "Stop the run" }));
      await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Stop the run" }));
      const stream = await openEventStream();
      vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: live({ id: 41, note: "mode=playground-to-issue\nthe newer" }), history: [] });
      stream.send(appEvent({ id: 900, type: "run.queued", subject_type: "Run", subject_id: 41, project_slug: "cta", payload: { kind: "convert" } }));
      await screen.findByText("Asked: the newer");
      await act(async () => answer(convertRun({ status: "cancelled", revisable: false, error: "cancelled by s" })));
      expect(screen.getByText("Asked: the newer")).toBeInTheDocument();
      await waitFor(() => expect(buttons()).toEqual(["Stop the run"]));  // once the dialog has closed
    });

    it("drops a slow read of the conversions answered after a newer one", async () => {
      installEventSource();
      let slow: (data: { latest: SetupRun | null; history: SetupRun[] }) => void = () => undefined;
      vi.mocked(setupApi.getConvertRuns).mockImplementationOnce(() => new Promise((resolve) => { slow = resolve; }))
        .mockResolvedValue({ latest: live({ id: 41 }), history: [] });
      renderApp("/projects/cta/playgrounds/5?tab=convert");
      await screen.findByTestId("playground-side-convert-loading");
      const stream = await openEventStream();
      stream.send(appEvent({ id: 900, type: "run.queued", subject_type: "Run", subject_id: 41, project_slug: "cta", payload: { kind: "convert" } }));
      await screen.findByRole("button", { name: "Stop the run" });
      await act(async () => slow({ latest: null, history: [] }));
      expect(buttons()).toEqual(["Stop the run"]);
    });

    it("opens on Convert while a conversion runs, and leaves the reader there when it ends", async () => {
      installEventSource();
      vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: live(), history: [] });
      renderApp("/projects/cta/playgrounds/5");
      await screen.findByRole("button", { name: "Stop the run" });
      const stream = await openEventStream();
      vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: convertRun(ENDED), history: [] });
      stream.send(appEvent({ id: 900, type: "run.finished", subject_type: "Run", subject_id: 40, project_slug: "cta", payload: {} }));
      expect(await screen.findByTestId("playground-convert-stopped")).toBeInTheDocument();
      expect(tab("Convert")).toHaveAttribute("aria-selected", "true");
    });

    it("opens the issue when the conversion ends converted while another tab is open, without the event stream too", async () => {
      vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: live(), history: [] });
      const { router } = renderApp("/projects/cta/playgrounds/5?tab=stack");
      await screen.findByRole("tab", { name: "Stack", selected: true });
      await waitFor(() => expect(setupApi.getConvertRuns).toHaveBeenCalled());
      vi.mocked(workspace.getInstance).mockResolvedValue(playground({ issue_key: "CTA-9", branch: "feature/CTA-9-tab-layout", kind: "issue", playground: null }));
      vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: convertRun({ outcome: "converted", issue_key: "CTA-9" }), history: [] });
      await waitFor(() => expect(router.state.location.pathname).toBe("/issues/CTA-9"));
    });

    it("never says \"not converted yet\" when the conversions couldn't be read", async () => {
      vi.mocked(setupApi.getConvertRuns).mockRejectedValueOnce(new ApiError(500, "boom"));
      renderApp("/projects/cta/playgrounds/5?tab=convert");
      const error = await screen.findByTestId("playground-side-convert-error");
      expect(screen.queryByRole("button", { name: "Convert to issue" })).not.toBeInTheDocument();
      await userEvent.setup().click(within(error).getByRole("button", { name: "Read again" }));
      expect(await screen.findByTestId("playground-convert")).toHaveTextContent("Not converted yet.");
    });
  });

  it.each([
    [ENDED, "Not converted", "waiting"],
    [{}, "Not converted", "waiting"],
    [{ status: "failed" as const, error: "boom" }, "Failed", "failed"],
    [{ status: "cancelled" as const, revisable: false }, "Cancelled", "cancelled"],
    [{ status: "failed" as const, outcome: "limit_stopped" as const, resumable: true }, "Stopped: usage limit", "waiting"],
    [{ outcome: "converted" as const, issue_key: "CTA-9" }, "Finished", "done"],
  ])("badges a run by how it ended, never done when it didn't convert (%#)", async (over, label, state) => {
    vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: convertRun(over), history: [] });
    renderApp("/projects/cta/playgrounds/5?tab=convert");
    const badge = await screen.findByTestId("playground-convert-status");
    expect(badge).toHaveTextContent(label);
    expect(badge).toHaveAttribute("data-state", state);
  });

  it("names a run's model once when its profile has no name", async () => {
    vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: convertRun({ model: "claude-opus-5-6", effort: "high" }), history: [] });
    renderApp("/projects/cta/playgrounds/5?tab=convert");
    expect(await screen.findByTestId("playground-convert-meta")).toHaveTextContent(/started by s · claude-opus-5-6, high/);
  });

  it("holds Convert while an op of the playground runs", async () => {
    vi.mocked(workspace.getInstance).mockResolvedValue(playground({ last_op: op({ action: "stop", status: "running", finished: null }) }));
    renderApp("/projects/cta/playgrounds/5?tab=convert");
    const panel = await screen.findByTestId("playground-convert");
    expect(within(panel).getByRole("button", { name: "Convert to issue" })).toBeDisabled();
  });
});
