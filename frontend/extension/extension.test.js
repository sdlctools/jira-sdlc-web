import { createHash } from "node:crypto";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EXTENSION_ORIGIN } from "../src/lib/extension.ts";
import { cropBox } from "./crop.js";
import { cancelChoice, componentNames, pickElement, showButton } from "./inpage.js";
import { appAddress, playgroundOf, sameServer } from "./match.js";
import manifest from "./manifest.json";
import { stringsOf } from "./strings.js";

describe("the manifest", () => {
  it("fixes the id the app listens to", () => {
    const hash = createHash("sha256").update(Buffer.from(manifest.key, "base64")).digest("hex").slice(0, 32);
    const id = [...hash].map((digit) => String.fromCharCode(97 + parseInt(digit, 16))).join("");
    expect(`chrome-extension://${id}`).toBe(EXTENSION_ORIGIN);
  });

  it("asks for this machine's addresses and no more", () => {
    expect(manifest.host_permissions).toEqual(["http://127.0.0.1/*", "http://localhost/*", "http://*.localhost/*"]);
    expect(manifest.permissions).toEqual(["sidePanel", "scripting", "storage", "activeTab"]);
    expect(manifest).not.toHaveProperty("content_scripts");
    expect(manifest).not.toHaveProperty("externally_connectable");
    expect(manifest).not.toHaveProperty("web_accessible_resources");
  });
});

describe("which playground a tab is", () => {
  const APP = "http://127.0.0.1:8790/";
  const trainer = { id: 1, urls: { "web app": "http://127.0.0.1:20014/chess-trainer-app/", "engine API (docs)": "http://127.0.0.1:20015/docs" } };
  const web = { id: 2, urls: { frontend: "http://i9.localhost:23034", api: "http://i9.localhost:23032/api/v1/" } };
  const stopped = { id: 3, urls: {} };
  const idOf = (page, list = [trainer, web, stopped]) => playgroundOf(page, APP, list)?.id ?? null;

  it("goes by any of its addresses, wherever in the app the page is", () => {
    expect(idOf("http://127.0.0.1:20014/chess-trainer-app/games?x=1#y")).toBe(1);
    expect(idOf("http://127.0.0.1:20014/")).toBe(1);
    expect(idOf("http://127.0.0.1:20015/docs")).toBe(1);
    expect(idOf("http://i9.localhost:23034/projects")).toBe(2);
    expect(idOf("http://i9.localhost:23032/admin/")).toBe(2);
  });

  it("takes localhost and 127.0.0.1 as one, and an instance's name as its own", () => {
    expect(idOf("http://localhost:20014/")).toBe(1);
    expect(idOf("http://127.0.0.1:23034/")).toBeNull();
    expect(idOf("http://i8.localhost:23034/")).toBeNull();
  });

  it("is none on our own app, another port, another machine or no page at all", () => {
    for (const page of ["http://127.0.0.1:8790/projects", "http://localhost:8790/", "http://127.0.0.1:20016/", "http://example.com:20014/", "https://127.0.0.1:20014/", "http://127.0.0.1.evil.com:20014/", "http://evillocalhost:20014/", "chrome://newtab/", "about:blank", ""]) {
      expect(idOf(page), page).toBeNull();
    }
    expect(playgroundOf("http://127.0.0.1:8790/", APP, [{ id: 9, urls: { app: APP } }])).toBeNull();
  });

  it("tells two on one server by the path, and by the exact name first", () => {
    const one = { id: 4, urls: { a: "http://localhost:80/one/" } };
    const two = { id: 5, urls: { a: "http://localhost:80/one/two" } };
    expect(idOf("http://localhost/one/x", [one, two])).toBe(4);
    expect(idOf("http://localhost/one/two/x", [one, two])).toBe(5);
    expect(idOf("http://localhost/one/twofold", [one, two])).toBe(4);
    expect(idOf("http://127.0.0.1/", [one, { id: 6, urls: { a: "http://127.0.0.1/" } }])).toBe(6);
  });

  it("takes only a local http address for the app's", () => {
    expect(appAddress(" 127.0.0.1:8790 ")).toBe("http://127.0.0.1:8790/");
    expect(appAddress("http://localhost:8790/app?x=1#y")).toBe("http://localhost:8790/app/");
    expect(appAddress("http://i9.localhost:23034")).toBe("http://i9.localhost:23034/");
    for (const typed of ["", "example.com", "https://127.0.0.1", "http://192.168.1.4:8790", "javascript://127.0.0.1/%0aalert(1)", "http://127.0.0.1@evil.com/"]) {
      expect(appAddress(typed), typed).toBeNull();
    }
    expect(sameServer("http://127.0.0.1:1/", "nonsense")).toBe(false);
  });
});

describe("the crop", () => {
  const view = { viewWidth: 1000, viewHeight: 500 };
  it("scales by the picture's size over the view's", () => {
    const box = { x: 100, y: 50, width: 200, height: 100, ...view };
    expect(cropBox(box, { width: 1000, height: 500 })).toEqual({ x: 100, y: 50, width: 200, height: 100 });
    expect(cropBox(box, { width: 2000, height: 1000 })).toEqual({ x: 200, y: 100, width: 400, height: 200 });
    expect(cropBox(box, { width: 1250, height: 625 })).toEqual({ x: 125, y: 62, width: 250, height: 126 });
  });

  it("stays inside the picture, and is never empty", () => {
    expect(cropBox({ x: -20, y: -5, width: 2000, height: 900, ...view }, { width: 1500, height: 750 })).toEqual({ x: 0, y: 0, width: 1500, height: 750 });
    expect(cropBox({ x: 1000, y: 500, width: 0, height: 0, ...view }, { width: 1500, height: 750 })).toEqual({ x: 1499, y: 749, width: 1, height: 1 });
  });
});

describe("the words", () => {
  it("are the same set in both languages, English for any other", () => {
    expect(Object.keys(stringsOf("he"))).toEqual(Object.keys(stringsOf("en")));
    expect(stringsOf("fr")).toBe(stringsOf("en"));
  });
});

describe("in the page", () => {
  const words = stringsOf("en");
  /*
    A person's event (`isTrusted`), which jsdom can't make: a dispatched one is a script's, as in a browser. So the
    listeners are kept as they are added, and called with one.
  */
  let listeners;
  const byHand = (target, type, over = {}) => {
    const event = { type, isTrusted: true, clientX: 5, clientY: 5, button: 0, stopPropagation: vi.fn(), stopImmediatePropagation: vi.fn(), preventDefault: vi.fn(), ...over };
    for (const { listener } of listeners.filter((one) => one.target === target && one.type === type)) listener(event);
    return event;
  };
  const mouse = (type) => byHand(window, type);
  const key = (name) => byHand(window, "keydown", { key: name });

  beforeEach(() => {
    globalThis.CSS ??= {};
    CSS.escape ??= (text) => text.replace(/["\\]/g, "\\$&");
    listeners = [];
    for (const owner of [window, EventTarget.prototype]) {
      const [add, remove] = [owner.addEventListener, owner.removeEventListener];
      vi.spyOn(owner, "addEventListener").mockImplementation(function (type, listener, options) {
        listeners.push({ target: this, type, listener });
        return add.call(this, type, listener, options);
      });
      vi.spyOn(owner, "removeEventListener").mockImplementation(function (type, listener, options) {
        listeners = listeners.filter((one) => !(one.target === this && one.type === type && one.listener === listener));
        return remove.call(this, type, listener, options);
      });
    }
  });
  afterEach(() => {
    cancelChoice();
    document.body.innerHTML = "";
    document.querySelector("#jsw-playground-chat")?.remove();
    delete document.elementsFromPoint;
    vi.unstubAllGlobals();
  });
  const point = (element) => { document.elementsFromPoint = () => [document.documentElement.lastElementChild, element]; };

  it("describes a clicked element, and keeps the click from the page", async () => {
    document.body.innerHTML = '<div data-testid="bar"><span>a</span><span><button id="_r_5_" class="MuiButton-root css-1ab2c">Save\n   it</button></span></div>';
    const button = document.querySelector("button");
    point(button);
    const picked = pickElement(words);
    const click = mouse("click");
    expect(await picked).toEqual({
      selector: '[data-testid="bar"] > span:nth-of-type(2) > button', inside: "", tag: "button", role: "button", name: "", text: "Save it",
      classes: ["MuiButton-root"], width: 0, height: 0,
    });
    expect(click.preventDefault).toHaveBeenCalled();
    expect(click.stopImmediatePropagation).toHaveBeenCalled();
  });

  it("cuts a long text, and leaves out what was typed in a field", async () => {
    document.body.innerHTML = `<p id="long">${"word ".repeat(200)}</p><input id="pw" type="password" placeholder="Password">`;
    document.querySelector("#pw").value = "secret";
    point(document.querySelector("#long"));
    let picked = pickElement(words);
    mouse("click");
    expect((await picked).text).toHaveLength(200);
    point(document.querySelector("#pw"));
    picked = pickElement(words);
    mouse("click");
    const field = await picked;
    expect(field).toMatchObject({ selector: "#pw", role: "textbox", name: "Password" });
    expect(JSON.stringify(field)).not.toContain("secret");
  });

  it("takes no text from what is editable, nor from it in what is around it", async () => {
    // jsdom has no `isContentEditable`: as a browser's, an element's own or the nearest setting above it.
    Object.defineProperty(HTMLElement.prototype, "isContentEditable", {
      configurable: true, get() { return (this.closest("[contenteditable]")?.getAttribute("contenteditable") ?? "false") !== "false"; },
    });
    document.body.innerHTML = `<form id="form"><h2>Note</h2><div><b>To: </b><i style="display: none">hidden</i>
      <div id="box" contenteditable role="textbox" aria-label="Your note"><p id="line">SECRET-1 <span id="chip" contenteditable="false">SECRET-2</span></p></div>
      <p id="fixed" contenteditable="false">Not sent yet</p></div><button>Send</button></form>`;
    const textAt = async (id) => {
      point(document.querySelector(id));
      const picked = pickElement(words);
      mouse("click");
      return picked;
    };
    try {
      expect(await textAt("#box")).toMatchObject({ role: "textbox", name: "Your note", text: "" });
      expect((await textAt("#line")).text).toBe("");
      expect((await textAt("#chip")).text).toBe("");
      expect((await textAt("#fixed")).text).toBe("Not sent yet");
      expect((await textAt("#form")).text).toBe("Note To: Not sent yet Send");
    } finally {
      delete HTMLElement.prototype.isContentEditable;
    }
  });

  it("moves with the arrow keys, picks with Enter and cancels with Esc", async () => {
    document.body.innerHTML = '<section id="outer"><i id="one"></i><i id="two"></i></section>';
    point(document.querySelector("#one"));
    let picked = pickElement(words);
    mouse("pointermove");
    for (const name of ["ArrowRight", "ArrowUp", "Enter"]) key(name);
    expect(await picked).toMatchObject({ selector: "#outer" });
    picked = pickElement(words);
    key("Escape");
    expect(await picked).toBeNull();
    picked = pickElement(words);
    cancelChoice();
    expect(await picked).toBeNull();
  });

  it("obeys no event the page's scripts make", async () => {
    document.body.innerHTML = '<b id="x">x</b>';
    point(document.querySelector("#x"));
    const done = vi.fn();
    void pickElement(words).then(done);
    window.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(done).not.toHaveBeenCalled();
  });

  it("puts one button in the page, closed to it, that asks for the panel on a person's click only", () => {
    const sendMessage = vi.fn();
    vi.stubGlobal("chrome", { runtime: { sendMessage } });
    let root;
    const attach = Element.prototype.attachShadow;
    vi.spyOn(Element.prototype, "attachShadow").mockImplementation(function (init) { root = attach.call(this, init); return root; });
    showButton(words);
    showButton(words);
    expect(document.querySelectorAll("#jsw-playground-chat")).toHaveLength(1);
    expect(document.querySelector("#jsw-playground-chat").shadowRoot).toBeNull();
    const [open, hide] = root.querySelectorAll("button");
    expect([open.getAttribute("aria-label"), hide.getAttribute("aria-label")]).toEqual([words.open, words.dismiss]);
    open.click();
    expect(sendMessage).not.toHaveBeenCalled();
    byHand(open, "click");
    expect(sendMessage).toHaveBeenCalledExactlyOnceWith({ type: "open" });
    byHand(hide, "click");
    expect(sendMessage).toHaveBeenLastCalledWith({ type: "dismiss" });
    expect(document.querySelector("#jsw-playground-chat")).toBeNull();
  });

  it("names the code's own components with their files, else the components' names", () => {
    document.body.innerHTML = '<a id="x"></a>';
    const stack = (...frames) => ({ stack: ["Error: react-stack-top-frame", ...frames].join("\n") });
    const library = "    at SvgIcon (http://127.0.0.1:1/node_modules/.vite/deps/mui.js?v=1:2:3)";
    const outer = { type: function Header() {}, _debugStack: stack("    at App (http://127.0.0.1:1/src/App.tsx?t=5:4:2)") };
    const middle = { type: { render: function SvgIcon() {} }, return: outer, _debugStack: stack(library, "    at Header (http://127.0.0.1:1/src/Header.tsx:9:1)") };
    const element = document.querySelector("#x");
    element.__reactFiber$abc = { type: "a", return: middle, _debugStack: stack(library) };
    expect(componentNames("#x")).toEqual(["App (/src/App.tsx)", "Header (/src/Header.tsx)"]);
    delete middle._debugStack;
    delete outer._debugStack;
    expect(componentNames("#x")).toEqual(["Header", "SvgIcon"]);
    expect(componentNames("#none")).toEqual([]);
    expect(componentNames("][")).toEqual([]);
  });
});
