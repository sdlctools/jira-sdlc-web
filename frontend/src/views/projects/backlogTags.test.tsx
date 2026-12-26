import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import i18n from "../../i18n";
import type { BacklogItem, BacklogItemDetail, BacklogRequestDetail } from "../../api/backlog";
import type { Project } from "../../api/types";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/backlog", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/backlog")>()),
  listBacklog: vi.fn(), listBacklogRequests: vi.fn(), listBacklogTags: vi.fn(), addBacklogItem: vi.fn(), getBacklogItem: vi.fn(),
  editBacklogItem: vi.fn(), makeBacklogRequest: vi.fn(), getBacklogRequest: vi.fn(), addBacklogTag: vi.fn(), renameBacklogTag: vi.fn(),
  mergeBacklogTag: vi.fn(), removeBacklogTag: vi.fn(),
}));
vi.mock("../../api/epics", async (importOriginal) => ({ ...(await importOriginal<typeof import("../../api/epics")>()), listEpics: vi.fn() }));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()), getProject: vi.fn(), listProjects: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as backlogApi from "../../api/backlog";
import * as epicsApi from "../../api/epics";
import * as workspace from "../../api/workspace";

const PROJECT = { id: 1, slug: "cta", name: "Chess trainer", jira_key: "CTA", jira_url: "", repo_path: "/r", counts: {} } as unknown as Project;
const item = (id: number, status: BacklogItem["status"], tags: string[]): BacklogItem => ({
  id, epic: null, project: "cta", title: `Finding ${id}`, what: "", why: "", urgency: "soon", impact: "medium", source: "session",
  by: "s", added_by_user: "", run: null, refs: [], status, merged_into: null, request: null, issue_keys: [], issues: [], reject_reason: "",
  created: `2026-12-2${id}T10:00:00Z`, updated: "2026-12-26T10:00:00Z", added_by: { kind: "staff", session: null, run: null }, tags,
});
const detail = (base: BacklogItem): BacklogItemDetail => ({ ...base, merged_into_item: null, merged_items: [], requests: [], history: [] });
const TAGS = [{ name: "chat", open: 2, total: 3 }, { name: "playground", open: 1, total: 1 }, { name: "runs", open: 0, total: 4 }];
const COUNTS = { new: 1, triaged: 1, in_request: 0, planned: 1, merged: 0, rejected: 0 };
let items: BacklogItem[];

const setUp = (staff = true) => {
  items = [item(1, "triaged", ["chat"]), item(2, "new", ["chat", "playground"]), item(3, "planned", ["chat"])];
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });
  vi.mocked(workspace.getProject).mockResolvedValue(PROJECT);
  vi.mocked(workspace.listProjects).mockResolvedValue([PROJECT]);
  vi.mocked(backlogApi.listBacklog).mockImplementation(() => Promise.resolve({ items: [...items], counts: COUNTS }));
  vi.mocked(backlogApi.listBacklogRequests).mockResolvedValue({ requests: [] });
  vi.mocked(backlogApi.listBacklogTags).mockResolvedValue({ tags: TAGS });
  vi.mocked(backlogApi.getBacklogItem).mockImplementation((_slug, id) => Promise.resolve(detail(items.find((i) => i.id === id)!)));
  // The server's own: what is put on and taken off, by name.
  vi.mocked(backlogApi.editBacklogItem).mockImplementation((_slug, id, fields) => {
    items = items.map((i) => (i.id === id ? { ...i, tags: [...i.tags, ...(fields.add_tags ?? [])].filter((tag) => !(fields.remove_tags ?? []).includes(tag)).sort() } : i));
    return Promise.resolve(detail(items.find((i) => i.id === id)!));
  });
  vi.mocked(epicsApi.listEpics).mockResolvedValue({ epics: [], count: 0 });
};
const query = (router: { state: { location: { search: string } } }) => router.state.location.search;

beforeEach(() => vi.clearAllMocks());

describe("the backlog's tags (backlog 1020)", () => {
  it("filters by several tags, kept in the address and kept while an item is opened and closed", async () => {
    setUp(false);
    const { router } = renderApp("/projects/cta/backlog?tag=chat");
    const chips = await screen.findByRole("group", { name: "Filter by tag: the items that have all of the ones picked" });
    expect(await within(chips).findByRole("button", { name: "chat 2 open items" })).toHaveAttribute("aria-pressed", "true");
    expect(backlogApi.listBacklog).toHaveBeenLastCalledWith("cta", { tag: ["chat"] });
    await userEvent.click(within(chips).getByRole("button", { name: "playground 1 open items" }));
    await waitFor(() => expect(backlogApi.listBacklog).toHaveBeenLastCalledWith("cta", { tag: ["chat", "playground"] }));
    expect(query(router)).toBe("?tag=chat&tag=playground");
    await userEvent.click(within(screen.getByTestId("backlog-items")).getByText("Finding 2"));
    await waitFor(() => expect(query(router)).toBe("?tag=chat&tag=playground&item=2"));
    await userEvent.click(await screen.findByRole("button", { name: "Close" }));
    await waitFor(() => expect(query(router)).toBe("?tag=chat&tag=playground"));
    await userEvent.click(within(chips).getByRole("button", { name: "chat 2 open items" }));
    expect(query(router)).toBe("?tag=playground");
  });

  it("shows the tags signed out, with nothing to change them", async () => {
    setUp(false);
    renderApp("/projects/cta/backlog?tag=chat");
    expect(await screen.findByTestId("backlog-row-tags-2")).toHaveTextContent("chatplayground");
    expect(screen.queryByTestId("backlog-row-tags-2-edit")).not.toBeInTheDocument();
    expect(screen.queryByTestId("backlog-tags-manage")).not.toBeInTheDocument();
    expect(screen.queryByTestId("backlog-combine-shown")).not.toBeInTheDocument();
    await expectNoAxeViolations(document.documentElement);
  });

  it("puts tags on and takes them off from the row, several in one visit, without opening the item", async () => {
    setUp();
    const { router } = renderApp("/projects/cta/backlog");
    const row = await screen.findByTestId("backlog-row-tags-1");
    await userEvent.click(within(row).getByRole("button", { name: "Tags of Finding 1" }));
    expect(await screen.findByRole("menuitemcheckbox", { name: "chat" })).toHaveAttribute("aria-checked", "true");
    await userEvent.click(screen.getByRole("menuitemcheckbox", { name: "runs" }));
    await waitFor(() => expect(screen.getByRole("menuitemcheckbox", { name: "runs" })).toHaveAttribute("aria-checked", "true"));
    expect(backlogApi.editBacklogItem).toHaveBeenLastCalledWith("cta", 1, { add_tags: ["runs"] });
    await userEvent.click(screen.getByRole("menuitemcheckbox", { name: "chat" }));
    await waitFor(() => expect(screen.getByTestId("backlog-row-tags-1")).toHaveTextContent(/^runs$/));
    expect(backlogApi.editBacklogItem).toHaveBeenLastCalledWith("cta", 1, { remove_tags: ["chat"] });
    expect(query(router)).toBe("");
  });

  it("disables the menu's tags while one is saved, so a second quick tick isn't lost without a sign", async () => {
    setUp();
    let save = () => {};
    const saved = vi.mocked(backlogApi.editBacklogItem).getMockImplementation()!;
    vi.mocked(backlogApi.editBacklogItem).mockImplementationOnce((...args) => new Promise((resolve) => { save = () => resolve(saved(...args)); }));
    renderApp("/projects/cta/backlog");
    await userEvent.click(within(await screen.findByTestId("backlog-row-tags-1")).getByRole("button", { name: "Tags of Finding 1" }));
    await userEvent.click(await screen.findByRole("menuitemcheckbox", { name: "runs" }));
    expect(screen.getByRole("menuitemcheckbox", { name: "playground" })).toHaveAttribute("aria-disabled", "true");
    save();
    await waitFor(() => expect(screen.getByRole("menuitemcheckbox", { name: "playground" })).not.toHaveAttribute("aria-disabled"));
    await userEvent.click(screen.getByRole("menuitemcheckbox", { name: "playground" }));
    await waitFor(() => expect(screen.getByTestId("backlog-row-tags-1")).toHaveTextContent("chatplaygroundruns"));
  });

  it("takes a tag off by its chip in the item's panel, and the row follows", async () => {
    setUp();
    renderApp("/projects/cta/backlog?item=2");
    const chip = await within(await screen.findByTestId("backlog-item")).findByTestId("backlog-item-tags-playground");
    await userEvent.click(within(chip).getByTitle("Take playground off"));
    await waitFor(() => expect(screen.queryByTestId("backlog-item-tags-playground")).not.toBeInTheDocument());
    expect(backlogApi.editBacklogItem).toHaveBeenLastCalledWith("cta", 2, { remove_tags: ["playground"] });
    await waitFor(() => expect(screen.getByTestId("backlog-row-tags-2")).toHaveTextContent(/^chat$/));
  });

  it("makes a request of the filtered list in one step, saying which are triaged on the way and which stay out", async () => {
    setUp();
    vi.mocked(backlogApi.makeBacklogRequest).mockResolvedValue({ id: 9 } as BacklogRequestDetail);
    vi.mocked(backlogApi.getBacklogRequest).mockReturnValue(new Promise(() => {}));
    const { router } = renderApp("/projects/cta/backlog?tag=chat");
    await userEvent.click(await screen.findByRole("button", { name: "Make a request of the 2 shown" }));
    const dialog = screen.getByRole("dialog", { name: "Combine into a request" });
    expect(within(dialog).getByTestId("backlog-combine-fresh")).toHaveTextContent("1 of them is new: it is triaged on the way.");
    expect(within(dialog).getByTestId("backlog-combine-left")).toHaveTextContent("1 other shown stays out");
    expect(within(dialog).getByRole("textbox", { name: "Title" })).toHaveValue("chat");
    await userEvent.click(within(dialog).getByRole("button", { name: "Make the draft" }));
    await waitFor(() => expect(backlogApi.makeBacklogRequest).toHaveBeenCalledWith("cta", [1, 2], "chat", true));
    await waitFor(() => expect(query(router)).toBe("?tag=chat&request=9"));
  });

  it("makes no request of the list from before a filter that was refused", async () => {
    setUp();
    const { router } = renderApp("/projects/cta/backlog");
    await screen.findByTestId("backlog-row-tags-1");
    vi.mocked(backlogApi.listBacklog).mockImplementation((_slug, filters) => (filters?.tag === undefined
      ? Promise.resolve({ items, counts: COUNTS }) : Promise.reject(new ApiError(400, "400", { error: "no tag chat in this project" }))));
    await userEvent.click(screen.getByTestId("backlog-filter-tags-chat"));
    expect(await screen.findByTestId("backlog-error")).toHaveTextContent("no tag chat in this project");
    expect(query(router)).toBe("?tag=chat");
    expect(screen.getByTestId("backlog-row-tags-2")).toBeInTheDocument(); // the unfiltered list is still there
    expect(screen.getByTestId("backlog-combine-shown")).toBeDisabled();
  });

  it("says how many items go into the request in Hebrew, two of them too", () => {
    for (const count of [1, 2, 3]) expect(i18n.t("backlog.combine.intro", { count, lng: "he" })).toMatch(/לטיוטת בקשה/);
  });

  it("offers no request of a list that isn't filtered", async () => {
    setUp();
    renderApp("/projects/cta/backlog");
    await screen.findByTestId("backlog-row-tags-1");
    expect(screen.queryByTestId("backlog-combine-shown")).not.toBeInTheDocument();
  });

  it("adds an item with the filter's tags, picked from the list only; Enter picks one and doesn't save", async () => {
    setUp();
    vi.mocked(backlogApi.addBacklogItem).mockResolvedValue(detail(items[0]));
    renderApp("/projects/cta/backlog?tag=chat");
    await screen.findByTestId("backlog-row-tags-1");
    await userEvent.click(screen.getByTestId("backlog-add"));
    await userEvent.type(screen.getByRole("textbox", { name: "Title" }), "New one");
    await userEvent.type(screen.getByRole("combobox", { name: "Tags" }), "ru{ArrowDown}{Enter}");
    expect(backlogApi.addBacklogItem).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(backlogApi.addBacklogItem).toHaveBeenCalledWith("cta", expect.objectContaining({ title: "New one", tags: ["chat", "runs"] })));
  });

  it("changes the list: a new tag, a rename the filter follows, a merge, a removal, and a refusal in the server's words", async () => {
    setUp();
    vi.mocked(backlogApi.addBacklogTag).mockRejectedValue(new ApiError(409, "409", { error: "there is a tag chat already" }));
    vi.mocked(backlogApi.renameBacklogTag).mockResolvedValue({ tags: [{ name: "live-chat", open: 2, total: 3 }, TAGS[1], TAGS[2]] });
    vi.mocked(backlogApi.mergeBacklogTag).mockResolvedValue({ tags: [TAGS[1], TAGS[2]] });
    vi.mocked(backlogApi.removeBacklogTag).mockResolvedValue({ tags: [TAGS[2]] });
    const { router } = renderApp("/projects/cta/backlog?tag=chat");
    await screen.findByTestId("backlog-row-tags-1");
    await userEvent.click(screen.getByTestId("backlog-tags-manage"));
    const dialog = screen.getByRole("dialog", { name: "The project's tags" });
    expect(within(dialog).getByTestId("backlog-tags-dialog-runs")).toHaveTextContent("0 open, 4 in all");
    await userEvent.type(within(dialog).getByRole("textbox", { name: "A new tag" }), "Chat{Enter}");
    expect(await within(dialog).findByTestId("backlog-tags-dialog-refused")).toHaveTextContent("there is a tag chat already");
    await userEvent.click(within(dialog).getByRole("button", { name: "Rename chat" }));
    const field = within(dialog).getByRole("textbox", { name: "Its new name" });
    expect(field).toHaveFocus();
    await userEvent.clear(field);
    vi.mocked(backlogApi.listBacklogTags).mockResolvedValue({ tags: [{ name: "live-chat", open: 2, total: 3 }, TAGS[1], TAGS[2]] });
    await userEvent.type(field, "Live chat{Enter}");
    await waitFor(() => expect(backlogApi.renameBacklogTag).toHaveBeenCalledWith("cta", "chat", "Live chat"));
    await waitFor(() => expect(query(router)).toBe("?tag=live-chat"));
    await expectNoAxeViolations(dialog);
    await userEvent.click(await within(dialog).findByRole("button", { name: "Merge live-chat into another tag" }));
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Into" }));
    vi.mocked(backlogApi.listBacklogTags).mockResolvedValue({ tags: [TAGS[1], TAGS[2]] });
    await userEvent.click(await screen.findByRole("option", { name: "playground" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Merge" }));
    await waitFor(() => expect(query(router)).toBe("?tag=playground"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove playground" }));
    expect(within(dialog).getByText("It comes off the 1 item that has it.")).toBeInTheDocument();
    vi.mocked(backlogApi.listBacklogTags).mockResolvedValue({ tags: [TAGS[2]] });
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(query(router)).toBe(""));
    expect(backlogApi.removeBacklogTag).toHaveBeenCalledWith("cta", "playground");
  });

  it("shows a long list in pages, and starts at the first one when the filter changes", async () => {
    setUp();
    items = Array.from({ length: 60 }, (_, n) => ({ ...item(1, "triaged", ["chat"]), id: n + 1, title: `Finding ${n + 1}` }));
    renderApp("/projects/cta/backlog");
    const pager = await screen.findByTestId("backlog-items-pager");
    await waitFor(() => expect(pager).toHaveTextContent("1–50 of 60"));
    await userEvent.click(within(pager).getByRole("button", { name: "Go to next page" }));
    expect(pager).toHaveTextContent("51–60 of 60");
    expect(screen.getAllByTestId(/^backlog-row-status-/)).toHaveLength(10);
    await userEvent.click(screen.getByTestId("backlog-filter-tags-chat"));
    await waitFor(() => expect(screen.getByTestId("backlog-items-pager")).toHaveTextContent("1–50 of 60"));
    // The request takes the whole filtered list, not the page.
    expect(await screen.findByRole("button", { name: "Make a request of the 60 shown" })).toBeInTheDocument();
  });

  it("says which tag of the address is gone, and lets it be taken off", async () => {
    setUp();
    vi.mocked(backlogApi.listBacklog).mockImplementation((_slug, filters) => (filters?.tag === undefined
      ? Promise.resolve({ items, counts: COUNTS }) : Promise.reject(new ApiError(400, "400", { error: "no tag old in this project" }))));
    const { router } = renderApp("/projects/cta/backlog?tag=old");
    expect(await screen.findByTestId("backlog-error")).toHaveTextContent("no tag old in this project");
    await userEvent.click(screen.getByRole("button", { name: "old" }));
    expect(await screen.findByTestId("backlog-row-tags-1")).toBeInTheDocument();
    expect(query(router)).toBe("");
  });
});
