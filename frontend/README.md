# react-mui-app-boilerplate-2026

A starting point for a React app: React 19 + TypeScript (Vite), MUI 9, react-router 8 and i18next, with Vitest tests
and Claude Code docs (`CLAUDE.md`, `.claude/rules/`).

- **Shell:** header (brand, language, light/dark), a sidebar of folders that follows the route (a drawer on narrow
  windows), body and footer; page titles, one `h1` per page, focus moved on navigation, a skip link.
- **Languages:** English and Hebrew. The language is in the URL (`/he/items`; English is unprefixed) and Hebrew
  mirrors the whole layout right-to-left.
- **Themes:** default, high contrast and console, each with a light and a dark scheme, picked in Settings → Appearance
  and remembered. A test holds every theme to WCAG AA contrast.
- **Design system:** 68 base components in 12 sections and 4 patterns (`DataTable`, `TreeView`, `TreePicker`,
  `UploadPanel`), each with tests, docs (`docs/design/`) and a **live gallery** at `/dev/design` in `yarn dev`
  (every variation under any theme, light/dark, LTR/RTL; dev-only, never in a build).
- **Examples:** a list, a record's own page and a form that guards unsaved work, over sample data
  (`src/views/items/`), plus Home, About and a not-found page.

```bash
yarn              # install (Yarn classic 1.x, yarn.lock; don't mix in npm)
yarn dev          # http://localhost:5173
yarn build        # type-check + production build into dist/
yarn lint         # oxlint
yarn test         # Vitest, watching; yarn test:run once, yarn test:unit / test:ui one group
```

## Starting a new app

1. Copy without history: `git archive HEAD | tar -x -C ../my-app`, then `cd ../my-app && yarn`.
2. Rename: `package.json` `name`; `app.brandText` in `src/locales/en.ts` and `he.ts`; `<title>` in `index.html`; the
   favicon; the `localStorage` keys `app.language` (`src/i18n.ts`) and `app.theme` (`src/theme/themeChoice.ts`).
3. Replace the examples (`src/views/items/`, `src/data/sampleItems.ts`, their routes, nav entries, catalog keys and
   the tests that name them) with your screens.
4. `yarn test:run && yarn lint && yarn build`, then `git init -b main` and push to your repo.

`CLAUDE.md` has the same checklist in more detail, for Claude Code.

## What is where
| Path | What |
|---|---|
| `src/routes.tsx` | Every route. Each has `handle.title` (a `pages.*` key): page title, `main` landmark name, hidden `h1`. |
| `src/views/main/` | The shell: `Layout.tsx` (header, sidebar rail / drawer, body, footer), `Sidebar.tsx` (folder tree, one open chain that follows the route) |
| `src/views/main/navFolders.ts`, `navItems.ts` | The sidebar's folders and screens. Adding a screen = a route + an entry in `navItems()` + a string in both catalogs. `singleEntry` folds a one-screen folder into a row; `pinToBottom` puts a folder at the sidebar's foot. |
| `src/i18n.ts`, `src/languages.ts`, `src/lib/languagePath.ts` | Languages. A stored choice redirects an unprefixed address before the first render. |
| `src/locales/en.ts`, `he.ts` | The catalogs. `he` is typed as `typeof en`, so a missing key is a compile error. |
| `src/theme/` | `AppThemeWithLang` (direction, RTL emotion cache, MUI locale and the theme choice, all from one place) and the header's switches. The language switch asks first while a screen declares unsaved work (`useUnsavedWorkGuard`). |
| `src/design-system/` | Themes (`themes/`: data, `registry.ts`, `contrast.ts`), the theme builder with the accessibility overrides, the base components (`components/<section>/`), the patterns (`patterns/<section>/`) and the gallery (`gallery/`). Docs: `docs/design/`. |
| `src/views/items/`, `src/data/sampleItems.ts` | The examples. |
| `src/test/` | Vitest setup and helpers: `renderApp(path)`, `expectNoAxeViolations`, viewport and reduced-motion stubs. |

## Conventions
- Use logical CSS properties (`paddingInlineStart`, `marginInlineEnd`, `borderInlineEnd`), never left/right, so a
  screen mirrors under Hebrew without changes.
- No literal UI text: every string is a key in both catalogs. User data is shown as written, with `dir="auto"`.
- Colours from the theme's palette, never hex literals in components.
- UI from the design system first: a section's `index.ts` (`design-system/components/dialogs`), never a deep import.
  A new component is a folder with its test, gallery and doc heading (the conventions tests enforce it).
- A screen with a visible title renders `ScreenHeader` (it takes over the page's `h1`); one that shows a record calls
  `usePageTitle(name)` to put it in the page title.
