import { useCallback, useState } from "react";

/** Where the reader's choice of a wide or a narrow sidebar is kept. */
export const SIDEBAR_STORAGE_KEY = "jsw.sidebar";

const readStoredCollapsed = (): boolean => {
  try {
    return localStorage.getItem(SIDEBAR_STORAGE_KEY) === "collapsed";
  } catch {
    return false;
  }
};

const storeCollapsed = (collapsed: boolean): void => {
  try {
    localStorage.setItem(SIDEBAR_STORAGE_KEY, collapsed ? "collapsed" : "expanded");
  } catch {
    // Private mode or a full quota: the choice still applies to this visit.
  }
};

/**
 * What decides the sidebar's width on a screen, in order:
 * 1. what the reader did with the toggle **on this screen**, if the screen
 *    asks for a collapsed sidebar (`override`: theirs until they leave it);
 * 2. the screen's own request (`handle.sidebar: "collapsed"`);
 * 3. the reader's standing choice (`preference`, kept across visits).
 */
export const sidebarCollapsedFor = (
  screenAsksCollapsed: boolean,
  preference: boolean,
  override: boolean | undefined,
): boolean => (screenAsksCollapsed ? (override ?? true) : preference);

/**
 * **The sidebar, wide or narrow** — a rail of icons when collapsed
 * (`Sidebar.tsx`). The reader's toggle sets their standing choice, kept for
 * the next visit. A screen that needs the room asks for the narrow one in its
 * route's `handle` (`routeHandle.ts`): it opens collapsed whatever the choice,
 * the reader can still widen it there, and leaving the screen gives the
 * sidebar back as the reader likes it — a screen's request never rewrites
 * their choice.
 *
 * `screenId` is the screen's identity (`screenIdOf`): the reader's override
 * lasts while it stays the same.
 */
export const useSidebarCollapsed = (screenId: string, screenAsksCollapsed: boolean): [collapsed: boolean, toggle: () => void] => {
  const [preference, setPreference] = useState(readStoredCollapsed);
  const [override, setOverride] = useState<{ screenId: string; collapsed: boolean } | null>(null);

  // The override is the reader's for one stay on one screen: leaving the screen ends it
  // (adjusted during render, so coming back never paints the old width first).
  if (override !== null && override.screenId !== screenId) setOverride(null);
  const current = override?.screenId === screenId ? override.collapsed : undefined;
  const collapsed = sidebarCollapsedFor(screenAsksCollapsed, preference, current);

  const toggle = useCallback(() => {
    if (screenAsksCollapsed) {
      setOverride({ screenId, collapsed: !collapsed });
      return;
    }
    setOverride(null);
    setPreference(!collapsed);
    storeCollapsed(!collapsed);
  }, [screenAsksCollapsed, screenId, collapsed]);

  return [collapsed, toggle];
};
