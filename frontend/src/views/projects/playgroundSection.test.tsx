import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import useMediaQuery from "@mui/material/useMediaQuery";

import type { SetupRun } from "../../api/setup";
import type { ChatSummary, ChatTurn, PlaygroundChat as Chat } from "../../api/types";
import i18n from "../../i18n";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import { expectNoAxeViolations } from "../../test/axe";
import { chatSummary, chatTurn, playgroundChat } from "../../test/chats";
import { appEvent, installEventSource, openEventStream } from "../../test/eventSource";
import { RUN_DEFAULTS } from "../../test/runs";
import { playgroundAgents } from "../../test/subagents";

vi.mock("@mui/material/useMediaQuery", () => ({ default: vi.fn() }));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getInstance: vi.fn(),
  getInstanceChanges: vi.fn(() => new Promise(() => undefined)),
  getPlaygroundChat: vi.fn(),
  getPlaygroundTurns: vi.fn(),
  getPlaygroundAgents: vi.fn(),
  sayToPlayground: vi.fn(),
}));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  getRunStream: vi.fn(),
  getRun: vi.fn(),
  getConvertRuns: vi.fn(),
}));
vi.mock("../../api/profiles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/profiles")>()),
  getProfiles: vi.fn(() => new Promise(() => undefined)),
}));
vi.mock("../auth/AuthProvider", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../auth/AuthProvider")>()),
  useIsStaff: () => true,
}));
import * as setupApi from "../../api/setup";
import * as workspace from "../../api/workspace";
import PlaygroundMain from "./PlaygroundMain";

/** The page's playground: made, running, or kept. */
const row = (over: object = {}) => ({
  id: 5, project: "cta", kind: "playground", issue_key: "", branch: "playground/tab-layout", worktree_path: "/w/pg", n: 31, state: "running",
  owner: "", home: "", urls: {}, services: [], status_exit: 0, status_text: "", checked_at: "2026-12-24T08:00:00Z", created: "2026-12-24T08:00:00Z",
  retired_at: null, last_op: null, refusals: { start: "", stop: "", teardown: "", wipe: "" }, conflicts: [], last_run: null, last_review: null, issue: null,
  last_landing: null, landing_refusal: "", behind: [], machine: null, retired_by: "", ops: null, read_only: "", merge: null, job: null,
  playground: { name: "tab-layout", made: true }, ...over,
}) as unknown as Awaited<ReturnType<typeof workspace.getInstance>>;

let turns: ChatTurn[];
let more: Record<number, Partial<ChatSummary>>;
let converts: SetupRun[];
const ofChat = (chat: number) => turns.filter((turn) => turn.chat === chat);
const lines = () => [...new Set(turns.map((turn) => turn.chat))].map((chat) => chatSummary(ofChat(chat), more[chat])).toReversed();
const answer = async (_id: number, asked: number | "latest"): Promise<Chat> => {
  const listed = lines();
  const chat = asked === "latest" ? listed[0]?.id : asked;
  return playgroundChat(chat === undefined ? [] : ofChat(chat), { chats: listed });
};
/** `n` chats of a turn each: 1 the oldest. */
const chatsOf = (n: number) => Array.from({ length: n }, (_, i) => chatTurn({ id: i + 1, chat: i + 1, message: `Chat number ${i + 1}.` }));

const draw = async (at = "/projects/cta/playgrounds/5") => {
  const router = createMemoryRouter([{ path: "/projects/:slug/playgrounds/:instanceId", element: <PlaygroundMain /> }], { initialEntries: [at] });
  render(<AppThemeWithLang><RouterProvider router={router} /></AppThemeWithLang>);
  await screen.findByTestId("playground-chat-header");
  return router;
};
const section = () => screen.getByRole("region", { name: "Chats" });
const listed = () => within(section()).getAllByRole("listitem").map((item) => /Chat number (\d+)|New chat/.exec(item.textContent ?? "")?.[1] ?? "new");
const wide = (yes: boolean) => vi.mocked(useMediaQuery).mockReturnValue(yes);

beforeEach(() => {
  vi.clearAllMocks();
  wide(true);
  turns = chatsOf(3);
  more = {};
  converts = [];
  vi.mocked(workspace.getInstance).mockResolvedValue(row());
  vi.mocked(workspace.getPlaygroundChat).mockImplementation(answer);
  vi.mocked(workspace.getPlaygroundTurns).mockImplementation(async () => playgroundChat(turns, { chat: null, chats: lines() }));
  vi.mocked(workspace.getPlaygroundAgents).mockImplementation(async () => playgroundAgents([], { chats: 3, runs: turns.length + converts.length }));
  vi.mocked(setupApi.getConvertRuns).mockImplementation(async () => ({ latest: converts[0] ?? null, history: converts }));
  const run = (id: number) => [...turns, ...converts].find((one) => one.id === id) as SetupRun;
  vi.mocked(setupApi.getRunStream).mockImplementation(async (_slug, id) => ({ entries: [{ kind: "text", text: `log of ${id}` }], offset: 1, status: run(id).status, run: run(id), asks: [] }));
  vi.mocked(setupApi.getRun).mockImplementation(async (id) => ({ report: "", prs: [], usage: {}, asks: [], ...run(id) }));
});

describe("the chats in the right column (backlog 990)", () => {
  it("lists them newest first between the services and the tabs, the open one marked, and opens one by a press", async () => {
    more = { 2: { context: 64500, window: 1000000, cost_usd: 1.25, model: "claude-opus-5-6", effort: "high", turns: 2 } };
    const user = userEvent.setup();
    await draw();
    expect(listed()).toEqual(["3", "2", "1"]);
    const second = within(section()).getAllByRole("button", { name: /Chat number/ })[1];
    expect(second).toHaveTextContent(/^Chat number 2\..*2 turnsOpus 5\.6, high64\.5K \/ 1M\$1\.25$/);
    const after = (a: Element, b: Element) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
    expect(after(screen.getByTestId("playground-services"), section()) && after(section(), screen.getByTestId("playground-side"))).toBe(true);
    // One place for them: the chat's header has neither the list nor New chat.
    expect(screen.queryByTestId("playground-chat-header-previous")).toBeNull();
    expect(screen.queryByTestId("playground-chat-header-new")).toBeNull();
    const current = () => within(section()).getAllByRole("button").filter((b) => b.getAttribute("aria-current") === "true").map((b) => b.textContent);
    expect(current()).toEqual([expect.stringContaining("Chat number 3.")]);
    await user.click(second);
    expect(await screen.findByTestId("playground-chat-turn-2")).toBeInTheDocument();
    expect(current()).toEqual([expect.stringContaining("Chat number 2.")]);
    await expectNoAxeViolations(section());
  });

  it("tells apart the one at work, the one that waits for the person and the one stopped on the limit", async () => {
    more = { 3: { live: 3, state: "working" }, 2: { live: 2, state: "waiting" }, 1: { state: "limit" } };
    await draw();
    const says = within(section()).getAllByRole("listitem").map((item) => item.textContent);
    expect(says).toEqual([expect.stringContaining("Working"), expect.stringContaining("Waiting for you"), expect.stringContaining("Usage limit")]);
  });

  it("stays short with many, the open one always in it, and shows the rest on a press", async () => {
    turns = chatsOf(30);
    const user = userEvent.setup();
    await draw();
    expect(listed()).toEqual(["30", "29", "28"]);
    await user.click(within(section()).getByRole("button", { name: "Show all 30 chats" }));
    expect(listed()).toHaveLength(30);
    await user.click(within(section()).getByRole("button", { name: /Chat number 4\./ }));
    await user.click(within(section()).getByRole("button", { name: "Show the latest only" }));
    expect(listed()).toEqual(["30", "29", "28", "4"]);
  });

  // The declared sizes only: jsdom lays nothing out, so that two chats really show is a browser's to tell.
  it("keeps room for two chats in a low window, before and after Show all", async () => {
    const px = (el: Element) => Number.parseFloat(getComputedStyle(el).minHeight);
    const list = () => screen.getByTestId("playground-chats-scroll");
    const user = userEvent.setup();
    turns = chatsOf(30);
    await draw();
    const twoWrapped = 2 * 82;  // a chat whose second line wraps, as measured in Chrome
    for (const press of ["Show all 30 chats", "Show the latest only"]) {
      expect(px(list())).toBeGreaterThanOrEqual(twoWrapped);
      expect(px(section())).toBeGreaterThan(px(list()));  // its title and button are on top of the list's own
      await user.click(within(section()).getByRole("button", { name: press }));
    }
  });

  it("gives one or two chats their own height, whatever the window's", async () => {
    turns = chatsOf(2);
    await draw();
    expect(getComputedStyle(section()).flexShrink).toBe("0");
    expect(getComputedStyle(screen.getByTestId("playground-chats-scroll")).minHeight).toMatch(/^0(px)?$/);
  });

  it("starts a new one, from another tab too, the message field focused", async () => {
    const user = userEvent.setup();
    const router = await draw("/projects/cta/playgrounds/5?view=subagents&agent=s/a&tab=stack");
    await user.click(within(section()).getByRole("button", { name: "New chat" }));
    expect(listed()).toEqual(["new", "3", "2", "1"]);
    expect(router.state.location.search).toBe("?view=chats&tab=stack");
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Message" })).toHaveFocus());
    expect(within(section()).getAllByRole("button", { name: /^New chat/ }).map((b) => b.getAttribute("aria-current"))).toEqual(["true"]);  // the line, not the action
    expect(workspace.sayToPlayground).not.toHaveBeenCalled();
    await user.click(within(section()).getByRole("button", { name: /Chat number 3\./ }));
    expect(listed()).toEqual(["3", "2", "1"]);
  });

  it("says so when there is none, and only reads them in a discarded playground", async () => {
    turns = [];
    await draw();
    expect(section()).toHaveTextContent("No chat yet: the first message starts one.");
    expect(within(section()).queryByRole("button")).toBeNull();
  });

  it("reads a discarded playground's, with no new one", async () => {
    vi.mocked(workspace.getInstance).mockResolvedValue(row({ state: "wiped", retired_at: "2026-12-24T09:00:00Z" }));
    await draw();
    expect(listed()).toEqual(["3", "2", "1"]);
    expect(within(section()).queryByRole("button", { name: "New chat" })).toBeNull();
  });

  it("leaves them to the chat's header where there is no right column", async () => {
    wide(false);
    await draw();
    expect(screen.queryByRole("region", { name: "Chats" })).toBeNull();
    expect(screen.getByRole("button", { name: "Previous chats (2)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New chat" })).toBeInTheDocument();
  });

  it("reads them again when one asks the person something", async () => {
    installEventSource();
    turns = [...chatsOf(2), chatTurn({ id: 3, chat: 3, message: "Chat number 3.", status: "running", finished: null, reply: "" })];
    await draw();
    const stream = openEventStream();
    expect(section()).toHaveTextContent("Working");
    more = { 3: { state: "waiting" } };
    act(() => stream.send(appEvent({ type: "ask.created", subject_type: "RunAsk", subject_id: 9, project_slug: "cta", payload: { run: 3 } })));
    await waitFor(() => expect(section()).toHaveTextContent("Waiting for you"));
  });

  it("speaks Hebrew", async () => {
    await i18n.changeLanguage("he");
    turns = chatsOf(5);
    await draw();
    const chats = screen.getByRole("region", { name: "שיחות" });
    expect(within(chats).getByRole("button", { name: "הצגת כל 5 השיחות" })).toBeInTheDocument();
  });
});

describe("the Runs tab (backlog 454)", () => {
  it("shows every turn and conversion as the issue's page shows its runs, and leads to a turn's chat", async () => {
    turns = [...chatsOf(2), chatTurn({ id: 5, chat: 1, message: "And **blue**.", note: "And **blue**.", revises: 1, created: "2026-12-23T10:00:00Z", finished: "2026-12-23T10:05:00Z" })];
    converts = [{ ...chatTurn({ id: 9 }), ...RUN_DEFAULTS, kind: "convert", note: "mode=playground-to-issue", outcome: "not_converted", marker: "NOT CONVERTED: no changes", created: "2026-12-24T10:00:00Z" } as SetupRun];
    const user = userEvent.setup();
    const router = await draw();
    await user.click(screen.getByRole("tab", { name: "Runs (4)" }));
    expect(router.state.location.search).toContain("view=runs");
    const rows = within(await screen.findByTestId("playground-chat-runs-rows"));
    expect(rows.getAllByRole("heading").map((h) => h.textContent)).toEqual([
      expect.stringMatching(/^Run 9.*Convert to issue.*4 of 4 · latest/), expect.stringMatching(/^Run 5.*Chat message.*3 of 4/), expect.stringMatching(/^Run 2/), expect.stringMatching(/^Run 1/)]);
    expect(rows.getByTestId("playground-chat-runs-row-5-numbers")).toBeInTheDocument();
    expect(rows.queryByText(/revision of/)).toBeNull();  // a turn goes on from the one before
    expect(await rows.findByText("log of 9")).toBeInTheDocument();  // the newest is open
    expect(rows.queryByText("log of 5")).toBeNull();
    await user.click(rows.getByRole("button", { name: /^Run 5/ }));
    expect(await rows.findByText("log of 5")).toBeInTheDocument();
    expect(rows.getByText("blue").tagName).toBe("STRONG");
    await user.click(rows.getByRole("button", { name: "Open its chat" }));
    expect(router.state.location.search).toContain("view=chats");
    expect(await screen.findByTestId("playground-chat-turn-5")).toBeInTheDocument();
  });

  it("says so when there is none, and when they can't be read", async () => {
    turns = [];
    await draw("/projects/cta/playgrounds/5?view=runs");
    expect(await screen.findByTestId("playground-chat-runs-empty")).toHaveTextContent("No runs yet");
  });

  it("says when they can't be read", async () => {
    vi.mocked(workspace.getPlaygroundTurns).mockRejectedValue(new Error("down"));
    await draw("/projects/cta/playgrounds/5?view=runs");
    expect(await screen.findByTestId("playground-chat-runs-error")).toBeInTheDocument();
  });
});
