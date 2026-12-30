import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";

import { ApiError } from "../../api/client";
import type { SetupRun } from "../../api/setup";
import type { IssueInstance, IssueQa, IssueWork, QaEvidence } from "../../api/types";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import { expectNoAxeViolations } from "../../test/axe";
import { grant, grantsPayload, NO_MERGE } from "../../test/mergeConflicts";
import { PROFILES } from "../../test/profiles";
import { renderApp } from "../../test/renderApp";
import { RUN_DEFAULTS, served } from "../../test/runs";
import QaPolicyPanel from "../shared/QaPolicyPanel";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  requestExecutorRun: vi.fn(),
  getRunStream: vi.fn(),
}));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getIssueWork: vi.fn(),
  getMergeCheck: vi.fn(),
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
vi.mock("../../api/qa", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/qa")>()),
  getQaEvidence: vi.fn(),
  getQaText: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as grantsApi from "../../api/grants";
import * as profilesApi from "../../api/profiles";
import * as qaApi from "../../api/qa";
import * as setupApi from "../../api/setup";
import * as workspace from "../../api/workspace";

const run = (over: Partial<SetupRun>): SetupRun => served({
  id: 21, kind: "qa", status: "done", requested_by: "run 11", note: "plan=docs/qa/JSW-20.md", created: "2026-11-29T08:00:00Z",
  started: "2026-11-29T08:00:05Z", finished: "2026-11-29T08:12:00Z", session_id: "9a1f", exit_code: 0, outcome: "", marker: "",
  pr_url: "", cost_usd: 0.8, error: "", waiting: 0, revises: null, revisable: false, issue_key: "JSW-20",
  checkout_path: "/w/worktree-JSW-20", instance: 4, issue_keys: [], landing_review: null, profile: null, model: "", effort: "", ...RUN_DEFAULTS, ...over,
});

const INSTANCE: IssueInstance = {
  id: 4, kind: "issue", worktree_path: "/w/worktree-JSW-20", branch: "feature/JSW-20-profiles", issue_key: "JSW-20", n: 58,
  state: "running", owner: "/w/worktree-JSW-20", home: "/h/i58", status_exit: 0, status_text: "api answers", conflicts: [], urls: {},
  checked_at: "2026-11-29T08:00:00Z", last_op: null, refusals: { start: "", stop: "", teardown: "", wipe: "" }, last_run: null,
  last_review: null, issue: { status: "In Review", done: false }, last_landing: null, landing_refusal: "", behind: [], machine: null,
  created: "2026-11-29T07:00:00Z", retired_at: null, retired_by: "", ops: null, read_only: "", merge: NO_MERGE,
};

const qa = (over: Partial<IssueQa>): IssueQa => ({
  mode: "reported", from: "project", current: "", executor: null, run: null, station: "hub", station_enabled: true, hold: null, ...over,
});

const FAILED = run({ outcome: "qa_failed", marker: "QA FAILED 1/3: the save button does nothing" });

const WORK: IssueWork = {
  key: "JSW-20", read_only: "",
  project: { slug: "jsw", name: "jira-sdlc workspace", jira_key: "JSW", jira_url: "" },
  issue: null, done_status: "Done", done: false, subtasks: [], story: false, parent_kind: "", instances: [INSTANCE], shown: 4,
  runs: { assigner: [], executor: [run({ id: 11, kind: "executor" })], reviewer: [], qa: [FAILED] },
  landings: [], conversations: [], where: { branch: "feature/JSW-20-profiles", worktree: "/w/worktree-JSW-20" }, prs: [],
  cost: { usd: null, measured: 0, runs: 1 }, live: "", waiting_on: "", running: false, station_runs: [],
  qa: qa({
    mode: "required", current: "run", executor: { id: 11, state: "queued", plan: "docs/qa/JSW-20.md", run: 21 },
    run: { id: 21, status: "done", outcome: "qa_failed", marker: FAILED.marker, created: FAILED.created, finished: FAILED.finished, heads: {}, error: "" },
    hold: "QA required: the latest QA run (21) on these heads says QA FAILED 1/3",
  }),
};

const EVIDENCE: QaEvidence = {
  run: 21, folder: "/h/.local/state/jsw/runs/21/qa", outcome: "qa_failed", marker: FAILED.marker,
  report: "# QA report\n\n- Case 1: the save button does nothing",
  files: [
    { name: "console-errors.txt", kind: "text", size: 40, gif: false },
    { name: "recording.gif", kind: "image", size: 90_000, gif: true },
    { name: "report.md", kind: "text", size: 60, gif: false },
    { name: "shots/01 login.png", kind: "image", size: 20_000, gif: false },
  ],
};

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

const setUp = (work: IssueWork, staff = true) => {
  signIn(staff);
  vi.mocked(workspace.getIssueWork).mockResolvedValue(work);
  vi.mocked(profilesApi.getProfiles).mockResolvedValue({ profiles: PROFILES });
  vi.mocked(grantsApi.getGrants).mockResolvedValue(grantsPayload());
  vi.mocked(qaApi.getQaEvidence).mockResolvedValue(EVIDENCE);
  vi.mocked(qaApi.getQaText).mockResolvedValue("TypeError: settings is undefined\n    at save (app.js:12)");
  vi.mocked(setupApi.getRunStream).mockImplementation(async (_slug, id) => {
    const found = [...work.runs.executor, ...(work.runs.qa ?? [])].find((r) => r.id === id)!;
    return { entries: [], offset: 0, status: found.status, run: found, asks: [] };
  });
};

beforeEach(() => vi.clearAllMocks());

describe("the issue's QA tab (JSW-51)", () => {
  it("on an instance, says its QA starts nothing, names the station and links the main app's QA tab (JSW-126)", async () => {
    const copy = "instance 121 on pc1 is a copy to look at and QA, and never writes to the real world";
    setUp({ ...WORK, read_only: copy });
    vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: true, username: "s", is_staff: true, instance: "121", station: "pc1", main_url: "http://127.0.0.1:8790" });
    renderApp("/issues/JSW-20/qa");
    const hint = await screen.findByTestId("issue-qa-copy-hint");
    expect(hint).toHaveTextContent("QA here starts nothing: instance 121 on pc1 is a copy");
    expect(hint).toHaveAttribute("title", copy);
    expect(screen.getByTestId("issue-qa-copy-hint-main")).toHaveAttribute("href", "http://127.0.0.1:8790/issues/JSW-20/qa");
    expect(await screen.findByTestId("layout-instance-banner")).toHaveTextContent("Instance 121 on pc1");
  });

  it("says nothing of an instance on the main app", async () => {
    setUp(WORK);
    renderApp("/issues/JSW-20/qa");
    await screen.findByTestId("issue-qa-run");
    expect(screen.queryByTestId("issue-qa-copy-hint")).not.toBeInTheDocument();
  });

  it("shows the latest QA run's outcome, its marker and its evidence: the report, screenshots, the GIF and the logs", async () => {
    setUp(WORK);
    renderApp("/issues/JSW-20/qa");
    expect(await screen.findByRole("tab", { name: "QA", selected: true })).toBeInTheDocument();
    const panel = await screen.findByTestId("issue-qa-run");
    expect(within(panel).getByTestId("issue-qa-run-outcome-badge")).toHaveTextContent("QA failed");
    expect(within(panel).getByTestId("issue-qa-run-marker")).toHaveTextContent("QA FAILED 1/3: the save button does nothing");
    const evidence = await within(panel).findByTestId("issue-qa-run-evidence");
    expect(qaApi.getQaEvidence).toHaveBeenCalledWith(21);
    expect(within(evidence).getByTestId("issue-qa-run-evidence-report")).toHaveTextContent("QA report");
    expect(within(evidence).getByRole("img", { name: "shots/01 login.png" })).toHaveAttribute("src", "/api/v1/runs/21/qa/files/shots/01%20login.png");
    expect(within(evidence).getByRole("img", { name: "The run's recording, recording.gif" })).toHaveAttribute("src", "/api/v1/runs/21/qa/files/recording.gif");
    // The report is drawn as the report, not read again as a log.
    expect(await within(evidence).findByTestId("issue-qa-run-evidence-log-0-text")).toHaveTextContent("TypeError: settings is undefined");
    expect(qaApi.getQaText).toHaveBeenCalledTimes(1);
    expect(qaApi.getQaText).toHaveBeenCalledWith(21, "console-errors.txt");
    await userEvent.click(within(evidence).getByRole("button", { name: "Open shots/01 login.png larger" }));
    const dialog = await screen.findByRole("dialog", { name: "shots/01 login.png" });
    expect(within(dialog).getByRole("img", { name: "shots/01 login.png" })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await expectNoAxeViolations(panel);
  });

  it("says QA's state from the latest run, and that the reviewer waits for it while QA is required", async () => {
    setUp(WORK);
    renderApp("/issues/JSW-20/qa");
    const line = await screen.findByTestId("issue-qa-state");
    expect(within(line).getByTestId("issue-qa-state-mode")).toHaveTextContent("QA required (the project's setting)");
    expect(within(line).getByTestId("issue-qa-state-current")).toHaveTextContent("QA FAILED 1/3: the save button does nothing (run 21)");
    expect(within(line).getByTestId("issue-qa-state-current-badge")).toHaveTextContent("QA failed");
    expect(within(line).getByTestId("issue-qa-state-hold")).toHaveTextContent("The reviewer waits for QA");
    expect(within(line).getByTestId("issue-qa-state-hold")).toHaveTextContent("QA required: the latest QA run (21) on these heads says QA FAILED 1/3");
  });

  it("shows the hold on the reviewer's tab too", async () => {
    setUp(WORK);
    renderApp("/issues/JSW-20/reviewer");
    expect(await screen.findByTestId("issue-reviewer-qa-hold")).toHaveTextContent("QA required: the latest QA run (21)");
  });

  it.each([
    [qa({ current: "none", executor: { id: 11, state: "none", reason: "backend only" } }), "QA: none, because backend only"],
    [qa({ current: "no_browser", executor: { id: 11, state: "no_browser", plan: "docs/qa/x.md", station: "hub" }, station_enabled: false }), "QA: no browser on hub"],
    [qa({ current: "no_plan", executor: { id: 11, state: "no_plan", reason: "the executor named no QA plan" } }), "QA: the executor named no QA plan"],
    [qa({ current: "queued", executor: { id: 11, state: "queued", plan: "docs/qa/x.md", run: 22 } }), "QA run 22 queued after the executor"],
  ])("says what the executor's end said when no QA run is the word: %#", async (state, text) => {
    setUp({ ...WORK, runs: { ...WORK.runs, qa: [] }, qa: state });
    renderApp("/issues/JSW-20/qa");
    expect(await screen.findByTestId("issue-qa-state-current")).toHaveTextContent(text);
    expect(screen.queryByTestId("issue-qa-state-hold")).not.toBeInTheDocument();
    if (!state.station_enabled) expect(screen.getByTestId("issue-qa-state-station-off")).toHaveTextContent("This station (hub) doesn't run QA.");
  });

  it("shows the QA line on the overview too", async () => {
    setUp({ ...WORK, qa: qa({ current: "none", executor: { id: 11, state: "none", reason: "docs only" } }) });
    renderApp("/issues/JSW-20");
    expect(await screen.findByTestId("issue-overview-qa-current")).toHaveTextContent("QA: none, because docs only");
  });

  it("runs QA in the issue's worktree, and shows the server's refusal", async () => {
    setUp({ ...WORK, runs: { ...WORK.runs, qa: [] }, qa: qa({}) });
    vi.mocked(setupApi.requestExecutorRun).mockRejectedValueOnce(
      new ApiError(400, "refused", { error: "QA: no browser on hub: this station doesn't run QA (Settings → QA)" }),
    );
    vi.mocked(setupApi.requestExecutorRun).mockResolvedValue(run({ id: 23, status: "queued", started: null, finished: null }));
    renderApp("/issues/JSW-20/qa");
    const panel = await screen.findByTestId("issue-qa-run");
    expect(within(panel).getByTestId("issue-qa-run-none")).toHaveTextContent("QA hasn't run here.");
    await userEvent.click(within(panel).getByRole("button", { name: "Run QA…" }));
    let dialog = await screen.findByRole("dialog", { name: "Run QA on JSW-20?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Run QA" }));
    expect(setupApi.requestExecutorRun).toHaveBeenLastCalledWith("jsw", 4, "", "qa", null);
    expect(await within(panel).findByTestId("issue-qa-run-refused")).toHaveTextContent("QA: no browser on hub: this station doesn't run QA");
    await userEvent.click(await within(panel).findByRole("button", { name: "Run QA…" }));
    dialog = await screen.findByRole("dialog", { name: "Run QA on JSW-20?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Run QA" }));
    expect(setupApi.requestExecutorRun).toHaveBeenCalledTimes(2);
  });

  it("sets the issue's own QA setting beside its merge setting", async () => {
    setUp(WORK);
    const own = grant({ id: 40, scope: "qa", level: "issue", issue_key: "JSW-20", value: "required", set_by: "s" });
    vi.mocked(grantsApi.setGrant).mockResolvedValue({ grant: own, ...grantsPayload() });
    renderApp("/issues/JSW-20/landing");
    const panel = await screen.findByTestId("issue-qa-policy");
    expect(within(panel).getByTestId("issue-qa-policy-here-state")).toHaveTextContent("Not set");
    expect(within(panel).getByTestId("issue-qa-policy-effective")).toHaveTextContent("In force for this issue: QA off, the default.");
    await userEvent.click(within(panel).getByRole("radio", { name: "QA required: the reviewer waits for it" }));
    await userEvent.click(within(panel).getByRole("button", { name: "Save" }));
    expect(grantsApi.setGrant).toHaveBeenLastCalledWith("jsw", { scope: "qa", level: "issue", issue_key: "JSW-20", allow: true, value: "required" });
  });
});

describe("the project's QA setting (JSW-51)", () => {
  const mount = (staff: boolean) =>
    render(
      <AppThemeWithLang>
        <MemoryRouter>
          <QaPolicyPanel slug="demo" staff={staff} testId="qa-policy" />
        </MemoryRouter>
      </AppThemeWithLang>,
    );
  const withQa = (project: ReturnType<typeof grant> | null) => {
    const payload = grantsPayload();
    return { ...payload, scopes: [...payload.scopes, { scope: "qa", project, issue: null, effective: project }], qa_modes: ["reported", "required"] };
  };

  it("says QA is off by default, and lets staff turn it on, reported", async () => {
    const on = grant({ id: 41, scope: "qa", value: "reported", set_by: "ada" });
    vi.mocked(grantsApi.getGrants).mockResolvedValue(withQa(null));
    vi.mocked(grantsApi.setGrant).mockResolvedValue({ grant: on, ...withQa(on) });
    mount(true);
    const panel = await screen.findByTestId("qa-policy");
    expect(within(panel).getByTestId("qa-policy-here-state")).toHaveTextContent("QA off");
    expect(within(panel).getByTestId("qa-policy-here-line")).toHaveTextContent("Not set: QA off.");
    expect(within(panel).getByRole("radio", { name: "QA off (the default)" })).toBeChecked();
    await userEvent.click(within(panel).getByRole("radio", { name: "QA on: reported, not required" }));
    await userEvent.click(within(panel).getByRole("button", { name: "Save" }));
    expect(grantsApi.setGrant).toHaveBeenLastCalledWith("demo", { scope: "qa", level: "project", allow: true, value: "reported" });
    expect(await within(panel).findByTestId("qa-policy-here-state")).toHaveTextContent("QA on, reported");
    expect(within(panel).getByTestId("qa-policy-here-line")).toHaveTextContent("Set by ada,");
    await expectNoAxeViolations(panel);
  });

  it("sets QA off as a deny, and clears a setting", async () => {
    const required = grant({ id: 42, scope: "qa", value: "required" });
    vi.mocked(grantsApi.getGrants).mockResolvedValue(withQa(required));
    vi.mocked(grantsApi.setGrant).mockResolvedValue({ grant: required, ...withQa(required) });
    vi.mocked(grantsApi.clearGrant).mockResolvedValue({ grant: { ...required, state: "cleared" }, ...withQa(null) });
    mount(true);
    const panel = await screen.findByTestId("qa-policy");
    expect(within(panel).getByTestId("qa-policy-here-state")).toHaveTextContent("QA required");
    await userEvent.click(within(panel).getByRole("radio", { name: "QA off (the default)" }));
    await userEvent.click(within(panel).getByRole("button", { name: "Save" }));
    expect(grantsApi.setGrant).toHaveBeenLastCalledWith("demo", { scope: "qa", level: "project", allow: false });
    await userEvent.click(within(panel).getByRole("button", { name: "Clear (back to QA off)" }));
    expect(grantsApi.clearGrant).toHaveBeenLastCalledWith("demo", 42);
    await waitFor(() => expect(within(panel).getByTestId("qa-policy-here-state")).toHaveTextContent("QA off"));
  });

  it("is read only without staff", async () => {
    vi.mocked(grantsApi.getGrants).mockResolvedValue(withQa(grant({ id: 43, scope: "qa", value: "required" })));
    mount(false);
    const panel = await screen.findByTestId("qa-policy");
    expect(within(panel).getByTestId("qa-policy-here-state")).toHaveTextContent("QA required");
    expect(within(panel).queryByRole("button", { name: "Save" })).toBeNull();
  });
});
