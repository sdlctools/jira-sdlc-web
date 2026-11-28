import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import type { BacklogItem, BacklogItemDetail, BacklogRequestDetail } from "../../api/backlog";
import type { Project } from "../../api/types";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import { appEvent, installEventSource, openEventStream } from "../../test/eventSource";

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
  getBacklogRequest: vi.fn(),
  editBacklogRequest: vi.fn(),
  planBacklogRequest: vi.fn(),
}));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  getRunStream: vi.fn(),
}));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getProject: vi.fn(),
  listProjects: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as backlogApi from "../../api/backlog";
import * as setupApi from "../../api/setup";
import * as workspace from "../../api/workspace";

const PROJECT = { id: 1, slug: "cta", name: "Chess trainer", jira_key: "CTA", jira_url: "", repo_path: "/r", counts: {} } as unknown as Project;
const item = (id: number, over: Partial<BacklogItem> = {}): BacklogItem => ({
  id, project: "cta", title: `Finding ${id}`, what: "", why: "", urgency: "soon", impact: "medium", source: "session",
  by: "session 4", added_by_user: "", run: null, refs: [], status: "triaged", merged_into: null, request: null,
  issue_keys: [], issues: [], reject_reason: "", created: `2026-11-2${id}T10:00:00Z`, updated: "2026-11-28T10:00:00Z", ...over,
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
  id: 9, project: "cta", title: "Queue fixes", text: "## Lost runs block the queue", text_max: 8000, status: "draft",
  items: [{ id: 1, title: "Lost runs block the queue", status: "in_request", position: 0 }, { id: 3, title: "Finding 3", status: "in_request", position: 1 }],
  run: null, current_run: null, waiting_for_reply: false, issue_keys: [], issues: [], error: "", by: "s",
  created: "2026-11-28T11:00:00Z", updated: "2026-11-28T11:00:00Z", run_detail: null, history: [],
};

const setUp = (who: "staff" | "member" | "anonymous") => {
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: who !== "anonymous", username: who === "staff" ? "s" : who === "member" ? "m" : "",
    is_staff: who === "staff", instance: null, own: null });
  vi.mocked(workspace.getProject).mockResolvedValue(PROJECT);
  vi.mocked(workspace.listProjects).mockResolvedValue([PROJECT]);
  vi.mocked(backlogApi.listBacklog).mockResolvedValue({ items: ITEMS, counts: COUNTS });
  vi.mocked(backlogApi.listBacklogRequests).mockResolvedValue({ requests: [] });
  vi.mocked(backlogApi.getBacklogItem).mockImplementation((_slug, id) => Promise.resolve(detail(ITEMS.find((i) => i.id === id)!)));
  vi.mocked(backlogApi.getBacklogRequest).mockResolvedValue(REQUEST);
};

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

  it("lets a signed-in user add an item", async () => {
    setUp("member");
    vi.mocked(backlogApi.addBacklogItem).mockResolvedValue(detail(item(5, { title: "New one", status: "new" })));
    renderApp("/projects/cta/backlog");
    await userEvent.click(await screen.findByTestId("backlog-add"));
    await userEvent.type(screen.getByRole("textbox", { name: "Title" }), "New one");
    await userEvent.type(screen.getByRole("textbox", { name: "What" }), "It **breaks**.");
    await userEvent.type(screen.getByRole("textbox", { name: "Refs" }), "CTA-3{enter}backlog/ui-fixes-01.md");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(backlogApi.addBacklogItem).toHaveBeenCalledWith("cta", {
      title: "New one", what: "It **breaks**.", why: "", urgency: "soon", impact: "medium", source: "human", refs: ["CTA-3", "backlog/ui-fixes-01.md"],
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

  it("shows a member their own new item as editable, and the triage actions off", async () => {
    setUp("member");
    renderApp("/projects/cta/backlog?item=2");
    const panel = await screen.findByTestId("backlog-item");
    expect(await within(panel).findByTestId("backlog-item-edit")).toBeEnabled();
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
    await waitFor(() => expect(backlogApi.makeBacklogRequest).toHaveBeenCalledWith("cta", [1, 3], "Queue fixes"));
    expect(await screen.findByTestId("backlog-request")).toHaveTextContent("Queue fixes");
  });

  it("edits a draft within the assigner's limit, and Plan it says why it is refused, leaving the draft", async () => {
    setUp("staff");
    vi.mocked(backlogApi.planBacklogRequest).mockRejectedValue(new ApiError(409, "409", {
      error: "a jst-survey run is queued for this project (run 12)", request: REQUEST }));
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
    await userEvent.click(within(screen.getByTestId("backlog-request-confirm")).getByRole("button", { name: "Plan it" }));
    expect(await within(panel).findByTestId("backlog-request-refused")).toHaveTextContent("a jst-survey run is queued for this project (run 12)");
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
      landing_review: null, profile: null, model: "", effort: "" } as unknown as BacklogRequestDetail["run_detail"];
    vi.mocked(backlogApi.getBacklogRequest).mockResolvedValue({ ...REQUEST, status: "planning", run: 30, current_run: 30, waiting_for_reply: true, run_detail: run });
    vi.mocked(setupApi.getRunStream).mockResolvedValue({ entries: [], offset: 0, status: "done", run: run!, asks: [] });
    renderApp("/projects/cta/backlog?request=9");
    const panel = await screen.findByTestId("backlog-request");
    expect(await within(panel).findByTestId("backlog-request-waiting")).toHaveTextContent("It waits for your reply");
    expect(within(panel).getByTestId("backlog-request-run")).toBeInTheDocument();
    expect(within(panel).getByTestId("backlog-request-run-revise")).toHaveTextContent("Reply");
    expect(within(panel).getByTestId("backlog-request-stop")).toBeEnabled();
  });
});
