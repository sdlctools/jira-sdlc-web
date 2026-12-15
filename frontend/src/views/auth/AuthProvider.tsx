// copied from controlfreak@f0ef543: frontend/src/views/auth/AuthProvider.tsx, then owned here
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

import { getSession, login as apiLogin, logout as apiLogout, type Session } from "../../api/auth";

export type AuthContextValue = {
  session: Session | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<Session>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
};

export const AuthContext = createContext<AuthContextValue | null>(null);

const ANONYMOUS: Session = { authenticated: false, username: "", is_staff: false, instance: null, station: "", main_url: "" };

/** Loads the session once at start and provides login/logout/refresh. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      setSession(await getSession());
    } catch {
      setSession(ANONYMOUS);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const login = useCallback(async (username: string, password: string) => {
    const next = await apiLogin(username, password);
    setSession(next);
    return next;
  }, []);

  const logout = useCallback(async () => {
    await apiLogout();
    setSession(ANONYMOUS);
  }, []);

  return <AuthContext.Provider value={{ session, loading, login, logout, refresh }}>{children}</AuthContext.Provider>;
}

/** The current auth state; must be under `AuthProvider`. */
export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (value === null) throw new Error("useAuth needs an <AuthProvider> above it.");
  return value;
}

/**
 * Whether a staff user is signed in (every write needs one); false while the session loads and
 * without a provider, so a screen can ask anywhere.
 */
export function useIsStaff(): boolean {
  const session = useContext(AuthContext)?.session;
  return Boolean(session?.authenticated && session.is_staff);
}

/**
 * The instance this app runs as (`./stack --instance N`), or null for the main app (JSW-29): an instance never writes
 * to the real world (JSW-126), so its screens show every action disabled. Null while the session loads and without a
 * provider.
 */
export function useInstance(): string | null {
  return useContext(AuthContext)?.session?.instance ?? null;
}

/** Where an instance runs (JSW-126): its N, the station's name and the main app's UI; null for the main app. */
export function useInstanceSite(): { n: string; station: string; mainUrl: string } | null {
  const session = useContext(AuthContext)?.session ?? null;
  if (session === null || session.instance === null) return null;
  return { n: session.instance, station: session.station, mainUrl: session.main_url };
}
