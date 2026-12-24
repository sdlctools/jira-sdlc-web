import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import type { Instance } from "../../api/types";
import i18n from "../../i18n";
import { EXTENSION_ORIGIN, withPage } from "../../lib/extension";
import { expectNoAxeViolations, PAGE_STRUCTURE_RULES } from "../../test/axe";
import { chatSummary, chatTurn, playgroundChat } from "../../test/chats";
import { PROFILES } from "../../test/profiles";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getInstance: vi.fn(),
  getPlaygroundChat: vi.fn(),
  sayToPlayground: vi.fn(),
}));
vi.mock("../../api/profiles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/profiles")>()),
  getProfiles: vi.fn(async () => ({ profiles: PROFILES })),
}));
import * as authApi from "../../api/auth";
import * as workspace from "../../api/workspace";

const SESSION = { authenticated: true, username: "s", is_staff: true, instance: null, station: "pc1", main_url: "" };
const ANONYMOUS = { ...SESSION, authenticated: false, username: "", is_staff: false };
const ROW = {
  id: 5, kind: "playground", playground: { name: "tab-layout", made: true }, branch: "playground/tab-layout", issue_key: "", state: "running",
  last_op: null, urls: {}, retired_at: null,
} as unknown as Instance;
const CHAT = playgroundChat([]);
const PATH = "/projects/cta/playgrounds/5/chat";
const ADDRESS = "http://127.0.0.1:20014/games";
const ELEMENT = {
  selector: "#save", inside: "", tag: "button", role: "button", name: "", text: "Save it", classes: [], components: [], width: 120, height: 36, address: ADDRESS,
};

/** The extension's panel around the page: what is posted to it, and what it says. */
const inPanel = () => {
  const parent = { postMessage: vi.fn() };
  vi.spyOn(window, "parent", "get").mockReturnValue(parent as unknown as Window);
  const say = (data: unknown, from: { origin?: string; source?: unknown } = {}) =>
    act(() => { window.dispatchEvent(new MessageEvent("message", { data, origin: from.origin ?? EXTENSION_ORIGIN, source: (from.source ?? parent) as Window })); });
  return { parent, say };
};
const open = async () => {
  const view = renderApp(PATH);
  await screen.findByTestId("playground-panel-chat");
  return view;
};

beforeEach(() => {
  vi.mocked(authApi.getSession).mockReset().mockResolvedValue(SESSION);
  vi.mocked(workspace.getInstance).mockReset().mockResolvedValue(ROW);
  vi.mocked(workspace.getPlaygroundChat).mockReset().mockResolvedValue(CHAT);
  vi.mocked(workspace.sayToPlayground).mockReset().mockResolvedValue(chatTurn({ chat: 60 }));
  Object.assign(URL, { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() });
});

describe("a playground's chat alone (backlog 918)", () => {
  it("is the chat with no shell, and in a tab of its own nothing of the extension's", async () => {
    await open();
    expect(screen.queryByTestId("layout-header")).toBeNull();
    expect(screen.getByRole("heading", { level: 1, name: "tab-layout" })).toBeVisible();
    await waitFor(() => expect(document.title).toMatch(/^tab-layout — /));
    expect(screen.queryByRole("button", { name: "Pick element" })).toBeNull();
    await userEvent.type(screen.getByRole("textbox", { name: "Message" }), "as written");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(workspace.sayToPlayground).toHaveBeenCalledWith(5, "as written", { fresh: true, images: [] });
  });

  it("sends the page's address and the picked element after the words, then keeps the address alone", async () => {
    const { parent, say } = inPanel();
    await open();
    expect(parent.postMessage).toHaveBeenCalledWith({ type: "jsw:ready", language: "en" }, EXTENSION_ORIGIN);
    say({ type: "jsw:address", address: ADDRESS });
    await userEvent.click(await screen.findByRole("button", { name: "Pick element" }));
    expect(parent.postMessage).toHaveBeenLastCalledWith({ type: "jsw:pick" }, EXTENSION_ORIGIN);
    say({ type: "jsw:element", element: ELEMENT });
    expect(screen.getByTestId("playground-panel-chat-page-address")).toHaveTextContent("127.0.0.1:20014/games");
    const tile = within(screen.getByRole("list", { name: "Attached to the message" })).getByRole("img", { name: "Picked element: button · “Save it” · #save" });
    expect(tile).toHaveTextContent("buttonSave it#save");
    await expectNoAxeViolations(document.documentElement, { enable: PAGE_STRUCTURE_RULES });
    await userEvent.type(screen.getByRole("textbox", { name: "Message" }), "make this smaller");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    const sent = vi.mocked(workspace.sayToPlayground).mock.calls[0][1];
    expect(sent).toMatch(/^make this smaller\n\n/);
    expect(sent).toContain(`page: ${ADDRESS}\nelement: #save\n`);
    await waitFor(() => expect(screen.queryByTestId("playground-panel-chat-page-element")).toBeNull());
    expect(screen.getByTestId("playground-panel-chat-page-address")).toBeVisible();
  });

  it("shows a sent message's address and element as the composer did, not as text (backlog 938)", async () => {
    const message = withPage("make this smaller", { address: ADDRESS, element: ELEMENT });
    vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(playgroundChat([chatTurn({ id: 60, chat: 60, message })]));
    await open();
    const sent = within(await screen.findByTestId("playground-panel-chat-turn-60-message"));
    expect(sent.getByText("make this smaller")).toBeInTheDocument();
    expect(sent.getByRole("img", { name: "Picked element: button · “Save it” · #save" })).toHaveTextContent("buttonSave it#save");
    expect(sent.getByTitle(ADDRESS)).toHaveTextContent("127.0.0.1:20014/games");
    expect(sent.queryByText(/added by the browser extension/)).toBeNull();
  });

  it("leaves out what is removed, the address until the message is sent", async () => {
    const { say } = inPanel();
    await open();
    say({ type: "jsw:address", address: ADDRESS });
    say({ type: "jsw:element", element: ELEMENT });
    await userEvent.click(screen.getByRole("button", { name: "Don't send the picked element" }));
    await userEvent.click(screen.getByRole("button", { name: "Don't send the page's address" }));
    expect(screen.getByRole("textbox", { name: "Message" })).toHaveFocus();
    say({ type: "jsw:address", address: `${ADDRESS}/2` });
    expect(screen.queryByTestId("playground-panel-chat-page-address")).toBeNull();
    await userEvent.type(screen.getByRole("textbox", { name: "Message" }), "only this");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(workspace.sayToPlayground).toHaveBeenCalledWith(5, "only this", { fresh: true, images: [] });
    expect(await screen.findByTestId("playground-panel-chat-page-address")).toHaveTextContent("games/2");
  });

  it("keeps for the next message what is picked, or left out, while one is being sent", async () => {
    let arrive = () => {};
    vi.mocked(workspace.sayToPlayground).mockReturnValue(new Promise((resolve) => { arrive = () => resolve(chatTurn({ chat: 60 })); }));
    const { say } = inPanel();
    await open();
    say({ type: "jsw:address", address: ADDRESS });
    say({ type: "jsw:element", element: ELEMENT });
    await userEvent.type(screen.getByRole("textbox", { name: "Message" }), "first");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    say({ type: "jsw:element", element: { ...ELEMENT, selector: "#other", text: "Other" } });
    await userEvent.click(screen.getByRole("button", { name: "Don't send the page's address" }));
    await act(async () => arrive());
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue(""));
    expect(screen.getByTestId("playground-panel-chat-page-element")).toHaveTextContent("Other");
    expect(screen.queryByTestId("playground-panel-chat-page-address")).toBeNull();
    expect(vi.mocked(workspace.sayToPlayground).mock.calls[0][1]).toContain("element: #save\n");
  });

  it("takes a picture of the page as any picture, and keeps everything when the send is refused", async () => {
    vi.mocked(workspace.sayToPlayground).mockRejectedValue(new ApiError(409, "x", { error: "turn 7 is running" }));
    const { say } = inPanel();
    await open();
    say({ type: "jsw:element", element: ELEMENT });
    say({ type: "jsw:picture", picture: new Blob(["png"], { type: "image/png" }) });
    expect(await screen.findByRole("img", { name: "Picture 1: page-1.png" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByTestId("playground-panel-chat-refused")).toHaveTextContent("turn 7 is running");
    expect(vi.mocked(workspace.sayToPlayground).mock.calls[0][2]?.images?.map((file) => file.name)).toEqual(["page-1.png"]);
    expect(screen.getByRole("img", { name: "Picture 1: page-1.png" })).toBeInTheDocument();
    expect(screen.getByTestId("playground-panel-chat-page-element")).toBeInTheDocument();
  });

  it("shows the element as a tile before the pictures, and moves the focus on as each is removed", async () => {
    const { say } = inPanel();
    await open();
    say({ type: "jsw:address", address: ADDRESS });
    say({ type: "jsw:picture", picture: new Blob(["png"], { type: "image/png" }) });
    say({ type: "jsw:element", element: { ...ELEMENT, components: ["App (/src/App.tsx)", "Toolbar (/src/Toolbar.tsx)"] } });
    const list = screen.getByRole("list", { name: "Attached to the message" });
    const [element, picture] = within(list).getAllByRole("img");
    expect(element).toHaveTextContent("buttonSave itToolbar");
    expect(element).toHaveAttribute("title", "Picked element: button · “Save it” · Toolbar (/src/Toolbar.tsx) · #save");
    expect(picture).toHaveAccessibleName("Picture 1: page-1.png");
    await userEvent.click(screen.getByRole("button", { name: "Don't send the picked element" }));
    const removePicture = screen.getByRole("button", { name: "Remove picture 1: page-1.png" });
    expect(removePicture).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(screen.getByRole("textbox", { name: "Message" })).toHaveFocus();
    expect(screen.queryByRole("list", { name: /Attached|Pictures to send/ })).toBeNull();
  });

  it("has the chat's header in the panel too: the model, the context, a new chat and the previous ones", async () => {
    const old = chatSummary([chatTurn({ id: 50, chat: 50, message: "An earlier one." })]);
    const turns = [chatTurn({ model: "claude-opus-5-5", effort: "high", profile: PROFILES[2] })];
    const here = chatSummary(turns, { context: 64500, window: 1000000 });
    vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(playgroundChat(turns, { chats: [here, old] }));
    inPanel();
    await open();
    const header = screen.getByTestId("playground-panel-chat-header");
    await waitFor(() => expect(within(header).getByRole("combobox", { name: "Model" })).toHaveTextContent("Opus 5.5, high · opus-high"));
    expect(within(header).getByRole("meter", { name: "Context" })).toHaveTextContent("64.5K of 1M");
    expect(within(header).getByRole("button", { name: "New chat" })).toBeEnabled();
    expect(within(header).getByRole("button", { name: "Previous chats (1)" })).toBeEnabled();
    await expectNoAxeViolations(document.documentElement, { enable: PAGE_STRUCTURE_RULES });
  });

  it("says what is being chosen, cancels it with Esc, and says what Chrome wants first", async () => {
    const { parent, say } = inPanel();
    await open();
    say({ type: "jsw:mode", mode: "pick" });
    expect(screen.getByTestId("playground-panel-chat-page-actions-choosing")).toHaveTextContent("Click the element you mean");
    expect(screen.getByRole("button", { name: "Screenshot" })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    expect(parent.postMessage).toHaveBeenLastCalledWith({ type: "jsw:cancel" }, EXTENSION_ORIGIN);
    say({ type: "jsw:mode", mode: null });
    say({ type: "jsw:problem", why: "leave", shortcut: "Alt+Shift+J" });
    expect(screen.getByTestId("playground-panel-chat-page-actions-problem")).toHaveTextContent("press Alt+Shift+J");
  });

  it("sends the choice's keys on to the page, but for those pressed where they mean something", async () => {
    const { parent, say } = inPanel();
    await open();
    const keys = () => parent.postMessage.mock.calls.map(([message]) => message).filter(({ type }) => type === "jsw:key").map(({ key }) => key);
    await userEvent.keyboard("{Enter}{ArrowDown}");
    expect(keys()).toEqual([]);
    say({ type: "jsw:mode", mode: "pick" });
    await userEvent.keyboard("{ArrowDown}{ArrowLeft}x{Shift>}{ArrowUp}{/Shift}{Enter}");
    expect(keys()).toEqual(["ArrowDown", "ArrowLeft", "Enter"]);
    act(() => { document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", repeat: true, bubbles: true })); });
    expect(keys()).toHaveLength(3);
    const message = screen.getByRole("textbox", { name: "Message" });
    await userEvent.type(message, "a{Enter}b{ArrowUp}{ArrowDown}");
    expect(message).toHaveValue("a\nb");
    expect(keys()).toHaveLength(3);
    screen.getByRole("button", { name: "Cancel" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(keys()).toHaveLength(3);
    expect(parent.postMessage).toHaveBeenLastCalledWith({ type: "jsw:cancel" }, EXTENSION_ORIGIN);
    say({ type: "jsw:mode", mode: null });
    act(() => (document.activeElement as HTMLElement).blur());
    await userEvent.keyboard("{Enter}");
    expect(keys()).toHaveLength(3);
  });

  it("hears the extension alone", async () => {
    const { say } = inPanel();
    await open();
    const forged = { type: "jsw:address", address: "http://evil/" };
    say(forged, { origin: "http://127.0.0.1:20014" });
    say(forged, { origin: "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" });
    say(forged, { source: window });
    expect(screen.queryByTestId("playground-panel-chat-page-address")).toBeNull();
    expect(screen.queryByRole("button", { name: "Pick element" })).toBeNull();
  });

  it("says to sign in, opens it in a tab, and sees it on coming back", async () => {
    vi.mocked(authApi.getSession).mockResolvedValue(ANONYMOUS);
    const { say } = inPanel();
    const opened = vi.spyOn(window, "open").mockReturnValue(null);
    const { router } = await open();
    say({ type: "jsw:address", address: ADDRESS });
    expect(await screen.findByTestId("playground-panel-signed-out")).toHaveTextContent("You aren't signed in here");
    expect(screen.getByRole("button", { name: "Pick element" })).toBeDisabled();
    await userEvent.click(screen.getByRole("link", { name: "Sign in" }));
    expect(opened).toHaveBeenCalledWith(expect.stringContaining("/login?next="), "_blank", "noopener");
    expect(router.state.location.pathname).toBe(PATH);
    vi.mocked(authApi.getSession).mockResolvedValue(SESSION);
    act(() => { window.dispatchEvent(new Event("focus")); });
    await waitFor(() => expect(screen.queryByTestId("playground-panel-signed-out")).toBeNull());
  });

  it("says what became of a playground that takes no more messages, or isn't there", async () => {
    vi.mocked(workspace.getInstance).mockResolvedValue({ ...ROW, kind: "issue", issue_key: "CTA-9" } as Instance);
    const converted = await open();
    expect(screen.getByTestId("playground-panel-converted")).toHaveTextContent("became an issue");
    expect(screen.getByRole("link", { name: "CTA-9" })).toBeInTheDocument();
    expect(screen.queryByTestId("playground-panel-chat-composer")).toBeNull();
    converted.unmount();
    vi.mocked(workspace.getInstance).mockResolvedValue({ ...ROW, state: "wiped", retired_at: "2026-12-22T10:00:00Z" } as Instance);
    const kept = await open();
    expect(screen.getByTestId("playground-panel-kept")).toBeInTheDocument();
    expect(screen.queryByTestId("playground-panel-chat-composer")).toBeNull();
    kept.unmount();
    vi.mocked(workspace.getInstance).mockRejectedValue(new ApiError(404, "no"));
    renderApp(PATH);
    expect(await screen.findByTestId("playground-panel-error")).toHaveTextContent("isn't here any more");
  });

  it("speaks Hebrew", async () => {
    await i18n.changeLanguage("he");
    const { parent, say } = inPanel();
    await open();
    say({ type: "jsw:address", address: ADDRESS });
    expect(parent.postMessage).toHaveBeenCalledWith({ type: "jsw:ready", language: "he" }, EXTENSION_ORIGIN);
    expect(screen.getByRole("button", { name: "בחירת רכיב" })).toBeInTheDocument();
    await expectNoAxeViolations(document.documentElement, { enable: PAGE_STRUCTURE_RULES });
  });
});
