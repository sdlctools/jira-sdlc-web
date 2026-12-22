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

/** Django's `CSRF_COOKIE_NAME` (backend/server/server/settings.py): the app's own, so other apps on 127.0.0.1 don't clash. */
export const CSRF_COOKIE_NAME = "jsw_csrftoken";

/** The CSRF cookie's value, read at call time (Django rotates it). */
export function csrfToken(): string | null {
  if (typeof document === "undefined") return null;
  for (const part of document.cookie.split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === CSRF_COOKIE_NAME) return decodeURIComponent(rest.join("="));
  }
  return null;
}

/**
 * The CSRF token of a page in a frame, where the browser keeps `document.cookie` from it: in the Chrome extension's side
 * panel (`frontend/extension/`) the session cookie goes with each request, but the page can't read its own cookies.
 * The server says it to its own origin (`auth/session/`'s `csrf_token`), read anew for each write: a sign-in in another
 * tab changes it.
 */
async function framedCsrfToken(): Promise<string | null> {
  if (typeof window === "undefined" || window.parent === window) return null;
  const session = await apiRequest<{ csrf_token?: string }>("/auth/session/");
  return session.csrf_token ?? null;
}

/** `GET`/`POST` … `/api/v1<path>`; resolves to the JSON body (`undefined` for 204), rejects with `ApiError`. */
/** The server's own words for a refusal (`{"error": …}`), English, shown as data. */
export function refusalText(cause: unknown): string {
  const body = cause instanceof ApiError ? (cause.body as { error?: unknown } | null) : null;
  if (typeof body?.error === "string") return body.error;
  return serverMessage(body, cause instanceof Error ? cause.message : String(cause));
}

export async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? "GET").toUpperCase();
  const headers = new Headers(init?.headers);
  if (method !== "GET" && method !== "HEAD" && !headers.has("X-CSRFToken")) {
    const token = csrfToken() ?? (await framedCsrfToken());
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
    throw new ApiError(response.status, serverMessage(body, `${response.status} ${response.statusText}`.trim()), body);
  }
  return (response.status === 204 ? undefined : await response.json()) as T;
}
