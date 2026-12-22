/**
 * The service worker: which tabs are a playground's running app. For those only, it lets the side panel open, puts the
 * button in the page and enables the toolbar icon; every other page is left alone, nothing is ever run in it.
 *
 * It asks the app (`GET api/v1/active/`, a read open on this machine, sent with no cookie) and keeps the answer per tab
 * (`chrome.storage.session`, `tab:<id>`), where the panel reads it.
 */
import { DEFAULT_APP, localUrl, playgroundOf, sameServer } from "./match.js";
import { cancelChoice, removeButton, showButton } from "./inpage.js";
import { currentStrings } from "./strings.js";

const LIST_FRESH_MS = 3000;
let list = null;

const appOf = async () => (await chrome.storage.local.get({ app: DEFAULT_APP })).app;

/** The app's live playgrounds, read at most every few seconds; null when it doesn't answer. */
function playgrounds(app) {
  if (list === null || list.app !== app || Date.now() - list.at > LIST_FRESH_MS) {
    const read = fetch(new URL("api/v1/active/", app), { credentials: "omit" })
      .then((response) => (response.ok ? response.json() : null))
      .then((body) => (Array.isArray(body?.playgrounds) ? body.playgrounds : null))
      .catch(() => null);
    list = { app, at: Date.now(), read };
  }
  return list.read;
}

const keyOf = (tabId) => `tab:${tabId}`;
const checks = new Map();

/** Looks at a tab again: on when it is a playground's page, off when it isn't any more. */
async function check(tabId, address) {
  const turn = (checks.get(tabId) ?? 0) + 1;
  checks.set(tabId, turn);
  const key = keyOf(tabId);
  const [app, before] = [await appOf(), (await chrome.storage.session.get(key))[key]];
  const local = localUrl(address ?? "") !== null && !sameServer(address, app);
  const found = local ? await playgrounds(app) : [];
  if (checks.get(tabId) !== turn) return;  // a later look at this tab is under way
  let match = found === null ? null : playgroundOf(address ?? "", app, found);
  if (match !== null) match = { id: match.id, slug: match.project.slug, name: match.name };
  // Stopped, converted or discarded since, or the app is down: the chat stays while the tab is on the same server, and
  // its page says what became of it.
  else if (local && before !== undefined && before.app === app && sameServer(address, before.address)) match = before.playground;

  if (match === null) {
    if (before === undefined) return;
    await chrome.storage.session.remove(key);
    await chrome.sidePanel.setOptions({ tabId, enabled: false }).catch(() => {});
    await chrome.action.disable(tabId).catch(() => {});
    await run(tabId, removeButton);
    return;
  }
  // Set once per tab: set again, an open panel would load anew and lose what was typed.
  if (before === undefined) await chrome.sidePanel.setOptions({ tabId, path: `panel.html?tab=${tabId}`, enabled: true });
  await chrome.action.enable(tabId);
  const hidden = before?.hidden === true && before.playground.id === match.id;
  await chrome.storage.session.set({ [key]: { app, address, playground: match, hidden } });
  if (!hidden) await run(tabId, showButton, [await currentStrings()]);
}

/** Runs a function in the tab's page; a page that can't take it (an error page, one being left) is no fault. */
const run = (tabId, func, args = []) => chrome.scripting.executeScript({ target: { tabId }, func, args }).catch(() => {});

async function checkAll() {
  for (const tab of await chrome.tabs.query({})) await check(tab.id, tab.url).catch(() => {});
}

// Off by default; a tab's own setting turns it on.
void chrome.action.disable();
chrome.runtime.onInstalled.addListener(() => void checkAll());
chrome.runtime.onStartup.addListener(() => void checkAll());
chrome.storage.local.onChanged.addListener(() => void checkAll());
chrome.tabs.onUpdated.addListener((tabId, change, tab) => {
  if (change.url !== undefined || change.status === "complete") void check(tabId, tab.url);
});
// A playground made, or its instance started, after its page was opened.
chrome.tabs.onActivated.addListener(({ tabId }) => {
  void chrome.tabs.get(tabId).then((tab) => check(tabId, tab.url), () => {});
});
chrome.tabs.onRemoved.addListener((tabId) => {
  checks.delete(tabId);
  void chrome.storage.session.remove(keyOf(tabId));
});

// Only this extension's own scripts can send these (no `externally_connectable`): the button in the page.
chrome.runtime.onMessage.addListener((message, sender) => {
  const tabId = sender.tab?.id;
  if (sender.id !== chrome.runtime.id || tabId === undefined) return;
  // At once, before anything is awaited: Chrome opens a panel only within the person's click.
  if (message?.type === "open") chrome.sidePanel.open({ tabId }).catch(() => {});
  if (message?.type === "dismiss") void hide(tabId);
});

// A choice in a tab's page, for as long as the panel that asked for it is there: closed in the middle, it is cancelled.
// The panel's other messages ("still") only keep this worker running until then.
chrome.runtime.onConnect.addListener((port) => {
  const [what, tabId] = port.name.split(":");
  if (what !== "choice" || port.sender?.id !== chrome.runtime.id) return;
  let over = false;
  port.onMessage.addListener((message) => { if (message === "over") over = true; });
  port.onDisconnect.addListener(() => { if (!over) void run(Number(tabId), cancelChoice); });
});

async function hide(tabId) {
  const key = keyOf(tabId);
  const { [key]: record } = await chrome.storage.session.get(key);
  if (record !== undefined) await chrome.storage.session.set({ [key]: { ...record, hidden: true } });
}

// The toolbar's icon (or its shortcut), on a playground's tab only: the panel, and the button back if it was hidden.
chrome.action.onClicked.addListener((tab) => {
  chrome.sidePanel.open({ tabId: tab.id }).catch(() => {});
  void (async () => {
    const key = keyOf(tab.id);
    const { [key]: record } = await chrome.storage.session.get(key);
    if (record?.hidden !== true) return;
    await chrome.storage.session.set({ [key]: { ...record, hidden: false } });
    await run(tab.id, showButton, [await currentStrings()]);
  })();
});
