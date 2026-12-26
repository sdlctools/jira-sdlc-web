import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";

import { ApiError } from "../../api/client";
import type { SetupRun } from "../../api/setup";
import type { ChatSummary, ChatTurn, PlaygroundChat as Chat } from "../../api/types";
import i18n from "../../i18n";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import { expectNoAxeViolations } from "../../test/axe";
import { chatSummary, chatTurn, playgroundChat } from "../../test/chats";
import { appEvent, installEventSource, openEventStream } from "../../test/eventSource";
import { PROFILES } from "../../test/profiles";

vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getPlaygroundChat: vi.fn(),
  sayToPlayground: vi.fn(),
}));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  getRunStream: vi.fn(),
  getRun: vi.fn(),
}));
vi.mock("../../api/profiles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/profiles")>()),
  getProfiles: vi.fn(),
}));
import * as profilesApi from "../../api/profiles";
import * as setupApi from "../../api/setup";
import * as workspace from "../../api/workspace";
import PlaygroundChat from "./PlaygroundChat";

const [, , OPUS, SONNET] = PROFILES;
const OPUS_MEDIUM = { ...OPUS, id: 11, name: "opus-medium", effort: "medium" as const };

/** The server's chats: each one's turns, the newest chat last; `more`: what else a line says of its chat. */
let chats: Map<number, ChatTurn[]>;
let more: Record<number, Partial<ChatSummary>>;
let rest: Partial<Chat>;

const on = (profile: typeof OPUS): Partial<ChatTurn> => ({ profile, model: profile.model, effort: profile.effort });
const answer = async (_id: number, asked: number | "latest"): Promise<Chat> => {
  const newest = [...chats.values()].toSorted((a, b) => b.at(-1)!.id - a.at(-1)!.id);
  const turns = asked === "latest" ? (newest[0] ?? []) : chats.get(asked);
  if (turns === undefined) throw new ApiError(404, "no such chat");
  const lines = newest.map((one) => chatSummary(one, more[one[0].chat]));
  const live = lines.find((line) => line.live !== null)?.live ?? null;
  return playgroundChat(turns, {
    chats: lines, live, refusal: live === null ? "" : `turn ${live} is running: wait for its reply, or stop it`,
    default_profile: { profile: OPUS, model: OPUS.model, effort: OPUS.effort }, ...rest,
  });
};
const fixed = (profile: typeof OPUS) => ({ profile, model: profile.model, effort: profile.effort });
/** A message sent: the turn it makes, ended at once, in the chat the server puts it in. */
const say: typeof workspace.sayToPlayground = async (_id, message, { chat, profile, subagents } = {}) => {
  const id = 1 + Math.max(0, ...[...chats.values()].flat().map((t) => t.id));
  const before = chat !== undefined && (more[chat]?.resumable ?? true) ? chats.get(chat)! : [];
  const ran = PROFILES.concat(OPUS_MEDIUM).find((p) => p.id === profile);
  const made = chatTurn({ ...before.at(-1), id, chat: before[0]?.chat ?? id, message, reply: `Reply ${id}`, ...(ran ? on(ran) : before.length > 0 ? {} : on(OPUS)) });
  const theirs = PROFILES.find((p) => p.id === subagents);
  if (subagents !== undefined) made.subagents = theirs === undefined ? null : fixed(theirs);
  chats.set(made.chat, [...before, made]);
  return made;
};

const draw = (props: Partial<Parameters<typeof PlaygroundChat>[0]> = {}) =>
  render(
    <MemoryRouter><AppThemeWithLang><PlaygroundChat slug="cta" instanceId={5} staff testId="chat" {...props} /></AppThemeWithLang></MemoryRouter>,
  );
const ready = async () => within(await screen.findByTestId("chat-header"));
const box = () => screen.getByRole("textbox", { name: "Message" });
const sent = () => vi.mocked(workspace.sayToPlayground).mock.calls.at(-1);
const openChat = async (user: ReturnType<typeof userEvent.setup>, id: number) => {
  await user.click(screen.getByTestId("chat-header-previous"));
  await user.click(await screen.findByTestId(`chat-header-chats-list-${id}`));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
};
const model = (header: ReturnType<typeof within>) => header.getByRole("combobox", { name: "Model" });

beforeEach(() => {
  vi.clearAllMocks();
  chats = new Map([
    [50, [chatTurn({ id: 50, chat: 50, message: "An earlier one.", session_id: "aaaa", ...on(SONNET) })]],
    [60, [
      chatTurn({ id: 60, chat: 60, message: "Move the tabs.", session_id: "bbbb", ...on(OPUS) }),
      chatTurn({ id: 61, chat: 60, message: "And blue.", session_id: "bbbb", revises: 60, cost_usd: 1.25, ...on(OPUS) }),
    ]],
  ]);
  more = { 60: { context: 64500, window: 1000000 } };
  rest = {};
  vi.mocked(workspace.getPlaygroundChat).mockImplementation(answer);
  vi.mocked(workspace.sayToPlayground).mockImplementation(say);
  vi.mocked(profilesApi.getProfiles).mockResolvedValue({ profiles: [...PROFILES, OPUS_MEDIUM] });
  const run = (id: number) => [...chats.values()].flat().find((t) => t.id === id) as SetupRun;
  vi.mocked(setupApi.getRunStream).mockImplementation(async (_slug, id) => ({ entries: [], offset: 0, status: run(id).status, run: run(id), asks: [] }));
  vi.mocked(setupApi.getRun).mockImplementation(async (id) => ({ report: "", prs: [], usage: {}, asks: [], ...run(id) }));
});

describe("a playground's chats (backlog 930)", () => {
  it("opens the latest, says how full it is, and goes on with it", async () => {
    const user = userEvent.setup();
    draw();
    const header = await ready();
    expect(screen.getByTestId("chat-turn-61-message")).toHaveTextContent("And blue.");
    expect(screen.queryByTestId("chat-turn-50")).toBeNull();  // one chat at a time
    expect(screen.queryByRole("combobox", { name: "Session" })).toBeNull();
    const meter = header.getByRole("meter", { name: "Context" });
    expect(meter).toHaveTextContent("64.5K of 1M");
    expect(meter).toHaveAttribute("title", "The conversation takes 64,500 of the 1,000,000 tokens the model can hold.");
    await user.type(box(), "Go on.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()).toEqual([5, "Go on.", { chat: 60, images: [] }]);
    expect(await screen.findByTestId("chat-turn-62-message")).toHaveTextContent("Go on.");
    expect(workspace.getPlaygroundChat).toHaveBeenLastCalledWith(5, 60);
    await expectNoAxeViolations(screen.getByTestId("chat"));
  });

  it("says little room is left before a message goes and sends it all the same; at its limit it takes none", async () => {
    const user = userEvent.setup();
    more = { 60: { context: 820_000, window: 1_000_000, limit: 900_000 } };
    const resume = (context: number, state: "little" | "none") => ({ session_id: "5e1d", turn: 61, turns: 2, context, window: 1_000_000, limit: 900_000, state });
    rest = { resume: resume(820_000, "little") };
    draw();
    const header = await ready();
    expect(header.getByRole("meter", { name: "Context" })).toHaveTextContent("820K of 900K");
    expect(header.getByRole("meter", { name: "Context" })).toHaveAttribute("data-tone", "warning");
    expect(screen.getByTestId("chat-room")).toHaveTextContent("this chat holds 820K of its 900K tokens, so your message has about 80K");
    await user.type(box(), "Go on.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()).toEqual([5, "Go on.", { chat: 60, images: [], little_room: true }]);
    await screen.findByTestId("chat-turn-62-message");
    // It filled up: that turn says so, never as a failure, and only a new chat takes a message.
    chats.set(60, chats.get(60)!.map((t) => (t.id === 62 ? { ...t, status: "failed" as const, outcome: "context_limit" as const, error: "reached its context limit", reply: "Left to do: the footer." } : t)));
    rest = { resume: resume(905_000, "none") };
    await user.type(box(), "And the footer.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByTestId("chat-turn-62-context-limit")).toHaveTextContent("This conversation is full. What is left to do is in its reply: go on in a new chat.");
    expect(screen.queryByTestId("chat-turn-62-error")).toBeNull();
    expect(screen.getByTestId("chat-room")).toHaveTextContent("takes no more messages");
    await user.type(box(), "More.");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    await user.click((await ready()).getByRole("button", { name: "New chat" }));
    expect(screen.queryByTestId("chat-room")).toBeNull();
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
  });

  it("opens a new chat that sends nothing, a press away from the one before, the draft kept", async () => {
    const user = userEvent.setup();
    draw();
    const header = await ready();
    await user.type(box(), "Something else.");
    await user.click(header.getByRole("button", { name: "New chat" }));
    expect(screen.getByTestId("chat-empty")).toHaveTextContent("A new chat. It starts with your first message");
    expect(header.queryByRole("meter")).toBeNull();
    expect(box()).toHaveFocus();
    expect(box()).toHaveValue("Something else.");
    expect(workspace.sayToPlayground).not.toHaveBeenCalled();
    await user.click(header.getByRole("button", { name: "Back to the chat" }));
    expect(await screen.findByTestId("chat-turn-61")).toBeInTheDocument();
    expect(box()).toHaveValue("Something else.");
    await user.click(header.getByRole("button", { name: "New chat" }));
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()).toEqual([5, "Something else.", { fresh: true, images: [] }]);
    expect(await screen.findByTestId("chat-turn-62-message")).toHaveTextContent("Something else.");
    expect(screen.queryByTestId("chat-turn-61")).toBeNull();
    expect(header.getByRole("button", { name: "New chat" })).toBeEnabled();  // started: no way back needed
    await user.type(box(), "More.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()).toEqual([5, "More.", { chat: 62, images: [] }]);
  });

  it("lists the chats, opens a previous one and writes to it", async () => {
    more[50] = { cost_usd: 0.3 };
    chats.set(40, [chatTurn({ id: 40, chat: 40, message: "", files: [1, 2].map((id) => ({ id, name: "a.png", type: "image/png", size: 1, url: "/x", missing: true })), cost_usd: null })]);
    const user = userEvent.setup();
    draw();
    const header = await ready();
    await user.click(header.getByRole("button", { name: "Previous chats (2)" }));
    const dialog = await screen.findByRole("dialog", { name: "This playground's chats" });
    const lines = within(dialog).getAllByRole("listitem");
    expect(lines).toHaveLength(3);
    expect(lines[0]).toHaveTextContent(/^Move the tabs\.Open now.*2 turnsOpus 5\.5, high64\.5K \/ 1M\$1\.25$/);
    expect(within(lines[0]).getByRole("button")).toHaveAttribute("aria-current", "true");
    expect(lines[1]).toHaveTextContent(/^An earlier one\..*1 turn.*\$0\.30$/);
    expect(lines[2]).toHaveTextContent(/^2 pictures, no words.*1 turn[^$]*$/);  // no cost measured: none shown
    await expectNoAxeViolations(dialog);
    await user.click(within(lines[1]).getByRole("button"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await screen.findByTestId("chat-turn-50-message")).toHaveTextContent("An earlier one.");
    await user.type(box(), "Back here.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()).toEqual([5, "Back here.", { chat: 50, images: [] }]);
    expect(await screen.findByTestId("chat-turn-62-message")).toHaveTextContent("Back here.");
  });

  it("stays in the open chat while another works, says so, and takes the person there", async () => {
    const onTurnEnded = vi.fn();
    installEventSource();
    const user = userEvent.setup();
    draw({ onTurnEnded });
    await ready();
    const stream = openEventStream();
    await user.type(box(), "Half a thought");
    const working = chatTurn({ id: 70, chat: 70, message: "From jsw.", status: "running", finished: null, reply: "", ...on(OPUS) });
    chats.set(70, [working]);
    stream.send(appEvent({ type: "run.queued", subject_type: "Run", subject_id: 70, project_slug: "cta", payload: { kind: "playground" } }));
    const notice = await screen.findByTestId("chat-other-working");
    expect(notice).toHaveTextContent("Another chat is working in this playground.");
    expect(screen.getByTestId("chat-turn-61")).toBeInTheDocument();
    expect(screen.queryByTestId("chat-turn-70")).toBeNull();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(screen.queryByText(/turn 70 is running/)).toBeNull();  // said once
    // It ends, unseen: the page around is told, as its commits are the playground's.
    chats.set(70, [{ ...working, status: "done", reply: "Done." }]);
    stream.send(appEvent({ type: "run.finished", subject_type: "Run", subject_id: 70, project_slug: "cta" }));
    await waitFor(() => expect(screen.queryByTestId("chat-other-working")).toBeNull());
    await waitFor(() => expect(onTurnEnded).toHaveBeenCalledTimes(1));  // told in an effect, after the drawing
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
    // Working again: a press opens it, what was being written with it.
    chats.set(70, [working]);
    stream.send(appEvent({ type: "run.started", subject_type: "Run", subject_id: 70, project_slug: "cta", payload: { kind: "playground" } }));
    await user.click(await screen.findByRole("button", { name: "Open that chat" }));
    expect(await screen.findByTestId("chat-turn-70-message")).toHaveTextContent("From jsw.");
    expect(screen.queryByTestId("chat-other-working")).toBeNull();
    expect(screen.getByText(/turn 70 is running/)).toBeInTheDocument();
    expect(box()).toHaveValue("Half a thought");
  });

  it("keeps what is typed while a message goes (backlog 936), and doesn't pull back who has moved on", async () => {
    let arrive = () => {};
    vi.mocked(workspace.sayToPlayground).mockImplementation((...args) => new Promise((resolve) => { arrive = () => resolve(say(...args)); }));
    const user = userEvent.setup();
    draw();
    await ready();
    await user.type(box(), "First.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await user.type(box(), " And then this");
    await openChat(user, 50);
    await act(async () => arrive());
    await waitFor(() => expect(box()).toHaveValue("And then this"));
    expect(screen.getByTestId("chat-turn-50")).toBeInTheDocument();
    expect(screen.queryByTestId("chat-turn-62")).toBeNull();
  });

  it("drops an answer about the chat that was open, when it comes after the next one's", async () => {
    const user = userEvent.setup();
    draw();
    await ready();
    let late = () => {};
    vi.mocked(workspace.getPlaygroundChat).mockImplementationOnce((...args) => new Promise((resolve) => { late = () => resolve(answer(...args)); }));
    await user.click(screen.getByRole("button", { name: "New chat" }));  // its read hangs
    await openChat(user, 50);
    await screen.findByTestId("chat-turn-50");
    await act(async () => late());
    expect(screen.getByTestId("chat-turn-50")).toBeInTheDocument();
  });

  it("says that a chat claude never answered in can't go on, and follows the message to the new one", async () => {
    more[60] = { resumable: false, session_id: null };
    const user = userEvent.setup();
    draw();
    await ready();
    expect(screen.getByTestId("chat-starts-new")).toHaveTextContent("the next message starts a new chat");
    await user.type(box(), "Again.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()?.[2]).toEqual({ chat: 60, images: [] });
    expect(await screen.findByTestId("chat-turn-62-message")).toHaveTextContent("Again.");
    expect(screen.queryByTestId("chat-turn-60")).toBeNull();
  });

  it("hints at a first message, not at going on, while no session was made (backlog 414)", async () => {
    chats = new Map();
    draw();
    await ready();
    expect(box()).toHaveAttribute("placeholder", "What to try first.");
  });

  it("hints so too in a chat claude never answered in", async () => {
    chats = new Map([[50, [chatTurn({ id: 50, chat: 50, status: "failed", session_id: "", reply: "" })]]]);
    more = { 50: { resumable: false, session_id: null } };
    draw();
    await ready();
    expect(box()).toHaveAttribute("placeholder", "What to try first.");
  });

  it("is read alone when it is kept: the previous chats, neither New chat nor the model's choice", async () => {
    const user = userEvent.setup();
    draw({ readOnly: true });
    const header = await ready();
    expect(header.queryByRole("button", { name: "New chat" })).toBeNull();
    expect(header.queryByRole("combobox")).toBeNull();
    expect(header.getByTestId("chat-header-model")).toHaveTextContent("Opus 5.5, high");
    await openChat(user, 50);
    expect(await screen.findByTestId("chat-turn-50")).toBeInTheDocument();
    expect(header.getByTestId("chat-header-model")).toHaveTextContent("Sonnet 5.5, high");
    expect(screen.queryByTestId("chat-composer")).toBeNull();
  });

  it("lets who isn't signed in read the chats, and nothing more", async () => {
    draw({ staff: false });
    const header = await ready();
    expect(header.getByRole("button", { name: "New chat" })).toBeDisabled();
    expect(model(header)).toHaveAttribute("aria-disabled", "true");
    expect(header.getByRole("button", { name: "Previous chats (1)" })).toBeEnabled();
    expect(box()).toBeDisabled();
  });
});

describe("a chat's model (backlog 934)", () => {
  it("changes from the next message on, the cost of another model said first", async () => {
    const user = userEvent.setup();
    draw();
    const header = await ready();
    await waitFor(() => expect(model(header)).toHaveTextContent("Opus 5.5, high · opus-high"));
    await user.click(model(header));
    expect((await screen.findAllByRole("option")).map((o) => o.textContent)).toEqual([
      "Fable 5.2, high · fable-high", "Fable 5.2, medium · fable-medium", "Opus 5.5, high · opus-high", "Sonnet 5.5, high · sonnet-high", "Opus 5.5, medium · opus-medium",
    ]);  // never the retired one
    await user.click(screen.getByRole("option", { name: /opus-medium/ }));
    expect(header.getByRole("status")).toBeEmptyDOMElement();  // the same model, less effort
    await user.click(model(header));
    await user.click(await screen.findByRole("option", { name: /sonnet-high/ }));
    expect(header.getByRole("status")).toHaveTextContent("The first message on another model costs more");
    // Another chat's model is its own.
    await user.click(header.getByRole("button", { name: "New chat" }));
    expect(model(header)).toHaveTextContent("opus-high");
    expect(header.getByRole("status")).toBeEmptyDOMElement();
    await user.click(header.getByRole("button", { name: "Back to the chat" }));
    expect(model(header)).toHaveTextContent("sonnet-high");
    await user.type(await screen.findByRole("textbox", { name: "Message" }), "Go on.");
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()?.[2]).toEqual({ chat: 60, profile: SONNET.id, images: [] });
    expect(await screen.findByTestId("chat-turn-62-model")).toHaveTextContent("Sonnet 5.5, high");
    // Now it is what the chat runs on: nothing to send or to warn of.
    await waitFor(() => expect(header.getByRole("status")).toBeEmptyDOMElement());
    expect(model(header)).toHaveTextContent("sonnet-high");
    await user.type(box(), "More.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()?.[2]).toEqual({ chat: 60, images: [] });
  });

  it("starts a new chat on the one picked for it", async () => {
    const user = userEvent.setup();
    draw();
    const header = await ready();
    await user.click(header.getByRole("button", { name: "New chat" }));
    await user.click(model(header));
    await user.click(await screen.findByRole("option", { name: /sonnet-high/ }));
    expect(header.getByRole("status")).toBeEmptyDOMElement();  // nothing to read again
    await user.type(box(), "Hi.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()?.[2]).toEqual({ fresh: true, profile: SONNET.id, images: [] });
  });

  it("goes on with what it runs on when no profile is that now", async () => {
    const old = { ...OPUS, id: 9, name: "haiku-old", model: "claude-haiku-4-5", effort: "" as const, retired: true };
    chats.set(60, [chatTurn({ ...on(old) })]);
    const user = userEvent.setup();
    draw();
    const header = await ready();
    await waitFor(() => expect(model(header)).toHaveTextContent("Haiku 4.5 · haiku-old"));
    await user.click(model(header));
    await user.click(await screen.findByRole("option", { name: /sonnet-high/ }));
    await user.click(model(header));
    await user.click(await screen.findByRole("option", { name: /haiku-old/ }));
    await user.type(box(), "Go on.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()?.[2]).toEqual({ chat: 60, images: [] });
  });
});

describe("the model of a chat's subagents", () => {
  const theirs = (header: ReturnType<typeof within>) => header.getByRole("combobox", { name: "Subagents" });

  it("is the chat's until a profile is fixed for them, from the next message on, and the chat keeps it", async () => {
    const user = userEvent.setup();
    draw();
    const header = await ready();
    await waitFor(() => expect(model(header)).toHaveTextContent("opus-high"));
    expect(theirs(header)).toHaveTextContent(/^Same as the chat$/);
    expect(screen.queryByTestId("chat-turn-61-subagents-model")).toBeNull();
    await user.click(theirs(header));
    expect((await screen.findAllByRole("option")).map((o) => o.textContent)).toEqual([
      "Same as the chat", "Fable 5.2, high · fable-high", "Fable 5.2, medium · fable-medium", "Opus 5.5, high · opus-high", "Sonnet 5.5, high · sonnet-high", "Opus 5.5, medium · opus-medium",
    ]);
    await user.click(screen.getByRole("option", { name: /sonnet-high/ }));
    expect(header.getByRole("status")).toBeEmptyDOMElement();  // the chat's own model reads nothing again
    expect(model(header)).toHaveTextContent("opus-high");
    // Another chat's are its own.
    await user.click(header.getByRole("button", { name: "New chat" }));
    expect(theirs(header)).toHaveTextContent("Same as the chat");
    await user.click(header.getByRole("button", { name: "Back to the chat" }));
    await user.type(await screen.findByRole("textbox", { name: "Message" }), "Go on.");
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()?.[2]).toEqual({ chat: 60, subagents: SONNET.id, images: [] });
    expect(await screen.findByTestId("chat-turn-62-subagents-model")).toHaveTextContent("Subagents: Sonnet 5.5, high");
    expect(screen.getByTestId("chat-turn-62-model")).toHaveTextContent("Opus 5.5, high");
    // Now the chat's own: nothing to send, until it is the chat's model again.
    await user.type(box(), "More.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()?.[2]).toEqual({ chat: 60, images: [] });
    await screen.findByTestId("chat-turn-63");
    expect(theirs(header)).toHaveTextContent("sonnet-high");
    await expectNoAxeViolations(screen.getByTestId("chat"));
    await user.click(theirs(header));
    await user.click(await screen.findByRole("option", { name: "Same as the chat" }));
    await user.type(box(), "As you are.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()?.[2]).toEqual({ chat: 60, subagents: "same", images: [] });
    await screen.findByTestId("chat-turn-64");
    expect(screen.queryByTestId("chat-turn-64-subagents-model")).toBeNull();
    expect(theirs(header)).toHaveTextContent("Same as the chat");
  });

  it("starts a new chat with both picked, and picking what is already so sends nothing", async () => {
    const user = userEvent.setup();
    draw();
    const header = await ready();
    await user.click(header.getByRole("button", { name: "New chat" }));
    await user.click(model(header));
    await user.click(await screen.findByRole("option", { name: /fable-high/ }));
    await user.click(theirs(header));
    await user.click(await screen.findByRole("option", { name: /opus-high/ }));
    await user.type(box(), "Hi.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()?.[2]).toEqual({ fresh: true, profile: 4, subagents: OPUS.id, images: [] });
    await screen.findByTestId("chat-turn-62");
    await user.click(theirs(header));
    await user.click(await screen.findByRole("option", { name: /sonnet-high/ }));
    await user.click(theirs(header));
    await user.click(await screen.findByRole("option", { name: /opus-high/ }));
    await user.type(box(), "Go on.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()?.[2]).toEqual({ chat: 62, images: [] });
  });

  it("goes on with one no profile is now, and is read where the chat is kept", async () => {
    const old = { ...OPUS, id: 9, name: "haiku-old", model: "claude-haiku-4-5", effort: "" as const, retired: true };
    chats.set(60, [chatTurn({ ...on(OPUS), subagents: fixed(old) })]);
    const user = userEvent.setup();
    const { unmount } = draw();
    const header = await ready();
    expect(theirs(header)).toHaveTextContent("Haiku 4.5 · haiku-old");
    await user.click(theirs(header));
    await user.click(await screen.findByRole("option", { name: "Same as the chat" }));
    await user.click(theirs(header));
    await user.click(await screen.findByRole("option", { name: /haiku-old/ }));
    await user.type(box(), "Go on.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(sent()?.[2]).toEqual({ chat: 60, images: [] });
    unmount();
    draw({ readOnly: true });
    expect((await ready()).getByTestId("chat-header-subagents")).toHaveTextContent("Subagents: Haiku 4.5");
  });
});

it("speaks Hebrew, its figures left to right", async () => {
  await i18n.changeLanguage("he");
  const user = userEvent.setup();
  draw();
  const header = await ready();
  expect(header.getByRole("button", { name: "שיחה חדשה" })).toBeEnabled();
  await waitFor(() => expect(within(header.getByRole("combobox", { name: "מודל" })).getByText(/Opus 5\.5, high/)).toHaveAttribute("dir", "ltr"));
  await user.click(header.getByRole("button", { name: "שיחות קודמות (1)" }));
  const dialog = await screen.findByRole("dialog", { name: "השיחות של מגרש המשחקים הזה" });
  expect(dialog.closest("[dir]")).toHaveAttribute("dir", "rtl");
  await expectNoAxeViolations(dialog);
});
