/** The one setting: where jira-sdlc web runs. */
import { appAddress, DEFAULT_APP } from "./match.js";
import { currentStrings } from "./strings.js";

const byId = (id) => document.getElementById(id);
const words = await currentStrings();
document.documentElement.dir = words.dir;
byId("label").textContent = words.address;
byId("help").textContent = words.addressHelp;
byId("save").textContent = words.save;
byId("app").value = (await chrome.storage.local.get({ app: DEFAULT_APP })).app;

byId("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const app = appAddress(byId("app").value);
  if (app === null) {
    byId("said").textContent = words.notLocal;
    return;
  }
  await chrome.storage.local.set({ app });
  byId("app").value = app;
  byId("said").textContent = words.saved;
});
