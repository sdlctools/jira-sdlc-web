---
paths:
  - "src/views/main/**"
  - "src/routes.tsx"
  - "src/App.tsx"
---

# The shell, the sidebar and the routes

Loaded when you work on `src/views/main/`, `src/routes.tsx` or `src/App.tsx`. Ported from the reference app's
`views/main/` (`~/projects/chess-app/chessapp-analyze-v1/src/views/main/` on the author's machine), less its board
machinery.

## 1. The shell — `Layout.tsx`

`DefaultLayout` is the root route's element; every screen is a child route rendered through its `<Outlet />`.

```text
SkipLink                         first tab stop, visually hidden until focused; moves focus to <main>
Header (AppBar)                  [menu button, compact only] brand link to "/" ... LanguageSwitch, ColorModeIconDropdown, Settings
row
  sidebar rail, 280 px (56 px collapsed)  or, under the breakpoint, NavDrawer opened from the header (same <SideBar/> inside)
  <main id="main-content">       the screen; it scrolls, not the window; p: { xs: 2, md: 3 }
Footer                           version (__APP_VERSION__, from package.json via vite.config.ts)
```

- **One breakpoint**, `useShellCompact()` (`shellCompact.ts`, MUI `md`). It is a media query in JS because what
  changes is the element, not only its style: under it the rail is a drawer, mounted only while open.
- **The drawer closes** on every navigation (`location.key` changes, a link to the current route included) and when
  the window grows past the breakpoint. Both are adjusted **during render** against the last-seen value, not in an
  effect: an effect paints the open drawer for a frame first.
- The root box is `height: 100vh; overflow: hidden`, and every flex child that must shrink has `minHeight: 0` /
  `minWidth: 0`. Remove one and the row grows past the viewport instead of scrolling inside `<main>`.
- Under the breakpoint the brand name is `visuallyHidden`, not removed: it stays the home link's accessible name.

## 2. Routes — `routes.tsx` and `routeHandle.ts`

Every screen route carries `handle: { title: "pages.<name>" }` (a catalog key). The shell turns it into:
- the document title, `"<detail> — <screen> — <app>"` (`pageTitleOf`), rendered as `<title>` (React 19 hoists it);
- the `main` landmark's `aria-label`;
- a visually hidden `<h1>`, unless the screen renders its own (`useOwnPageHeading`, which `ScreenHeader` calls).

The title key is also the **screen's identity** (`screenIdOf`): moving to a route with a different title moves focus
to the new page's `h1` after a tick (so a screen reader announces it); moving between routes with the same title
(Settings tabs) leaves focus alone. Not on first load.

`pageTitle.ts` is a small external store (`useSyncExternalStore`) so a screen can add a record's name
(`usePageTitle(name)`) without re-rendering the shell. Both hooks are no-ops outside the shell.

A handle may also say `sidebar: "collapsed"`: the screen needs the room, so it opens with the sidebar narrowed
to its rail (`asksCollapsedSidebar`, §4). Use it for an editor, a canvas, a wide table. On a parent route it
covers its children.

The last child is `path: "*"` → `NotFoundMain`, inside the shell so the sidebar is still there. Keep it last.

One screen is outside the shell: `/projects/:slug/playgrounds/:instanceId/chat` (`PlaygroundPanelMain`), which the
Chrome extension's side panel frames (`extension/README.md`). It renders its own `<title>`, `<main>` and `h1`.

Static segments rank above dynamic ones regardless of order (`/items/new` beats `/items/:itemId`).

## 3. One router per language — `App.tsx`

The language is in the URL (see `theming-and-languages.md`), and a router can't change its `basename`, so `routerFor`
makes a new browser router when the language changes and disposes the old one. `RouterProvider` is keyed on the
language, so screens **remount** on a language switch. That is why the switch asks first while a screen holds unsaved
work (`unsavedWork.ts`).

Links inside the app are written without the prefix (`<Link to="/items">`); the basename adds `/he`.

## 4. The sidebar — `navFolders.ts`, `navItems.ts`, `navTree.ts`, `Sidebar.tsx`

A folder tree over the routes. A folder never appears in a URL.

| Layer | File | Owns |
| --- | --- | --- |
| Data | `navFolders()` | Folders: `{ id, labelKey, icon, children?, singleEntry?, pinToBottom?, keepFolder? }` |
| Data | `navItems()` | Screens: `{ to, labelKey, icon, folder }`, in display order |
| Builder | `navTree.ts` | `buildNavTree`, the two folds, `folderPath`, `folderChain` |
| Renderer | `Sidebar.tsx` | Recursive `TreeRow`: folders are `aria-expanded` toggles, screens are links |

Both registries are **functions**, so a dev-only entry can be a spread gated on `import.meta.env.DEV`.

- **`singleEntry`** (About): a top-level folder with exactly one screen renders as one row under the *folder's*
  name and icon, straight to the screen. Any other shape and the flag is ignored.
- **A sub-folder with one screen** is drawn as that screen (`collapseLeafCategory`) unless `keepFolder`. Applied below
  the top level only; the top level is folded only by `singleEntry`.
- **`pinToBottom`**: a folder rendered at the sidebar's foot under a divider; the rows above scroll, the foot doesn't.
  No shipped folder uses it now.
- **Settings is not in the sidebar**: it is the app's own chrome, a gear icon at the header's end
  (`layout-settings-link`, to `/settings`). The header's start is the brand's alone (plus, under the breakpoint, the
  button that opens the drawer).
- **One chain of folders is open at a time, and the route decides which.** It is re-derived from the pathname during
  render (not in an effect); a path that is no screen in the tree (`/`, an item's own page) leaves it alone.
  Clicking a folder opens the chain down to it; clicking the open one closes it and everything below.
- **The active row is an exact pathname match** (`"/"` would prefix everything). A detail page like
  `/items/:itemId` highlights nothing unless you add that rule deliberately.
- **Depth is `paddingInlineStart`**, so the tree indents correctly in RTL.
- **Wide or collapsed** (above the breakpoint; under it the sidebar is a drawer, always whole). The sidebar's last row
  (`CollapseToggle`, `layout-nav-toggle`: `«` alone, at the row's end in line with the folders' arrows, mirrored on
  the rail and under RTL) narrows it to a 56px **rail**: each top-level entry's icon, named by a tooltip; a screen is a
  link, a folder opens a menu of every screen under it (`RailRow`, `screensUnder`). The width on a screen is decided
  in `sidebarState.ts`: the reader's standing choice (`localStorage` `app.sidebar`), unless the route asks
  for `sidebar: "collapsed"`. There the reader can still widen it, for that stay only: a screen's request never
  rewrites their choice, and leaving the screen restores it. A new top-level entry needs a distinct icon, since on the
  rail the icon is all there is.
- The home page builds its cards from `navTree()` too (`views/home/HomeMain.tsx`), so a new top-level section appears
  there with no edit.

## 5. Adding a screen

1. The screen component in `src/views/<module>/<Name>Main.tsx` (see `screens.md`).
2. Its route in `routes.tsx` with `handle: { title: "pages.<name>" }`, before the `*` route; plus
   `sidebar: "collapsed"` if it needs the width.
3. `pages.<name>` in **both** `src/locales/en.ts` and `he.ts`.
4. If it belongs in the sidebar: an entry in `navItems()` with a `nav.<name>` key (both catalogs), filed under an
   existing folder or a new one in `navFolders()` (`nav.folders.<id>`, both catalogs).
   A record's own page (`/items/:itemId`) is a route only, reached from its list screen.
5. `yarn build && yarn lint`, then check it in a browser in English and Hebrew.
