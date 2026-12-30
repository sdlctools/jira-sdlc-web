import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import type { BacklogItem, BacklogItemDetail, BacklogRequestDetail } from "../../api/backlog";
import type { SetupRun } from "../../api/setup";
import type { Project } from "../../api/types";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import { TEAMS, TEAMS_NO_DEFAULT } from "../../test/profiles";
import { appEvent, installEventSource, openEventStream } from "../../test/eventSource";
import { RUN_DEFAULTS, served } from "../../test/runs";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/backlog", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/backlog")>()),
  listBacklog: vi.fn(),
  listBacklogRequests: vi.fn(),
  addBacklogItem: vi.fn(),
  getBacklogItem: vi.fn(),
  triageBacklogItem: vi.fn(),
  rejectBacklogItem: vi.fn(),
  makeBacklogRequest: vi.fn(),
  editBacklogItem: vi.fn(),
  listBacklogTags: vi.fn(),
  addBacklogTag: vi.fn(),
  renameBacklogTag: vi.fn(),
  mergeBacklogTag: vi.fn(),
  removeBacklogTag: vi.fn(),
  getBacklogRequest: vi.fn(),
  editBacklogRequest: vi.fn(),
  planBacklogRequest: vi.fn(),
  setBacklogRequestTeam: vi.fn(),
  stopBacklogRequest: vi.fn(),
}));
vi.mock("../../api/teams", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/teams")>()),
  getTeams: vi.fn(),
}));
vi.mock("../../api/stations", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/stations")>()),
  getStations: vi.fn(),
}));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  getRunStream: vi.fn(),
}));
vi.mock("../../api/epics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/epics")>()),
  listEpics: vi.fn(),
  linkToEpic: vi.fn(),
  unlinkFromEpic: vi.fn(),
}));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getProject: vi.fn(),
  listProjects: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as backlogApi from "../../api/backlog";
import * as epicsApi from "../../api/epics";
import * as setupApi from "../../api/setup";
import * as stationsApi from "../../api/stations";
import type { Station } from "../../api/stations";
import * as teamsApi from "../../api/teams";
import * as workspace from "../../api/workspace";

const PROJECT = { id: 1, slug: "cta", name: "Chess trainer", jira_key: "CTA", jira_url: "", repo_path: "/r", counts: {} } as unknown as Project;
const item = (id: number, over: Partial<BacklogItem> = {}): BacklogItem => ({
  id, epic: null, project: "cta", title: `Finding ${id}`, what: "", why: "", urgency: "soon", impact: "medium", source: "session",
  by: "session 4", added_by_user: "", run: null, refs: [], status: "triaged", merged_into: null, request: null,
  issue_keys: [], issues: [], reject_reason: "", created: `2026-11-2${id}T10:00:00Z`, updated: "2026-11-28T10:00:00Z",
  added_by: { kind: "command", session: null, run: null }, tags: [], ...over,
});
const ITEMS = [
  item(1, { title: "Lost runs block the queue", urgency: "now", impact: "high" }),
  item(2, { title: "The filter forgets its state", source: "human", by: "m", added_by_user: "m", status: "new" }),
  item(3),
  item(4, { title: "Planned one", status: "planned", issue_keys: ["CTA-40"], issues: [{ key: "CTA-40", summary: "Queue", status: "Done", known: true }] }),
];
const COUNTS = { new: 1, triaged: 2, in_request: 0, planned: 1, merged: 0, rejected: 0 };
const detail = (base: BacklogItem): BacklogItemDetail => ({ ...base, merged_into_item: null, merged_items: [], requests: [], history: [
  { id: 1, type: "backlog_item.added", payload: { by: base.by, status: "new" }, created: base.created },
] });
afterEach(() => {
  vi.useRealTimers();
});

const REQUEST: BacklogRequestDetail = {
  id: 9, epic: null, project: "cta", title: "Queue fixes", text: "## Lost runs block the queue", text_max: 8000, status: "draft",
  items: [{ id: 1, title: "Lost runs block the queue", status: "in_request", position: 0 }, { id: 3, title: "Finding 3", status: "in_request", position: 1 }],
  run: null, current_run: null, waiting_for_reply: false, can_stop: false, issue_keys: [], issues: [], error: "", by: "s", team: null, team_changes: [],
  created: "2026-11-28T11:00:00Z", updated: "2026-11-28T11:00:00Z", run_detail: null, history: [],
};

const setUp = (who: "staff" | "member" | "anonymous") => {
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: who !== "anonymous", username: who === "staff" ? "s" : who === "member" ? "m" : "",
    is_staff: who === "staff", instance: null, station: "pc1", main_url: "" });
  vi.mocked(workspace.getProject).mockResolvedValue(PROJECT);
  vi.mocked(workspace.listProjects).mockResolvedValue([PROJECT]);
  vi.mocked(backlogApi.listBacklog).mockResolvedValue({ items: ITEMS, counts: COUNTS });
  vi.mocked(backlogApi.listBacklogRequests).mockResolvedValue({ requests: [] });
  vi.mocked(backlogApi.listBacklogTags).mockResolvedValue({ tags: [] });
  vi.mocked(backlogApi.getBacklogItem).mockImplementation((_slug, id) => Promise.resolve(detail(ITEMS.find((i) => i.id === id)!)));
  vi.mocked(backlogApi.getBacklogRequest).mockResolvedValue(REQUEST);
  vi.mocked(teamsApi.getTeams).mockResolvedValue(TEAMS);
  vi.mocked(epicsApi.listEpics).mockResolvedValue({ epics: [], count: 0 });
  vi.mocked(stationsApi.getStations).mockResolvedValue({ stations: STATIONS, kinds: [], version: { api: 1, events: 1 } });
};

/** The hub (this station) and one paired station. */
const STATIONS = [
  { id: null, name: "hub", hub: true },
  { id: 2, name: "pc2", hub: false },
] as unknown as Station[];

beforeEach(() => vi.clearAllMocks());

describe("a project's backlog", () => {
  it("lists the items with their source and by, counts them per status, and filters", async () => {
    setUp("anonymous");
    renderApp("/projects/cta/backlog");
    const table = await screen.findByTestId("backlog-items");
    expect(await within(table).findByText("Lost runs block the queue")).toBeInTheDocument();
    expect(within(table).getByText("m")).toBeInTheDocument();
    expect(within(table).getAllByText("Session").length).toBeGreaterThan(0);
    expect(screen.getByTestId("backlog-count-triaged")).toHaveTextContent("2");
    expect(screen.getByRole("tab", { name: "Backlog" })).toHaveAttribute("aria-selected", "true");
    // Signed out: adding is off, with the hint; no picks.
    expect(screen.getByTestId("backlog-add")).toBeDisabled();
    expect(screen.getByTestId("backlog-sign-in-hint")).toBeInTheDocument();
    expect(screen.queryByTestId("backlog-items-select-all")).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId("backlog-count-new-open"));
    await waitFor(() => expect(backlogApi.listBacklog).toHaveBeenLastCalledWith("cta", { status: "new" }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Search" }), "q");
    await waitFor(() => expect(backlogApi.listBacklog).toHaveBeenLastCalledWith("cta", { status: "new", q: "q" }));
    await expectNoAxeViolations(document.documentElement);
  });

  it("lets staff add an item", async () => {
    setUp("staff");
    vi.mocked(backlogApi.addBacklogItem).mockResolvedValue(detail(item(5, { title: "New one", status: "new" })));
    renderApp("/projects/cta/backlog");
    await userEvent.click(await screen.findByTestId("backlog-add"));
    await userEvent.type(screen.getByRole("textbox", { name: "Title" }), "New one");
    await userEvent.type(screen.getByRole("textbox", { name: "What" }), "It **breaks**.");
    await userEvent.type(screen.getByRole("textbox", { name: "Refs" }), "CTA-3{enter}backlog/ui-fixes-01.md");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(backlogApi.addBacklogItem).toHaveBeenCalledWith("cta", {
      title: "New one", what: "It **breaks**.", why: "", urgency: "soon", impact: "medium", source: "human", refs: ["CTA-3", "backlog/ui-fixes-01.md"], tags: [],
    }));
  });

  it("opens an item's panel: what it was planned as, its Jira status, and the triage actions for staff", async () => {
    setUp("staff");
    vi.mocked(backlogApi.triageBacklogItem).mockResolvedValue(detail({ ...ITEMS[1], status: "triaged" }));
    renderApp("/projects/cta/backlog?item=4");
    const panel = await screen.findByTestId("backlog-item");
    expect(await within(panel).findByTestId("backlog-item-issues-CTA-40")).toHaveAttribute("href", "/issues/CTA-40");
    expect(within(panel).getByTestId("backlog-item-issues-CTA-40-status")).toHaveTextContent("Done");
    await userEvent.click(within(screen.getByTestId("backlog-items")).getByText("The filter forgets its state"));
    const opened = await screen.findByTestId("backlog-item");
    await within(opened).findByTestId("backlog-item-triage");
    await userEvent.click(within(opened).getByTestId("backlog-item-triage"));
    await waitFor(() => expect(backlogApi.triageBacklogItem).toHaveBeenCalledWith("cta", 2));
    await userEvent.click(within(opened).getByRole("tab", { name: "History" }));
    expect(await within(opened).findByText("Added")).toBeInTheDocument();
  });

  it("shows the item's epic, and lets staff move it to another or take it off (JSW-76)", async () => {
    setUp("staff");
    const onEpic = item(1, { epic: { key: "CTA-70", summary: "Queue" } });
    vi.mocked(backlogApi.getBacklogItem).mockResolvedValue(detail(onEpic));
    vi.mocked(epicsApi.listEpics).mockResolvedValue({ count: 2, epics: [
      { key: "CTA-70", summary: "Queue" }, { key: "CTA-80", summary: "צוותים" }] as never });
    vi.mocked(epicsApi.linkToEpic).mockResolvedValue({} as never);
    vi.mocked(epicsApi.unlinkFromEpic).mockResolvedValue({} as never);
    const user = userEvent.setup();
    renderApp("/projects/cta/backlog?item=1");
    const field = await screen.findByTestId("backlog-item-epic");
    expect(within(field).getByTestId("backlog-item-epic-link")).toHaveAttribute("href", "/epics/CTA-70");
    await user.click(await within(field).findByRole("combobox", { name: "Move it to another epic" }));
    await user.click(await screen.findByRole("option", { name: "CTA-80 צוותים" }));
    await user.click(within(field).getByRole("button", { name: "Move" }));
    await waitFor(() => expect(epicsApi.linkToEpic).toHaveBeenCalledWith("CTA-80", "item", 1));
    // The panel reads the item again after the move: take the button from the field as it is then.
    await waitFor(() => expect(within(screen.getByTestId("backlog-item-epic")).getByRole("button", { name: "Take it off CTA-70" })).toBeEnabled());
    await user.click(within(screen.getByTestId("backlog-item-epic")).getByRole("button", { name: "Take it off CTA-70" }));
    await waitFor(() => expect(epicsApi.unlinkFromEpic).toHaveBeenCalledWith("CTA-70", "item", 1));
  });

  it("gives a member who isn't staff no write, their own new item included (JSW-100)", async () => {
    setUp("member");
    renderApp("/projects/cta/backlog?item=2");
    expect(await screen.findByTestId("backlog-add")).toBeDisabled();
    const panel = await screen.findByTestId("backlog-item");
    expect(await within(panel).findByTestId("backlog-item-edit")).toBeDisabled();
    expect(within(panel).getByTestId("backlog-item-triage")).toBeDisabled();
    expect(within(panel).getByTestId("backlog-item-sign-in-hint")).toBeInTheDocument();
  });

  it("combines picked triaged items into a draft request", async () => {
    setUp("staff");
    vi.mocked(backlogApi.makeBacklogRequest).mockResolvedValue(REQUEST);
    renderApp("/projects/cta/backlog");
    const table = await screen.findByTestId("backlog-items");
    await within(table).findByText("Lost runs block the queue");
    // Only triaged items can be picked.
    expect(within(table).queryByRole("checkbox", { name: "Pick The filter forgets its state" })).not.toBeInTheDocument();
    await userEvent.click(within(table).getByRole("checkbox", { name: "Pick Lost runs block the queue" }));
    await userEvent.click(within(table).getByRole("checkbox", { name: "Pick Finding 3" }));
    expect(screen.getByTestId("backlog-selection")).toHaveTextContent("2 items picked");
    await userEvent.click(screen.getByTestId("backlog-combine"));
    await userEvent.type(within(screen.getByRole("dialog", { name: "Combine into a request" })).getByRole("textbox", { name: "Title" }), "Queue fixes");
    await userEvent.click(screen.getByRole("button", { name: "Make the draft" }));
    await waitFor(() => expect(backlogApi.makeBacklogRequest).toHaveBeenCalledWith("cta", [1, 3], "Queue fixes", false));
    expect(await screen.findByTestId("backlog-request")).toHaveTextContent("Queue fixes");
  });

  it("edits a draft within the assigner's limit, and Plan it says why it is refused, leaving the draft", async () => {
    setUp("staff");
    vi.mocked(backlogApi.planBacklogRequest).mockRejectedValue(new ApiError(409, "409", {
      error: "a stack:survey run is queued for this project (run 12)", request: REQUEST }));
    renderApp("/projects/cta/backlog?request=9");
    const panel = await screen.findByTestId("backlog-request");
    const text = await within(panel).findByRole("textbox", { name: "The request for the assigner" });
    expect(within(panel).getByText("28 of 8000 characters")).toBeInTheDocument();
    await userEvent.type(text, "!");
    // Unsaved: Plan it waits for the save.
    expect(within(panel).getByTestId("backlog-request-plan")).toBeDisabled();
    expect(within(panel).getByTestId("backlog-request-plan-blocked")).toHaveTextContent("Save the changes first.");
    vi.mocked(backlogApi.editBacklogRequest).mockResolvedValue({ ...REQUEST, text: `${REQUEST.text}!`, updated: "2026-11-28T11:01:00Z" });
    await userEvent.click(within(panel).getByTestId("backlog-request-save"));
    await waitFor(() => expect(backlogApi.editBacklogRequest).toHaveBeenCalledWith("cta", 9, { text: `${REQUEST.text}!` }));
    vi.mocked(backlogApi.getBacklogRequest).mockResolvedValue({ ...REQUEST, text: `${REQUEST.text}!`, updated: "2026-11-28T11:01:00Z" });
    await waitFor(() => expect(within(panel).getByTestId("backlog-request-plan")).toBeEnabled());
    await userEvent.click(within(panel).getByTestId("backlog-request-plan"));
    const dialog = await screen.findByRole("dialog", { name: "Plan the request" });
    await within(dialog).findByTestId("backlog-request-plan-dialog-here");
    await userEvent.click(within(dialog).getByRole("button", { name: "Plan it" }));
    expect(await within(panel).findByTestId("backlog-request-refused")).toHaveTextContent("a stack:survey run is queued for this project (run 12)");
    expect(within(panel).getByTestId("backlog-request-status")).toHaveTextContent("Draft");
  });

  it("says when a draft's text is longer than the assigner takes", async () => {
    setUp("staff");
    vi.mocked(backlogApi.getBacklogRequest).mockResolvedValue({ ...REQUEST, text: "x".repeat(8001) });
    renderApp("/projects/cta/backlog?request=9");
    const panel = await screen.findByTestId("backlog-request");
    expect(await within(panel).findAllByText("Longer than the assigner takes (8000 characters): shorten it.")).not.toHaveLength(0);
    expect(within(panel).getByTestId("backlog-request-plan")).toBeDisabled();
  });

  it("reads a planning request again on its own events and its run's, without polling while the stream is up (JSW-42)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installEventSource();
    // Counted below: the earlier tests' calls don't count.
    vi.mocked(backlogApi.getBacklogRequest).mockClear();
    setUp("staff");
    vi.mocked(backlogApi.getBacklogRequest).mockResolvedValue({ ...REQUEST, status: "planning", run: null, current_run: null });
    renderApp("/projects/cta/backlog?request=9");
    await screen.findByTestId("backlog-request");
    const stream = openEventStream();
    await waitFor(() => expect(backlogApi.getBacklogRequest).toHaveBeenCalledTimes(2));  // the stream came up: read once
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });
    expect(backlogApi.getBacklogRequest).toHaveBeenCalledTimes(2);
    stream.send(appEvent({ type: "backlog_request.edited", project_slug: "cta", subject_type: "BacklogRequest", subject_id: 8 }));
    await act(async () => undefined);
    expect(backlogApi.getBacklogRequest).toHaveBeenCalledTimes(2);  // another request's
    vi.mocked(backlogApi.getBacklogRequest).mockResolvedValue({ ...REQUEST, status: "failed", error: "the assigner created no issues" });
    stream.send(appEvent({ type: "backlog_request.failed", project_slug: "cta", subject_type: "BacklogRequest", subject_id: 9 }));
    await waitFor(() => expect(backlogApi.getBacklogRequest).toHaveBeenCalledTimes(3));
  });

  it("follows a planning request's run, and says when the assigner waits for a reply", async () => {
    setUp("staff");
    const run = { id: 30, kind: "assigner", status: "done", note: REQUEST.text, issue_keys: [], revisable: true, revises: null, marker: "",
      requested_by: "s", created: "2026-11-28T11:02:00Z", started: "2026-11-28T11:02:01Z", finished: "2026-11-28T11:04:00Z", session_id: "x",
      exit_code: 0, outcome: "", pr_url: "", cost_usd: null, error: "", waiting: 0, issue_key: "", checkout_path: "", instance: null,
      landing_review: null, profile: null, model: "", effort: "", go_on: { from: 30, how: "changes", refused: "" } } as unknown as BacklogRequestDetail["run_detail"];
    vi.mocked(backlogApi.getBacklogRequest).mockResolvedValue({ ...REQUEST, status: "planning", run: 30, current_run: 30, waiting_for_reply: true, can_stop: true, run_detail: run });
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "done", run: run!, asks: [] });
    renderApp("/projects/cta/backlog?request=9");
    const panel = await screen.findByTestId("backlog-request");
    expect(await within(panel).findByTestId("backlog-request-waiting")).toHaveTextContent("It waits for your reply");
    expect(within(panel).getByTestId("backlog-request-run")).toBeInTheDocument();
    expect(within(panel).getByTestId("backlog-request-run-revise")).toHaveTextContent("Reply");
    expect(within(panel).getByTestId("backlog-request-stop")).toBeEnabled();
  });

  it("a request whose planning stopped on the usage limit says so, and can be stopped behind a word of its own (JSW-177)", async () => {
    setUp("staff");
    vi.mocked(backlogApi.getBacklogRequest).mockResolvedValue({ ...REQUEST, status: "planning", run: 30, current_run: 30, can_stop: true, issue_keys: ["CTA-4"],
      issues: [{ key: "CTA-4", summary: "Made before the limit", status: "To Do", known: true, story: false }] as BacklogRequestDetail["issues"] });
    vi.mocked(backlogApi.stopBacklogRequest).mockResolvedValue({ ...REQUEST, status: "failed" });
    renderApp("/projects/cta/backlog?request=9");
    const panel = await screen.findByTestId("backlog-request");
    expect(await within(panel).findByTestId("backlog-request-limit")).toHaveTextContent("Planning stopped on the usage limit");
    expect(within(panel).queryByTestId("backlog-request-waiting")).toBeNull();  // nobody asked anything
    await userEvent.click(within(panel).getByRole("button", { name: "Stop the request" }));
    const dialog = await screen.findByRole("dialog", { name: "Stop this request?" });
    expect(dialog).toHaveTextContent("issues it made already stay");
    await userEvent.click(within(dialog).getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(backlogApi.stopBacklogRequest).toHaveBeenCalledWith("cta", 9));
  });

  it("a request whose planning was cancelled comes back with the run that goes on, and says so (JSW-177)", async () => {
    setUp("staff");
    const run = (go_on: SetupRun["go_on"]) => served({ id: 30, kind: "assigner", status: "cancelled", cancelled_by: "s", error: "cancelled by s", note: REQUEST.text, issue_keys: [],
      revisable: go_on?.refused === "", revises: null, marker: "", requested_by: "s", created: REQUEST.created, started: REQUEST.created, finished: REQUEST.created, session_id: "x",
      exit_code: null, outcome: "", pr_url: "", cost_usd: null, waiting: 0, issue_key: "", checkout_path: "", instance: null, landing_review: null, profile: null, model: "", effort: "",
      ...RUN_DEFAULTS, go_on } as SetupRun);
    const asked = async (way: SetupRun["go_on"]) => {
      vi.mocked(backlogApi.getBacklogRequest).mockResolvedValue({ ...REQUEST, status: "failed", run: 30, current_run: 30, error: "cancelled by s", run_detail: run(way) });
      vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "cancelled", run: run(way), asks: [] });
      const shown = renderApp("/projects/cta/backlog?request=9");
      return [await screen.findByTestId("backlog-request-run-stopped"), shown] as const;
    };
    const [box, first] = await asked({ from: 30, how: "continue", refused: "" });
    expect(screen.getByTestId("backlog-request-comes-back")).toHaveTextContent("brings this request back with its items");
    expect(within(box).getByRole("button", { name: "Continue" })).toBeEnabled();
    first.unmount();
    // One of its items is another request's by now: the server names both, and nothing says that it comes back.
    const taken = "item 3 (Finding 3) of its backlog request 9 is in request 12 by now: take it out of that one first, or plan a new request";
    const [held] = await asked({ from: 30, how: "continue", refused: taken });
    expect(within(held).getByTestId("backlog-request-run-stopped-cant")).toHaveTextContent(taken);
    expect(within(held).queryByRole("button", { name: "Continue" })).toBeNull();
    expect(screen.queryByTestId("backlog-request-comes-back")).toBeNull();
  });

  it("plans in a dialog: this station ticked, its team preset to the default; other stations shown, needing N3 (JSW-61)", async () => {
    setUp("staff");
    vi.mocked(backlogApi.planBacklogRequest).mockResolvedValue({ ...REQUEST, status: "planning", team: { id: 8, name: "beta" } });
    renderApp("/projects/cta/backlog?request=9");
    const panel = await screen.findByTestId("backlog-request");
    await userEvent.click(await within(panel).findByTestId("backlog-request-plan"));
    const dialog = await screen.findByRole("dialog", { name: "Plan the request" });
    const here = await within(dialog).findByTestId("backlog-request-plan-dialog-here");
    expect(within(here).getByRole("checkbox", { name: "hub (this station)" })).toBeChecked();
    expect(within(here).getByRole("combobox", { name: "Team on hub" })).toHaveTextContent("acme");
    const other = within(dialog).getByTestId("backlog-request-plan-dialog-station-2");
    const otherBox = within(other).getByRole("checkbox", { name: "pc2" });
    expect(otherBox).toBeDisabled();
    expect(otherBox).not.toBeChecked();
    expect(other).toHaveTextContent("needs N3");
    await expectNoAxeViolations(dialog);
    // Unticking this station leaves nothing to plan.
    await userEvent.click(within(here).getByRole("checkbox", { name: "hub (this station)" }));
    expect(within(dialog).getByRole("button", { name: "Plan it" })).toBeDisabled();
    await userEvent.click(within(here).getByRole("checkbox", { name: "hub (this station)" }));
    await userEvent.click(within(here).getByRole("combobox", { name: "Team on hub" }));
    await userEvent.click(await screen.findByRole("option", { name: "beta" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Plan it" }));
    await waitFor(() => expect(backlogApi.planBacklogRequest).toHaveBeenCalledWith("cta", 9, { team: 8 }));
  });

  it("plans on the built-in default when the station has no default team, and with the stations unread shows this one (JSW-61)", async () => {
    setUp("staff");
    vi.mocked(teamsApi.getTeams).mockResolvedValue(TEAMS_NO_DEFAULT);
    vi.mocked(stationsApi.getStations).mockRejectedValue(new ApiError(500, "down"));
    vi.mocked(backlogApi.planBacklogRequest).mockResolvedValue({ ...REQUEST, status: "planning" });
    renderApp("/projects/cta/backlog?request=9");
    await userEvent.click(await within(await screen.findByTestId("backlog-request")).findByTestId("backlog-request-plan"));
    const dialog = await screen.findByRole("dialog", { name: "Plan the request" });
    expect(await within(dialog).findByRole("combobox", { name: "Team on hub" })).toHaveTextContent("The built-in default");
    expect(within(dialog).getByTestId("backlog-request-plan-dialog-stations-error")).toBeInTheDocument();
    expect(within(dialog).queryByTestId("backlog-request-plan-dialog-station-2")).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Plan it" }));
    await waitFor(() => expect(backlogApi.planBacklogRequest).toHaveBeenCalledWith("cta", 9, { team: null }));
  });

  it("shows a planned request's team and its changes, and lets whoever may plan change it (JSW-61)", async () => {
    setUp("staff");
    const planned: BacklogRequestDetail = {
      ...REQUEST, status: "planned", team: { id: 7, name: "acme" },
      team_changes: [{ by: "s", at: "2026-11-28T12:00:00Z", from: null, to: "acme" }],
    };
    vi.mocked(backlogApi.getBacklogRequest).mockResolvedValue(planned);
    vi.mocked(backlogApi.setBacklogRequestTeam).mockResolvedValue({
      ...planned, team: { id: 8, name: "beta" }, team_changes: [...planned.team_changes, { by: "s", at: "2026-11-28T13:00:00Z", from: "acme", to: "beta" }],
    });
    renderApp("/projects/cta/backlog?request=9");
    const panel = await screen.findByTestId("backlog-request");
    expect(await within(panel).findByTestId("backlog-request-team-shown-name")).toHaveTextContent("acme");
    expect(within(panel).getByTestId("backlog-request-team-shown-changes")).toHaveTextContent("none → acme, by s");
    await userEvent.click(within(panel).getByRole("button", { name: "Change the team…" }));
    const dialog = await screen.findByRole("dialog", { name: "Change the request's team" });
    const submit = within(dialog).getByRole("button", { name: "Change it" });
    await waitFor(() => expect(within(dialog).getByRole("combobox", { name: "Team" })).toHaveTextContent("acme"));
    expect(submit).toBeDisabled(); // the team it has
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Team" }));
    await userEvent.click(await screen.findByRole("option", { name: "beta" }));
    await userEvent.click(submit);
    await waitFor(() => expect(backlogApi.setBacklogRequestTeam).toHaveBeenCalledWith("cta", 9, 8));
  });

  it("shows the team without the change to a member, and no change once a request failed (JSW-61)", async () => {
    setUp("member");
    vi.mocked(backlogApi.getBacklogRequest).mockResolvedValue({ ...REQUEST, status: "planned", team: null });
    renderApp("/projects/cta/backlog?request=9");
    const panel = await screen.findByTestId("backlog-request");
    expect(await within(panel).findByTestId("backlog-request-team-shown-name")).toHaveTextContent("None: this station's default team, else the built-in default");
    expect(within(panel).queryByRole("button", { name: "Change the team…" })).toBeNull();
  });
});
