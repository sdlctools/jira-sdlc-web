import { beforeEach, describe, expect, it, vi } from "vitest";
import { createEvent, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { SetupRun } from "../../api/setup";
import type { ChatTurn, Instance, InstanceChanges, InstanceOp, Instances, PlaygroundBrief, PlaygroundChat, Project } from "../../api/types";
import { ApiError } from "../../api/client";
import { expectNoAxeViolations } from "../../test/axe";
import { NO_MERGE } from "../../test/mergeConflicts";
import { PROFILES } from "../../test/profiles";
import { renderApp } from "../../test/renderApp";
import { RUN_DEFAULTS } from "../../test/runs";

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
  sayToPlayground: vi.fn(),
}));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  getRunStream: vi.fn(),
  getRun: vi.fn(),
  cancelRun: vi.fn(),
  getConvertRuns: vi.fn(),
  requestConvertRun: vi.fn(),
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

const turn = (over: Partial<ChatTurn>): ChatTurn => ({
  id: 60, kind: "playground", status: "done", requested_by: "s", note: "Move the tabs to the left.", created: CREATED,
  started: CREATED, finished: CREATED, session_id: "5e1d", exit_code: 0, outcome: "", marker: "", pr_url: "", cost_usd: 0.4,
  error: "", waiting: 0, revises: null, revisable: false, issue_key: "", checkout_path: "/w/worktree-playground-tab-layout",
  instance: 5, issue_keys: [], landing_review: null, profile: null, model: "", effort: "", ...RUN_DEFAULTS,
  message: "Move the tabs to the left.", reply: "Moved them; committed **abc123** on playground/tab-layout.", ...over,
});

const chat = (turns: ChatTurn[], over: Partial<PlaygroundChat> = {}): PlaygroundChat => ({
  playground: {
    id: 5, kind: "playground", name: "tab-layout", branch: "playground/tab-layout", issue_key: "", state: "running",
    urls: { "web app": "http://i31.localhost:2031/" }, worktree_path: "/w/worktree-playground-tab-layout",
    project: { slug: "cta", name: "Chess trainer" },
  },
  session_id: turns.length > 0 ? "5e1d" : null, turns, count: turns.length,
  live: turns.find((t) => t.status === "queued" || t.status === "running")?.id ?? null, held_by: null, refusal: "", ...over,
});

const convertRun = (over: Partial<SetupRun> = {}): SetupRun => ({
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
      expect(await within(section).findByTestId("playground-chat-empty")).toHaveTextContent("the first one starts the session");
      expect(screen.getByRole("link", { name: "Open web: http://i31.localhost:2031/" })).toBeInTheDocument(); // the stack beside it
      expect(within(section).getByTestId("playground-chat-next-session")).toHaveTextContent("The next message starts a new session.");
      const send = within(section).getByRole("button", { name: "Send" });
      expect(send).toBeDisabled();
      await user.type(within(section).getByRole("textbox", { name: "Message" }), "Move the tabs to the left.");
      vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(chat([turn({ status: "queued", finished: null, reply: "" })]));
      await user.click(send);
      expect(workspace.sayToPlayground).toHaveBeenCalledWith(5, "Move the tabs to the left.", false, []);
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

    it("clamps earlier turns, keeps the latest reply open, and marks where each session starts", async () => {
      // jsdom lays nothing out: every message and reply is as tall as this.
      vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(1000);
      vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(chat([
        turn({ id: 60, session_id: "aaaa1111-0c34" }),
        turn({ id: 61, session_id: "aaaa1111-0c34", revises: 60, cost_usd: 0.65, own_cost_usd: 0.25, session_cost_usd: 0.65 }),
        turn({ id: 62, session_id: "bbbb2222-4de8" }),
      ], { session_id: "bbbb2222-4de8" }));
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
      // A resumed turn's own cost; a session's start marked where it changes.
      expect(within(section).getByTestId("playground-chat-turn-61-cost")).toHaveTextContent("$0.25");
      expect(within(section).getByTestId("playground-chat-turn-60-session")).toHaveTextContent(/^Session aaaa1111 · started /);
      expect(within(section).queryByTestId("playground-chat-turn-61-session")).not.toBeInTheDocument();
      expect(within(section).getByTestId("playground-chat-turn-62-session")).toHaveTextContent(/^Session bbbb2222 · started /);
      expect(within(section).getByRole("combobox", { name: "Session" })).toHaveTextContent(/^Resume bbbb2222$/); // no resume figures
      await expectNoAxeViolations(section);
    });

    it("resumes the last session by default, or starts a new one when chosen (backlog 688)", async () => {
      vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(chat([turn({ session_id: "9914df6d-0c34" })], {
        session_id: "9914df6d-0c34", resume: { session_id: "9914df6d-0c34", turn: 60, turns: 3, context: 120000, window: 1000000 } }));
      vi.mocked(workspace.sayToPlayground).mockResolvedValue(turn({ id: 61, status: "queued", finished: null, reply: "" }));
      const user = userEvent.setup();
      renderApp("/projects/cta/playgrounds/5");
      const section = await screen.findByRole("region", { name: "Chat" });
      const choice = await within(section).findByRole("combobox", { name: "Session" });
      expect(choice).toHaveTextContent("Resume 9914df6d (3 turns · 120K of 1M context)");
      expect(within(section).queryByTestId("playground-chat-next-session")).not.toBeInTheDocument();
      const box = within(section).getByRole("textbox", { name: "Message" });
      await user.type(box, "Go on.");
      await user.click(within(section).getByRole("button", { name: "Send" }));
      expect(workspace.sayToPlayground).toHaveBeenLastCalledWith(5, "Go on.", false, []);
      await user.click(choice);
      await user.click(await screen.findByRole("option", { name: "New session" }));
      expect(choice).toHaveTextContent("New session");
      await user.type(box, "Something else.");
      await user.click(within(section).getByRole("button", { name: "Send" }));
      expect(workspace.sayToPlayground).toHaveBeenLastCalledWith(5, "Something else.", true, []);
      // Sent: back to resuming, which is then the new session.
      await waitFor(() => expect(choice).toHaveTextContent(/^Resume/));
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
    expect(workspace.sayToPlayground).toHaveBeenCalledWith(5, "Like this.", false, [dropped]);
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

  it.each([
    [{ outcome: "not_converted" as const, marker: "NOT CONVERTED: the playground has no changes against its base" }, "Not converted: the playground is as it was.", "the playground has no changes against its base"],
    [{ status: "failed" as const, error: "exit 3: boom" }, "The run ended without converting", "exit 3: boom"],
    [{}, "The run ended without its marker", null],
  ])("says why a run that didn't convert left the playground as it was (%#)", async (over, says, detail) => {
    vi.mocked(setupApi.getConvertRuns).mockResolvedValue({ latest: convertRun(over), history: [] });
    renderApp("/projects/cta/playgrounds/5?tab=convert");
    const result = await screen.findByTestId("playground-convert-result");
    expect(result).toHaveTextContent(says);
    // An end with no marker may come after the issue was made: Reply carries the same conversion on (a new Convert
    // would make a second issue); NOT CONVERTED made none.
    const again = within(result).queryByTestId("playground-convert-result-again");
    if ("outcome" in over) expect(again).not.toBeInTheDocument();
    else expect(again).toHaveTextContent("Reply to carry on this conversion: a new Convert would create a second Jira issue.");
    if (detail === null) expect(within(result).queryByTestId("playground-convert-result-detail")).not.toBeInTheDocument();
    else expect(within(result).getByTestId("playground-convert-result-detail")).toHaveTextContent(detail);
  });

  it("says to look in Jira before converting again when a stopped run offers no Reply", async () => {
    vi.mocked(setupApi.getConvertRuns).mockResolvedValue({
      latest: convertRun({ status: "cancelled", revisable: false, error: "cancelled by s" }), history: [],
    });
    renderApp("/projects/cta/playgrounds/5?tab=convert");
    const result = await screen.findByTestId("playground-convert-result");
    expect(within(result).getByTestId("playground-convert-result-again"))
      .toHaveTextContent("look in Jira before converting again: a new Convert would create a second Jira issue.");
  });

  it("holds Convert while an op of the playground runs", async () => {
    vi.mocked(workspace.getInstance).mockResolvedValue(playground({ last_op: op({ action: "stop", status: "running", finished: null }) }));
    renderApp("/projects/cta/playgrounds/5?tab=convert");
    const panel = await screen.findByTestId("playground-convert");
    expect(within(panel).getByRole("button", { name: "Convert to issue" })).toBeDisabled();
  });
});
