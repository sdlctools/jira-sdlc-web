import { vi } from "vitest";

/**
 * **A narrow window** — every `max-width` media query answers yes, so the
 * shell is under its breakpoint (`useShellCompact`) and the sidebar is a
 * drawer; every other query still answers no, as `setup.ts`'s stand-in does.
 * Until the test's `vi.restoreAllMocks()` (`setup.ts` runs it after each test).
 */
export const stubNarrowViewport = () =>
  vi.spyOn(window, "matchMedia").mockImplementation((query: string) => ({
    matches: /max-width/.test(query),
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
