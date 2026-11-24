# react-mui-app-boilerplate-2026

A boilerplate for a Vite + React 19 + TypeScript app on MUI 9, react-router 8 and i18next. Clone it to start a new
app: the shell, the themes, two languages (one right-to-left), the accessibility baseline, the tests and these Claude
docs are in place, a library of components comes with a live gallery, and a few example screens show the patterns a
real screen needs.

The shell was ported from `~/projects/chess-app/chessapp-analyze-v1` (on the author's machine) and first used in
`talking-frontend`; the design system and its gallery come from the same reference. When the reference has something
this boilerplate lacks (a theme editor, a few competition-specific tables), port it from there rather than writing a new
one.

What ships:
- **Shell:** a header (brand; at its end language, light/dark, settings), a sidebar of folders that follows the
  route (a drawer on narrow windows; collapsible to a rail of icons, by its last row or by a screen that asks:
  `handle.sidebar`), the body, a footer; page titles, one `h1`, focus on navigation, a skip link.
- **Languages:** English and Hebrew, the language in the URL (`/he/...`), right-to-left mirroring.
- **Themes:** default, high contrast and console, each light and dark, picked in Settings → Appearance and checked for
  WCAG AA contrast by a test.
- **Design system** (`src/design-system/`, [`docs/design/README.md`](docs/design/README.md)): 68 base components in
  12 sections (dialogs, tables, forms, autocompletes, feedback, states, toolbars, navigation, tabs, menus, lists, cards)
  and 4 patterns (`DataTable`, `TreeView`, `TreePicker`, `UploadPanel`), each with its tests, gallery demos and doc.
  The **gallery** (`/dev/design`, dev-only, the sidebar's *Development* folder) shows every variation under any theme,
  scheme and direction.
- **Example screens** (`views/items/`, over `data/sampleItems.ts`): a list with links, a record's own page that adds
  its name to the page title, a form that guards unsaved work. Plus Home (a card per sidebar section), About (a
  single-entry folder), Settings → Appearance and a not-found page.

## Starting a new app from this boilerplate

1. Copy the files (not `.git`): `git archive HEAD | tar -x -C <new-folder>`, or clone and drop `.git`. Then `yarn`.
2. Rename: `name` in `package.json`; `app.brandText` in **both** `src/locales/en.ts` and `he.ts`; `<title>` in
   `index.html`; the favicon in `public/`; the logo icon in `views/main/Layout.tsx` (`AppsRoundedIcon`).
3. Rename the `localStorage` keys so two apps on one origin don't share preferences: `LANGUAGE_STORAGE_KEY`
   (`app.language`, `src/i18n.ts`), `THEME_STORAGE_KEY` (`app.theme`, `src/theme/themeChoice.ts`) and
   `SIDEBAR_STORAGE_KEY` (`app.sidebar`, `src/views/main/sidebarState.ts`).
4. Replace the examples: delete `src/views/items/`, `src/data/sampleItems.ts`, their routes in `src/routes.tsx`,
   their entries in `navItems()`/`navFolders()`, and the `items`/`nav.items`/`nav.newItem`/`pages.item*` keys in both
   catalogs; then the About screen if it isn't wanted. Add real screens (`shell-and-navigation.md` §5).
5. Update the tests that name the example pages (`views/main/Sidebar.test.tsx`, `Layout.test.tsx`, `navTree.test.ts`
   "the shipped tree", `routes.test.tsx`), and this file, `README.md` and the rules where they describe the examples.
6. Keep the design system and the gallery (they never reach a production build). Drop a component nobody will need
   with its folder, its `export *` line and its doc heading.
7. Languages: to drop Hebrew or add another, see `theming-and-languages.md` §5.
8. `yarn test:run && yarn lint && yarn build`, then `git init -b main`, commit, add the remote, push.

## Where the detail is

This file is what every session needs. The rest is in `.claude/rules/`, each file loaded only when the work touches
its `paths:`, so **Read one by hand** when the question is its subject but the files you are on are not:

| File | Loads when you work on | Covers |
| --- | --- | --- |
| [`shell-and-navigation.md`](.claude/rules/shell-and-navigation.md) | `src/views/main/`, `src/routes.tsx`, `src/App.tsx` | The layout, the sidebar tree, routes and their `handle`, page titles and focus, **adding a screen** |
| [`theming-and-languages.md`](.claude/rules/theming-and-languages.md) | `src/theme/`, `src/design-system/theme(s)/`, `src/i18n.ts`, `src/languages.ts`, `src/lib/languagePath.ts`, `src/locales/`, `src/main.tsx` | The themes and the stored choice, light/dark, direction and RTL, the language in the URL, the catalogs, **adding a theme or a language** |
| [`design-system.md`](.claude/rules/design-system.md) | `src/design-system/components/`, `patterns/`, `gallery/`, `src/views/shared/`, `src/views/dev/`, `docs/design/` | **Use it before writing UI**; tiers and imports; the house rules the conventions tests enforce; the gallery; porting more |
| [`screens.md`](.claude/rules/screens.md) | `src/views/**`, `src/data/**` | How a screen is written: its title, strings, unsaved work, mirroring, data from a server |
| [`testing.md`](.claude/rules/testing.md) | `src/**/*.test.ts(x)`, `src/test/`, `vite.config.ts` | Vitest's two groups, the helpers, what each existing test covers, how to test a screen, what jsdom can't check |

## Commands

The package manager is **Yarn classic (1.22, `yarn.lock` v1)**; never run `npm install` here (it would write a
`package-lock.json` beside `yarn.lock`). On the author's machine Node comes from `fnm`, so run these from a shell
where it is on `PATH`.

```bash
yarn              # install
yarn dev          # http://localhost:5173
yarn build        # tsc -b, then vite build into dist/ (the >500 kB chunk warning is MUI; expected)
yarn lint         # oxlint (.oxlintrc.json)
yarn test:run     # every test once (Vitest: `unit` = *.test.ts, `ui` = *.test.tsx); `yarn test` watches
yarn test:unit    # pure logic only, ~2 s
yarn test:ui      # components and screens on jsdom
yarn test:coverage
```

Before calling a change done: `yarn test:run`, `yarn lint` and `yarn build` (which is also the type-check, test files
included via `tsconfig.test.json`). A change to behaviour comes with a test; a new screen with at least one
(`testing.md`).

## Layout of the source

```text
src/
  main.tsx, App.tsx           boot: i18n first, then the theme provider, then one router per language
  routes.tsx                  every route; each names its screen in handle.title
  i18n.ts, languages.ts       i18next set-up and the language list (en, he)
  lib/languagePath.ts         the language prefix in the URL (/he/...)
  locales/en.ts, he.ts        the catalogs; he is typed as typeof en
  theme/                      AppThemeWithLang (theme choice + direction + MUI locale), themeChoice, the header's switches
  design-system/theme/        buildTheme, the RTL/LTR emotion caches, the accessibility overrides, MUI type augmentation
  design-system/themes/       themes as data (default, highContrast, console), registry.ts, knobs → overrides, contrast.ts
  design-system/components/   base components, one folder per section (dialogs/, tables/, forms/, …), each section's index.ts its surface
  design-system/patterns/     whole widgets composed from them: tables/DataTable, trees/TreeView + TreePicker, forms/UploadPanel
  design-system/gallery/      the gallery: DesignGallery, discovery of *.gallery.tsx, WithState / WithHook / DialogFrame
  views/main/                 the shell: Layout, Sidebar, nav registries, route handle, page title, unsaved work
  views/shared/               ScreenHeader, PlaceholderScreen
  views/<module>/             screens: home/, items/ (the examples), about/, settings/, dev/design/ (the gallery's route)
  data/sampleItems.ts         the examples' data — replace with a real source
  test/                       Vitest setup and helpers, tierConventions.ts (the design system's house rules)
docs/design/                  the design system's docs: README (tiers, sections, rules, gallery), a doc per section, adding-a-component
```

## Core principles

- **Everything mirrors.** Hebrew is right-to-left, so use logical properties (`paddingInlineStart`, `marginInlineEnd`,
  `borderInlineEnd`, `insetInlineStart`), never left/right. MUI's own `ml`/`mr`/`left` are flipped by the RTL
  stylis plugin, but logical properties are clearer and are what the code uses. Direction-bearing icons (back,
  forward) flip by hand (`views/items/ItemMain.tsx`, `BackIcon`).
- **No literal user-facing text.** Every string is a key in `src/locales/en.ts` *and* `he.ts`. The Hebrew catalog is
  typed as `typeof en`, so a missing key fails `yarn build`. Data (names, descriptions a user wrote) is not chrome:
  show it as written, with `dir="auto"`.
- **One owner for the look.** `AppThemeWithLang` derives direction, the emotion cache and the MUI locale from the
  language and holds the theme choice; do not add a second `ThemeProvider` or `CacheProvider` that sets any of them.
- **Colours come from the theme**: `text.secondary`, `background.sunken`, `primary.main` in `sx`, or a palette name
  as a component's `color` (`StatusChip`), never a hex literal in a component. Light and dark are CSS variables, so a
  colour read from the palette follows the toggle and every theme for free.
- **Accessibility is WCAG 2.2 AA**, and the shell and shared components carry most of it (see `design-system.md`).
  Icon-only buttons go through `IconAction` (its `label` is the accessible name and the tooltip).

## MUI questions: use the mui-mcp server

1. Call `useMuiDocs` for the package the question is about.
2. Call `fetchDocs` for anything more, using only URLs from the content it returned.
3. Repeat until you have what you need, then answer from that content. This project is on **MUI 9**; do not answer
   from memory of older versions (`slotProps` replaced most `*Props` props).

## Verifying in a browser

The assistant can't look at the running app directly. Check behaviour with a headless Playwright script against
`yarn dev`. Playwright is not a dependency here: on the author's machine `require` it from
`~/projects/chess-app/chessapp-analyze-v1/node_modules/playwright`; elsewhere install it outside the repo. Keep the
script outside this repo (`/tmp/...`) and collect console errors as well as screenshots. Prefer DOM checks (URL,
`document.title`, `dir`, roles and names) to screenshots; take screenshots for layout and RTL questions, and wait
out MUI's transitions before one (a button's enabled colour fades in).

## Git

Repo `git@github.com:kantorv/react-mui-app-boilerplate-2026.git`, branch `main`. Commit and push only when asked.
