/**
 * The side panel: a frame holding the app's own chat page, and the hands it has in the tab beside it (the address, a
 * picked element, a picture of an area). The chat is the app's alone: nothing of it, and no sign-in, is held here.
 *
 * The two talk by `postMessage`, each checking who sent (`event.origin`, `event.source`) and naming who it writes to.
 * The app's side, and the messages' shapes, are `src/lib/extension.ts`.
 */
import { cropBox } from "./crop.js";
import { cancelChoice, chooseArea, componentNames, hideButton, pickElement, pressKey } from "./inpage.js";
import { currentStrings } from "./strings.js";

const READY_MS = 15000;
const STILL_MS = 20000;  // under the 30 s without a message after which Chrome stops an idle service worker
const tabId = Number(new URLSearchParams(location.search).get("tab"));
const key = `tab:${tabId}`;
const byId = (id) => document.getElementById(id);

let shown = null;  // {app, playground, frame, ready}: the chat in the panel now
let latest = 0;  // the last choice begun, by number
let wantsPicture = false;  // refused for want of the person's leave: taken as soon as they click the icon

function notice(text, retry = false) {
  byId("words").textContent = text;
  byId("actions").hidden = !retry;
  byId("notice").hidden = false;
}

const answers = (app) => fetch(new URL("api/v1/auth/session/", app), { credentials: "omit" }).then((response) => response.ok, () => false);

/** Shows the tab's playground, unless it is the one already here. */
async function show(again = false) {
  const words = await currentStrings();
  document.documentElement.dir = words.dir;
  byId("retry").textContent = words.retry;
  byId("settings").textContent = words.settings;
  const { [key]: record } = await chrome.storage.session.get(key);
  if (record === undefined) {
    if (shown === null) notice(words.noPlayground);
    return;
  }
  const { app, playground } = record;
  if (!again && shown !== null && shown.app === app && shown.playground.id === playground.id) return;
  shown?.frame?.remove();
  const mine = { app, playground, frame: null, ready: false };
  shown = mine;
  notice(words.loading);
  const up = await answers(app);
  if (shown !== mine) return;
  if (!up) return notice(words.noApp.replace("{app}", app), true);
  mine.frame = document.createElement("iframe");
  mine.frame.title = playground.name;
  mine.frame.className = "waiting";
  mine.frame.src = new URL(`projects/${encodeURIComponent(playground.slug)}/playgrounds/${playground.id}/chat`, app).href;
  document.body.append(mine.frame);
  setTimeout(() => {
    if (shown === mine && !mine.ready) notice(words.noChat.replace("{app}", app), true);
  }, READY_MS);
}

/** To the app's page in the frame, and to no other page that may have taken its place. */
const tell = (message) => {
  if (shown?.ready) shown.frame.contentWindow.postMessage(message, new URL(shown.app).origin);
};
const tellAddress = async () => {
  const tab = await chrome.tabs.get(tabId).catch(() => null);
  if (tab?.url) tell({ type: "jsw:address", address: tab.url });
};

/** Runs one of `inpage.js`'s in the tab; its answer, or null when the page went meanwhile. */
const run = async (func, args = [], world = "ISOLATED") => {
  const [answer] = await chrome.scripting.executeScript({ target: { tabId }, func, args, world });
  return answer?.result ?? null;
};

/**
 * Tells the service worker that a choice is under way, by a port it holds the other end of: a panel closed in the middle
 * can't give the page back itself. An open port alone doesn't keep the worker running, a message on it does; one that was
 * stopped anyway (a hidden panel's timers run late) is connected to again. Returns what ends it, which never throws.
 */
function holdChoice() {
  const connect = () => chrome.runtime.connect({ name: `choice:${tabId}` });
  let port = connect();
  const timer = setInterval(() => {
    try {
      port.postMessage("still");
    } catch {
      port = connect();
    }
  }, STILL_MS);
  return () => {
    clearInterval(timer);
    try {
      port.postMessage("over");
      port.disconnect();
    } catch {
      // The worker was stopped, and its end of the port with it: nothing is left to tell.
    }
  };
}

/**
 * One choice in the page, said to the chat while it lasts. It ends one still under way there (a refused picture goes on
 * during a pick), before anything is captured; that one's end is not said, as the chat is on this one by then.
 */
async function choose(mode, work) {
  latest += 1;
  const mine = latest;
  tell({ type: "jsw:mode", mode });
  const letGo = holdChoice();
  try {
    await run(cancelChoice);
    await work();
  } catch {
    tell({ type: "jsw:problem", why: "page" });
  } finally {
    letGo();
    if (mine === latest) tell({ type: "jsw:mode", mode: null });
  }
}

const pick = () => choose("pick", async () => {
  const element = await run(pickElement, [await currentStrings()]);
  if (element === null) return;
  const components = await run(componentNames, [element.selector], "MAIN").catch(() => []);
  const tab = await chrome.tabs.get(tabId);
  tell({ type: "jsw:element", element: { ...element, components, address: tab.url } });
});

const takePicture = () => choose("picture", async () => {
  wantsPicture = false;
  const tab = await chrome.tabs.get(tabId);
  if (!tab.active) return;
  await run(hideButton, [true]);
  let captured;
  try {
    captured = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "png" });
  } catch {
    // Chrome gives a picture of a tab only after a click on the extension's icon there, or its shortcut (activeTab).
    wantsPicture = true;
    const command = (await chrome.commands.getAll()).find(({ name }) => name === "_execute_action");
    tell({ type: "jsw:problem", why: "leave", shortcut: command?.shortcut ?? "" });
    return;
  } finally {
    await run(hideButton, [false]).catch(() => {});
  }
  const box = await run(chooseArea, [await currentStrings()]);
  if (box === null) return;
  const image = await createImageBitmap(await (await fetch(captured)).blob());
  const part = cropBox(box, image);
  const canvas = new OffscreenCanvas(part.width, part.height);
  canvas.getContext("2d").drawImage(image, part.x, part.y, part.width, part.height, 0, 0, part.width, part.height);
  image.close();
  tell({ type: "jsw:picture", picture: await canvas.convertToBlob({ type: "image/png" }) });
});

window.addEventListener("message", (event) => {
  if (shown === null || shown.frame === null) return;
  if (event.source !== shown.frame.contentWindow || event.origin !== new URL(shown.app).origin) return;
  const type = event.data?.type;
  if (type === "jsw:ready") {
    shown.ready = true;
    shown.frame.className = "";
    byId("notice").hidden = true;
    const { language } = event.data;
    if (language === "en" || language === "he") void chrome.storage.local.set({ language });
    void tellAddress();
  }
  if (type === "jsw:pick") void pick();
  if (type === "jsw:take-picture") void takePicture();
  if (type === "jsw:cancel") void run(cancelChoice).catch(() => {});
  if (type === "jsw:key") void run(pressKey, [String(event.data.key)]).catch(() => {});
});

chrome.tabs.onUpdated.addListener((id, change) => {
  if (id === tabId && change.url !== undefined) void tellAddress();
});
chrome.storage.session.onChanged.addListener((changes) => {
  if (key in changes) void show();
});
chrome.action.onClicked.addListener((tab) => {
  if (tab.id === tabId && wantsPicture) void takePicture();
});
byId("retry").addEventListener("click", () => void show(true));
byId("settings").addEventListener("click", () => void chrome.runtime.openOptionsPage());

void show();
