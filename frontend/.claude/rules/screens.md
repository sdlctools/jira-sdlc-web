---
paths:
  - "src/views/**"
  - "src/data/**"
---

# Writing a screen

Loaded when you work anywhere in `src/views/`. Adding the route and the sidebar entry is in
`shell-and-navigation.md` §5; this file is the screen itself.

## 1. Shape

- **Build from the design system** (`design-system.md` §1, `docs/design/README.md`, the gallery at `/dev/design`):
  a list is `DataTable`, a confirm is `ConfirmDialog`, an empty list is `EmptyState`, a missing record `MissState`,
  a field is `TextInputField` / `SelectField` / …, an outcome `useSnackbar()`. Write a new component only when none
  fits, and then in the design system with its gallery (`docs/design/adding-a-component.md`).

- One file per routed screen, `src/views/<module>/<Name>Main.tsx`, default export. Pieces only that screen uses sit
  beside it in the same folder; pieces two modules share go to `views/shared/`, and domain-free ones to
  `design-system/components/` (`design-system.md`).
- Start with `<ScreenHeader title={t("pages.<name>")} subtitle=... actions=... />`. It renders the page's visible
  `h1` and tells the shell to drop its hidden one. A screen without a visible title renders nothing and the shell's
  hidden `h1` stays.
- A screen showing one record (an item, a document) calls `usePageTitle(record?.name)` near the top, before any early
  return, with whatever it knows so far (`undefined` while loading). The page title becomes
  `"<name> — <screen> — <app>"`.
- The shell gives `<main>` its padding and scrolling. Don't set `height: 100vh` or a second scroll container for the
  whole screen; an inner region that scrolls on its own needs `minHeight: 0` on its flex ancestors.
- Settings is one screen with a tab per route segment (`/settings/:tab`, `SettingsMain.tsx`): a new tab is an entry in
  its `TABS`, a `<Name>Tab.tsx` beside it (as `AppearanceTab.tsx`) and a branch in the render (Settings is reached from the header's gear, not the sidebar; with a second tab it needs tabs of its own on the screen). An unknown tab redirects to the first.

## 2. Text and direction

- Every user-facing string through `useTranslation().t`, with keys in **both** `locales/en.ts` and `he.ts`, grouped
  under the screen's name. Interpolate with `{{name}}`; i18next's escaping is off because React escapes.
- Logical properties only (`paddingInlineStart`, `marginInlineEnd`, `textAlign: "start"`). Icons that point a
  direction (arrows, chevrons for back/forward) must flip in RTL; MUI icons don't flip by themselves.
- Content that is LTR whatever the language (an id, a file path, a CLI flag, a timestamp like `00:12.5`) gets the
  `dir="ltr"` **attribute**, not `direction: ltr` in `sx` (the RTL plugin flips that declaration), and
  `fontFamily: "monospace"` from `theme.typography.fontFamilyMonospace` where it is machine text.
- Scripts, segments and labels the user writes are data, not chrome: show them as written, and give multi-line text
  `dir="auto"` so a Hebrew script reads right-to-left inside an English UI and vice versa.

## 3. Unsaved work

A screen holding edits in memory (an editor, a half-filled form) calls `useUnsavedWorkGuard(dirty)` from
`views/main/unsavedWork.ts`. While `dirty` is true the browser asks before reload/close, and the language switch asks
before remounting the screen. Pass `false` as soon as the work is saved.

## 4. The examples

`views/items/` over `data/sampleItems.ts` shows each pattern once; copy from it, then delete it
(`CLAUDE.md`, "Starting a new app"):

| Screen | Route | Shows |
| --- | --- | --- |
| `ItemsMain.tsx` | `/items` | A list: `ScreenHeader` with an action, a table whose names link to each record's page, a status as a palette-coloured chip, dates through `Intl.DateTimeFormat(i18n.language)` (`itemFormat.tsx`) |
| `ItemMain.tsx` | `/items/:itemId` | A record's page: `usePageTitle(item?.name)` above the early return, a missing id handled in the screen, a back button whose arrow flips in RTL, data shown with `dir="auto"` |
| `NewItemMain.tsx` | `/items/new` | A form: `useUnsavedWorkGuard(dirty)`, fields with `slotProps.htmlInput.dir: "auto"`, submit disabled until valid, a success `Alert` |
| `about/AboutMain.tsx` | `/about` | A single-entry folder's screen; a list labelled by its heading |

## 5. Data from a server

The examples read a module (`data/sampleItems.ts`); a real app swaps it for a client. Keep that shape:
- Put the client in `src/api/` (base URL from `import.meta.env.VITE_API_BASE_URL`, declared in `src/globals.d.ts`
  and documented in the README), with typed functions per resource. Screens call those functions, never `fetch`
  with a hand-written URL, so a test mocks the module (`testing.md`).
- Take the types from the server's schema (OpenAPI, if it has one) rather than guessing field names.
- Show loading, empty and error states. Work the server does in the background changes status on its own: refresh or
  poll rather than assuming a request finishes it.
- Server error messages are usually English: show them as data (`dir="auto"`), next to a translated explanation.
