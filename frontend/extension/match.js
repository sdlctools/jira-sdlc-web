/** Which playground a tab's page belongs to, by its address alone (the page itself is never asked). */

export const DEFAULT_APP = "http://127.0.0.1:8790/";

/** The two names of this machine; `i<N>.localhost` is an instance's own name, never an alias of another. */
const THIS_MACHINE = ["127.0.0.1", "localhost"];

const parse = (text) => {
  try {
    return new URL(text);
  } catch {
    return null;
  }
};

/** An address on this machine, what the extension may reach (the manifest's `host_permissions`); else null. */
export function localUrl(text) {
  const url = parse(text);
  if (url === null || url.protocol !== "http:") return null;
  return THIS_MACHINE.includes(url.hostname) || url.hostname.endsWith(".localhost") ? url : null;
}

/** The app's address as typed in the settings, ending in "/" (its path kept, no query); null when it isn't a local one. */
export function appAddress(text) {
  const typed = text.trim();
  const url = localUrl(/^[a-z]+:\/\//i.test(typed) ? typed : `http://${typed}`);
  if (url === null) return null;
  return `${url.origin}${url.pathname.replace(/\/*$/, "/")}`;
}

/** Whether two addresses are one server: the same origin, `localhost` and `127.0.0.1` being the same. */
export function sameServer(a, b) {
  const [one, two] = [localUrl(a), localUrl(b)];
  if (one === null || two === null || one.port !== two.port) return false;
  return one.hostname === two.hostname || (THIS_MACHINE.includes(one.hostname) && THIS_MACHINE.includes(two.hostname));
}

const folder = (path) => path.replace(/\/*$/, "/");

/**
 * The playground whose running app `page` is, from the app's list (`GET /api/v1/active/`'s `playgrounds`), or null: no
 * playground's page, or our own app's. By the server, not the path (an app served under a path, any of a playground's
 * several addresses); where two playgrounds share a server, the exact host first, then the longest path the page is under.
 */
export function playgroundOf(page, app, playgrounds) {
  const url = localUrl(page);
  if (url === null || sameServer(page, app)) return null;
  let best = null;
  for (const playground of playgrounds) {
    for (const address of Object.values(playground.urls ?? {})) {
      if (!sameServer(page, address)) continue;
      const at = new URL(address);
      const under = folder(url.pathname).startsWith(folder(at.pathname)) ? at.pathname.length : 0;
      const score = (at.hostname === url.hostname ? 100000 : 0) + under;
      if (best === null || score > best.score) best = { playground, score };
    }
  }
  return best === null ? null : best.playground;
}
