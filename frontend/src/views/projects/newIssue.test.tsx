import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import type { BacklogRequestDetail } from "../../api/backlog";
import type { EpicRow } from "../../api/epics";
import type { Project } from "../../api/types";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import { TEAMS, TEAMS_NO_DEFAULT } from "../../test/profiles";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/backlog", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/backlog")>()),
  listBacklog: vi.fn(),
  listBacklogRequests: vi.fn(),
  getBacklogRequest: vi.fn(),
  planPrompt: vi.fn(),
}));
vi.mock("../../api/teams", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/teams")>()),
  getTeams: vi.fn(),
}));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  getRunStream: vi.fn(),
}));
vi.mock("../../api/epics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/epics")>()),
  listEpics: vi.fn(),
}));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getProject: vi.fn(),
  listProjects: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as backlogApi from "../../api/backlog";
import * as epicsApi from "../../api/epics";
import * as teamsApi from "../../api/teams";
import * as workspace from "../../api/workspace";

const PROJECT = { id: 1, slug: "cta", name: "Chess trainer", jira_key: "CTA", jira_url: "", repo_path: "/r", counts: {} } as unknown as Project;
const EPIC = { key: "CTA-50", summary: "Openings", status: "In Progress", status_category: "indeterminate" } as EpicRow;
const REQUEST: BacklogRequestDetail = {
  id: 12, epic: { key: "CTA-50", summary: "Openings" }, project: "cta", title: "Add a dark mode", text: "Add a dark mode\n\nIn Appearance.",
  text_max: 64000, status: "planning", items: [], run: 30, current_run: 30, waiting_for_reply: false, can_stop: false, issue_keys: [], issues: [],
  error: "", by: "s", team: { id: 8, name: "beta" }, team_changes: [], created: "2026-12-16T10:00:00Z", updated: "2026-12-16T10:00:00Z",
  run_detail: null, history: [],
};

const setUp = (who: "staff" | "member") => {
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: true, username: who === "staff" ? "s" : "m",
    is_staff: who === "staff", instance: null, station: "pc1", main_url: "" });
  vi.mocked(workspace.getProject).mockResolvedValue(PROJECT);
  vi.mocked(workspace.listProjects).mockResolvedValue([PROJECT]);
  vi.mocked(backlogApi.listBacklog).mockResolvedValue({ items: [], counts: { new: 0, triaged: 0, in_request: 0, planned: 0, merged: 0, rejected: 0 } });
  vi.mocked(backlogApi.listBacklogRequests).mockResolvedValue({ requests: [REQUEST] });
  vi.mocked(backlogApi.getBacklogRequest).mockResolvedValue(REQUEST);
  vi.mocked(teamsApi.getTeams).mockResolvedValue(TEAMS);
  vi.mocked(epicsApi.listEpics).mockResolvedValue({ epics: [EPIC], count: 1 });
};

beforeEach(() => vi.clearAllMocks());

describe("a project's New issue tab (JSW-145)", () => {
  it("is the project's 13th tab: a prompt, the team preset to the station's default, an optional epic, and Plan it", async () => {
    setUp("staff");
    renderApp("/projects/cta/new-issue");
    const tab = await screen.findByRole("tab", { name: "New issue" });
    expect(tab).toHaveAttribute("aria-selected", "true");
    expect(screen.getAllByRole("tab")).toHaveLength(13);
    const form = await screen.findByTestId("new-issue");
    expect(await within(form).findByRole("combobox", { name: "Team on hub" })).toHaveTextContent("acme");
    expect(within(form).getByRole("combobox", { name: "Epic" })).toHaveTextContent("None");
    const plan = within(form).getByRole("button", { name: "Plan it" });
    expect(plan).toBeDisabled(); // nothing to plan yet
    await expectNoAxeViolations(form);
  });

  it("plans the prompt with the team and epic picked, then lands on the request's panel on the Backlog tab", async () => {
    setUp("staff");
    vi.mocked(backlogApi.planPrompt).mockResolvedValue(REQUEST);
    renderApp("/projects/cta/new-issue");
    const form = await screen.findByTestId("new-issue");
    await userEvent.type(within(form).getByRole("textbox", { name: "What to do" }), "Add a dark mode{enter}{enter}In Appearance.");
    await userEvent.click(await within(form).findByRole("combobox", { name: "Team on hub" }));
    await userEvent.click(await screen.findByRole("option", { name: "beta" }));
    await userEvent.click(within(form).getByRole("combobox", { name: "Epic" }));
    await userEvent.click(await screen.findByRole("option", { name: "CTA-50 · Openings" }));
    await userEvent.click(within(form).getByRole("button", { name: "Plan it" }));
    await waitFor(() => expect(backlogApi.planPrompt).toHaveBeenCalledWith("cta", {
      text: "Add a dark mode\n\nIn Appearance.", epic: "CTA-50", team: 8,
    }));
    await waitFor(() => expect(screen.getByRole("tab", { name: "Backlog" })).toHaveAttribute("aria-selected", "true"));
    expect(await screen.findByTestId("backlog-request")).toBeInTheDocument();
    expect(backlogApi.getBacklogRequest).toHaveBeenCalledWith("cta", 12);
  });

  it("sends no team when the station has none (the built-in default) and no epic when none is picked", async () => {
    setUp("staff");
    vi.mocked(teamsApi.getTeams).mockResolvedValue(TEAMS_NO_DEFAULT);
    vi.mocked(backlogApi.planPrompt).mockResolvedValue({ ...REQUEST, team: null, epic: null });
    renderApp("/projects/cta/new-issue");
    const form = await screen.findByTestId("new-issue");
    expect(await within(form).findByRole("combobox", { name: "Team on hub" })).toHaveTextContent("The built-in default");
    await userEvent.type(within(form).getByRole("textbox", { name: "What to do" }), "Fix the login");
    await userEvent.click(within(form).getByRole("button", { name: "Plan it" }));
    await waitFor(() => expect(backlogApi.planPrompt).toHaveBeenCalledWith("cta", { text: "Fix the login", epic: null, team: null }));
  });

  it("keeps the text and shows the reason when planning is refused", async () => {
    setUp("staff");
    vi.mocked(backlogApi.planPrompt).mockRejectedValue(new ApiError(409, "409", {
      error: "a stack:survey run is queued for this project (run 4)",
    }));
    renderApp("/projects/cta/new-issue");
    const form = await screen.findByTestId("new-issue");
    const prompt = within(form).getByRole("textbox", { name: "What to do" });
    await userEvent.type(prompt, "Fix the login");
    await userEvent.click(await within(form).findByRole("button", { name: "Plan it" }));
    const refused = await within(form).findByTestId("new-issue-refused");
    expect(refused).toHaveTextContent("Not planned");
    expect(refused).toHaveTextContent("a stack:survey run is queued for this project (run 4)");
    expect(prompt).toHaveValue("Fix the login");
    expect(within(form).getByRole("button", { name: "Plan it" })).toBeEnabled(); // try again once the run ends
    expect(screen.getByRole("tab", { name: "New issue" })).toHaveAttribute("aria-selected", "true");
  });

  it("says why its epics are missing, and still plans on none", async () => {
    setUp("staff");
    vi.mocked(epicsApi.listEpics).mockRejectedValue(new ApiError(500, "down"));
    renderApp("/projects/cta/new-issue");
    expect(await screen.findByTestId("new-issue-epics-error")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Epic" })).toHaveAttribute("aria-disabled", "true");
  });

  it("leaves a member who isn't staff no Plan it, with the sign-in hint", async () => {
    setUp("member");
    renderApp("/projects/cta/new-issue");
    const form = await screen.findByTestId("new-issue");
    await userEvent.type(within(form).getByRole("textbox", { name: "What to do" }), "Fix the login");
    expect(within(form).getByRole("button", { name: "Plan it" })).toBeDisabled();
    expect(await screen.findByTestId("new-issue-sign-in-hint")).toBeInTheDocument();
  });
});
