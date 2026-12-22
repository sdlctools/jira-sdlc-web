import { mkdtempSync, rmSync } from "node:fs";
import { createServer as createHttpServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createServer } from "vite";
import { afterAll, beforeAll, expect, it } from "vitest";

import { EXTENSION_ORIGIN } from "../src/lib/extension.ts";

/*
  What the app's server lets another page on this machine do, asked of a real one with our config in front of a stand-in
  for the API: browsers reach the API through it, so its headers are the ones that count.
*/
const api = createHttpServer((_, response) => response.setHeader("Content-Type", "application/json").end('{"csrf_token": "t"}'));
// Its own, never the one a running app works from (node_modules/.vite).
const cacheDir = mkdtempSync(join(tmpdir(), "jsw-vite-"));
let server;
let origin;

beforeAll(async () => {
  await new Promise((resolve) => api.listen(0, "127.0.0.1", resolve));
  server = await createServer({
    configFile: join(import.meta.dirname, "../vite.config.ts"), cacheDir, logLevel: "silent", optimizeDeps: { noDiscovery: true, entries: [] },
    server: { host: "127.0.0.1", port: 0, strictPort: false, hmr: false, ws: false, watch: null, proxy: { "/api": { target: `http://127.0.0.1:${api.address().port}` } } },
  });
  await server.listen();
  origin = `http://127.0.0.1:${server.httpServer.address().port}`;
});
afterAll(async () => {
  await server?.close();
  await new Promise((resolve) => api.close(resolve));
  rmSync(cacheDir, { recursive: true, force: true });
});

const ask = (path, init = {}) => fetch(`${origin}${path}`, { ...init, headers: { Origin: "http://127.0.0.1:20007", ...init.headers } });
const allowed = (response) => [...response.headers.keys()].filter((name) => name.startsWith("access-control-"));

it("lets no other origin read an answer, the API's through it included", async () => {
  const session = await ask("/api/v1/auth/session/");
  expect(await session.json()).toEqual({ csrf_token: "t" });
  expect(allowed(session)).toEqual([]);
  expect(allowed(await ask("/"))).toEqual([]);
  expect(allowed(await ask("/api/v1/auth/session/", { method: "OPTIONS", headers: { "Access-Control-Request-Method": "POST" } }))).toEqual([]);
});

it("is framed by itself and the extension alone", async () => {
  const page = await ask("/", { headers: { Accept: "text/html" } });
  expect(page.headers.get("content-security-policy")).toBe(`frame-ancestors 'self' ${EXTENSION_ORIGIN}`);
});
