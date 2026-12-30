---
paths:
  - "src/**/*.test.ts"
  - "src/**/*.test.tsx"
  - "src/test/**"
  - "vite.config.ts"
  - "tsconfig.test.json"
---

# Tests

Loaded when you work on a test, `src/test/` or the Vitest config. The set-up is a trimmed port of the reference app's
(`~/projects/chess-app/chessapp-analyze-v1` on the author's machine: `vite.config.ts` `test`, `src/test/`).

## 1. Running and grouping

Vitest 4 on jsdom, configured in `vite.config.ts` (`test`), with `globals: true` (imports from `vitest` are still
written out). Two projects, split **by file name**, so a test never moves to join one:

| Group | Files | What | Command |
| --- | --- | --- | --- |
| `unit` | `src/**/*.test.ts`, `extension/*.test.js` | Pure logic: nothing renders; the Chrome extension | `yarn test:unit` |
| `ui` | `src/**/*.test.tsx` | Components and screens rendered on jsdom | `yarn test:ui` |

`yarn test:run` runs both once — about 2,000 tests in ~15 s — (the gate, with `yarn lint` and `yarn build`); `yarn test` watches;
`yarn test:coverage` adds v8 coverage. A test file sits beside what it tests (`Sidebar.tsx` → `Sidebar.test.tsx`).
Test files are type-checked by `tsconfig.test.json` (part of `tsc -b`, so `yarn build` fails on a test's type
error) and excluded from `tsconfig.app.json`.

## 2. What every test starts from — `src/test/setup.ts`

- jest-dom matchers; `asyncUtilTimeout` 5 s (per-test timeout is 20 s in the config).
- **The time zone is UTC**, whatever the PC's or the shell's (`test.env` in `vite.config.ts`, checked by
  `src/test/timeZone.test.ts`). So a fault that shows only in another zone, a time shown or saved as UTC, shows in no
  run unless a test sets the zone itself: `vi.stubEnv("TZ", "Asia/Jerusalem")`, put back in `onTestFinished`
  (`LeadTab.test.tsx`; `timeScale.test.ts` does it by hand). A screen that converts a time needs such a test.
- i18next initialised (imported, as `main.tsx` does), in English.
- `matchMedia` stubbed: **every query answers no** — a wide window, a light system, no reduced motion. Installed anew
  after each test, so a stub (`stubNarrowViewport`, `stubReducedMotion`) lasts for its own test only.
- `ResizeObserver` stubbed (MUI's autosizing parts construct one).
- `Range.getClientRects` / `getBoundingClientRect` stubbed (empty rects): CodeMirror, the merge screen's editor,
  measures text with them. An editor's text is read with `EditorView.findFromDOM(box.closest(".cm-editor"))`, its
  textbox is the content element (`role="textbox"`, `aria-readonly` when read only), not an `<input>`.
- After each test: unmount, `vi.restoreAllMocks()`, `localStorage.clear()` (the language, the theme, MUI's colour
  mode), the address back to `/`, the language back to English, a new event hub, no fake `EventSource`, the tab
  visible. So a test that changes any of them needs no cleanup.
- No `EventSource` (jsdom has none): the app's event stream (`api/events.ts`, JSW-42) is never up, so every screen
  keeps its fallback poll. A test of the live path installs the fake (`eventSource.ts`, below).

## 3. Helpers — `src/test/`

| Helper | Use |
| --- | --- |
| `renderApp(path)` (`renderApp.tsx`) | The real route table under a memory router, in the app's theme: shell + sidebar + screen. Returns `router` too (`router.state.location.pathname`, `router.navigate`). No language prefix: set the language with `i18n.changeLanguage` before rendering. |
| `expectNoAxeViolations(context, options?)` (`axe.ts`) | Fails on any WCAG 2.2 A/AA violation in `context`. `color-contrast` and `target-size` are off (jsdom paints and lays out nothing). For a whole page pass `document.documentElement` and `{ enable: PAGE_STRUCTURE_RULES }`. |
| `stubNarrowViewport()` (`viewport.ts`) | Every `max-width` query answers yes: the shell is under its breakpoint and the sidebar is a drawer. |
| `stubReducedMotion()` (`reducedMotion.ts`) | `prefers-reduced-motion: reduce` answers yes. |
| `installEventSource()`, `openEventStream()`, `openStreams()`, `setTabHidden(hidden)`, `appEvent({type, …})` (`eventSource.ts`) | A fake `EventSource` for one test: the tab's one stream (`stream.send(appEvent(…))`, `stream.fail()`), which also carries a followed run's lines (`runs=` in its URL; `send({run, line, offset, entries}, { event: "line" })`, `{ event: "run_end" }`); `setTabHidden` hides or shows the tab (the stream closes, and resumes from its last id). With the stream up, or the tab hidden, a screen must not poll: advance the timers and count the API mock's calls (`mockClear()` it first: a module mock's calls outlive `restoreAllMocks`). |
| `pasteInto(field, text)` (`pasteInto.ts`) | Fills a field in one go. `userEvent.type` sends each key through the whole form, which redraws every time: a form's worth of values took seconds, and ran out of the 20 s on a busy PC. Use it where the test is about what the form does with its values, and **type one field all the same**: pasted whole, a form nobody can type into passes. A test of what happens while one types keeps `type`. |

To render one component rather than the app, wrap it in `<AppThemeWithLang>` (and a `MemoryRouter` if it links), as
`Sidebar.test.tsx` does.

## 4. What is covered

| File | Covers |
| --- | --- |
| `lib/languagePath.test.ts`, `i18n.test.ts` | The language prefix maths; `asAppLanguage`; the stored language |
| `locales/locales.test.ts` | Same keys in both catalogs, nothing left untranslated or empty, and every key the sidebar, the routes' titles and the themes' names use exists in both |
| `views/main/navTree.test.ts` | The builder and both folds on a fixture; `folderPath`/`folderChain`; the shipped tree's shape |
| `views/main/routeHandle.test.ts` | Title key, screen identity, page title composition |
| `routes.test.tsx` | Every screen route has a `pages.*` title; every sidebar entry has its own route; `*` is last |
| `design-system/themes/registry.test.ts` | The registry's ids, labels, fallbacks, required accessibility colours |
| `design-system/themes/contrast.test.ts` | **Every theme at WCAG AA in light and dark** (`contrast.ts`: text 4.5:1 on page/paper/sunken and on a hovered row, `contrastText` on each palette colour, the focus ring and control border 3:1) |
| `theme/AppThemeWithLang.test.tsx` | Direction, MUI locale and `dir`/`lang` follow the language; the theme choice (stored, unknown ids ignored); reduced motion |
| `theme/LanguageSwitch.test.tsx` | Switching rewrites the address (query and hash kept) and stores the choice; the confirm while work is unsaved |
| `views/main/Sidebar.test.tsx` | The open chain follows the route; `aria-current`; one folder open; nesting; axe |
| `views/main/sidebarCollapse.test.tsx` + `sidebarState.test.ts` | The rail of icons and its folder menus; the collapse toggle and its stored choice; a screen that asks for the rail; Settings in the header |
| `views/main/Layout.test.tsx` | Landmarks, page title and `main`'s name, one `h1`, focus on navigation, skip link, colour toggle, not-found, the drawer under the breakpoint, the home cards, whole-page axe |
| `views/items/items.test.tsx` | The examples: list links and localized dates, a record's page title and missing id, the back link, the form's validation and its unsaved-work guard with the language switch, About as one row; axe on each |
| `views/settings/AppearanceTab.test.tsx` | Redirects to the tab, theme radios (apply, store, reopen), colour mode incl. system, axe |
| `views/settings/ProfilesTab.test.tsx` | Settings → Worker profiles: the table read only without staff, create (a field's refusal), edit, retire and bring back, axe |
| `design-system/**/<Name>.test.tsx` | Each of the 72 components: its roles and names, keyboard, every variation's prop, its ids, axe — the bulk of the suite |
| `design-system/components/conventions.test.ts`, `patterns/conventions.test.ts` | The house rules over the source, per component (`src/test/tierConventions.ts`, see `design-system.md` §3) — most of the `unit` group's ~1,500 tests |
| `design-system/components/a11y.test.tsx` | The accessibility contract: required names (`@ts-expect-error` cases), announcements, keyboard |
| `design-system/gallery/DesignGallery.test.tsx`, `discover.test.ts` | The gallery: discovery and grouping, the menu tree, landing on the first page, the theme / scheme / direction switches |

## 5. Writing a test

- Query by **role and accessible name** (`getByRole("link", { name: "About" })`), as a screen reader would; use
  `getByTestId` only for what has no role (a preview, a container). Names are the English catalog's strings; a
  Hebrew test switches language first and uses Hebrew names.
- Interact with `userEvent.setup()`, not `fireEvent`.
- A new screen gets at least: it renders under its route with its `h1` and page title, its main interaction, and
  `expectNoAxeViolations` over it. Add a Hebrew case when it has its own layout (anything not mirrored by the shell).
- Mock data at the module boundary, not `fetch`: today `data/sampleItems.ts`, later the client in `src/api/`
  (`vi.mock("../../api/items")`); screens never call `fetch` directly, so the module is the seam.
- **jsdom can't check visuals**: no layout, no painting, and MUI's colours and fonts are CSS variables jsdom does not
  resolve (`getComputedStyle` returns `var(...)` or the user-agent default). Colours are covered by `contrast.test.ts`;
  layout, RTL mirroring and fonts are checked in a real browser (`CLAUDE.md`, "Verifying in a browser").
- A contrast failure is fixed in the theme's tokens with the smallest change, never by loosening the check.
