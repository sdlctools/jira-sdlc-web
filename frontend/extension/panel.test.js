import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { act, renderHook } from "@testing-library/react";

import { EXTENSION_ORIGIN } from "../src/lib/extension.ts";
import { usePageTools } from "../src/views/projects/usePageTools.ts";
import { cancelChoice, chooseArea, componentNames, hideButton, pickElement, pressKey } from "./inpage.js";

/*
  The panel and the service worker as Chrome loads them, each a fresh module on a stand-in for `chrome`. A port has
  Chrome's rules that matter here: `postMessage` on a disconnected one throws, and only the other end hears a disconnect.
*/
const APP = "http://127.0.0.1:8790/";
const TAB = 7;
const PICKED = { selector: "#save", tag: "button" };

const event = () => {
  const heard = [];
  return { addListener: (listener) => heard.push(listener), fire: (...args) => { for (const listener of heard) listener(...args); } };
};

function portPair(name) {
  const end = () => ({ name, sender: { id: "ours" }, onMessage: event(), onDisconnect: event() });
  const [panel, worker] = [end(), end()];
  let open = true;
  const said = [];
  const join = (from, to) => {
    from.postMessage = (message) => {
      if (!open) throw new Error("Attempting to use a disconnected port object");
      said.push(message);
      to.onMessage.fire(message);
    };
    from.disconnect = () => {
      if (open) to.onDisconnect.fire(to);
      open = false;
    };
  };
  join(panel, worker);
  join(worker, panel);
  return { panel, worker, said };
}

let ports;
let scripts;  // what is run in the tab's page, by function: its answer
let ran;

beforeEach(() => {
  ports = [];
  ran = [];
  scripts = new Map();
  const onConnect = event();
  const record = { app: APP, playground: { id: 3, slug: "shop", name: "tabs" } };
  vi.stubGlobal("chrome", {
    runtime: {
      id: "ours", onConnect, onInstalled: event(), onStartup: event(), onMessage: event(),
      connect: ({ name }) => {
        const pair = portPair(name);
        ports.push(pair);
        onConnect.fire(pair.worker);
        return pair.panel;
      },
    },
    scripting: {
      executeScript: async ({ func, args }) => {
        ran.push(func.name);
        return [{ result: await scripts.get(func.name)?.(...args) }];
      },
    },
    storage: {
      local: { get: async () => ({ language: "en" }), set: async () => {}, onChanged: event() },
      session: { get: async () => ({ [`tab:${TAB}`]: record }), onChanged: event() },
    },
    tabs: { get: async () => ({ id: TAB, url: "http://127.0.0.1:20014/", active: true }), captureVisibleTab: vi.fn(), onUpdated: event(), onActivated: event(), onRemoved: event() },
    action: { onClicked: event(), disable: async () => {} },
    commands: { getAll: async () => [{ name: "_execute_action", shortcut: "Alt+Shift+J" }] },
  });
  vi.stubGlobal("fetch", async () => ({ ok: true }));
  vi.resetModules();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
  window.history.replaceState(null, "", "/");
});

/** The panel with its chat ready; what it tells the chat, and the chat's way to ask. */
async function openPanel() {
  window.history.replaceState(null, "", `/?tab=${TAB}`);
  document.body.innerHTML = '<main id="notice"><p id="words"></p><p id="actions"><button id="retry"></button><button id="settings"></button></p></main>';
  const add = vi.spyOn(window, "addEventListener");
  await import("./panel.js");
  const hear = add.mock.calls.find(([type]) => type === "message")[1];
  add.mockRestore();
  await vi.waitFor(() => expect(document.querySelector("iframe")).not.toBeNull());
  const chat = document.querySelector("iframe").contentWindow;
  const told = [];
  vi.spyOn(chat, "postMessage").mockImplementation((message) => { if (message.type !== "jsw:address") told.push(message); });
  // Heard directly, not through `window`: the panel of an earlier test still listens there.
  const say = (type, over = {}) => hear({ source: chat, origin: new URL(APP).origin, data: { type }, ...over });
  say("jsw:ready");
  return { told, say, chat, hear };
}

/** A pick the test ends when it likes. */
function slowPick() {
  let end;
  scripts.set(pickElement.name, () => new Promise((resolve) => { end = resolve; }));
  scripts.set(componentNames.name, () => []);
  return { started: () => vi.waitFor(() => expect(end).toBeDefined()), finish: (picked) => end(picked) };
}
const modes = (told) => told.filter(({ type }) => type === "jsw:mode").map(({ mode }) => mode);

describe("a choice in the page, from the panel", () => {
  it("ends in the chat too when the service worker was stopped meanwhile", async () => {
    const { told, say } = await openPanel();
    const pick = slowPick();
    say("jsw:pick");
    await pick.started();
    ports[0].worker.disconnect();
    pick.finish(PICKED);
    await vi.waitFor(() => expect(modes(told)).toEqual(["pick", null]));
    expect(told.map(({ type }) => type)).toEqual(["jsw:mode", "jsw:element", "jsw:mode"]);
  });

  it("keeps the worker running while it lasts, and connects again to one that was stopped", async () => {
    const { told, say } = await openPanel();
    const pick = slowPick();
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    say("jsw:pick");
    await pick.started();
    vi.advanceTimersByTime(25000);
    expect(ports[0].said).toEqual(["still"]);
    ports[0].worker.disconnect();
    vi.advanceTimersByTime(40000);
    expect(ports).toHaveLength(2);
    expect(ports[1].said).toEqual(["still"]);
    pick.finish(null);
    await vi.waitFor(() => expect(modes(told)).toEqual(["pick", null]));
    vi.advanceTimersByTime(60000);
    expect(ports).toHaveLength(2);
    expect(ports[1].said).toEqual(["still", "over"]);
  });

  it("is asked for by the chat in the frame alone", async () => {
    const { told, say } = await openPanel();
    slowPick();
    say("jsw:pick", { origin: "http://127.0.0.1:20014" });
    say("jsw:pick", { source: window });
    expect(ports).toHaveLength(0);
    expect(told).toEqual([]);
    say("jsw:pick");
    expect(ports).toHaveLength(1);
  });
});

describe("a second choice, begun during the first", () => {
  it("ends the first before the capture, and is the one whose end the chat hears", async () => {
    const { told, say } = await openPanel();
    const pick = slowPick();
    let endArea;
    scripts.set(chooseArea.name, () => new Promise((resolve) => { endArea = resolve; }));
    const { captureVisibleTab } = chrome.tabs;
    captureVisibleTab.mockRejectedValueOnce(new Error("activeTab")).mockImplementationOnce(async () => { ran.push("capture"); return "data:,"; });
    say("jsw:take-picture");
    await vi.waitFor(() => expect(modes(told)).toEqual(["picture", null]));
    expect(told).toContainEqual({ type: "jsw:problem", why: "leave", shortcut: "Alt+Shift+J" });

    say("jsw:pick");
    await pick.started();
    scripts.set(cancelChoice.name, () => pick.finish(null));
    ran = [];
    chrome.action.onClicked.fire({ id: TAB });
    await vi.waitFor(() => expect(endArea).toBeDefined());
    expect(ran).toEqual([cancelChoice.name, hideButton.name, "capture", hideButton.name, chooseArea.name]);
    expect(modes(told)).toEqual(["picture", null, "pick", "picture"]);
    endArea(null);
    await vi.waitFor(() => expect(modes(told)).toEqual(["picture", null, "pick", "picture", null]));
  });
});

/*
  The whole way of a key: the app's hook in the frame, the panel, and `inpage.js`'s own functions in the page. One jsdom
  window plays all three, so the page's listener hears the key too; but it isn't a person's there (`isTrusted`), and is
  ignored: what ends the choice came through the panel.
*/
describe("a key pressed in the chat, for the choice in the page", () => {
  const press = (key, target = document.body) => act(async () => { target.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true })); });
  const overlay = () => document.querySelector("html > div[style*='crosshair']");

  async function openAll() {
    globalThis.CSS ??= {};
    CSS.escape ??= (text) => text;
    for (const func of [pickElement, chooseArea, cancelChoice, pressKey]) scripts.set(func.name, func);
    scripts.set(componentNames.name, () => []);
    const { chat, hear } = await openPanel();
    const parent = { postMessage: (data) => hear({ source: chat, origin: new URL(APP).origin, data }) };
    vi.spyOn(window, "parent", "get").mockReturnValue(parent);
    chat.postMessage.mockImplementation((data) => act(() => { window.dispatchEvent(new MessageEvent("message", { data, origin: EXTENSION_ORIGIN, source: parent })); }));
    const { result } = renderHook(() => usePageTools());
    await vi.waitFor(() => expect(result.current).not.toBeNull());
    return result;
  }

  it("moves to an element and picks it", async () => {
    const tools = await openAll();
    act(() => tools.current.pick());
    await vi.waitFor(() => expect(overlay()).not.toBeNull());
    await press("ArrowDown");
    await press("Enter");
    await vi.waitFor(() => expect(tools.current.element).toMatchObject({ selector: "#notice", tag: "main" }));
    await vi.waitFor(() => expect(tools.current.choosing).toBeNull());
    expect(overlay()).toBeNull();
  });

  it("takes the whole view", async () => {
    chrome.tabs.captureVisibleTab.mockResolvedValue("data:,");
    const drawImage = vi.fn();
    vi.stubGlobal("createImageBitmap", async () => ({ width: window.innerWidth, height: window.innerHeight, close: () => {} }));
    vi.stubGlobal("OffscreenCanvas", class {
      getContext() { return { drawImage }; }
      async convertToBlob() { return new Blob(["png"], { type: "image/png" }); }
    });
    vi.stubGlobal("fetch", async () => ({ ok: true, blob: async () => new Blob() }));
    const tools = await openAll();
    const taken = vi.fn();
    tools.current.onPicture(taken);
    act(() => tools.current.takePicture());
    await vi.waitFor(() => expect(overlay()).not.toBeNull());
    await press("Enter");
    await vi.waitFor(() => expect(taken).toHaveBeenCalledOnce());
    expect(drawImage.mock.calls[0].slice(1, 5)).toEqual([0, 0, window.innerWidth, window.innerHeight]);
    await vi.waitFor(() => expect(tools.current.choosing).toBeNull());
  });
});

describe("the service worker, holding a choice", () => {
  const cancelled = () => ran.filter((name) => name === cancelChoice.name).length;
  const choice = () => chrome.runtime.connect({ name: `choice:${TAB}` });

  it("cancels it in the page when the panel closes in the middle, however long it lasted", async () => {
    await import("./background.js");
    const port = choice();
    port.postMessage("still");
    port.disconnect();
    expect(cancelled()).toBe(1);
  });

  it("leaves the page alone once it is over", async () => {
    await import("./background.js");
    const port = choice();
    port.postMessage("still");
    port.postMessage("over");
    port.disconnect();
    expect(cancelled()).toBe(0);
  });
});
