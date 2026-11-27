// copied from controlfreak@f0ef543: frontend/src/api/auth.ts, then owned here
import { apiRequest } from "./client";

/**
 * The session payload (`GET /api/v1/auth/session/`). `instance`: this app runs as instance N (`./stack --instance N`),
 * which acts only on its own worktree, `own` (JSW-29); both null for the main app.
 */
export type Session = {
  authenticated: boolean;
  username: string;
  is_staff: boolean;
  instance: string | null;
  own: string | null;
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
