import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";

import { ApiError } from "../../api/client";
import type { PlaygroundAgents as Agents, Subagent, SubagentCaller, SubagentConversation, TranscriptEntry } from "../../api/types";
import i18n from "../../i18n";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import { expectNoAxeViolations } from "../../test/axe";
import { chatTurn, playgroundChat } from "../../test/chats";
import { appEvent, installEventSource, openEventStream, setTabHidden } from "../../test/eventSource";
import { batch, chatCaller, leadCaller, playgroundAgents, subagent, unlinked } from "../../test/subagents";

vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getPlaygroundChat: vi.fn(),
  getPlaygroundAgents: vi.fn(),
  getPlaygroundAgent: vi.fn(),
  linkPlaygroundAgent: vi.fn(),
  sayToPlayground: vi.fn(),
}));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  getRunStream: vi.fn(() => new Promise(() => undefined)),
}));
vi.mock("../../api/profiles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/profiles")>()),
  getProfiles: vi.fn(() => new Promise(() => undefined)),
}));
import * as workspace from "../../api/workspace";
import PlaygroundTalk from "./PlaygroundTalk";
import { BLOCKS_STORAGE_KEY } from "./subagentBlocks";
import { useOpenChat } from "./useOpenChat";
import { usePlaygroundAgents } from "./usePlaygroundAgents";

const WORKING = { state: "working", ended: null, doing: { tool: "Edit", what: "JobPage.tsx" } } as const;
/** The sketch's: a lead's three, two of one message, and a chat's two. */
const SKETCH = () => playgroundAgents([
  leadCaller([
    batch("m2", [subagent("a1", { description: "Sketch the job page", cost_usd: 2.1, ...WORKING }), subagent("a2", { description: "Sketch the start form", model: "claude-sonnet-5-6", cost_usd: 1.7 })], { text: "draw the Jobs v2 pages" }),
    batch("m1", [subagent("a3", { description: "Read version 1's pages" })], { text: "look at version 1" }),
  ]),
  chatCaller([batch("60", [subagent("c1", { session: "5e1d", description: "Write the crash tests" }), subagent("c2", { session: "5e1d", description: "Check on Postgres", model: "claude-haiku-5-5", effort: "", state: "failed", error: "API Error: overloaded", cost_usd: 0.4 })], { run: 60, text: "Write the crash tests. Use subagents." })]),
], { unlinked: [unlinked("u1", { description: "Fix the build", cost_usd: 0.8 })], chats: 2, cost: { cost_usd: 13.3, unknown: 0 }, holding: [{ id: "a1", description: "Sketch the job page", lead: "lead-56" }] });

let agents: Agents;
const says = (kind: "user" | "text", text: string): TranscriptEntry => ({ kind, text }) as TranscriptEntry;

function Page({ staff = true, readOnly = false }: { staff?: boolean; readOnly?: boolean }) {
  const read = usePlaygroundAgents("cta", 5);
  return <PlaygroundTalk slug="cta" instanceId={5} staff={staff} readOnly={readOnly} agents={read} chat={useOpenChat(5)} testId="talk" />;
}
const draw = (props: Parameters<typeof Page>[0] = {}, at = "/p") => {
  const router = createMemoryRouter([{ path: "/p", element: <Page {...props} /> }], { initialEntries: [at] });
  return { router, ...render(<AppThemeWithLang><RouterProvider router={router} /></AppThemeWithLang>) };
};
const list = () => screen.findByTestId("talk-agents");
const toggle = (name: string) => screen.findByRole("button", { name: `${name}: its subagents` });
/** Which callers' blocks are open, by name. */
const openOnes = () => screen.getAllByRole("button", { name: /: its subagents$/ }).filter((b) => b.getAttribute("aria-expanded") === "true").map((b) => b.getAttribute("aria-label")!.split(":")[0]);

beforeEach(() => {
  vi.clearAllMocks();
  agents = SKETCH();
  vi.mocked(workspace.getPlaygroundAgents).mockImplementation(async () => agents);
  vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(playgroundChat([chatTurn({})]));
});

describe("one the usage limit stopped", () => {
  const LIMIT = "You've hit your 5-hour limit · resets 1:10am (UTC)";
  const stopped = subagent("c1", { session: "5e1d", description: "Write the crash tests", state: "limit", error: LIMIT });

  it("is told as a run's stop is, never as failed", async () => {
    agents = playgroundAgents([chatCaller([batch("60", [stopped], { run: 60 })])]);
    vi.mocked(workspace.getPlaygroundAgent).mockResolvedValue({ agent: stopped, entries: [], offset: 0 });
    draw({}, "/p?view=subagents");
    const row = "talk-agents-row-c1";
    const state = await screen.findByTestId(`${row}-state`);
    expect(state).toHaveTextContent(/^Usage limit$/);
    expect(screen.getByTestId(`${row}-now`)).toHaveTextContent(/^Stopped on the usage limit$/);
    expect(await list()).not.toHaveTextContent("Failed");
    await userEvent.click(screen.getByTestId(`${row}-open`));
    expect(await screen.findByTestId(/-limit$/)).toHaveTextContent(`Stopped on the usage limit${LIMIT}`);
  });

  it("is Resumed once the same id works again, on its one row", async () => {
    agents = playgroundAgents([chatCaller([batch("60", [subagent("c1", { session: "5e1d", ...WORKING, resumed: true }), subagent("c2", { session: "5e1d", ...WORKING, resumed: false })], { run: 60 })])]);
    draw({}, "/p?view=subagents");
    expect(await screen.findByTestId("talk-agents-row-c1-state")).toHaveTextContent(/^Resumed$/);
    expect(screen.getByTestId("talk-agents-row-c2-state")).toHaveTextContent(/^Working$/);
  });
});

describe("the two tabs", () => {
  it("count what they hold, with the playground's cost beside them, and the address keeps the open one", async () => {
    const user = userEvent.setup();
    const { router } = draw();
    expect(await screen.findByRole("tab", { name: "Chats (2)" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId("talk-total")).toHaveTextContent("This playground: $13.30");
    // What is being written waits under the other tab.
    await user.type(await screen.findByRole("textbox", { name: "Message" }), "Half a thought");
    await user.click(screen.getByRole("tab", { name: "Subagents (5)" }));
    expect(await list()).toBeVisible();
    expect(router.state.location.search).toBe("?view=subagents");
    expect(screen.queryByRole("textbox", { name: "Message" })).toBeNull();
    await user.click(screen.getByRole("tab", { name: "Chats (2)" }));
    expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue("Half a thought");
  });

  it("say at least what is known, and nothing before anything cost", async () => {
    agents = playgroundAgents([], { cost: { cost_usd: 5.7, unknown: 1 } });
    const { unmount } = draw();
    expect(await screen.findByTestId("talk-total")).toHaveTextContent("This playground: at least $5.70");
    unmount();
    agents = playgroundAgents([], { chats: 0, cost: { cost_usd: null, unknown: 0 } });
    draw();
    await screen.findByRole("tab", { name: "Chats (0)" });
    expect(screen.queryByTestId("talk-total")).toBeNull();
  });
});

describe("the subagents", () => {
  it("are grouped by who started them and by message, a lead's added to the total, a chat's a part of its cost", async () => {
    const user = userEvent.setup();
    const { container } = draw({}, "/p?view=subagents");
    await user.click(await toggle("Chat 1"));
    const lead = within(await screen.findByRole("region", { name: "lead-56" }));
    expect(lead.getByText("lead session")).toBeInTheDocument();
    expect(lead.getByTestId("talk-agents-lead-conv-1-cost")).toHaveTextContent("3 subagents: 3.6M tokens · $5.70 added to the total");
    expect(lead.getAllByRole("list").map((l) => within(l).getAllByRole("listitem").length)).toEqual([2, 1]);
    expect(lead.getByText("draw the Jobs v2 pages")).toBeInTheDocument();
    const chat = within(screen.getByRole("region", { name: "Chat 1" }));
    expect(chat.getByTestId("talk-agents-chat-60-cost")).toHaveTextContent("2 subagents: 2.4M tokens · $2.30 of the chat's $7.60");
    // A row: its words, model, time, cost, state, and what it is doing, or why it failed.
    const working = screen.getByTestId("talk-agents-row-a1");
    expect(working).toHaveTextContent(/Sketch the job page.*Edit · JobPage\.tsx.*Opus 5\.6, high.*\$2\.10.*Working/);
    expect(screen.getByTestId("talk-agents-row-a3")).toHaveTextContent(/Opus 5\.6, high4m 2s\$1\.90FinishedContext64\.5K of 1M1\.2M tokens/);
    expect(screen.getByTestId("talk-agents-row-c2")).toHaveTextContent(/API Error: overloadedHaiku 5\.5.*Failed/);
    expect(screen.getByTestId("talk-agents-holding")).toHaveTextContent("1 subagent is working in this playground. A chat message, Convert or Discard waits until the work ends.");
    await expectNoAxeViolations(container);
  });

  it("show what isn't known as a dash, never $0, and what one started under it", async () => {
    agents = playgroundAgents([leadCaller([batch("m1", [
      subagent("a1", { description: "The parent" }),
      subagent("a2", { parent: "a1", description: "", model: "", effort: "", cost_usd: null, started: null, ended: null, context: null, window: null, tokens: null, state: "lost" }),
    ])])]);
    draw({}, "/p?view=subagents");
    const row = await screen.findByTestId("talk-agents-row-a2");
    expect(row).toHaveTextContent(/Subagent a2.*started by The parent.*———.*Cut offContext ——/);
    for (const name of ["cost not known", "context not known", "tokens not known"]) expect(within(row).getByRole("img", { name })).toBeInTheDocument();
    expect(screen.getByTestId("talk-agents-lead-conv-1-cost")).toHaveTextContent("at least 1.2M tokens · at least $1.90 added");
  });

  it("take the time one slept out of its time", async () => {
    agents = playgroundAgents([leadCaller([batch("m1", [subagent("a1", { idle_s: 122 })])])]);
    draw({}, "/p?view=subagents");
    expect(await screen.findByTestId("talk-agents-row-a1-time")).toHaveTextContent("2m 0s");
  });

  it("say so when there are none, and when they can't be read", async () => {
    agents = playgroundAgents();
    const { unmount } = draw({}, "/p?view=subagents");
    expect(await screen.findByTestId("talk-agents-empty")).toHaveTextContent("No subagents yet");
    unmount();
    vi.mocked(workspace.getPlaygroundAgents).mockRejectedValue(new ApiError(500, "no"));
    draw({}, "/p?view=subagents");
    expect(await screen.findByTestId("talk-agents-error")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Subagents" })).toBeInTheDocument();  // no count it doesn't know
  });
});

describe("a caller's block", () => {
  const three = (over: { newest?: Partial<SubagentCaller>; old?: Partial<Subagent> } = {}) => playgroundAgents([
    leadCaller([batch("m3", [subagent("a1")])], over.newest),
    chatCaller([batch("60", [subagent("c1", { session: "5e1d", ...WORKING })], { run: 60 })]),
    leadCaller([batch("m1", [subagent("o1", { session: "conv-old", ...over.old })])], { id: "conv-old", label: "lead-55" }),
  ]);
  const poll = () => act(() => vi.advanceTimersByTimeAsync(3100));

  it("is open at first when it is the newest or one works in it, and opens and closes by mouse and keyboard", async () => {
    agents = three();
    const user = userEvent.setup();
    const { container } = draw({}, "/p?view=subagents");
    await toggle("lead-55");
    expect(openOnes()).toEqual(["lead-56", "Chat 1"]);
    expect(screen.queryByTestId("talk-agents-row-o1")).toBeNull();
    await user.click(screen.getByTestId("talk-agents-lead-conv-old-header"));  // anywhere on the header
    expect(screen.getByTestId("talk-agents-row-o1")).toBeInTheDocument();
    const chat = await toggle("Chat 1");
    expect(document.getElementById(chat.getAttribute("aria-controls")!)).toContainElement(screen.getByTestId("talk-agents-row-c1"));
    chat.focus();
    await user.keyboard("{Enter}");
    expect(chat).toHaveAttribute("aria-expanded", "false");
    // Closed, its header says all it did, and that one works in it.
    const closed = screen.getByRole("region", { name: "Chat 1" });
    expect(closed).toHaveTextContent(/Chat 1this playground1 working1 subagent: 1\.2M tokens · \$1\.90 of the chat's \$7\.60The chat's context395\.6K of 1M/);
    expect(within(closed).queryByRole("list")).toBeNull();
    expect(within(screen.getByRole("region", { name: "lead-55" })).queryByText(/working/)).toBeNull();
    await expectNoAxeViolations(container);
    await user.keyboard(" ");
    expect(chat).toHaveAttribute("aria-expanded", "true");
  });

  it("stays as the reader left it in this browser, on this playground alone", async () => {
    agents = three();
    const user = userEvent.setup();
    const { unmount } = draw({}, "/p?view=subagents");
    await user.click(await toggle("lead-56"));
    await user.click(await toggle("lead-55"));
    unmount();
    draw({}, "/p?view=subagents");
    await toggle("lead-56");
    expect(openOnes()).toEqual(["Chat 1", "lead-55"]);
    expect(JSON.parse(localStorage.getItem(BLOCKS_STORAGE_KEY)!)).toEqual({ "5/lead-conv-1": false, "5/lead-conv-old": true });
  });

  it("opens as at first where what was kept can't be read", async () => {
    localStorage.setItem(BLOCKS_STORAGE_KEY, "[not json");
    agents = three();
    draw({}, "/p?view=subagents");
    await toggle("lead-55");
    expect(openOnes()).toEqual(["lead-56", "Chat 1"]);
  });

  it("is never moved by an update of the page", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      agents = three();
      draw({}, "/p?view=subagents");
      await user.click(await toggle("lead-56"));
      // One starts in a block that was closed, in the one the reader closed too; the chat's ends; a new caller comes first.
      agents = three({ old: WORKING });
      agents.callers[0].batches[0].agents[0] = subagent("a1", WORKING);
      agents.callers[1].batches[0].agents[0] = subagent("c1", { session: "5e1d" });
      agents.callers.unshift(leadCaller([batch("m9", [subagent("n1", { session: "conv-new" })])], { id: "conv-new", label: "lead-57" }));
      await poll();
      await toggle("lead-57");
      expect(openOnes()).toEqual(["lead-57", "Chat 1"]);
      expect(screen.getByTestId("talk-agents-lead-conv-old-working")).toHaveTextContent("1 working");
      expect(screen.getByTestId("talk-agents-lead-conv-1-working")).toHaveTextContent("1 working");
      agents = { ...agents, callers: [...agents.callers].reverse() };  // another becomes the newest
      await poll();
      expect(openOnes()).toEqual(["Chat 1", "lead-57"]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("opens for what the reader came for: a message's batch, a row they come back to", async () => {
    agents = three();
    agents.callers[1].batches[0].agents[0] = subagent("c1", { session: "5e1d" });
    localStorage.setItem(BLOCKS_STORAGE_KEY, JSON.stringify({ "5/chat-60": false }));
    const user = userEvent.setup();
    const { unmount } = draw();
    await user.click(await screen.findByRole("button", { name: "1 subagent worked on this" }));
    expect(await screen.findByTestId("talk-agents-batch-60")).toHaveFocus();
    unmount();
    vi.mocked(workspace.getPlaygroundAgent).mockResolvedValue({ agent: agents.callers[2].batches[0].agents[0], entries: [], offset: 0 });
    draw({}, "/p?view=subagents&agent=conv-old/o1");
    await user.click(await screen.findByRole("button", { name: "All subagents" }));
    expect(await screen.findByRole("button", { name: "Do o1" })).toHaveFocus();
  });
});

describe("contexts and tokens", () => {
  it("are a row's own, now or at its end, out of the window when it is known", async () => {
    agents = playgroundAgents([leadCaller([batch("m1", [
      subagent("a1", { context: 742_000, ...WORKING }),
      subagent("a2", { context: 900_001 }),
      subagent("a3", { context: 30_912, window: null }),
    ])])]);
    draw({}, "/p?view=subagents");
    const context = (id: string) => within(screen.getByTestId(`talk-agents-row-${id}`)).queryByRole("meter", { name: "Context" });
    await screen.findByTestId("talk-agents-row-a1");
    expect(context("a1")).toHaveTextContent("742K of 1M");
    expect(context("a1")).toHaveAttribute("aria-valuetext", "Its conversation takes 742,000 of the 1,000,000 tokens its model can hold.");
    expect(context("a1")).toHaveAttribute("data-tone", "warning");
    expect(context("a2")).toHaveAttribute("aria-valuetext", "At its end, its conversation took 900,001 of the 1,000,000 tokens its model can hold.");
    expect(context("a2")).toHaveAttribute("data-tone", "error");
    expect(context("a3")).toBeNull();  // no window: no bar, no share made up
    expect(screen.getByTestId("talk-agents-row-a3-context")).toHaveTextContent(/^Context30\.9K$/);
    // The caller's is its own, and says so.
    expect(screen.getByRole("meter", { name: "The lead's context" })).toHaveTextContent("395.6K of 1M");
  });

  it("say a caller's isn't known when its transcript is gone, and still what its subagents used", async () => {
    agents = playgroundAgents([leadCaller([batch("m1", [subagent("a1")])], { context: null, window: null })]);
    draw({}, "/p?view=subagents");
    const context = await screen.findByTestId("talk-agents-lead-conv-1-context");
    expect(context).toHaveTextContent("The lead's context —");
    expect(within(context).getByRole("img", { name: "context not known" })).toBeInTheDocument();
    expect(screen.getByTestId("talk-agents-lead-conv-1-cost")).toHaveTextContent("1 subagent: 1.2M tokens");
  });

  it("show the tokens' four parts on hover and on focus, and a press on them opens nothing", async () => {
    const user = userEvent.setup();
    const { router } = draw({}, "/p?view=subagents");
    const of = within(await screen.findByTestId("talk-agents-row-a3")).getByRole("button", { name: "1.2M tokens" });
    await user.hover(of);
    const tip = await screen.findByRole("tooltip");
    expect(tip).toHaveTextContent("All the tokens it usedInput20Read from the cache1,100,000Written to the cache80,000Output19,980");
    expect(of).toHaveAccessibleDescription(/Read from the cache/);
    await user.click(of);
    expect(router.state.location.search).toBe("?view=subagents");
    await user.unhover(of);
    await waitFor(() => expect(screen.queryByRole("tooltip")).toBeNull());
    // jsdom loses track of `:focus-visible` from one test to the next: here, what has the focus shows it.
    const matches = Element.prototype.matches;
    vi.spyOn(Element.prototype, "matches").mockImplementation(function (this: Element, of: string) {
      return of === ":focus-visible" ? document.activeElement === this : matches.call(this, of);
    });
    const all = screen.getByTestId("talk-agents-lead-conv-1-cost-tokens");
    (await toggle("lead-56")).focus();
    await user.tab();
    expect(all).toHaveFocus();
    expect(await screen.findByRole("tooltip")).toHaveTextContent("All the tokens its subagents usedInput60Read from the cache3,300,000");
    await user.click(all);
    expect(openOnes()).toEqual(["lead-56"]);  // its own press, not its header's
  });
});

describe("a lead's that nobody linked", () => {
  it("is offered at the bottom, and linked by a press", async () => {
    const user = userEvent.setup();
    draw({}, "/p?view=subagents");
    const group = within(await screen.findByRole("region", { name: "Not linked yet" }));
    expect(group.getByTestId("talk-agents-row-u1")).toHaveTextContent(/Fix the build.*started from lead-55/);
    vi.mocked(workspace.linkPlaygroundAgent).mockRejectedValueOnce(new ApiError(409, "no", { error: "linked to other already" }));
    await user.click(group.getByRole("button", { name: "Link it: Fix the build" }));
    expect(await screen.findByTestId("talk-agents-link-refused")).toHaveTextContent("linked to other already");
    vi.mocked(workspace.linkPlaygroundAgent).mockImplementation(async () => {
      agents = playgroundAgents([leadCaller([batch("m9", [subagent("u1", { session: "conv-old" })])], { id: "conv-old", label: "lead-55" })]);
      return { linked: true, playground: 5, agent: subagent("u1") };
    });
    await user.click(group.getByRole("button", { name: "Link it: Fix the build" }));
    expect(workspace.linkPlaygroundAgent).toHaveBeenLastCalledWith(5, "u1", "conv-old");
    expect(await screen.findByRole("region", { name: "lead-55" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Not linked yet" })).toBeNull();
  });

  it("says when another playground counts it now (backlog 1001)", async () => {
    agents = playgroundAgents([], { unlinked: [unlinked("u1", { description: "Fix the build", playground: { id: 7, name: "flow-view", project: "cta" } })] });
    draw({}, "/p?view=subagents");
    const group = within(await screen.findByRole("region", { name: "Not linked yet" }));
    expect(group.getByTestId("talk-agents-row-u1")).toHaveTextContent("started from lead-55 · counted in the playground flow-view: linking moves it here");
  });

  it("waits for a sign-in, and isn't offered once the playground is kept", async () => {
    const { unmount } = draw({ staff: false }, "/p?view=subagents");
    expect(await screen.findByRole("button", { name: "Link it: Fix the build" })).toBeDisabled();
    unmount();
    draw({ readOnly: true }, "/p?view=subagents");
    await screen.findByRole("region", { name: "lead-56" });
    expect(screen.queryByRole("region", { name: "Not linked yet" })).toBeNull();
    expect(screen.getByTestId("talk-agents-holding")).not.toHaveTextContent("waits");
  });
});

describe("one, opened", () => {
  it("shows what it was asked and its conversation, goes on while it works, and leads back to its row", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      const [a1] = agents.callers[0].batches[0].agents;
      const answers: SubagentConversation[] = [
        { agent: a1, entries: [says("user", "Draw the page of one job."), says("text", "I'll start with the card.")], offset: 100 },
        { agent: { ...a1, state: "finished", doing: null, ended: "2026-12-23T18:50:00Z" }, entries: [says("text", "The page draws.")], offset: 180 },
      ];
      vi.mocked(workspace.getPlaygroundAgent).mockImplementation(async () => answers.shift()!);
      const { router } = draw({}, "/p?view=subagents");
      await user.click(await screen.findByTestId("talk-agents-row-a1"));
      expect(router.state.location.search).toBe("?view=subagents&agent=conv-1%2Fa1");
      expect(await screen.findByTestId("talk-agents-one-asked")).toHaveTextContent("Draw the page of one job.");
      expect(screen.getByTestId("talk-agents-one-context")).toHaveTextContent("64.5K of 1M");
      expect(screen.getByTestId("talk-agents-one-tokens")).toHaveTextContent("1.2M tokens");
      const said = screen.getByRole("list", { name: "The subagent's conversation" });
      expect(said).toHaveTextContent("I'll start with the card.");
      expect(said).not.toHaveTextContent("Draw the page");
      await act(() => vi.advanceTimersByTimeAsync(3100));
      expect(said).toHaveTextContent(/I'll start with the card\..*The page draws\./);
      expect(screen.getByTestId("talk-agents-one-state")).toHaveTextContent("Finished");
      expect(vi.mocked(workspace.getPlaygroundAgent).mock.calls).toEqual([[5, "a1", "conv-1", 0], [5, "a1", "conv-1", 100]]);
      await act(() => vi.advanceTimersByTimeAsync(9000));
      expect(workspace.getPlaygroundAgent).toHaveBeenCalledTimes(2);  // it ended: nothing more to ask
      await user.click(screen.getByRole("button", { name: "All subagents" }));
      expect(await screen.findByRole("button", { name: "Sketch the job page" })).toHaveFocus();
    } finally {
      vi.useRealTimers();
    }
  });

  it("opens from a link, and says so when it can't", async () => {
    vi.mocked(workspace.getPlaygroundAgent).mockRejectedValue(new ApiError(404, "no"));
    draw({}, "/p?agent=conv-1/a9");
    expect(await screen.findByTestId("talk-agents-one-error")).toHaveTextContent("This subagent could not be opened.");
  });
});

describe("following", () => {
  it("polls while one works, with the event stream up too, never in a hidden tab, and stops once none does", async () => {
    installEventSource();
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      draw({}, "/p?view=subagents");
      await openEventStream();
      await list();
      vi.mocked(workspace.getPlaygroundAgents).mockClear();
      await act(() => vi.advanceTimersByTimeAsync(3100));
      expect(workspace.getPlaygroundAgents).toHaveBeenCalledTimes(1);
      act(() => setTabHidden(true));
      await act(() => vi.advanceTimersByTimeAsync(9000));
      expect(workspace.getPlaygroundAgents).toHaveBeenCalledTimes(1);
      agents = playgroundAgents([chatCaller([batch("60", [subagent("c1")], { run: 60 })])]);
      act(() => setTabHidden(false));
      const stream = await openEventStream();
      await act(() => vi.advanceTimersByTimeAsync(3100));
      vi.mocked(workspace.getPlaygroundAgents).mockClear();
      await act(() => vi.advanceTimersByTimeAsync(9000));
      expect(workspace.getPlaygroundAgents).not.toHaveBeenCalled();
      // One linked from a terminal is an event: read at once.
      act(() => stream.send(appEvent({ id: 9, type: "instance.agent_linked", subject_type: "Instance", subject_id: 5, project_slug: "cta" })));
      await waitFor(() => expect(workspace.getPlaygroundAgents).toHaveBeenCalledTimes(1));
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("the chat beside them", () => {
  it("says of a message how many subagents worked on it, and leads to them", async () => {
    const user = userEvent.setup();
    draw();
    await user.click(await screen.findByRole("button", { name: "2 subagents worked on this" }));
    expect(await screen.findByTestId("talk-agents-batch-60")).toHaveFocus();
    expect(screen.getByRole("tab", { name: "Subagents (5)" })).toHaveAttribute("aria-selected", "true");
  });

  it("holds a message back while a linked one works, and sends it anyway when told to", async () => {
    const user = userEvent.setup();
    vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(playgroundChat([chatTurn({})], { refusal: "a subagent is working in this worktree", can_go_on: true }));
    vi.mocked(workspace.sayToPlayground).mockResolvedValue(chatTurn({ id: 61 }));
    draw();
    const anyway = await screen.findByRole("button", { name: "Send anyway" });
    expect(anyway).toBeDisabled();  // nothing to send yet
    await user.type(screen.getByRole("textbox", { name: "Message" }), "Go on.");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    await user.click(anyway);
    expect(workspace.sayToPlayground).toHaveBeenCalledWith(5, "Go on.", { chat: 60, images: [], anyway: true });
  });
});

describe("kept", () => {
  it("opens on its subagents when only a lead worked there", async () => {
    agents = { ...agents, chats: 0, callers: [agents.callers[0]] };
    vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(playgroundChat([]));
    draw({ readOnly: true });
    expect(await screen.findByRole("region", { name: "lead-56" })).toBeInTheDocument();
  });

  it("reads in Hebrew", async () => {
    await i18n.changeLanguage("he");
    draw({}, "/p?view=subagents");
    expect(await screen.findByRole("tab", { name: "סוכני משנה (5)" })).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "שיחה 1" })).toHaveTextContent("שני סוכני משנה");
    expect(screen.getByTestId("talk-agents-row-a1")).toHaveTextContent("עובד");
  });
});
