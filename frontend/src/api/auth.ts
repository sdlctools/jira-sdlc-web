// copied from controlfreak@f0ef543: frontend/src/api/auth.ts, then owned here
import { apiRequest } from "./client";

/**
 * The session payload (`GET /api/v1/auth/session/`). `instance`: this app runs as instance N (`./stack --instance N`),
 * a copy that never writes to the real world (JSW-126), null for the main app. `station`: the machine it runs on;
 * `main_url`: the main app's UI there, where the real actions live ("" on the main app).
 */
export type Session = {
  authenticated: boolean;
  username: string;
  is_staff: boolean;
  instance: string | null;
  station: string;
  main_url: string;
  /** What `client.ts` sends with a write when it can't read the CSRF cookie: its name not known yet, or hidden (a frame). */
  csrf_token?: string;
  /** The CSRF cookie's name: each installation has its own (backend/server/server/cookies.py). */
  csrf_cookie?: string;
};

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** The current session; always resolves (anonymous is a payload, not an error). */
export function getSession(): Promise<Session> {
  return apiRequest<Session>("/auth/session/");
}

/** Log in as staff; rejects with `ApiError` carrying the server's `error`. */
export function login(username: string, password: string): Promise<Session> {
  return apiRequest<Session>("/auth/login/", json({ username, password }));
}

/** End the session (204). */
export function logout(): Promise<void> {
  return apiRequest<void>("/auth/logout/", { method: "POST" });
}
