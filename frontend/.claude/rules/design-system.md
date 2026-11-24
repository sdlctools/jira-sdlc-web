---
paths:
  - "src/design-system/components/**"
  - "src/design-system/patterns/**"
  - "src/design-system/gallery/**"
  - "src/views/shared/**"
  - "src/views/dev/**"
  - "docs/design/**"
---

# The design system and its gallery

Loaded when you work on `src/design-system/` (components, patterns, gallery), `src/views/shared/`, the gallery's route
or `docs/design/`. The full reference is [`docs/design/README.md`](../../docs/design/README.md) (tiers, sections, the
component rules, the gallery) and [`docs/design/adding-a-component.md`](../../docs/design/adding-a-component.md) (the
checklist); each section's components are documented in `docs/design/sections/<section>.md`. This file is what a
session must not get wrong.

## 1. Use it before writing UI

Before a screen hand-builds a table, a dialog, a field, an empty state or a menu, look it up: the gallery
(`yarn dev` → sidebar *Development* → *Design system*, `/dev/design`) shows every component and variation live, and
`docs/design/README.md` lists them by section. **A screen imports a section's `index.ts`**
(`design-system/components/dialogs`), never a component's file.

Wrapped MUI jobs come from here, not from MUI directly, in screens: `BaseDialog`/`ConfirmDialog`/`FormDialog`/…
instead of `Dialog`; `TableFrame` + cells or the `DataTable` pattern instead of a bare `Table`; `PanelTabs` instead of
`Tabs`; `IconAction` instead of `IconButton` + `Tooltip`; `SelectField`, `SwitchField`, `SliderField`… instead of the
raw inputs; `useSnackbar()` (the provider is in `AppThemeWithLang`) instead of a `Snackbar` of one's own. Layout
atoms (`Box`, `Stack`, `Typography`, `Paper`, `Button`) are fine directly. (The example screens in `views/items/`
predate the library and use MUI's `Table` directly — fine as a minimal example, but a real list screen should use
`DataTable`.)

## 2. Tiers and placement

| Tier | Folder | Knows the domain | Reads stores / routes |
| --- | --- | --- | --- |
| Screens | `src/views/<module>/` | yes | **yes — the only one** |
| Patterns | `src/design-system/patterns/<section>/<Name>/` | no | no |
| Base | `src/design-system/components/<section>/<Name>/` | no | no |

- The design system knows **no record, no store, no route, no catalog**: words are props (a screen passes `t(...)`),
  a link is a `LinkTarget` (`components/link.ts`), colours are the theme's. It never imports from `src/views/`,
  `src/lib/` or `src/data/`. The router appears in two places only, by design: `useTableUrlState` (it keeps a
  table's sort and page in the URL) and the gallery (its pages are routes); `components/link.ts` merely names it in a
  comment.
- A base component never imports a pattern. A pattern composes base components.
- Something domain-specific but reusable across screens goes in `src/views/shared/` — or a new `src/blocks/` tier with
  its own gallery tier, as the reference app has (`DesignGallery` takes extra `tiers`; `tierConventions.ts` already
  supports a "blocks" tier with fixtures).

## 3. The house rules (checked by `conventions.test.ts` in each tier)

`src/test/tierConventions.ts` reads every source file as text and fails the suite when a component:
- is not a folder of `Name.tsx`, `Name.test.tsx`, `Name.gallery.tsx`, `index.ts`, re-exported from its section;
- lives in a section not registered in `components/sections.ts` (`SECTIONS`) or `patterns/sections.ts`
  (`PATTERN_SECTIONS`), or a registered section is empty;
- lacks a `testId` prop;
- writes a **colour literal** (`#fff`, `rgb(…)`) — palette keys only (`"text.secondary"`, `"divider"`), or `alpha()`
  over one;
- uses a **physical side** (`ml`, `mr`, `pl`, `pr`, `marginLeft`, `left:`, `textAlign: "left"`) — logical
  properties only;
- writes a literal `transition` (use `theme.transitions`, so reduced motion stops it);
- writes a `:focus-visible` rule without spreading `theme.mixins.focusRing`;
- has a gallery with no demo;
- has **no heading in its section's doc** (`## Name` in `docs/design/sections/<section>.md`, or
  `sections/patterns/<section>.md`).

So a new component is a folder, an `export *` line in its section's `index.ts`, a gallery, a test and a doc heading,
or the suite is red. Every table pattern (`…Table`) also takes the optional `paging` prop (`TablePaging`).

Not checked, but required (by review): a control's accessible name is a **required** prop (`VisibleLabel` or
`string`, with a `@ts-expect-error` case in its test — see `components/a11y.test.tsx`); a portalled part (dialog,
menu, popover) sets `dir` from the theme; a widget with non-page keys (a tree, a sortable table) takes a required
`hint`.

## 4. The gallery

- `*.gallery.tsx` default-exports `{ section, title, demos: [{ name, render }] }` (`gallery/types.ts`) and **declares
  no component** (the fast-refresh lint rule): live state via `WithState`, a hook via `WithHook`, an open dialog via
  `DialogFrame`. Discovery is `import.meta.glob` (`gallery/discover.ts`) — no registration.
- Demo data is generic and includes a **Hebrew** name wherever a reader's words show, for the RTL switch. Shared demo
  rows are `gallery/demoTable.tsx` (`DEMO_ROWS`, `demoTable`, `textCell`); a preview image stand-in is
  `gallery/demoPreview.tsx`.
- The preview builds its own theme (`buildTheme(theme, "light" | "dark", direction)` — one scheme, no CSS variables),
  emotion cache and `dir`; its switches never touch the app's theme. Its preview is a one-column grid
  (`minmax(0, 1fr)`), so a wide demo scrolls inside its frame.
- The route is `src/views/dev/design/DesignMain.tsx`, mounted by `routes.tsx`'s `devRoutes` through the route's own
  `lazy`, only under `import.meta.env.DEV`. The sidebar's *Development* folder is dev-only the same way
  (`navFolders`/`navItems`). Production builds contain none of it (`adding-a-component.md` §8 has the grep).
- `vite.config.ts` `optimizeDeps.entries` scans `src/**/*.tsx` so the gallery's MUI imports are pre-bundled; without
  it the first visit after a fresh install fails once with "Outdated Optimize Dep".
- The gallery's own words (titles, demo names) are English and not in the catalogs: it never ships.

## 5. Porting more from the reference

The reference (`~/projects/chess-app/chessapp-analyze-v1/src/design-system/`, on the author's machine) also has
`tables/Flag`, `tables/ResultMark` and the table patterns `StandingsTable`, `CrossTable`, `Bracket` — left out here as
competition-specific. To port one: copy its folder, add its `export *` to the section's `index.ts`, copy its doc
heading from the reference's `docs/design/sections/…`, strip ticket numbers (`CTA-…`) and domain examples from
comments, demos and test data, and run `yarn test:run` (the conventions test lists anything missing).
