import { afterEach, describe, expect, it, onTestFinished, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import i18n from "../../i18n";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/workspace", () => ({ getProject: vi.fn(), listProjects: vi.fn() }));
vi.mock("../../api/profiles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/profiles")>()),
  getProfiles: vi.fn(),
}));
vi.mock("../../api/teams", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/teams")>()),
  getTeams: vi.fn(),
}));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  inspectRepo: vi.fn(),
  registerProject: vi.fn(),
  getSetup: vi.fn(),
  getCheck: vi.fn(),
  requestCheck: vi.fn(),
  writeTeamConfig: vi.fn(),
  writeSecrets: vi.fn(),
  setCredentials: vi.fn(),
  getJiraProjects: vi.fn(),
  getJiraStatuses: vi.fn(),
  getActions: vi.fn(),
  requestAction: vi.fn(),
  requestRun: vi.fn(),
  getRunStream: vi.fn(),
  getRun: vi.fn(),
  cancelRun: vi.fn(),
  answerAsk: vi.fn(),
  reviseRun: vi.fn(),
  resumeRun: vi.fn(),
  getSurveyDocument: vi.fn(),
  getReleases: vi.fn(),
}));
vi.mock("../../api/credentialProfiles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/credentialProfiles")>()),
  getCredentialProfiles: vi.fn(),
  updateCredentialProfile: vi.fn(),
}));
vi.mock("../../api/grants", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/grants")>()),
  getGrants: vi.fn(),
  setGrant: vi.fn(),
  clearGrant: vi.fn(),
}));
vi.mock("../../api/stories", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/stories")>()),
  getStoryQa: vi.fn(), setStoryQa: vi.fn(),
}));
vi.mock("mermaid", () => ({
  default: { initialize: vi.fn(), parse: vi.fn(async () => ({})), render: vi.fn(async () => ({ svg: '<svg data-drawn="yes"></svg>' })) },
}));
import * as authApi from "../../api/auth";
import * as storiesApi from "../../api/stories";
import * as credentialApi from "../../api/credentialProfiles";
import * as grantsApi from "../../api/grants";
import * as profilesApi from "../../api/profiles";
import * as setupApi from "../../api/setup";
import * as teamsApi from "../../api/teams";
import type { RunAsk, RunStream, Secrets, Setup, SetupAction, SetupRun, StatusCheck } from "../../api/setup";
import type { Project } from "../../api/types";
import * as workspace from "../../api/workspace";
import { grant, grantsPayload, mergeGrant } from "../../test/mergeConflicts";
import { PROFILES, TEAMS, TEAMS_NO_DEFAULT } from "../../test/profiles";
import { ASK_DEFAULTS, RUN_DEFAULTS, served } from "../../test/runs";
import { appEvent, installEventSource, openEventStream, openStreams, setTabHidden } from "../../test/eventSource";
import { LIVE_POLL_MS, RUN_POLL_MS } from "../shared/pollPeriods";

const STAFF: authApi.Session = { authenticated: true, username: "ada", is_staff: true, instance: null, station: "pc1", main_url: "" };
const ANON = { authenticated: false, username: "", is_staff: false, instance: null, station: "pc1", main_url: "" };

const PROJECT: Project = {
  id: 1, slug: "demo", name: "Demo", repo_path: "/src/demo", jira_key: "DEM", jira_url: "", statuses: [], kind: "single",
  members: [], remote: "", default_base_branch: "development", production_branch: "main", current_branch: "development",
  tip_sha: "", commit_count: 0, collects_conversations: false, imported_at: null, synced_at: null, jira_synced_at: null,
  jira_full_synced_at: null, conversations_synced_at: null, counts: { commits: 0, issues: 0, conversations: null, branches: 0, worktrees: 0 },
};

const CHECK: StatusCheck = {
  id: 7, status: "done", requested_by: "registration", created: "2026-11-24T10:00:00Z", started: "2026-11-24T10:00:01Z",
  finished: "2026-11-24T10:00:30Z", plugin_root: "/plugin", plugin_sha: "f8f30ede9a00", error: "", titles: {},
  sections: [
    { id: "tooling", state: "ok", rows: [{ name: "jst_dir", status: "OK", detail: "/src/demo/.jst", remedy: "", role: null }] },
    {
      id: "github", state: "fail", rows: [
        { name: "gh_auth", status: "FAIL", detail: "GET /user failed: 401", remedy: "set GITHUB_PAT_TOKEN, then run the checks again.", role: null },
      ],
    },
    {
      id: "jira", state: "ok", rows: [
        { name: "jira_auth", status: "OK", detail: "executor authenticated", remedy: "", role: "executor" },
        { name: "jira_auth", status: "OK", detail: "assigner authenticated", remedy: "", role: "assigner" },
      ],
    },
    { id: "healthcheck", state: "fail", rows: [{ name: "executor", status: "FAIL", detail: "exit 1: 1 FAIL, 0 WARN", remedy: "", role: "executor" }] },
  ],
  base_sync: { base: "development", ahead: 0, behind: 0 },
};

const SECRETS: Secrets = {
  path: ".jst/jira-sdlc-tools.local.env", exists: true, mode: "0600", private: true, ignored: true, tracked: false,
  keys: setupApi.LOCAL_KEYS.map((key) => ({ key, state: key === "GITHUB_PAT_TOKEN" ? "placeholder" : "unset", secret: key.endsWith("TOKEN") })),
  credential_group: "partial",
};

const SETUP: Setup = {
  checkout_present: true,
  jst_present: true,
  plugin_problem: null,
  read_only: "",
  credential_offers: [],
  check: CHECK,
  actions: { base_branch: null, workflow_trial: null },
  runs: { survey: null, stack: null, history: [] },
  secrets: SECRETS,
  team_config: {
    path: ".jst/jira-sdlc-tools.env", exists: true, submodules: [], branches: ["development", "main"],
    remote_branches: ["development", "main"], uncommitted: [],
    stack_branches: { base: "development", production: "main", error: "" },
    stack_members: { members: [], error: "" },
    values: {
      PROJECT_KEY: "DEM", STATUS_TODO: "To Do",
      STATUS_IN_PROGRESS: "In Progress", STATUS_IN_REVIEW: "In Review", STATUS_DONE: "Done",
    },
  },
};

function arrange(session = STAFF, setup: Setup = SETUP) {
  vi.mocked(authApi.getSession).mockResolvedValue(session);
  vi.mocked(workspace.getProject).mockResolvedValue(PROJECT);
  vi.mocked(workspace.listProjects).mockResolvedValue([PROJECT]);
  vi.mocked(setupApi.getSetup).mockResolvedValue(setup);
  vi.mocked(storiesApi.getStoryQa).mockResolvedValue({  // JSW-92: the Merging section's story QA panel
    values: { JST_QA: "", JST_STORY_QA_ON_REFRESH: "", JST_STORY_QA_ROUNDS: "", JST_QA_HOLD_TTL: "" },
    defaults: { JST_QA: "reported", JST_STORY_QA_ON_REFRESH: "keep-if-clean", JST_STORY_QA_ROUNDS: "3", JST_QA_HOLD_TTL: "86400" },
    choices: {},
  });
  vi.mocked(profilesApi.getProfiles).mockResolvedValue({ profiles: PROFILES });
  vi.mocked(teamsApi.getTeams).mockResolvedValue(TEAMS);
  vi.mocked(grantsApi.getGrants).mockResolvedValue(grantsPayload());
  vi.mocked(setupApi.getReleases).mockResolvedValue({ repos: [], pinned: null, source: "" });
}

afterEach(() => {
  vi.useRealTimers();
});

describe("the Setup tab", () => {
  it("shows statuscheck's rows by section, a failing row's remedy open, and passes axe", async () => {
    arrange();
    renderApp("/projects/demo/setup");
    const github = await screen.findByTestId("setup-section-github");
    expect(screen.getByRole("tab", { name: "Setup" })).toHaveAttribute("aria-selected", "true");
    expect(within(github).getByTestId("setup-row-gh_auth-remedy")).toHaveTextContent("set GITHUB_PAT_TOKEN");
    // A passing section starts folded; opening it shows each role's row.
    await userEvent.click(screen.getByRole("button", { name: /3 · Jira/ }));
    expect(screen.getByTestId("setup-row-jira_auth-assigner")).toHaveTextContent("as Assigner");
    expect(screen.getByTestId("setup-check-meta")).toHaveTextContent("f8f30ede9a");
    expect(screen.getByTestId("setup-secret-GITHUB_PAT_TOKEN-state")).toHaveTextContent("Template placeholder");
    await expectNoAxeViolations(screen.getByTestId("setup-checklist").parentElement!);
  });

  it("is read-only without a staff session", async () => {
    arrange(ANON);
    renderApp("/projects/demo/setup");
    expect(await screen.findByTestId("setup-read-only")).toBeInTheDocument();
    expect(screen.queryByTestId("setup-run-check")).not.toBeInTheDocument();
    expect(screen.queryByTestId("setup-secrets-save")).not.toBeInTheDocument();
    expect(screen.getByTestId("setup-secret-JIRA_EXECUTOR_TOKEN-input")).toBeDisabled();
  });

  it("is read-only on an instance's copy of a project, staff or not, the profiles excepted (JSW-29)", async () => {
    arrange({ ...STAFF, instance: "121", station: "pc1", main_url: "http://127.0.0.1:8790" }, { ...SETUP, read_only: "instance 121 on pc1 never writes to the real world" });
    renderApp("/projects/demo/setup");
    const copy = await screen.findByTestId("setup-instance-copy");
    expect(copy).toHaveTextContent("This instance's copy of the project");
    expect(screen.queryByTestId("setup-read-only")).not.toBeInTheDocument(); // staff are signed in: that isn't why
    expect(screen.queryByTestId("setup-run-check")).not.toBeInTheDocument();
    expect(screen.queryByTestId("setup-secrets-save")).not.toBeInTheDocument();
    expect(screen.getByTestId("setup-secret-JIRA_EXECUTOR_TOKEN-input")).toBeDisabled();
  });

  it("follows a check on its events, without polling while the event stream is up (JSW-42)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installEventSource();
    // Counted below: the earlier tests' calls don't count.
    vi.mocked(setupApi.getCheck).mockClear();
    vi.mocked(setupApi.getActions).mockClear();
    vi.mocked(setupApi.getRun).mockClear();
    vi.mocked(setupApi.getRunStream).mockClear();
    arrange(STAFF, { ...SETUP, check: null });
    const queued = { ...CHECK, status: "queued" as const, finished: null, sections: [] };
    vi.mocked(setupApi.requestCheck).mockResolvedValue(queued);
    vi.mocked(setupApi.getCheck).mockResolvedValue(queued);
    renderApp("/projects/demo/setup");
    await userEvent.click(await screen.findByTestId("setup-run-check"));
    expect(await screen.findByTestId("setup-check-status")).toHaveTextContent("Queued");
    const stream = openEventStream();
    await waitFor(() => expect(setupApi.getCheck).toHaveBeenCalledTimes(1));  // the stream came up: read once
    await act(async () => {
      vi.advanceTimersByTime(LIVE_POLL_MS * 10);
    });
    expect(screen.getByTestId("setup-check-status")).toHaveTextContent("Queued");
    expect(setupApi.getCheck).toHaveBeenCalledTimes(1);  // then nothing polled
    vi.mocked(setupApi.getCheck).mockResolvedValue(CHECK);
    stream.send(appEvent({ type: "statuscheck.started", project_slug: "other" }));  // another project's
    stream.send(appEvent({ type: "statuscheck.finished", project_slug: "demo", subject_type: "StatusCheck" }));
    await waitFor(() => expect(screen.getByTestId("setup-check-status")).toHaveTextContent("Checked"));
    expect(setupApi.getCheck).toHaveBeenCalledTimes(2);
  });

  it("queues a check and follows it until it is done", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    arrange(STAFF, { ...SETUP, check: null });
    vi.mocked(setupApi.requestCheck).mockResolvedValue({ ...CHECK, status: "queued", finished: null, sections: [] });
    vi.mocked(setupApi.getCheck).mockResolvedValue(CHECK);
    renderApp("/projects/demo/setup");
    expect(await screen.findByTestId("setup-check-none")).toBeInTheDocument();
    await userEvent.click(await screen.findByTestId("setup-run-check"));
    expect(await screen.findByTestId("setup-check-status")).toHaveTextContent("Queued");
    expect(screen.getByTestId("setup-run-check")).toBeDisabled();
    await act(async () => {
      vi.advanceTimersByTime(LIVE_POLL_MS);
    });
    await waitFor(() => expect(screen.getByTestId("setup-check-status")).toHaveTextContent("Checked"));
    expect(setupApi.getCheck).toHaveBeenCalledWith("demo");
    expect(screen.getByTestId("setup-section-github")).toBeInTheDocument();
  });

  it("warns when the main checkout's base branch is behind origin's", async () => {
    arrange(STAFF, { ...SETUP, check: { ...CHECK, base_sync: { base: "development", ahead: 1, behind: 2 } } });
    renderApp("/projects/demo/setup");
    const behind = await screen.findByTestId("setup-check-behind");
    expect(behind).toHaveTextContent("The main checkout is behind origin");
    expect(behind).toHaveTextContent("Its development is 2 commits behind origin/development");
  });

  it("says nothing about origin when the checkout is up to date", async () => {
    arrange();
    renderApp("/projects/demo/setup");
    expect(await screen.findByTestId("setup-section-github")).toBeInTheDocument();
    expect(screen.queryByTestId("setup-check-behind")).not.toBeInTheDocument();
  });

  it("names the plugin problem and doesn't offer a run", async () => {
    arrange(STAFF, { ...SETUP, plugin_problem: "the plugin predates JST-331 (no gh.sh)" });
    renderApp("/projects/demo/setup");
    expect(await screen.findByTestId("setup-plugin-problem")).toHaveTextContent("JST-331");
    expect(screen.getByTestId("setup-run-check")).toBeDisabled();
  });
});

describe("the project's grant for merge conflicts (JSW-33)", () => {
  const allow = grant({ id: 3, set_by: "ada", set_at: "2026-11-27T10:00:00Z" });

  it("says none is set, and lets staff allow it with an expiry", async () => {
    arrange();
    vi.mocked(grantsApi.setGrant).mockResolvedValue({ grant: allow, ...grantsPayload({ project: allow }) });
    renderApp("/projects/demo/setup/merging");
    const panel = await screen.findByTestId("setup-grants");
    expect(grantsApi.getGrants).toHaveBeenCalledWith("demo", "");
    expect(within(panel).getByTestId("setup-grants-here-state")).toHaveTextContent("Not set");
    expect(within(panel).getByTestId("setup-grants-here-line")).toHaveTextContent("No grant: the card asks on every pause.");
    expect(within(panel).getByRole("button", { name: "Clear" })).toBeDisabled();
    const expires = within(panel).getByLabelText("Expires (optional)");
    await userEvent.type(expires, "2027-01-31T18:00");
    await userEvent.click(within(panel).getByRole("button", { name: "Set the grant" }));
    expect(grantsApi.setGrant).toHaveBeenLastCalledWith("demo", {
      scope: "resolve-conflicts", level: "project", allow: true, expires_at: new Date("2027-01-31T18:00").toISOString(),
    });
    expect(await within(panel).findByTestId("setup-grants-here-state")).toHaveTextContent("Allowed");
    expect(within(panel).getByTestId("setup-grants-here-line")).toHaveTextContent("Set by ada,");
    expect(within(panel).getByTestId("setup-grants-here-line")).toHaveTextContent("No expiry.");
    expect(await screen.findByText("Grant set.")).toBeInTheDocument();
    await expectNoAxeViolations(panel);
  });

  it("sets a deny, clears the grant in force, and keeps the cleared one in the history", async () => {
    const cleared = { ...allow, cleared_by: "bo", cleared_at: "2026-11-28T09:00:00Z", state: "cleared" as const };
    const deny = grant({ id: 4, allow: false, set_by: "ada", expires_at: "2027-02-01T00:00:00Z" });
    arrange();
    vi.mocked(grantsApi.getGrants).mockResolvedValue(grantsPayload({ project: allow }));
    vi.mocked(grantsApi.setGrant).mockResolvedValue({ grant: deny, ...grantsPayload({ project: deny, history: [deny, cleared] }) });
    vi.mocked(grantsApi.clearGrant).mockResolvedValue({ grant: { ...deny, state: "cleared", cleared_by: "ada", cleared_at: "2026-11-28T10:00:00Z" },
      ...grantsPayload({ history: [{ ...deny, state: "cleared", cleared_by: "ada", cleared_at: "2026-11-28T10:00:00Z" }, cleared] }) });
    renderApp("/projects/demo/setup/merging");
    const panel = await screen.findByTestId("setup-grants");
    expect(within(panel).getByTestId("setup-grants-here-state")).toHaveTextContent("Allowed");
    await userEvent.click(within(panel).getByRole("radio", { name: "Deny: always ask" }));
    await userEvent.click(within(panel).getByRole("button", { name: "Set the grant" }));
    expect(grantsApi.setGrant).toHaveBeenLastCalledWith("demo", { scope: "resolve-conflicts", level: "project", allow: false });
    expect(await within(panel).findByText("Denied")).toBeInTheDocument();
    expect(within(panel).getByTestId("setup-grants-here-line")).toHaveTextContent("Expires");

    await userEvent.click(within(panel).getByRole("button", { name: "Clear" }));
    expect(grantsApi.clearGrant).toHaveBeenLastCalledWith("demo", 4);
    await waitFor(() => expect(within(panel).getByTestId("setup-grants-here-state")).toHaveTextContent("Not set"));
    // The history is folded; open, it keeps both, cleared, by whom.
    expect(within(panel).queryByTestId("setup-grants-history-list")).toBeNull();
    expect(within(panel).getByTestId("setup-grants-history")).toHaveTextContent("2 grants");
    await userEvent.click(within(panel).getByTestId("setup-grants-history-summary"));
    const history = await within(panel).findByTestId("setup-grants-history-list");
    expect(within(history).getByTestId("setup-grants-history-4")).toHaveTextContent("Denied · project · set by ada,");
    expect(within(history).getByTestId("setup-grants-history-4")).toHaveTextContent("cleared by ada,");
    expect(within(history).getByTestId("setup-grants-history-3")).toHaveTextContent("Allowed · project · set by ada,");
    expect(within(history).getByTestId("setup-grants-history-3")).toHaveTextContent("cleared by bo,");
  });

  it("shows the server's refusal", async () => {
    arrange();
    vi.mocked(grantsApi.setGrant).mockRejectedValue(new ApiError(400, "expires_at is in the past", { error: "expires_at is in the past" }));
    renderApp("/projects/demo/setup/merging");
    const panel = await screen.findByTestId("setup-grants");
    await userEvent.click(within(panel).getByRole("button", { name: "Set the grant" }));
    expect(await within(panel).findByTestId("setup-grants-refused")).toHaveTextContent("expires_at is in the past");
  });

  it("is read only without staff: what is in force, the sign-in, no Allow / Deny", async () => {
    arrange(ANON);
    vi.mocked(grantsApi.getGrants).mockResolvedValue(grantsPayload({ project: allow }));
    renderApp("/projects/demo/setup/merging");
    const panel = await screen.findByTestId("setup-grants");
    expect(within(panel).getByTestId("setup-grants-here-state")).toHaveTextContent("Allowed");
    expect(within(panel).queryByRole("button", { name: "Set the grant" })).toBeNull();
    expect(within(panel).queryByRole("button", { name: "Clear" })).toBeNull();
    expect(within(panel).getByTestId("setup-grants-sign-in-hint-sign-in")).toHaveTextContent("Sign in to set or clear a grant.");
  });
});

describe("the project's merge setting (JSW-44)", () => {
  it("says you merge by default, and lets staff let agents merge when approved and green", async () => {
    const set = mergeGrant({ id: 21, set_by: "ada" });
    arrange();
    vi.mocked(grantsApi.setGrant).mockResolvedValue({ grant: set, ...grantsPayload({ merge: { project: set } }) });
    renderApp("/projects/demo/setup/merging");
    const panel = await screen.findByTestId("setup-merge-policy");
    expect(within(panel).getByTestId("setup-merge-policy-here-state")).toHaveTextContent("You merge");
    expect(within(panel).getByTestId("setup-merge-policy-here-line")).toHaveTextContent("Not set: you merge.");
    expect(within(panel).getByTestId("setup-merge-policy-main")).toHaveTextContent("Into the production branch it is always you");
    expect(within(panel).getByRole("radio", { name: "You merge (the default): an agent's merge is refused" })).toBeChecked();
    expect(within(panel).getByRole("button", { name: "Clear (back to you merge)" })).toBeDisabled();
    await userEvent.click(within(panel).getByRole("radio", { name: "Agents, when approved and checks are green" }));
    await userEvent.click(within(panel).getByRole("button", { name: "Save" }));
    expect(grantsApi.setGrant).toHaveBeenLastCalledWith("demo", { scope: "merge", level: "project", allow: true, value: "approved-green" });
    expect(await within(panel).findByTestId("setup-merge-policy-here-state")).toHaveTextContent("Agents, when approved and green");
    expect(within(panel).getByTestId("setup-merge-policy-here-line")).toHaveTextContent("Set by ada,");
    expect(await screen.findByText("Merge setting saved.")).toBeInTheDocument();
    await expectNoAxeViolations(panel);
  });

  it("sets you merge as a deny, and clears a setting", async () => {
    const approved = mergeGrant({ id: 22, value: "approved" });
    arrange();
    vi.mocked(grantsApi.getGrants).mockResolvedValue(grantsPayload({ merge: { project: approved } }));
    vi.mocked(grantsApi.setGrant).mockResolvedValue({ grant: approved, ...grantsPayload({ merge: { project: approved } }) });
    vi.mocked(grantsApi.clearGrant).mockResolvedValue({ grant: { ...approved, state: "cleared" }, ...grantsPayload() });
    renderApp("/projects/demo/setup/merging");
    const panel = await screen.findByTestId("setup-merge-policy");
    expect(within(panel).getByTestId("setup-merge-policy-here-state")).toHaveTextContent("Agents, when approved");
    expect(within(panel).getByRole("radio", { name: "Agents, when approved (projects without CI)" })).toBeChecked();
    await userEvent.click(within(panel).getByRole("radio", { name: "You merge (the default): an agent's merge is refused" }));
    await userEvent.click(within(panel).getByRole("button", { name: "Save" }));
    expect(grantsApi.setGrant).toHaveBeenLastCalledWith("demo", { scope: "merge", level: "project", allow: false });
    await userEvent.click(within(panel).getByRole("button", { name: "Clear (back to you merge)" }));
    expect(grantsApi.clearGrant).toHaveBeenLastCalledWith("demo", 22);
    await waitFor(() => expect(within(panel).getByTestId("setup-merge-policy-here-state")).toHaveTextContent("You merge"));
  });

  it("is read only without staff", async () => {
    arrange(ANON);
    vi.mocked(grantsApi.getGrants).mockResolvedValue(grantsPayload({ merge: { project: mergeGrant({}) } }));
    renderApp("/projects/demo/setup/merging");
    const panel = await screen.findByTestId("setup-merge-policy");
    expect(within(panel).getByTestId("setup-merge-policy-here-state")).toHaveTextContent("Agents, when approved and green");
    expect(within(panel).queryByRole("button", { name: "Save" })).toBeNull();
    expect(within(panel).getByTestId("setup-merge-policy-sign-in-hint-sign-in")).toBeInTheDocument();
  });
});

describe("the secrets form", () => {
  it("sends only the filled keys, then forgets the value and shows the key as set", async () => {
    arrange();
    vi.mocked(setupApi.writeSecrets).mockResolvedValue({
      ...SECRETS, keys: SECRETS.keys.map((k) => (k.key === "JIRA_EXECUTOR_TOKEN" ? { ...k, state: "set" } : k)),
    });
    renderApp("/projects/demo/setup/config");
    const input = await screen.findByTestId("setup-secret-JIRA_EXECUTOR_TOKEN-input");
    expect(input).toHaveAttribute("type", "password");
    expect(screen.getByTestId("setup-secrets-save")).toBeDisabled();
    await userEvent.type(input, "tok-123");
    await userEvent.click(screen.getByTestId("setup-secrets-save"));
    expect(setupApi.writeSecrets).toHaveBeenCalledWith("demo", { JIRA_EXECUTOR_TOKEN: "tok-123" });
    await waitFor(() => expect(input).toHaveValue(""));
    expect(screen.getByTestId("setup-secret-JIRA_EXECUTOR_TOKEN-state")).toHaveTextContent("Set");
    expect(document.body.innerHTML).not.toContain("tok-123");
  });

  it("shows a refusal under its field", async () => {
    arrange();
    vi.mocked(setupApi.writeSecrets).mockRejectedValue(
      new ApiError(400, "some values were refused", { error: "some values were refused", fields: { WORKTREES_DIR: "must be an absolute path" } }),
    );
    renderApp("/projects/demo/setup/config");
    await userEvent.type(await screen.findByTestId("setup-secret-WORKTREES_DIR-input"), "relative/dir");
    await userEvent.click(screen.getByTestId("setup-secrets-save"));
    expect(await screen.findByText("must be an absolute path")).toBeInTheDocument();
    expect(screen.getByTestId("setup-secrets-error")).toHaveTextContent("some values were refused");
  });
});

describe("the credentials' source (JSW-37)", () => {
  const PROFILE: credentialApi.CredentialProfile = {
    name: "acme", path: "~/.config/jira-sdlc/profiles/acme.env", mode: "0600", private: true, owners: ["acme"],
    keys: credentialApi.CREDENTIAL_KEYS.map((key) => ({ key, state: "set", secret: key.endsWith("TOKEN") })),
    complete: true, default: false, projects: [{ slug: "demo", name: "Demo", seen: "check" }],
  };
  const onProfile = (): Setup => ({
    ...SETUP,
    secrets: { ...SECRETS, credential_group: "none", keys: SECRETS.keys.map((k) => ({ ...k, state: "unset" })) },
    check: {
      ...CHECK,
      credentials: {
        source: "profile", profile: "acme", path: PROFILE.path, via: "JST_CREDENTIALS in .jst/jira-sdlc-tools.env", owners: ["acme"],
        detail: "profile acme (…)",
      },
    },
    team_config: { ...SETUP.team_config!, values: { ...SETUP.team_config!.values, JST_CREDENTIALS: "acme" } },
  });

  it("offers the owner's profile and uses it", async () => {
    arrange(STAFF, { ...SETUP, credential_offers: [{ name: "acme", owners: ["acme"], default: false, private: true }] });
    vi.mocked(setupApi.setCredentials).mockResolvedValue(onProfile());
    renderApp("/projects/demo/setup/config");
    expect(await screen.findByTestId("setup-credentials-source")).toHaveTextContent("Not checked yet");
    await userEvent.click(screen.getByRole("button", { name: "Use profile acme (acme)" }));
    expect(setupApi.setCredentials).toHaveBeenCalledWith("demo", "acme");
  });

  it("on a profile, writes the credential keys into the profile and the others into the local file", async () => {
    arrange(STAFF, onProfile());
    vi.mocked(credentialApi.getCredentialProfiles).mockResolvedValue({ folder: "~/.config/jira-sdlc/profiles", default: null, profiles: [PROFILE], read_only: "" });
    vi.mocked(credentialApi.updateCredentialProfile).mockResolvedValue({ ...PROFILE, checks_queued: ["demo"] });
    vi.mocked(setupApi.writeSecrets).mockResolvedValue(onProfile().secrets!);
    renderApp("/projects/demo/setup/config");
    expect(await screen.findByTestId("setup-credentials-source")).toHaveTextContent("Profile acme (JST_CREDENTIALS in .jst/jira-sdlc-tools.env), for GitHub owners acme.");
    await waitFor(() => expect(screen.getByTestId("setup-secret-GITHUB_PAT_TOKEN-state")).toHaveTextContent("Set"));
    await userEvent.type(screen.getByTestId("setup-secret-GITHUB_PAT_TOKEN-input"), "pat-1");
    await userEvent.type(screen.getByTestId("setup-secret-WORKTREES_DIR-input"), "/srv/wt");
    await userEvent.click(screen.getByTestId("setup-secrets-save"));
    expect(credentialApi.updateCredentialProfile).toHaveBeenCalledWith("acme", { GITHUB_PAT_TOKEN: "pat-1" });
    expect(setupApi.writeSecrets).toHaveBeenCalledWith("demo", { WORKTREES_DIR: "/srv/wt" });
    await waitFor(() => expect(screen.getByTestId("setup-secret-WORKTREES_DIR-input")).toHaveValue(""));
    expect(document.body.innerHTML).not.toContain("pat-1");
    expect(screen.getByRole("button", { name: "Use this project's own credentials" })).toBeInTheDocument();
  });

  it("shows why the scripts refuse the credentials, with the remedy", async () => {
    arrange(STAFF, {
      ...SETUP,
      check: { ...CHECK, credentials: { source: "error", profile: "acme", detail: "profile 'acme' is for GitHub owner(s) acme, but this project's remotes are owned by globex", remedy: "name a profile whose owners cover globex" } },
    });
    renderApp("/projects/demo/setup/config");
    const source = await screen.findByTestId("setup-credentials-source");
    expect(source).toHaveTextContent("owned by globex");
    expect(source).toHaveTextContent("name a profile whose owners cover globex");
  });
});

describe("the team config form", () => {
  it("saves the edited values", async () => {
    arrange();
    vi.mocked(setupApi.writeTeamConfig).mockImplementation(async (_slug, values) => ({ ...SETUP.team_config!, values }));
    renderApp("/projects/demo/setup/config");
    const todo = await screen.findByRole("textbox", { name: "STATUS_TODO" });
    expect(screen.getByTestId("setup-team-save")).toBeDisabled();
    await userEvent.clear(todo);
    await userEvent.type(todo, "Backlog");
    await userEvent.click(screen.getByTestId("setup-team-save"));
    expect(setupApi.writeTeamConfig).toHaveBeenCalledWith("demo", expect.objectContaining({ STATUS_TODO: "Backlog", PROJECT_KEY: "DEM" }));
    // The branches and the members are stack.d/stack.conf's (JSW-148, JSW-151): the form sends no branch key, nor members.
    const sent = vi.mocked(setupApi.writeTeamConfig).mock.calls[0][1] as Record<string, unknown>;
    expect(Object.keys(sent).filter((k) => k.endsWith("_BRANCH") || k.includes("MEMBERS"))).toEqual([]);
    await waitFor(() => expect(screen.getByTestId("setup-team-save")).toBeDisabled());
  });

  it("shows the branches stack.d/stack.conf records, read-only (JSW-148)", async () => {
    arrange();
    renderApp("/projects/demo/setup/config");
    const branches = await screen.findByTestId("setup-team-branches");
    expect(branches).toHaveTextContent("Base branch");
    expect(branches).toHaveTextContent("development");
    expect(branches).toHaveTextContent("main");
    expect(branches).toHaveTextContent("none: a single repository");
    expect(screen.queryByRole("textbox", { name: /_BRANCH$/ })).toBeNull();  // no input for either: nothing to edit
    expect(screen.queryByRole("combobox", { name: /_BRANCH$/ })).toBeNull();
    expect(screen.queryByTestId("setup-team-branches-missing")).not.toBeInTheDocument();
  });

  it("shows a workspace's members stack.d/stack.conf records, read-only, with no input for them (JSW-151)", async () => {
    arrange(STAFF, {
      ...SETUP,
      team_config: { ...SETUP.team_config!, submodules: ["app", "server", "vendor/lib"], stack_members: { members: ["app", "server"], error: "" } },
    });
    renderApp("/projects/demo/setup/config");
    const branches = await screen.findByTestId("setup-team-branches");
    expect(branches).toHaveTextContent("Member repos");
    expect(branches).toHaveTextContent("app server");
    expect(screen.queryByTestId("setup-team-JST_MEMBERS")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: /MEMBERS/ })).toBeNull();
  });

  it("without stack.d/stack.conf, says so and points at the Stack tab, and offers no base branch to create", async () => {
    const error = "no stack.d/stack.conf: it records the repo's members, branches and release (stack contract 4); run /stack:survey";
    arrange(STAFF, {
      ...SETUP,
      team_config: { ...SETUP.team_config!, remote_branches: [], stack_branches: { base: "", production: "", error } },
    });
    renderApp("/projects/demo/setup/config");
    const notice = await screen.findByTestId("setup-team-branches-missing");
    expect(notice).toHaveTextContent("No branches recorded");
    expect(screen.getByTestId("setup-team-branches-error")).toHaveTextContent(error);
    expect(screen.getByTestId("setup-team-branches-stack")).toHaveAttribute("href", "/projects/demo/setup/stack#setup-runs-block");
    expect(screen.queryByTestId("setup-team-branches")).not.toBeInTheDocument();
    expect(screen.queryByTestId("setup-branch")).not.toBeInTheDocument();
  });
});

describe("registering a project", () => {
  it("is offered to staff, inspects the path, then opens the new project's Setup tab", async () => {
    arrange();
    vi.mocked(setupApi.inspectRepo).mockResolvedValue({
      repo_path: "/src/new-app", origin: "git@github.com:me/new-app.git", branches: ["development", "main"],
      current_branch: "development", submodules: [], registered: null,
      jst: { present: false, team_config: null, local_env_present: false },
      stack_branches: { base: "", production: "", error: "no stack.d/stack.conf: it records the repo's members, branches and release (stack contract 4); run /stack:survey" },
      suggested: { slug: "new-app", name: "New App", jira_key: "" },
    });
    vi.mocked(setupApi.registerProject).mockResolvedValue({ ...PROJECT, slug: "new-app", name: "New App" });
    const { router } = renderApp("/projects");
    await userEvent.click(await screen.findByTestId("projects-register"));
    const dialog = await screen.findByRole("dialog", { name: "Register a project" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Path" }), "/src/new-app/");
    await userEvent.click(within(dialog).getByRole("button", { name: "Look at it" }));
    expect(setupApi.inspectRepo).toHaveBeenCalledWith("/src/new-app/");
    expect(await within(dialog).findByRole("textbox", { name: "Slug" })).toHaveValue("new-app");
    expect(within(dialog).getByTestId("register-facts")).toHaveTextContent("absent: the Setup tab writes it");
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Jira project key" }), "nap");
    await userEvent.click(within(dialog).getByRole("button", { name: "Register" }));
    expect(setupApi.registerProject).toHaveBeenCalledWith({ slug: "new-app", name: "New App", repo_path: "/src/new-app", jira_key: "NAP" });
    await waitFor(() => expect(router.state.location.pathname).toBe("/projects/new-app/setup"));
  });

  it("says when the checkout is registered already, and asks the anonymous to sign in", async () => {
    arrange();
    vi.mocked(setupApi.inspectRepo).mockResolvedValue({
      repo_path: "/src/demo", origin: "", branches: [], current_branch: "", submodules: [],
      jst: { present: true, team_config: null, local_env_present: true },
      stack_branches: { base: "development", production: "main", error: "" },
      registered: { slug: "demo", name: "Demo" }, suggested: { slug: "demo-2", name: "Demo", jira_key: "" },
    });
    renderApp("/projects");
    await userEvent.click(await screen.findByTestId("projects-register"));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Path" }), "/src/demo");
    await userEvent.click(within(dialog).getByRole("button", { name: "Look at it" }));
    expect(await within(dialog).findByTestId("register-taken")).toHaveTextContent("registered already");
    expect(within(dialog).getByRole("button", { name: "Register" })).toBeDisabled();
  });

  it.each([
    [{ base: "trunk", production: "live", error: "" }, "configured (base trunk, production live, from stack.d/stack.conf)"],
    [{ base: "", production: "", error: "no stack.d/stack.conf: …; run /stack:survey" }, "configured; no branches recorded yet"],
  ])("names the branches stack.d/stack.conf records beside a configured .jst/, or says it records none (JSW-148)", async (stackBranches, said) => {
    arrange();
    vi.mocked(setupApi.inspectRepo).mockResolvedValue({
      repo_path: "/src/old-app", origin: "", branches: ["trunk", "live"], current_branch: "trunk", submodules: [], registered: null,
      jst: { present: true, team_config: SETUP.team_config!.values, local_env_present: true },
      stack_branches: stackBranches,
      suggested: { slug: "old-app", name: "Old App", jira_key: "DEM" },
    });
    renderApp("/projects");
    await userEvent.click(await screen.findByTestId("projects-register"));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Path" }), "/src/old-app");
    await userEvent.click(within(dialog).getByRole("button", { name: "Look at it" }));
    expect(await within(dialog).findByTestId("register-facts")).toHaveTextContent(said);
  });

  it("asks an anonymous reader to sign in instead", async () => {
    arrange(ANON);
    renderApp("/projects");
    expect(await screen.findByTestId("projects-sign-in")).toHaveAttribute("href", "/login?next=%2Fprojects");
    expect(screen.queryByTestId("projects-register")).not.toBeInTheDocument();
  });
});

describe("reading the board (jst-install 3b)", () => {
  it("offers the board's statuses and won't save one the board lacks", async () => {
    arrange();
    vi.mocked(setupApi.getJiraProjects).mockResolvedValue({ projects: [{ key: "DEM", name: "Demo", type: "software/next-gen" }] });
    vi.mocked(setupApi.getJiraStatuses).mockResolvedValue({
      key: "DEM", issue_types: ["Task"],
      statuses: [{ name: "Backlog", category: "new" }, { name: "In Progress", category: "indeterminate" },
                 { name: "In Review", category: "indeterminate" }, { name: "Done", category: "done" }],
    });
    vi.mocked(setupApi.writeTeamConfig).mockImplementation(async (_slug, values) => ({ ...SETUP.team_config!, values }));
    renderApp("/projects/demo/setup/config");
    await userEvent.click(await screen.findByTestId("setup-team-read-jira"));
    expect(await screen.findByTestId("setup-team-board-state")).toHaveTextContent("DEM's board: 4 statuses.");
    expect(setupApi.getJiraStatuses).toHaveBeenCalledWith("demo", "DEM");
    // "To Do" was the file's value, but this board has none.
    expect(screen.getByText("Not a status on DEM's board (names match exactly).")).toBeInTheDocument();
    const todo = screen.getByRole("combobox", { name: "STATUS_TODO" });
    await userEvent.clear(todo);
    await userEvent.click(todo);
    await userEvent.click(await screen.findByRole("option", { name: "Backlog" }));
    expect(screen.queryByText(/Not a status on/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId("setup-team-save"));
    expect(setupApi.writeTeamConfig).toHaveBeenCalledWith("demo", expect.objectContaining({ STATUS_TODO: "Backlog" }));
  });

  it("falls back to typing when Jira can't be read", async () => {
    arrange();
    vi.mocked(setupApi.getJiraProjects).mockRejectedValue(new ApiError(502, "jira.sh exited 3: HTTP 401", { error: "jira.sh exited 3: HTTP 401" }));
    renderApp("/projects/demo/setup/config");
    await userEvent.click(await screen.findByTestId("setup-team-read-jira"));
    expect(await screen.findByTestId("setup-team-board-error")).toHaveTextContent("HTTP 401");
    expect(screen.getByRole("textbox", { name: "STATUS_TODO" })).toBeEnabled();
  });
});

const action = (over: Partial<SetupAction>): SetupAction => ({
  id: 3, kind: "base_branch", status: "queued", requested_by: "ada", created: "2026-11-24T10:00:00Z", started: null,
  finished: null, params: {}, results: {}, error: "", ...over,
});

describe("the base branch (jst-install 2b)", () => {
  it("asks before pushing, then follows the run until the branch is there", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    arrange(STAFF, { ...SETUP, team_config: { ...SETUP.team_config!, remote_branches: ["main"] } });
    vi.mocked(setupApi.requestAction).mockResolvedValue(action({ params: { base: "development", production: "main", remote: "origin" } }));
    vi.mocked(setupApi.getActions).mockResolvedValue({
      workflow_trial: null,
      base_branch: action({
        status: "done", finished: "2026-11-24T10:00:09Z", params: { base: "development", production: "main", remote: "origin" },
        results: { steps: [{ id: "probe", outcome: "done", detail: "origin lacks development" }, { id: "push", outcome: "done", detail: "development pushed to origin" }] },
      }),
    });
    renderApp("/projects/demo/setup/config");
    expect(await screen.findByTestId("setup-branch")).toHaveTextContent("The base branch development is missing");
    await userEvent.click(screen.getByRole("button", { name: "Push development to origin…" }));
    const confirm = await screen.findByRole("dialog", { name: "Set up the branch development?" });
    expect(confirm).toHaveTextContent("pre-push hook runs");
    expect(setupApi.requestAction).not.toHaveBeenCalled();
    await userEvent.click(within(confirm).getByRole("button", { name: "Go ahead" }));
    expect(setupApi.requestAction).toHaveBeenCalledWith("demo", "base_branch");
    await act(async () => {
      vi.advanceTimersByTime(LIVE_POLL_MS);
    });
    await waitFor(() => expect(screen.getByTestId("setup-branch")).toHaveTextContent("development is ready, here and on origin"));
    expect(screen.getByTestId("setup-branch-step-push")).toHaveTextContent("Pushed");
  });

  it("follows the run on its events while the event stream is up (JSW-42)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installEventSource();
    // Counted below: the earlier tests' calls don't count.
    vi.mocked(setupApi.getCheck).mockClear();
    vi.mocked(setupApi.getActions).mockClear();
    vi.mocked(setupApi.getRun).mockClear();
    vi.mocked(setupApi.getRunStream).mockClear();
    arrange(STAFF, { ...SETUP, team_config: { ...SETUP.team_config!, remote_branches: ["main"] } });
    vi.mocked(setupApi.requestAction).mockResolvedValue(action({ params: { base: "development", production: "main", remote: "origin" } }));
    const params = { base: "development", production: "main", remote: "origin" };
    vi.mocked(setupApi.getActions).mockResolvedValue({ workflow_trial: null, base_branch: action({ status: "running", params }) });
    renderApp("/projects/demo/setup/config");
    await userEvent.click(await screen.findByRole("button", { name: "Push development to origin…" }));
    await userEvent.click(within(await screen.findByRole("dialog", { name: "Set up the branch development?" })).getByRole("button", { name: "Go ahead" }));
    const stream = openEventStream();
    await waitFor(() => expect(setupApi.getActions).toHaveBeenCalledTimes(1));  // the stream came up: read once
    await act(async () => {
      vi.advanceTimersByTime(LIVE_POLL_MS * 10);
    });
    expect(setupApi.getActions).toHaveBeenCalledTimes(1);  // then nothing polled
    vi.mocked(setupApi.getActions).mockResolvedValue({
      workflow_trial: null,
      base_branch: action({ status: "done", finished: "2026-11-24T10:00:09Z", params,
        results: { steps: [{ id: "push", outcome: "done", detail: "development pushed to origin" }] } }),
    });
    stream.send(appEvent({ type: "setup_action.finished", project_slug: "demo", subject_type: "SetupAction", subject_id: 3 }));
    await waitFor(() => expect(screen.getByTestId("setup-branch")).toHaveTextContent("development is ready, here and on origin"));
    // A later event of the family reads it again; the panel still says the branch is ready.
    stream.send(appEvent({ type: "setup_action.queued", project_slug: "demo" }));
    await waitFor(() => expect(setupApi.getActions).toHaveBeenCalledTimes(3));
    expect(screen.getByTestId("setup-branch")).toHaveTextContent("development is ready, here and on origin");
  });

  it("says nothing while the branch is there", async () => {
    arrange();
    renderApp("/projects/demo/setup/config");
    await screen.findByTestId("setup-team");
    expect(screen.queryByTestId("setup-branch")).not.toBeInTheDocument();
  });
});

describe("the workflow trial (jst-install 3d)", () => {
  it("asks first, then shows each status's outcome and the verified deletion", async () => {
    arrange();
    vi.mocked(setupApi.requestAction).mockResolvedValue(action({
      kind: "workflow_trial", status: "done", finished: "2026-11-24T10:01:00Z",
      results: {
        issue_type: "Task", issue_key: "DEM-77", deleted: true,
        steps: [
          { key: "STATUS_TODO", status: "To Do", outcome: "already", detail: "" },
          { key: "STATUS_IN_PROGRESS", status: "In Progress", outcome: "moved", detail: "" },
          { key: "STATUS_IN_REVIEW", status: "In Review", outcome: "not_offered", detail: "jira: no transition" },
          { key: "STATUS_DONE", status: "Done", outcome: "moved", detail: "" },
        ],
      },
    }));
    renderApp("/projects/demo/setup/stack");
    await userEvent.click(await screen.findByTestId("setup-trial-run"));
    const confirm = await screen.findByRole("dialog", { name: "Try the workflow on DEM's board?" });
    expect(confirm).toHaveTextContent("teammates may see it");
    await userEvent.click(within(confirm).getByRole("button", { name: "Run the trial" }));
    expect(setupApi.requestAction).toHaveBeenCalledWith("demo", "workflow_trial");
    expect(await screen.findByTestId("setup-trial-step-STATUS_IN_REVIEW")).toHaveAttribute("data-outcome", "not_offered");
    expect(screen.getByTestId("setup-trial-meta")).toHaveTextContent("DEM-77");
    expect(screen.getByTestId("setup-trial-deleted")).toHaveTextContent("Deleted, and checked gone");
    expect(screen.getByTestId("setup-trial-not-offered")).toBeInTheDocument();
  });

  it("waits for a saved team config", async () => {
    arrange(STAFF, { ...SETUP, team_config: { ...SETUP.team_config!, exists: false } });
    renderApp("/projects/demo/setup/stack");
    expect(await screen.findByTestId("setup-trial-run")).toBeDisabled();
    expect(screen.getByTestId("setup-trial")).toHaveTextContent("Save the team config");
  });
});

const run = (over: Partial<SetupRun> = {}): SetupRun => served({
  id: 41, kind: "survey", status: "running", requested_by: "ada", note: "", created: "2026-11-25T09:00:00Z",
  started: "2026-11-25T09:00:02Z", finished: null, session_id: "1b2c", exit_code: null, outcome: "", marker: "", pr_url: "",
  cost_usd: null, error: "", waiting: 0, revises: null, revisable: false, issue_key: "", checkout_path: "", instance: null, issue_keys: [], landing_review: null, profile: null, model: "", effort: "", ...RUN_DEFAULTS, ...over,
});

const stream = (r: SetupRun, entries: RunStream["entries"], offset = 100, asks: RunAsk[] = []): RunStream => ({
  entries, offset, status: r.status, run: r, asks,
});

const ask = (over: Partial<RunAsk> = {}): RunAsk => ({
  id: 5, kind: "question", status: "pending", tool_use_id: "toolu_q", tool_name: "AskUserQuestion", input: {}, answers: [], reply: "", note: "",
  decided_by: "", decided_at: null, expires_at: "2026-11-25T10:00:00Z", created: "2026-11-25T09:00:00Z", ...ASK_DEFAULTS,
  questions: [
    { id: "q1", header: "Ports", question: "Which port layout?", multi: false, options: [
      { label: "One block (Recommended)", description: "24000 + 3N" }, { label: "Keep the old bases", description: "" }] },
    { id: "q2", header: "Shared", question: "Which services share?", multi: true, options: [
      { label: "Kafka", description: "" }, { label: "Postgres", description: "" }] },
  ],
  ...over,
});
const permission = (over: Partial<RunAsk> = {}): RunAsk =>
  ask({ id: 6, kind: "permission", tool_name: "WebFetch", input: { url: "https://example.com" }, questions: [], ...over });

describe("the stack's setup runs (/stack:survey, /stack:build, JSW-132)", () => {
  it("asks first, sends the note, then shows the transcript, the outcome and the PR", async () => {
    arrange();
    const live = run({ note: "the API moved" });
    const ended = run({
      note: "the API moved", status: "done", finished: "2026-11-25T09:04:00Z", outcome: "written",
      marker: "SURVEY WRITTEN stack/survey", branch: "stack/survey", pr_url: "https://github.com/o/r/pull/7", cost_usd: 0.42,
    });
    vi.mocked(setupApi.requestRun).mockResolvedValue(live);
    vi.mocked(setupApi.getRunStream)
      .mockResolvedValueOnce(stream(live, [
        { kind: "text", text: "Reading the repo." },
        { kind: "tool", id: "t1", name: "Bash", summary: "git status" },
      ]))
      .mockResolvedValue(stream(ended, [{ kind: "result", text: "Delivered as https://github.com/o/r/pull/7.\n\nSURVEY WRITTEN stack/survey", is_error: false, cost_usd: 0.42, turns: 9 }], 200));
    renderApp("/projects/demo/setup/stack");
    const user = userEvent.setup();
    await user.click(await screen.findByTestId("setup-run-survey-run"));
    const confirm = await screen.findByRole("dialog", { name: "Run the survey?" });
    await user.type(within(confirm).getByRole("textbox", { name: /A note for the skill/ }), "the API moved");
    // A Setup step has no role: without a pick, the CLI's default model.
    expect(within(confirm).getByRole("combobox", { name: "Worker profile" })).toHaveTextContent("The CLI's default model");
    await user.click(within(confirm).getByRole("button", { name: "Run the survey" }));
    expect(setupApi.requestRun).toHaveBeenCalledWith("demo", "survey", "the API moved", null);
    const transcript = await screen.findByRole("list", { name: "The run's transcript" });
    expect(transcript).toHaveTextContent("Reading the repo.");
    expect(transcript).toHaveTextContent("Bash git status");
    // The stack step can't start while the survey runs.
    expect(screen.getByTestId("setup-run-stack-run")).toBeDisabled();
    await waitFor(() => expect(screen.getByTestId("setup-run-survey-status")).toHaveTextContent("Finished"), { timeout: 6000 });
    expect(setupApi.getRunStream).toHaveBeenCalledWith("demo", 41, 100);  // each read starts where the last ended
    expect(screen.getByTestId("setup-run-survey-outcome")).toHaveTextContent("Written");
    expect(within(screen.getByTestId("setup-run-survey-pr")).getByRole("link", { name: "https://github.com/o/r/pull/7" })).toHaveAttribute("href", "https://github.com/o/r/pull/7");
    // The final message is Markdown: its PR address is a link too.
    expect(within(screen.getByTestId("setup-run-survey-transcript")).getAllByRole("link", { name: "https://github.com/o/r/pull/7" })[0]).toHaveAttribute("target", "_blank");
    expect(screen.getByTestId("setup-run-survey-meta")).toHaveTextContent("$0.42");
    await expectNoAxeViolations(screen.getByTestId("setup-runs"));
  }, 20000);

  it("follows a live run's lines and events on the tab's one stream, without polling (JSW-42)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installEventSource();
    // Counted below: the earlier tests' calls don't count.
    vi.mocked(setupApi.getRun).mockClear();
    vi.mocked(setupApi.getRunStream).mockClear();
    const live = run({ kind: "stack" });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: live, history: [live] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ ...stream(live, [{ kind: "text", text: "Reading the repo." }], 120), lines: 2 });
    vi.mocked(setupApi.getRun).mockResolvedValue({ ...live, report: "", prs: [], usage: {}, asks: [] });
    renderApp("/projects/demo/setup/stack");
    const transcript = await screen.findByTestId("setup-run-stack-transcript");
    expect(await within(transcript).findByText("Reading the repo.")).toBeInTheDocument();
    // The transcript so far, then its lines on the tab's stream, from the line it ended at: one connection (F1).
    await waitFor(() => expect(openStreams().at(-1)?.url).toContain("runs=41:2"));
    expect(openStreams()).toHaveLength(1);
    expect(openStreams()[0].url).not.toContain("/runs/");
    const tab = openStreams()[0];
    tab.open();
    await waitFor(() => expect(setupApi.getRun).toHaveBeenCalledWith(41));  // the stream came up: read once
    const reads = vi.mocked(setupApi.getRunStream).mock.calls.length;
    const line = { run: 41, line: 3, offset: 180, entries: [{ kind: "text", text: "Writing the stack." }] };
    tab.send(line, { event: "line" });
    tab.send(line, { event: "line" });  // a resend
    tab.send({ ...line, run: 40, line: 4 }, { event: "line" });  // another run's
    expect(await within(transcript).findByText("Writing the stack.")).toBeInTheDocument();
    expect(within(transcript).getAllByText("Writing the stack.")).toHaveLength(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(RUN_POLL_MS * 10);
    });
    expect(setupApi.getRunStream).toHaveBeenCalledTimes(reads);  // the stream up: nothing polled
    // An ask of this run: only the run and its asks are read again (the transcript is the stream's).
    vi.mocked(setupApi.getRun).mockResolvedValue({ ...run({ kind: "stack", waiting: 1 }), report: "", prs: [], usage: {}, asks: [ask()] });
    tab.send(appEvent({ type: "ask.created", subject_type: "RunAsk", subject_id: 5, payload: { run: 41 } }));
    expect(await screen.findByText("Which port layout?")).toBeInTheDocument();
    // Its end: the run is read as it ended; the tab's stream stays.
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ ...stream(run({ kind: "stack", status: "done", finished: "2026-11-25T09:04:00Z", outcome: "written" }), [], 180), lines: 0 });
    tab.send({ run: 41, status: "done", line: 3, offset: 180 }, { event: "run_end" });
    await waitFor(() => expect(screen.getByTestId("setup-run-stack-status")).toHaveTextContent("Finished"));
    expect(setupApi.getRunStream).toHaveBeenLastCalledWith("demo", 41, 180);
    expect(tab.closed).toBe(false);
  });

  it("closes the tab's stream while the tab is hidden, and resumes from the last id and line with nothing lost (JSW-42)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installEventSource();
    vi.mocked(setupApi.getRun).mockClear();
    vi.mocked(setupApi.getRunStream).mockClear();
    const live = run({ kind: "stack" });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: live, history: [live] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ ...stream(live, [{ kind: "text", text: "Reading the repo." }], 120), lines: 2 });
    vi.mocked(setupApi.getRun).mockResolvedValue({ ...live, report: "", prs: [], usage: {}, asks: [] });
    renderApp("/projects/demo/setup/stack");
    const transcript = await screen.findByTestId("setup-run-stack-transcript");
    await waitFor(() => expect(openStreams().at(-1)?.url).toContain("runs=41:2"));
    const first = openStreams()[0];
    first.open();
    first.send({ after: 500, version: 1 }, { event: "ready", id: 500 });  // the server's cursor: "after 500"
    first.send({ run: 41, line: 3, offset: 180, entries: [{ kind: "text", text: "Line three." }] }, { event: "line" });
    expect(await within(transcript).findByText("Line three.")).toBeInTheDocument();
    first.send(appEvent({ id: 501, type: "project.registered", project_slug: "other" }));
    // Hidden: the stream closes, and nothing polls, however long.
    setTabHidden(true);
    expect(first.closed).toBe(true);
    const reads = vi.mocked(setupApi.getRunStream).mock.calls.length + vi.mocked(setupApi.getRun).mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(RUN_POLL_MS * 20);
    });
    expect(openStreams()).toHaveLength(0);
    expect(vi.mocked(setupApi.getRunStream).mock.calls.length + vi.mocked(setupApi.getRun).mock.calls.length).toBe(reads);
    // Visible again: one new stream, from the last event id and the run's last line.
    setTabHidden(false);
    expect(openStreams()).toHaveLength(1);
    const again = openStreams()[0];
    expect(again.url).toContain("after=501");
    expect(again.url).toContain("runs=41:3");
    again.open();
    await waitFor(() => expect(vi.mocked(setupApi.getRun).mock.calls.length).toBeGreaterThan(0));  // what changed meanwhile
    again.send({ run: 41, line: 4, offset: 240, entries: [{ kind: "text", text: "Line four, written while hidden." }] }, { event: "line" });
    expect(await within(transcript).findByText("Line four, written while hidden.")).toBeInTheDocument();
    expect(within(transcript).getAllByText("Line three.")).toHaveLength(1);
  });

  it("stops a running run after asking", async () => {
    const live = run({ kind: "stack" });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: live, history: [live] } });
    const cancelled = run({ kind: "stack", status: "cancelled", error: "cancelled by ada" });
    let now = live;  // what the server says the run is
    vi.mocked(setupApi.getRunStream).mockImplementation(async () => stream(now, []));
    vi.mocked(setupApi.cancelRun).mockImplementation(async () => (now = cancelled));
    renderApp("/projects/demo/setup/stack");
    const user = userEvent.setup();
    await user.click(await screen.findByTestId("setup-run-stack-cancel"));
    const confirm = await screen.findByRole("dialog", { name: "Stop this run?" });
    await user.click(within(confirm).getByRole("button", { name: "Stop the run" }));
    expect(setupApi.cancelRun).toHaveBeenCalledWith("demo", 41);
    expect(await screen.findByTestId("setup-run-stack-status")).toHaveTextContent("Cancelled");
    expect(screen.queryByTestId("setup-run-stack-error")).not.toBeInTheDocument();
  });

  it("follows a run of its step started elsewhere, on that run's setup_run.queued (JSW-67)", async () => {
    installEventSource();
    vi.mocked(setupApi.getRun).mockClear();
    const ended = run({ id: 40, status: "done", finished: "2026-11-25T09:04:00Z", outcome: "written" });
    const started = run({ id: 42, waiting: 1 });
    const stackRun = run({ id: 41, kind: "stack" });
    arrange(STAFF, { ...SETUP, runs: { survey: ended, stack: null, history: [ended] } });
    vi.mocked(setupApi.getRunStream).mockImplementation(async (_slug, id) =>
      id === 42 ? stream(started, [{ kind: "text", text: "Started from a terminal." }], 100, [ask()])
        : id === 41 ? stream(stackRun, [{ kind: "text", text: "The stack step's own run." }]) : stream(ended, []));
    vi.mocked(setupApi.getRun).mockImplementation(async (id) => ({ ...(id === 42 ? started : stackRun), report: "", prs: [], usage: {}, asks: [] }));
    renderApp("/projects/demo/setup/stack");
    expect(await screen.findByTestId("setup-run-survey-status")).toHaveTextContent("Finished");
    const tab = openEventStream();
    // Another project's run, and an older one of this step, aren't followed.
    tab.send(appEvent({ type: "setup_run.queued", subject_type: "Run", subject_id: 43, project_slug: "other", payload: { kind: "survey" } }));
    tab.send(appEvent({ type: "setup_run.queued", subject_type: "Run", subject_id: 39, project_slug: "demo", payload: { kind: "survey" } }));
    await act(async () => undefined);
    expect(setupApi.getRun).not.toHaveBeenCalled();
    // The other step's run goes to that step only.
    tab.send(appEvent({ type: "setup_run.queued", subject_type: "Run", subject_id: 41, project_slug: "demo", payload: { kind: "stack" } }));
    expect(await screen.findByText("The stack step's own run.")).toBeInTheDocument();
    expect(screen.getByTestId("setup-run-stack-status")).toHaveTextContent("Running");
    expect(screen.getByTestId("setup-run-survey-status")).toHaveTextContent("Finished");
    // This step's new run: its transcript, its card and its Stop, without reloading the tab.
    tab.send(appEvent({ type: "setup_run.queued", subject_type: "Run", subject_id: 42, project_slug: "demo", payload: { kind: "survey" } }));
    expect(await screen.findByText("Started from a terminal.")).toBeInTheDocument();
    expect(screen.getByTestId("setup-run-survey-status")).toHaveTextContent("Waiting for you");
    expect(screen.getByRole("group", { name: "The run asks you" })).toBeInTheDocument();
    expect(screen.getByTestId("setup-run-survey-cancel")).toBeInTheDocument();
  });

  it("drops a read answered after a newer one: a late poll doesn't bring an answered card back (JSW-67)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const asking = run({ kind: "stack", waiting: 1 });
    const answered = run({ kind: "stack", waiting: 0 });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: asking, history: [asking] } });
    let late: (value: RunStream) => void = () => undefined;
    vi.mocked(setupApi.getRunStream)
      .mockResolvedValueOnce(stream(asking, [], 100, [ask()]))
      .mockImplementationOnce(() => new Promise<RunStream>((resolve) => { late = resolve; }))
      .mockResolvedValue(stream(answered, [], 100, [ask({ status: "answered", decided_by: "human:bo" })]));
    renderApp("/projects/demo/setup/stack");
    expect(await screen.findByRole("group", { name: "The run asks you" })).toBeInTheDocument();
    // The stream is down (jsdom): a poll leaves, and its answer is slow; the next poll's answer comes first.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(RUN_POLL_MS);
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(RUN_POLL_MS);
    });
    await waitFor(() => expect(screen.queryByRole("group", { name: "The run asks you" })).not.toBeInTheDocument());
    expect(screen.getByTestId("setup-run-stack-status")).toHaveTextContent("Running");
    // The first poll answers now, with the card still pending: older than what is shown, so it is dropped.
    await act(async () => {
      late(stream(asking, [], 100, [ask()]));
    });
    expect(screen.queryByRole("group", { name: "The run asks you" })).not.toBeInTheDocument();
    expect(screen.getByTestId("setup-run-stack-status")).toHaveTextContent("Running");
  });

  it("shows a skill that stopped without writing, and a refusal", async () => {
    const stopped = run({ kind: "stack", status: "done", finished: "2026-11-25T09:01:00Z", outcome: "not_written", marker: "STACK NOT WRITTEN: no stack.d/STACK.md on development" });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: stopped, history: [stopped] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(stopped, []));
    vi.mocked(setupApi.requestRun).mockRejectedValue(new ApiError(400, "a stack:survey run is running for this project (run 40)", { error: "a stack:survey run is running for this project (run 40)" }));
    renderApp("/projects/demo/setup/stack");
    expect(await screen.findByTestId("setup-run-stack-marker")).toHaveTextContent("STACK NOT WRITTEN: no stack.d/STACK.md on development");
    const user = userEvent.setup();
    await user.click(screen.getByTestId("setup-run-survey-run"));
    await user.click(within(await screen.findByRole("dialog", { name: "Run the survey?" })).getByRole("button", { name: "Run the survey" }));
    expect(await screen.findByTestId("setup-run-survey-refused")).toHaveTextContent("is running for this project");
  });

  it("shows what the repo has from the check's rows, whoever ran the skill, and follows a new check", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const issue = (stack: string) => ({
      id: "issue" as const, state: "info" as const, rows: [
        { name: "stack_doc", status: "INFO" as const, detail: "stack.d/STACK.md (layout single, pattern toolchain, members none)", remedy: "", role: null },
        { name: "stack", status: "INFO" as const, detail: stack, remedy: "", role: null },
      ],
    });
    const before = { ...CHECK, sections: [...CHECK.sections, issue("none needed (pattern toolchain), but no .jst/bootstrap.sh yet — the project adds one")] };
    const after = { ...CHECK, id: 8, sections: [...CHECK.sections, issue("none needed (pattern toolchain: nothing to run; .jst/bootstrap.sh sets up each worktree)")] };
    arrange(STAFF, { ...SETUP, check: before });
    vi.mocked(setupApi.requestCheck).mockResolvedValue({ ...before, status: "queued", finished: null });
    vi.mocked(setupApi.getCheck).mockResolvedValue(after);
    renderApp("/projects/demo/setup/stack");
    expect(await screen.findByTestId("setup-run-survey-repo")).toHaveTextContent("In the main checkout, at the last check: stack.d/STACK.md (layout single, pattern toolchain, members none)");
    expect(screen.getByTestId("setup-run-stack-repo")).toHaveTextContent("but no .jst/bootstrap.sh yet");
    expect(screen.getByTestId("setup-run-stack-none")).toHaveTextContent("Not run from here yet.");
    await userEvent.click(screen.getByTestId("setup-run-check"));
    await act(async () => {
      vi.advanceTimersByTime(LIVE_POLL_MS);
    });
    await waitFor(() => expect(screen.getByTestId("setup-run-stack-repo")).toHaveTextContent(".jst/bootstrap.sh sets up each worktree"));
  });

  it("shows a toolchain project's stack as an outcome, not a skip", async () => {
    const hook = run({ kind: "stack", status: "done", finished: "2026-11-25T09:15:00Z", outcome: "skipped", marker: "STACK SKIPPED stack/build", branch: "stack/build", pr_url: "https://github.com/o/r/pull/24" });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: hook, history: [hook] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(hook, []));
    renderApp("/projects/demo/setup/stack");
    expect(await screen.findByTestId("setup-run-stack-outcome")).toHaveTextContent("No ./stack needed (toolchain)");
    expect(screen.queryByTestId("setup-run-stack-marker")).not.toBeInTheDocument();
  });

  it("shows a stack whose trial didn't run, with the skill's reason", async () => {
    const marker = "STACK WRITTEN, TRIAL NOT RUN: nothing listens on the main checkout's shared port(s) 29392 52790 stack/build";
    const untried = run({ kind: "stack", status: "done", finished: "2026-11-25T11:00:00Z", outcome: "untried", marker, branch: "stack/build", pr_url: "https://github.com/o/r/pull/7" });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: untried, history: [untried] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(untried, []));
    renderApp("/projects/demo/setup/stack");
    expect(await screen.findByTestId("setup-run-stack-outcome")).toHaveTextContent("Written, not tried");
    const alert = screen.getByTestId("setup-run-stack-marker");
    expect(alert).toHaveTextContent("the trial didn't run");
    expect(alert).toHaveTextContent("shared port(s) 29392 52790");
    expect(screen.getByRole("link", { name: "https://github.com/o/r/pull/7" })).toBeInTheDocument();
    expect(screen.queryByTestId("setup-run-stack-branch")).not.toBeInTheDocument();  // delivered: its PR says it
  });

  it("shows a failed trial as a failed run, with its step, its branch and the two ways on", async () => {
    const failed = run({
      kind: "stack", status: "failed", finished: "2026-11-25T11:00:00Z", outcome: "trial_failed",
      marker: "STACK WRITTEN, TRIAL FAILED: start stack/build", branch: "stack/build", trial_step: "start",
      error: "the trial failed at start: the stack is on stack/build, with its commits and the trial's logs, not delivered",
    });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: failed, history: [failed] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(failed, []));
    renderApp("/projects/demo/setup/stack");
    expect(await screen.findByTestId("setup-run-stack-status")).toHaveTextContent("Failed");
    expect(screen.getByTestId("setup-run-stack-outcome")).toHaveTextContent("Trial failed");
    const alert = screen.getByTestId("setup-run-stack-trial-failed");
    expect(alert).toHaveTextContent("The trial failed at “start”");
    expect(screen.getByTestId("setup-run-stack-trial-failed-again")).toHaveTextContent("Build the stack again: it continues on stack/build, with two fresh fix rounds.");
    expect(screen.getByTestId("setup-run-stack-trial-failed-by-hand")).toHaveTextContent("stack-trial.sh --ref <the commit>");
    // The command is machine text: left to right, a line of its own (it scrolls, never wraps), in either language.
    const command = screen.getByTestId("setup-run-stack-trial-failed-command");
    expect(command).toHaveAttribute("dir", "ltr");
    expect(command).toHaveTextContent("bash <the stack plugin>/skills/_shared/scripts/stack-trial.sh --ref <the commit>");
    const branch = screen.getByTestId("setup-run-stack-branch");
    expect(branch).toHaveTextContent("Committed on stack/build");
    // Under the alert (revision 1 of JSW-132, QA run 710): the alert first, then the branch.
    expect(alert.compareDocumentPosition(branch) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByTestId("setup-run-stack-error")).not.toBeInTheDocument();  // the trial's alert says it
    expect(screen.getByTestId("setup-run-stack-run")).toBeEnabled();  // building again continues on the branch
    await expectNoAxeViolations(screen.getByTestId("setup-run-stack"));
  });

  it("says a finished run's branch wasn't delivered, never that the run failed (JSW-132 round 2)", async () => {
    const undelivered = run({
      kind: "survey", status: "done", finished: "2026-11-25T11:00:00Z", outcome: "written", marker: "SURVEY WRITTEN stack/survey",
      branch: "stack/survey", error: "stack/survey wasn't delivered: .: push failed: remote rejected",
    });
    arrange(STAFF, { ...SETUP, runs: { survey: undelivered, stack: null, history: [undelivered] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(undelivered, []));
    renderApp("/projects/demo/setup/stack");
    const alert = await screen.findByTestId("setup-run-survey-error");
    expect(screen.getByTestId("setup-run-survey-status")).toHaveTextContent("Finished");
    expect(alert).toHaveTextContent("The run finished, but its branch wasn't delivered");
    expect(alert).toHaveTextContent("stack/survey wasn't delivered: .: push failed: remote rejected");
    expect(alert).not.toHaveTextContent("The run failed");
    expect(screen.getByTestId("setup-run-survey-branch")).toHaveTextContent("Committed on stack/survey");
  });

  it("shows the run's question, waits for every answer, and sends them back", async () => {
    const live = run({ waiting: 1 });
    arrange(STAFF, { ...SETUP, runs: { survey: live, stack: null, history: [live] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(live, [], 100, [ask()]));
    vi.mocked(setupApi.answerAsk).mockImplementation(async (_s, _r, _a, decision) =>
      ask({ status: "answered", decided_by: "human:ada", answers: "answers" in decision ? decision.answers : [] }));
    renderApp("/projects/demo/setup/stack");
    const card = await screen.findByRole("group", { name: "The run asks you" });
    expect(screen.getByTestId("setup-run-survey-status")).toHaveTextContent("Waiting for you");
    await expectNoAxeViolations(card);
    const send = within(card).getByRole("button", { name: "Send the answers" });
    expect(send).toBeDisabled();
    const user = userEvent.setup();
    await user.click(within(card).getByRole("radio", { name: /Keep the old bases/ }));
    expect(send).toBeDisabled();  // the second question still has no answer
    await user.click(within(card).getByRole("checkbox", { name: "Kafka" }));
    await user.type(within(card).getAllByRole("textbox", { name: "Your own answer (optional)" })[1], "and Redis");
    await user.click(send);
    expect(setupApi.answerAsk).toHaveBeenCalledWith("demo", 41, 5, { answers: [
      { id: "q1", pick: ["Keep the old bases"], text: "" }, { id: "q2", pick: ["Kafka"], text: "and Redis" }] });
    const decided = await screen.findByTestId("setup-run-survey-asks-5-decided");
    expect(decided).toHaveTextContent("Answered by ada:");
    expect(within(decided).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Ports: Keep the old bases", "Shared: Kafka, and Redis"]);
    expect(screen.queryByRole("group", { name: "The run asks you" })).not.toBeInTheDocument();
  });

  it("asks before a tool it may not use, and shows a refused decision", async () => {
    const live = run({ kind: "stack", waiting: 1 });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: live, history: [live] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(live, [], 100, [permission()]));
    vi.mocked(setupApi.answerAsk)
      .mockRejectedValueOnce(new ApiError(400, "ask 6 is expired", { error: "ask 6 is expired" }))
      .mockResolvedValue(permission({ status: "denied", decided_by: "human:ada", note: "no network" }));
    renderApp("/projects/demo/setup/stack");
    const card = await screen.findByRole("group", { name: "The run asks to use WebFetch" });
    expect(within(card).getByLabelText("What it would run")).toHaveTextContent('"url": "https://example.com"');
    const user = userEvent.setup();
    await user.type(within(card).getByRole("textbox", { name: "A note for the run (optional)" }), "no network");
    await user.click(within(card).getByRole("button", { name: "Deny" }));
    expect(await within(card).findByTestId("setup-run-stack-asks-6-refused")).toHaveTextContent("ask 6 is expired");
    await user.click(within(card).getByRole("button", { name: "Deny" }));
    expect(setupApi.answerAsk).toHaveBeenLastCalledWith("demo", 41, 6, { allow: false, note: "no network" });
    expect(await screen.findByTestId("setup-run-stack-asks-6-decided")).toHaveTextContent("WebFetch denied by ada · no network");
  });

  it("shows a pending question read-only without a staff session, and what expired", async () => {
    const live = run({ waiting: 1 });
    arrange(ANON, { ...SETUP, runs: { survey: live, stack: null, history: [live] } });
    const expired = ask({ id: 4, status: "expired", decided_by: "timeout" });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(live, [], 100, [expired, ask()]));
    renderApp("/projects/demo/setup/stack");
    const card = await screen.findByRole("group", { name: "The run asks you" });
    expect(card).toHaveTextContent("A staff member answers here.");
    expect(within(card).queryByRole("button")).not.toBeInTheDocument();
    expect(within(card).getByRole("radio", { name: /Keep the old bases/ })).toBeDisabled();
    expect(screen.getByTestId("setup-run-survey-asks-4-decided")).toHaveTextContent("Not answered (timeout): the run took its recommendation");
  });

  it("asks for changes on a finished step, then follows the revision", async () => {
    const ended = run({ status: "done", finished: "2026-11-25T09:04:00Z", outcome: "written", revisable: true,
      marker: "SURVEY WRITTEN stack/survey", branch: "stack/survey", pr_url: "https://github.com/o/r/pull/17" });
    const revision = run({ id: 42, revises: 41, note: "Hard-link media/ too.\nAnd say why." });
    arrange(STAFF, { ...SETUP, runs: { survey: ended, stack: null, history: [ended] } });
    vi.mocked(setupApi.getRunStream).mockImplementation(async (_s, id) => stream(id === 42 ? revision : ended, []));
    vi.mocked(setupApi.reviseRun).mockResolvedValue(revision);
    renderApp("/projects/demo/setup/stack");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Ask for changes…" }));
    const dialog = await screen.findByRole("dialog", { name: "Ask for changes?" });
    const send = within(dialog).getByRole("button", { name: "Ask for the changes" });
    expect(send).toBeDisabled();
    await user.type(within(dialog).getByRole("textbox", { name: "What should change" }), "Hard-link media/ too.");
    await user.click(send);
    expect(setupApi.reviseRun).toHaveBeenCalledWith("demo", 41, "Hard-link media/ too.");
    expect(await screen.findByTestId("setup-run-survey-revises")).toHaveTextContent("Continues run 41 with the changes asked for");
    expect(screen.getByTestId("setup-run-survey-note")).toHaveTextContent("Changes asked: Hard-link media/ too. And say why.");
    expect(screen.getByTestId("setup-run-survey-cancel")).toBeInTheDocument();  // the revision runs like any run
    expect(screen.queryByRole("button", { name: "Ask for changes…" })).not.toBeInTheDocument();
  });

  it("offers the Release step beside Survey and Build, with the project's releases read-only (JSW-143)", async () => {
    const released = run({ id: 44, kind: "release", status: "done", finished: "2026-12-15T09:04:00Z", outcome: "written",
      marker: "RELEASE WRITTEN stack/release", branch: "stack/release", pr_url: "https://github.com/o/r/pull/21" });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: null, release: released, history: [released] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(released, []));
    vi.mocked(setupApi.getReleases).mockResolvedValue({
      source: "the checkouts' local tags, as last fetched",
      repos: [
        { name: "Demo", path: "/w/demo", slug: "o/demo", readable: true, releases_url: "https://github.com/o/demo/releases",
          latest: { tag: "v0.2.0", date: "2026-12-01T10:00:00+00:00", url: "https://github.com/o/demo/releases/tag/v0.2.0" } },
        { name: "web", path: "/w/demo/web", slug: "o/web", readable: true, releases_url: "https://github.com/o/web/releases", latest: null },
        { name: "lib", path: "/w/demo/lib", slug: "", readable: false, releases_url: "", latest: null },
      ],
      pinned: { tag: "v0.2.0", url: "https://github.com/o/demo/releases/tag/v0.2.0", members: [
        { path: "web", sha: "0123456789abcdef0123", version: "untagged", url: "" },
        { path: "plugin", sha: "fedcba", version: "v0.11.0", url: "https://github.com/o/plugin/releases/tag/v0.11.0" },
      ] },
    });
    renderApp("/projects/demo/setup/stack");
    const step = await screen.findByTestId("setup-run-release");
    expect(within(step).getByRole("heading", { name: "Release" })).toBeInTheDocument();
    expect(within(step).getByRole("button", { name: "Write the release workflows…" })).toBeEnabled();
    expect(screen.getByTestId("setup-run-release-outcome")).toHaveTextContent("Written");
    expect(screen.getByTestId("setup-run-release-pr")).toHaveTextContent("https://github.com/o/r/pull/21");
    const latest = await screen.findByTestId("setup-run-release-releases-repo-Demo");
    expect(within(latest).getByRole("link", { name: "v0.2.0" })).toHaveAttribute("href", "https://github.com/o/demo/releases/tag/v0.2.0");
    expect(within(latest).getByRole("link", { name: "All releases" })).toHaveAttribute("href", "https://github.com/o/demo/releases");
    expect(screen.getByTestId("setup-run-release-releases-repo-web")).toHaveTextContent("web: no release yet");
    expect(screen.getByTestId("setup-run-release-releases-repo-lib")).toHaveTextContent("lib: its tags can't be read");
    expect(screen.getByTestId("setup-run-release-releases-pinned")).toHaveTextContent("Members pinned at v0.2.0");
    expect(screen.getByTestId("setup-run-release-releases-pinned-web")).toHaveTextContent("untagged (0123456789ab)");
    expect(within(screen.getByTestId("setup-run-release-releases-pinned-plugin")).getByRole("link", { name: "v0.11.0" }))
      .toHaveAttribute("href", "https://github.com/o/plugin/releases/tag/v0.11.0");
    expect(within(step).queryByRole("button", { name: /^Release all|^Cut release/ })).not.toBeInTheDocument();  // releasing stays on GitHub
    const user = userEvent.setup();
    vi.mocked(setupApi.requestRun).mockResolvedValue(run({ id: 45, kind: "release", status: "queued" }));
    await user.click(within(step).getByRole("button", { name: "Write the release workflows…" }));
    await user.click(await screen.findByRole("button", { name: "Write the release workflows" }));
    expect(setupApi.requestRun).toHaveBeenCalledWith("demo", "release", "", null);
  });

  it("offers changes only on a run that ended with a session", async () => {
    const ended = run({ status: "done", finished: "2026-11-25T09:04:00Z", outcome: "written", revisable: true });
    const cancelled = run({ id: 43, kind: "stack", status: "cancelled", finished: "2026-11-25T09:04:00Z", revisable: false });
    arrange(STAFF, { ...SETUP, runs: { survey: ended, stack: cancelled, history: [cancelled, ended] } });
    vi.mocked(setupApi.getRunStream).mockImplementation(async (_s, id) => stream(id === 41 ? ended : cancelled, []));
    renderApp("/projects/demo/setup/stack");
    expect(await screen.findByTestId("setup-run-survey-revise")).toBeInTheDocument();
    expect(screen.queryByTestId("setup-run-stack-revise")).not.toBeInTheDocument();
  });

  it("draws a decided question under the tool call that asked it, not in the list", async () => {
    const ended = run({ status: "done", finished: "2026-11-25T09:04:00Z", outcome: "written" });
    arrange(STAFF, { ...SETUP, runs: { survey: ended, stack: null, history: [ended] } });
    const answered = ask({ status: "answered", decided_by: "human:ada", answers: [
      { id: "q1", pick: ["Keep the old bases"], text: "" }, { id: "q2", pick: ["Kafka"], text: "" }] });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(ended, [
      { kind: "tool", id: "toolu_q", name: "AskUserQuestion", summary: "{}" },
      { kind: "tool_result", id: "toolu_q", is_error: false, text: "Your questions have been answered" },
    ], 100, [answered]));
    renderApp("/projects/demo/setup/stack");
    const transcript = await screen.findByRole("list", { name: "The run's transcript" });
    const decided = await within(transcript).findByTestId("setup-run-survey-asks-5-decided");
    expect(decided).toHaveTextContent("Answered by ada:");
    expect(within(decided).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Ports: Keep the old bases", "Shared: Kafka"]);
    expect(screen.queryByRole("region", { name: "Asked during the run" })).not.toBeInTheDocument();
  });

  it("names the agent that answered a question as itself (JSW-41: no human: prefix)", async () => {
    const ended = run({ status: "done", finished: "2026-11-25T09:04:00Z", outcome: "written" });
    arrange(STAFF, { ...SETUP, runs: { survey: ended, stack: null, history: [ended] } });
    const answered = ask({ status: "answered", decided_by: "manager-2 for admin", answers: [
      { id: "q1", pick: ["Keep the old bases"], text: "" }, { id: "q2", pick: ["Kafka"], text: "" }] });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(ended, [
      { kind: "tool", id: "toolu_q", name: "AskUserQuestion", summary: "{}" },
      { kind: "tool_result", id: "toolu_q", is_error: false, text: "Your questions have been answered" },
    ], 100, [answered]));
    renderApp("/projects/demo/setup/stack");
    const transcript = await screen.findByRole("list", { name: "The run's transcript" });
    expect(await within(transcript).findByTestId("setup-run-survey-asks-5-decided")).toHaveTextContent("Answered by manager-2 for admin:");
  });

  it("reads the survey's document, its diagram drawn, and says where it was read", async () => {
    arrange();
    vi.mocked(setupApi.getSurveyDocument)
      .mockResolvedValueOnce({ text: null, source: "" })
      .mockResolvedValue({ text: "# Stack\n\n| Run pattern | `toolchain` |\n|---|---|\n\n```mermaid\nflowchart LR\n  a --> b\n```\n", source: "the survey's worktree (stack/survey)" });
    renderApp("/projects/demo/setup/stack");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Read the document" }));
    expect(await screen.findByTestId("setup-run-survey-document-none")).toHaveTextContent("No stack.d/STACK.md yet");
    await user.click(screen.getByRole("button", { name: "Close" }));
    await user.click(await screen.findByRole("button", { name: "Read the document" }));
    const dialog = await screen.findByRole("dialog", { name: "The survey's document" });
    expect(await within(dialog).findByTestId("setup-run-survey-document-source")).toHaveTextContent("Read from the survey's worktree (stack/survey)");
    expect(within(dialog).getByRole("heading", { name: "Stack" })).toBeInTheDocument();
    expect(within(dialog).getByRole("table")).toHaveTextContent("toolchain");
    expect(await within(dialog).findByRole("img", { name: "The stack's diagram" })).toBeInTheDocument();
    expect(setupApi.getSurveyDocument).toHaveBeenCalledTimes(2);  // read again on each opening: a revision changes it
  });

  it("offers no run without a staff session", async () => {
    arrange(ANON);
    renderApp("/projects/demo/setup/stack");
    expect(await screen.findByTestId("setup-run-survey-none")).toHaveTextContent("Not run from here yet.");
    expect(screen.queryByTestId("setup-run-survey-repo")).not.toBeInTheDocument();
    expect(screen.queryByTestId("setup-run-survey-run")).not.toBeInTheDocument();
  });
});

describe("Setup → Workers: the station's default team (JSW-61)", () => {
  it("names the station's default team, read only, with a link to Settings → Teams", async () => {
    arrange();
    renderApp("/projects/demo/setup/workers");
    const section = await screen.findByTestId("setup-workers-team");
    expect(await within(section).findByTestId("setup-workers-team-name")).toHaveTextContent("acme");
    expect(within(section).getByTestId("setup-workers-team-line")).toHaveTextContent("this station's default team: acme.");
    expect(within(section).getByRole("link", { name: "Manage the teams (Settings → Teams)" })).toHaveAttribute("href", "/settings/teams");
    // Nothing to edit here any more: a project sets no profile of its own.
    expect(within(section).queryByRole("combobox")).toBeNull();
    expect(within(section).queryByRole("button")).toBeNull();
    await expectNoAxeViolations(section);
  });

  it("says the built-in default applies when the station has no default team", async () => {
    arrange(ANON);
    vi.mocked(teamsApi.getTeams).mockResolvedValue(TEAMS_NO_DEFAULT);
    renderApp("/projects/demo/setup/workers");
    const line = await screen.findByTestId("setup-workers-team-line");
    expect(line).toHaveTextContent("This station has no default team: a request without one gets the built-in default.");
    expect(screen.queryByTestId("setup-workers-team-name")).toBeNull();
  });
});

describe("a run's activity, live, and its usage-limit stop (JSW-47)", () => {
  const LIMIT = { window: "five_hour", resets_at: "2026-11-28T20:10:00Z" };

  it("shows a limit stop as its own outcome, never a crash, and resumes it after the reset", async () => {
    const stopped = run({
      kind: "stack", status: "failed", finished: "2026-11-28T19:53:00Z", exit_code: 1, outcome: "limit_stopped", revisable: true,
      error: "stopped on the usage limit (five_hour), resets 2026-11-28T20:10:00+00:00", limit: LIMIT, resumable: true,
    });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: stopped, history: [stopped] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(stopped, []));
    const resumed = run({ id: 42, kind: "stack", status: "queued", started: null, revises: 41, limit_resume: true, not_before: null,
      note: "You stopped on the usage limit at 2026-11-28 19:53 UTC; continue where you stopped." });
    vi.mocked(setupApi.resumeRun).mockResolvedValue(resumed);
    renderApp("/projects/demo/setup/stack");
    const notice = await screen.findByTestId("setup-run-stack-limit");
    expect(notice).toHaveTextContent("Stopped: usage limit, resets");
    expect(notice).toHaveTextContent("5-hour limit stopped this run; it didn't crash");
    expect(screen.getByTestId("setup-run-stack-status")).toHaveTextContent("Stopped: usage limit");
    expect(screen.queryByTestId("setup-run-stack-error")).not.toBeInTheDocument();  // not "The run failed"
    expect(screen.queryByTestId("setup-run-stack-outcome")).not.toBeInTheDocument();
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(resumed, []));
    await userEvent.click(within(notice).getByRole("button", { name: "Resume now" }));  // its reset has passed
    expect(setupApi.resumeRun).toHaveBeenCalledWith("demo", 41, false);
    expect(within(notice).queryByTestId("setup-run-stack-limit-resume-now")).toBeNull();  // one button once the reset passed
    expect(await screen.findByTestId("setup-run-stack-scheduled")).toHaveTextContent("Resumes the run that stopped on the usage limit.");
  });

  it("says when a resume waiting for the reset starts, and offers to cancel it", async () => {
    const waiting = run({ kind: "stack", status: "queued", started: null, revises: 40, limit_resume: true,
      not_before: new Date(Date.now() + 3 * 3600_000).toISOString() });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: waiting, history: [waiting] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(waiting, []));
    renderApp("/projects/demo/setup/stack");
    expect(await screen.findByTestId("setup-run-stack-scheduled")).toHaveTextContent("Resumes after the reset: starts at");
    expect(screen.getByTestId("setup-run-stack-cancel")).toBeEnabled();
  });

  it("says once a run is past its minutes, how long it worked and what it does, and that nothing stops it", async () => {
    const live = run({
      kind: "stack", time_limit_min: 90, notice_at: new Date(Date.now() - (12 * 60 + 30) * 1000).toISOString(),
      last_line_at: new Date().toISOString(), activity: { at: null, tool: "Bash: Run the full suite", turns: 3, context: null, cost_usd: null },
    });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: live, history: [live] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(live, []));
    renderApp("/projects/demo/setup/stack");
    const notice = await screen.findByTestId("setup-run-stack-notice-over-time");
    expect(notice).toHaveTextContent("Working longer than 90 minutes");
    expect(notice).toHaveTextContent("It has worked for 102 minutes so far. Nothing stops it for that: let it go on, or stop it. Now: Bash: Run the full suite");
    expect(screen.getByTestId("setup-run-stack-activity-over-time")).toHaveTextContent("past 90 min");
  });

  it("shows a run that reached its context limit as that, with its report, and starts fresh with it", async () => {
    const user = userEvent.setup();
    const full = run({
      kind: "stack", status: "failed", outcome: "context_limit", error: "reached its context limit (905,000 tokens)", revisable: true, session_id: "s",
      finished: new Date().toISOString(), context_stop: { at: "", context: 905_000, limit: 900_000, by: "run" },
      room: { context: 905_000, limit: 900_000, state: "none" },
    });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: full, history: [full] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(full, []));
    vi.mocked(setupApi.getRun).mockResolvedValue({ ...full, report: "Built **six** of eight services. Left to do: the last two." } as never);
    renderApp("/projects/demo/setup/stack");
    const box = await screen.findByTestId("setup-run-stack-context-limit");
    expect(box).toHaveTextContent("Its conversation was full (905,000 tokens), so it stopped and reported. It didn't fail");
    expect(await within(box).findByTestId("setup-run-stack-context-limit-report")).toHaveTextContent("Left to do: the last two.");
    expect(screen.getByTestId("setup-run-stack-status")).toHaveTextContent("Reached its context limit");
    expect(screen.queryByTestId("setup-run-stack-error")).toBeNull();
    expect(screen.queryByTestId("setup-run-stack-revise")).toBeNull();  // no round starts in its session
    await user.click(within(box).getByRole("button", { name: "Start fresh with its report…" }));
    expect((await screen.findByTestId("setup-run-stack-note-input") as HTMLTextAreaElement).value).toContain(`Run ${full.id} did this until it reached its context limit`);
    expect((screen.getByTestId("setup-run-stack-note-input") as HTMLTextAreaElement).value).toContain("> Built **six** of eight services.");
  });

  it("says little room is left before a round starts, and sends it when it is asked for all the same", async () => {
    const user = userEvent.setup();
    const done = run({
      kind: "stack", status: "done", outcome: "written", revisable: true, session_id: "s", finished: new Date().toISOString(),
      room: { context: 820_000, limit: 900_000, state: "little" },
    });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: done, history: [done] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(done, []));
    vi.mocked(setupApi.reviseRun).mockResolvedValue({ ...done, id: 99, status: "queued" });
    renderApp("/projects/demo/setup/stack");
    await user.click(await screen.findByTestId("setup-run-stack-revise"));
    expect(await screen.findByTestId("setup-run-stack-little-room")).toHaveTextContent("this conversation holds 820K of its 900K tokens, so another round has about 80K");
    await user.type(screen.getByTestId("setup-run-stack-changes-input"), "Rename it.");
    await user.click(screen.getByRole("button", { name: i18n.t("setup.runs.reviseButton") }));
    expect(setupApi.reviseRun).toHaveBeenLastCalledWith("demo", done.id, "Rename it.", { little_room: true });
  });

  it("shows what a running run is doing, quiet once its stream is, and waiting on you rather than quiet", async () => {
    const quiet = run({
      kind: "stack", quiet_after_min: 10, last_line_at: new Date(Date.now() - 12 * 60_000).toISOString(),
      activity: { at: null, tool: "Bash: Run the full suite", turns: 34, context: 120_000, cost_usd: null },
    });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: quiet, history: [quiet] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream(quiet, []));
    renderApp("/projects/demo/setup/stack");
    const line = await screen.findByTestId("setup-run-stack-activity");
    expect(line).toHaveTextContent("Bash: Run the full suite · 34 turns · context 120K · cost so far unknown");
    expect(within(line).getByTestId("setup-run-stack-activity-quiet")).toHaveTextContent("Quiet for 12 min");
    // A pending card: waiting on you, not quiet.
    vi.mocked(setupApi.getRunStream).mockResolvedValue(stream({ ...quiet, waiting: 1 }, [], 100, [ask()]));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, RUN_POLL_MS + 200));
    });
    expect(await screen.findByTestId("setup-run-stack-activity-waiting")).toHaveTextContent("Waiting on you");
    expect(screen.queryByTestId("setup-run-stack-activity-quiet")).not.toBeInTheDocument();
  });

  it("asks the tab's stream for the run's activity and patches it in, reading nothing again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installEventSource();
    vi.mocked(setupApi.getRun).mockClear();
    vi.mocked(setupApi.getRunStream).mockClear();
    const live = run({ kind: "stack", activity: {}, last_line_at: null });
    arrange(STAFF, { ...SETUP, runs: { survey: null, stack: live, history: [live] } });
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ ...stream(live, [], 120), lines: 2 });
    vi.mocked(setupApi.getRun).mockResolvedValue({ ...live, report: "", prs: [], usage: {}, asks: [] });
    renderApp("/projects/demo/setup/stack");
    expect(await screen.findByTestId("setup-run-stack-activity")).toHaveTextContent("No line yet");
    await waitFor(() => expect(openStreams().at(-1)?.url).toContain("include=activity"));
    const tab = openStreams().at(-1)!;
    tab.open();
    await waitFor(() => expect(setupApi.getRun).toHaveBeenCalled());
    const reads = vi.mocked(setupApi.getRun).mock.calls.length + vi.mocked(setupApi.getRunStream).mock.calls.length;
    tab.send(appEvent({ type: "setup_run.activity", subject_type: "Run", subject_id: 41,
      payload: { at: "2026-11-28T12:00:00Z", tool: "Read", turns: 3, context: 4200, cost_usd: 0.05 } }));
    tab.send(appEvent({ type: "setup_run.activity", subject_type: "Run", subject_id: 40, payload: { tool: "another run's", turns: 9 } }));
    await waitFor(() => expect(screen.getByTestId("setup-run-stack-activity")).toHaveTextContent("Read · 3 turns · context 4.2K · $0.05 so far"));
    expect(screen.getByTestId("setup-run-stack-activity")).not.toHaveTextContent("another run's");
    expect(vi.mocked(setupApi.getRun).mock.calls.length + vi.mocked(setupApi.getRunStream).mock.calls.length).toBe(reads);
  });
});

describe("the Setup tab's sections (JSW-49)", () => {
  const SECTIONS = ["checklist", "config", "stack", "workers", "merging"] as const;
  const selected = (id: string) => expect(screen.getByTestId(`setup-tabs-tab-${id}`)).toHaveAttribute("aria-selected", "true");
  const shown = (id: string) => {
    for (const other of SECTIONS) {
      if (other === id) expect(screen.getByTestId(`setup-panel-${other}`)).toBeVisible();
      else expect(screen.getByTestId(`setup-panel-${other}`)).not.toBeVisible();
    }
  };
  /** A set-up project: every key set, every row passing. */
  const CLEAN: Setup = {
    ...SETUP,
    check: { ...CHECK, sections: CHECK.sections.map((s) => ({ ...s, state: "ok", rows: s.rows.map((r) => ({ ...r, status: "OK", remedy: "" })) })) },
    secrets: { ...SECRETS, credential_group: "all", keys: SECRETS.keys.map((k) => ({ ...k, state: "set" })) },
  };

  it.each([
    ["config", "setup-team"],
    ["stack", "setup-trial"],
    ["workers", "setup-workers-team"],
    ["merging", "setup-merge-policy"],
  ])("opens %s at its own URL, as a reload of it does, the project's Setup tab selected", async (section, inside) => {
    arrange();
    renderApp(`/projects/demo/setup/${section}`);
    expect(await screen.findByTestId("setup-tabs")).toBeInTheDocument();
    selected(section);
    shown(section);
    expect(await within(screen.getByTestId(`setup-panel-${section}`)).findByTestId(inside)).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Setup" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId(`setup-panel-${section}`)).toHaveAttribute("aria-labelledby", `setup-tab-${section}`);
  });

  it("lands an old /setup link on the checklist, the alerts above the strip on every section, and passes axe", async () => {
    arrange(ANON);
    const { router } = renderApp("/projects/demo/setup");
    expect(await screen.findByTestId("setup-tabs")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/projects/demo/setup");
    selected("checklist");
    shown("checklist");
    expect(screen.getByTestId("setup-read-only")).toBeVisible();
    await userEvent.click(screen.getByRole("tab", { name: /Merging/ }));
    expect(router.state.location.pathname).toBe("/projects/demo/setup/merging");
    expect(screen.getByTestId("setup-read-only")).toBeVisible();
    await expectNoAxeViolations(screen.getByTestId("setup-tabs").parentElement!);
  });

  it("lands an unknown section on the checklist", async () => {
    arrange();
    const { router } = renderApp("/projects/demo/setup/nope");
    expect(await screen.findByTestId("setup-tabs")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/projects/demo/setup");
    selected("checklist");
  });

  it("moves between sections on one load, a half-typed secret kept", async () => {
    vi.mocked(setupApi.getSetup).mockClear();
    arrange();
    const { router } = renderApp("/projects/demo/setup/config");
    await userEvent.type(await screen.findByTestId("setup-secret-WORKTREES_DIR-input"), "/srv/wt");
    await userEvent.click(screen.getByRole("tab", { name: /^Stack/ }));
    expect(router.state.location.pathname).toBe("/projects/demo/setup/stack");
    shown("stack");
    await userEvent.click(screen.getByRole("tab", { name: /^Config and credentials/ }));
    expect(screen.getByTestId("setup-secret-WORKTREES_DIR-input")).toHaveValue("/srv/wt");
    expect(setupApi.getSetup).toHaveBeenCalledTimes(1);
  });

  it("counts the failing rows and the values not set, with their words in the tab's name", async () => {
    arrange();
    renderApp("/projects/demo/setup");
    // gh_auth and the executor's healthcheck fail; the PAT is the template's, the other six credentials and the site unset.
    expect(await screen.findByRole("tab", { name: "Checklist 2 failing checks" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Config and credentials 1 failing check, 8 values not set" })).toBeInTheDocument();
    // Apart, never added up: the template PAT is both a value not set and the failing gh_auth row.
    expect(screen.getByTestId("setup-tabs-badge-config-fails")).toHaveTextContent(/^1$/);
    expect(screen.getByTestId("setup-tabs-badge-config-unset")).toHaveTextContent(/^8$/);
    expect(screen.getByTestId("setup-tabs-badge-config")).not.toHaveTextContent("9");
    expect(screen.getByTestId("setup-tabs-badge-checklist-fails")).toHaveTextContent(/^2$/);
    expect(screen.queryByTestId("setup-tabs-badge-checklist-unset")).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Stack" })).toBeInTheDocument();
    expect(screen.queryByTestId("setup-tabs-badge-stack")).not.toBeInTheDocument();
    expect(screen.queryByTestId("setup-tabs-badge-workers")).not.toBeInTheDocument();
    expect(screen.queryByTestId("setup-tabs-badge-merging")).not.toBeInTheDocument();
  });

  it("counts no local credential on a profile", async () => {
    arrange(STAFF, {
      ...CLEAN,
      secrets: { ...SECRETS, credential_group: "none", keys: SECRETS.keys.map((k) => ({ ...k, state: k.key === "WORKTREES_DIR" ? "set" : "unset" })) },
      check: { ...CLEAN.check!, credentials: { source: "profile", profile: "acme", path: "p", via: "JST_CREDENTIALS", owners: ["acme"], detail: "" } },
      team_config: { ...SETUP.team_config!, values: { ...SETUP.team_config!.values, JIRA_ACCOUNT_URL: "acme.atlassian.net" } },
    });
    renderApp("/projects/demo/setup");
    expect(await screen.findByRole("tab", { name: "Config and credentials" })).toBeInTheDocument();
    expect(screen.queryByTestId("setup-tabs-badge-config")).not.toBeInTheDocument();
    expect(screen.queryByTestId("setup-tabs-badge-checklist")).not.toBeInTheDocument();
  });

  it("follows a new check without a reload", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    arrange(STAFF, { ...SETUP, secrets: CLEAN.secrets });
    vi.mocked(setupApi.requestCheck).mockResolvedValue({ ...CHECK, status: "queued", finished: null });
    vi.mocked(setupApi.getCheck).mockResolvedValue(CLEAN.check!);
    renderApp("/projects/demo/setup");
    expect(await screen.findByRole("tab", { name: "Config and credentials 1 failing check" })).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("setup-run-check"));
    await act(async () => {
      vi.advanceTimersByTime(LIVE_POLL_MS);
    });
    await waitFor(() => expect(screen.getByRole("tab", { name: "Config and credentials" })).toBeInTheDocument());
    expect(screen.getByRole("tab", { name: "Checklist" })).toBeInTheDocument();
  });

  it("follows a saved team config without a reload: the key, and the trial waiting on it", async () => {
    arrange(STAFF, { ...CLEAN, team_config: { ...SETUP.team_config!, values: { ...SETUP.team_config!.values, STATUS_DONE: "" } } });
    vi.mocked(setupApi.writeTeamConfig).mockImplementation(async (_slug, values) => ({ ...SETUP.team_config!, values }));
    renderApp("/projects/demo/setup/config");
    expect(await screen.findByRole("tab", { name: "Config and credentials 1 value not set" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Stack waits for the team config" })).toBeInTheDocument();
    expect(screen.getByTestId("setup-tabs-badge-stack-waiting")).toBeInTheDocument();
    expect(screen.getByTestId("setup-tabs-badge-config-unset")).toHaveTextContent(/^1$/);
    expect(screen.queryByTestId("setup-tabs-badge-config-fails")).not.toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox", { name: "STATUS_DONE" }), "Done");
    await userEvent.click(screen.getByTestId("setup-team-save"));
    await waitFor(() => expect(screen.getByRole("tab", { name: "Config and credentials" })).toBeInTheDocument());
    expect(screen.getByRole("tab", { name: "Stack" })).toBeInTheDocument();
  });

  it("follows saved secrets without a reload", async () => {
    const pat = { ...CLEAN.secrets!, keys: CLEAN.secrets!.keys.map((k) => ({ ...k, state: k.key === "GITHUB_PAT_TOKEN" ? ("placeholder" as const) : k.state })) };
    arrange(STAFF, { ...CLEAN, secrets: pat });
    vi.mocked(setupApi.writeSecrets).mockResolvedValue(CLEAN.secrets!);
    renderApp("/projects/demo/setup/config");
    expect(await screen.findByRole("tab", { name: "Config and credentials 1 value not set" })).toBeInTheDocument();
    await userEvent.type(screen.getByTestId("setup-secret-GITHUB_PAT_TOKEN-input"), "pat-1");
    await userEvent.click(screen.getByTestId("setup-secrets-save"));
    await waitFor(() => expect(screen.getByRole("tab", { name: "Config and credentials" })).toBeInTheDocument());
  });

  it("links a failing row to the section and the form that fix it, and not a row no form fixes", async () => {
    arrange();
    const { router } = renderApp("/projects/demo/setup");
    const link = await screen.findByRole("link", { name: "Fix it in Config and credentials" });
    expect(link).toHaveAttribute("href", "/projects/demo/setup/config#setup-secrets-block");
    expect(within(screen.getByTestId("setup-row-gh_auth")).getByTestId("setup-row-gh_auth-fix")).toBe(link);
    expect(screen.queryByTestId("setup-row-executor-fix")).not.toBeInTheDocument();
    await userEvent.click(link);
    expect(router.state.location.pathname).toBe("/projects/demo/setup/config");
    selected("config");
    shown("config");
    await waitFor(() => expect(document.getElementById("setup-secrets-block")).toHaveFocus());
  });

  it("brings the form back into view each time a fix link is followed, the same one again included", async () => {
    // jsdom has no scrollIntoView: a spy for this test only.
    const scroll = vi.fn();
    Object.defineProperty(Element.prototype, "scrollIntoView", { value: scroll, configurable: true, writable: true });
    onTestFinished(() => {
      delete (Element.prototype as Partial<Element>).scrollIntoView;
    });
    arrange();
    const { router } = renderApp("/projects/demo/setup");
    await userEvent.click(await screen.findByRole("link", { name: "Fix it in Config and credentials" }));
    const block = document.getElementById("setup-secrets-block")!;
    await waitFor(() => expect(block).toHaveFocus());
    expect(scroll).toHaveBeenCalledTimes(1);
    // Read on, then follow the very same link again: the address doesn't change, the form comes back anyway.
    block.blur();
    await act(async () => {
      await router.navigate("/projects/demo/setup/config#setup-secrets-block");
    });
    await waitFor(() => expect(block).toHaveFocus());
    expect(scroll).toHaveBeenCalledTimes(2);
    // And from the checklist, by its link, once more.
    await userEvent.click(screen.getByRole("tab", { name: /^Checklist/ }));
    await userEvent.click(screen.getByRole("link", { name: "Fix it in Config and credentials" }));
    await waitFor(() => expect(block).toHaveFocus());
    expect(scroll).toHaveBeenCalledTimes(3);
  });

  it("reads in Hebrew, right to left", async () => {
    await i18n.changeLanguage("he");
    arrange();
    renderApp("/projects/demo/setup/stack");
    expect(await screen.findByRole("tablist", { name: "חלקי ההגדרה" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "הסביבה" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "תצורה ואישורי גישה בדיקה אחת נכשלת, 8 ערכים לא הוגדרו" })).toBeInTheDocument();
    // Not Settings → Agents' name; and the preposition never glued onto a tab's name.
    expect(screen.getByRole("tab", { name: "עובדים" })).toBeInTheDocument();
    expect(screen.getByRole("link", { hidden: true, name: "לתיקון בלשונית תצורה ואישורי גישה" })).toBeInTheDocument();
    expect(document.documentElement).toHaveAttribute("dir", "rtl");
  });
});

describe("the project's story QA settings (JSW-92)", () => {
  const settings = (values: Partial<Record<string, string>> = {}) => ({
    values: { JST_QA: "", JST_STORY_QA_ON_REFRESH: "", JST_STORY_QA_ROUNDS: "", JST_QA_HOLD_TTL: "", ...values },
    defaults: { JST_QA: "reported", JST_STORY_QA_ON_REFRESH: "keep-if-clean", JST_STORY_QA_ROUNDS: "3", JST_QA_HOLD_TTL: "86400" },
    choices: { JST_QA: ["off", "reported", "required"], JST_STORY_QA_ON_REFRESH: ["keep-if-clean", "hold", "ask"] },
  });

  it("edits the team file's story QA keys, saving only what changed", async () => {
    arrange();
    vi.mocked(storiesApi.getStoryQa).mockResolvedValue(settings());
    vi.mocked(storiesApi.setStoryQa).mockResolvedValue(settings({ JST_STORY_QA_ROUNDS: "2" }));
    renderApp("/projects/demo/setup/merging");
    const panel = await screen.findByTestId("setup-story-qa");
    expect(within(panel).getByRole("combobox", { name: "QA on a story (JST_QA)" })).toBeInTheDocument();
    const save = within(panel).getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.type(within(panel).getByRole("textbox", { name: "Failed rounds before it stops (JST_STORY_QA_ROUNDS)" }), "2");
    await userEvent.click(save);
    expect(storiesApi.setStoryQa).toHaveBeenCalledWith("demo", { JST_STORY_QA_ROUNDS: "2" });
    await expectNoAxeViolations(panel);
  });

  it("is read only without staff", async () => {
    arrange(ANON);
    vi.mocked(storiesApi.getStoryQa).mockResolvedValue(settings({ JST_QA: "required" }));
    renderApp("/projects/demo/setup/merging");
    const panel = await screen.findByTestId("setup-story-qa");
    expect(within(panel).queryByRole("button", { name: "Save" })).toBeNull();
  });
});
