/**
 * The jira-sdlc-web API client's one request function. Screens call the
 * typed functions beside it (`plans.ts`, `events.ts`), never `fetch`, so a
 * test mocks those modules (`.claude/rules/testing.md`).
 *
 * Copied from controlfreak@ada8bed (`src/api/client.ts`), ported there from `talking-head-web` (`apiRequest`,
 * `ApiError`, `serverMessage`), with the base URL changed: `""` by default
 * (same origin — the dev server proxies `/api`), `VITE_API_BASE_URL`
 * overriding.
 */

import { DATABASE_DOWN, databaseBack, databaseDown, databaseIsDown } from "./databaseDown";

/** The base URL: `VITE_API_BASE_URL`, else `""` (same origin). */
export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");

/** A request the server refused or never answered: `status` is 0 when it never answered. */
export class ApiError extends Error {
  readonly status: number;
  /** The refusal's JSON body, when it had one. */
  readonly body: unknown;

  constructor(status: number, message: string, body?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

/**
 * The server's own words for a refusal: DRF answers `{"detail": "…"}`, or one
 * list of messages per field (`{"image": ["…"]}`). English, so a screen shows
 * them as data beside its own translated explanation.
 */
export function serverMessage(body: unknown, fallback: string): string {
  if (body && typeof body === "object") {
    const record = body as Record<string, unknown>;
    if (typeof record.detail === "string") return record.detail;
    const fields = Object.entries(record).map(([field, value]) =>
      `${field}: ${Array.isArray(value) ? value.join(" ") : String(value)}`,
    );
    if (fields.length > 0) return fields.join("; ");
  }
  return fallback;
}

/** The CSRF cookie's name, as the app said it; each installation has its own (backend/server/server/cookies.py). */
let csrfCookie: string | undefined;

function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  for (const part of document.cookie.split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) return decodeURIComponent(rest.join("="));
  }
  return null;
}

/**
 * A write's CSRF token: the cookie's value, read at call time (Django rotates it). When the page can't read it, the app
 * says it to its own origin, with the cookie's name (`auth/session/`, open to somebody not signed in):
 * - at a page's first write, whose cookie's name isn't known yet;
 * - at every write in a frame, where the browser keeps `document.cookie` from the page: the Chrome extension's side
 *   panel (`frontend/extension/`). Read anew each time: a sign-in in another tab changes it.
 */
async function csrfToken(): Promise<string | null> {
  const token = csrfCookie === undefined ? null : readCookie(csrfCookie);
  if (token !== null) return token;
  const session = await send<{ csrf_token?: string; csrf_cookie?: string }>("/auth/session/");
  csrfCookie = session.csrf_cookie;
  return session.csrf_token ?? null;
}

/** The server's own words for a refusal (`{"error": …}`), English, shown as data. */
export function refusalText(cause: unknown): string {
  const body = cause instanceof ApiError ? (cause.body as { error?: unknown } | null) : null;
  if (typeof body?.error === "string") return body.error;
  return serverMessage(body, cause instanceof Error ? cause.message : String(cause));
}

const methodOf = (init?: RequestInit) => (init?.method ?? "GET").toUpperCase();

/** The reads waiting for the database, by path: a screen that polls meanwhile waits once. */
const waiting = new Map<string, Promise<unknown>>();

/**
 * `GET`/`POST` … `/api/v1<path>`; resolves to the JSON body (`undefined` for 204), rejects with `ApiError`. While the app's
 * database is down (`databaseDown.ts`) a read waits for it, then asks again; a write is refused at once, never sent later,
 * when nobody expects it any more.
 */
export async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  if (methodOf(init) !== "GET") return send<T>(path, init);
  if (databaseDown() === null) {
    try {
      return await send<T>(path, init);
    } catch (cause) {
      if (!isDatabaseDown(cause)) throw cause;
    }
  }
  let again = waiting.get(path);
  if (again === undefined) {
    again = databaseBack().then(() => {
      waiting.delete(path);
      return apiRequest<T>(path, init);
    });
    waiting.set(path, again);
  }
  return again as Promise<T>;
}

const isDatabaseDown = (cause: unknown) =>
  cause instanceof ApiError && cause.status === 503 && (cause.body as { reason?: unknown } | null)?.reason === DATABASE_DOWN;

/** Ask the app whether its database answers: false while it doesn't, or the app itself doesn't. */
export const databaseAnswers = (): Promise<boolean> =>
  send("/events/?limit=1").then(() => true, (cause: unknown) => cause instanceof ApiError && cause.status > 0 && cause.status < 500);

async function send<T>(path: string, init?: RequestInit): Promise<T> {
  const method = methodOf(init);
  const headers = new Headers(init?.headers);
  if (method !== "GET" && method !== "HEAD" && !headers.has("X-CSRFToken")) {
    const token = await csrfToken();
    if (token !== null) headers.set("X-CSRFToken", token);
  }
  let response: Response;
  try {
    response = await globalThis.fetch(`${API_BASE_URL}/api/v1${path}`, { credentials: "same-origin", ...init, headers });
  } catch (cause) {
    throw new ApiError(0, cause instanceof Error ? cause.message : String(cause));
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const refused = new ApiError(response.status, serverMessage(body, `${response.status} ${response.statusText}`.trim()), body);
    if (isDatabaseDown(refused)) databaseIsDown({ start: String((body as { start?: unknown }).start ?? "") }, databaseAnswers);
    throw refused;
  }
  return (response.status === 204 ? undefined : await response.json()) as T;
}
