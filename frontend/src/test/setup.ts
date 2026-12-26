import "@testing-library/jest-dom/vitest";
import { afterEach, vi } from "vitest";
import { cleanup, configure } from "@testing-library/react";

// i18next is initialised by importing it, as `main.tsx` does: a component's
// `useTranslation` finds the catalogs whether or not its test imports it.
import i18n from "../i18n";
import { resetDatabaseDown } from "../api/databaseDown";
import { resetEventHub } from "../api/events";
import { resetTabVisibility, uninstallEventSource } from "./eventSource";

/*
  How long a `findBy…` / `waitFor` waits: 5 s, not testing-library's 1 s —
  for the reason `vite.config.ts` raises the per-test timeout. A wait that is
  met returns at once, so only a real miss takes longer to report.
*/
configure({ asyncUtilTimeout: 5_000 });

// MUI's colour-scheme provider and `useMediaQuery` read `matchMedia`, which
// jsdom does not implement. Every query answers no — a wide window, light
// system, no reduced motion. A test that needs another answer spies on it
// (`test/reducedMotion.ts`, `test/viewport.ts`).
//
// Installed anew after each test as well: a stub is a `mockImplementation` on
// this same mock function (`vi.spyOn` of a mock returns the mock), which
// `vi.restoreAllMocks()` does not take back — the next test in the file
// would still be in the narrow window.
const installMatchMedia = () => {
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
};
installMatchMedia();

// jsdom ships no ResizeObserver; MUI's autosizing parts construct one.
if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof globalThis.ResizeObserver;
}

// jsdom lays nothing out, and its Range has no rects; CodeMirror (the merge screen's editor) measures text with them.
const noRect = (): DOMRect => ({ x: 0, y: 0, top: 0, left: 0, bottom: 0, right: 0, width: 0, height: 0, toJSON: () => ({}) });
if (typeof Range.prototype.getClientRects !== "function") {
  Range.prototype.getClientRects = () => ({ length: 0, item: () => null, [Symbol.iterator]: [][Symbol.iterator] }) as unknown as DOMRectList;
}
if (typeof Range.prototype.getBoundingClientRect !== "function") Range.prototype.getBoundingClientRect = noRect;

/*
  Every test starts where a first visit does: nothing rendered, nothing stored
  (the language, the theme, MUI's colour mode), English, at `/`. The language
  switch rewrites the address with `history.replaceState`, so the address is
  put back too.
*/
afterEach(async () => {
  cleanup();
  // The tab's event stream (JSW-42): a new hub, no fake EventSource left behind (`eventSource.ts`).
  uninstallEventSource();
  resetTabVisibility();
  resetEventHub();
  resetDatabaseDown();
  vi.restoreAllMocks();
  installMatchMedia();
  localStorage.clear();
  window.history.replaceState(null, "", "/");
  await i18n.changeLanguage("en");
});
