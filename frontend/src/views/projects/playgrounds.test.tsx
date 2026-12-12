import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { SetupRun } from "../../api/setup";
import type { Instance, InstanceChanges, InstanceOp, Instances, PlaygroundBrief, Project } from "../../api/types";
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
}));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  getConvertRuns: vi.fn(),
  requestConvertRun: vi.fn(),
  getRunStream: vi.fn(),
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
  behind: [], machine: null, created: CREATED, retired_at: null, retired_by: "", ops: null, read_only: "", merge: NO_MERGE, ...over,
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

const convertRun = (over: Partial<SetupRun> = {}): SetupRun => ({
  id: 40, kind: "convert", status: "done", requested_by: "s", note: "mode=playground-to-issue", created: CREATED,
  started: CREATED, finished: CREATED, session_id: "5e1d", exit_code: 0, outcome: "", marker: "", pr_url: "", cost_usd: 1.5,
  error: "", waiting: 0, revises: null, revisable: true, issue_key: "", checkout_path: "/w/worktree-playground-tab-layout",
  instance: 5, issue_keys: [], landing_review: null, profile: null, model: "", effort: "", ...RUN_DEFAULTS, ...over,
});

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, own: null });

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
    renderApp("/projects/cta/playgrounds/5");
    expect(await screen.findByRole("heading", { level: 1, name: "tab-layout" })).toBeInTheDocument();
    await waitFor(() => expect(document.title).toMatch(/^tab-layout — Playground/));
    expect(screen.getByTestId("playground-state")).toHaveTextContent("Running");
    expect(screen.getByRole("link", { name: "http://i31.localhost:2031/" })).toBeInTheDocument();
    const changes = await screen.findByTestId("playground-changes-repo-app");
    expect(workspace.getInstanceChanges).toHaveBeenCalledWith("cta", 5);
    expect(changes).toHaveTextContent("1 ahead, 0 behind origin/development");
    expect(within(changes).getByTestId("playground-changes-repo-app-commits")).toHaveTextContent("0123456789 tab layout");
    expect(within(changes).getByTestId("playground-changes-repo-app-files")).toHaveTextContent("tabs.txt");
    expect(within(changes).getByTestId("playground-changes-repo-app-uncommitted")).toHaveTextContent("notes.txt");
    expect(screen.getByTestId("playground-changes-repo-root")).toHaveTextContent("No changes.");
    await expectNoAxeViolations(screen.getByTestId("playground"));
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
});

describe("Convert to issue (JSW-123)", () => {
  it("converts from the playground's page: the assigner's playground mode with what was asked", async () => {
    const queued = convertRun({ status: "queued", finished: null, exit_code: null, revisable: false, note: "mode=playground-to-issue\nasked: tabs" });
    vi.mocked(setupApi.requestConvertRun).mockResolvedValue(queued);
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "queued", run: queued, asks: [] });
    const user = userEvent.setup();
    renderApp("/projects/cta/playgrounds/5");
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
    renderApp("/projects/cta/playgrounds/5");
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
    renderApp("/projects/cta/playgrounds/5");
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
    renderApp("/projects/cta/playgrounds/5");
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
    renderApp("/projects/cta/playgrounds/5");
    const result = await screen.findByTestId("playground-convert-result");
    expect(within(result).getByTestId("playground-convert-result-again"))
      .toHaveTextContent("look in Jira before converting again: a new Convert would create a second Jira issue.");
  });

  it("holds Convert while an op of the playground runs", async () => {
    vi.mocked(workspace.getInstance).mockResolvedValue(playground({ last_op: op({ action: "stop", status: "running", finished: null }) }));
    renderApp("/projects/cta/playgrounds/5");
    const panel = await screen.findByTestId("playground-convert");
    expect(within(panel).getByRole("button", { name: "Convert to issue" })).toBeDisabled();
  });
});
