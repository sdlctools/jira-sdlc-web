# The design system

`src/design-system/` — the app's library of components, ported from chessapp-analyze-v1 without its chess parts.
Everything in it is **generic**: it knows no record, no store, no route and no catalog. Words arrive as props, a link
as a `LinkTarget` (`components/link.ts`), and colours from the theme.

The gallery shows every component, every variation, under any theme, either colour scheme and either direction:
**`/dev/design`** in `yarn dev` (the sidebar's *Development* folder). It is dev-only and never reaches a build.

## The tiers

| Tier | Folder | What | Imports |
| --- | --- | --- | --- |
| **Base** | `components/<section>/<Name>/` | One MUI job, wrapped with the house rules: a dialog, a field, a table cell, a menu | MUI, `theme/`, other base sections |
| **Patterns** | `patterns/<section>/<Name>/` | A whole generic widget composed from base components: a data table, a tree, an upload panel | MUI, `theme/`, base sections |
| **Blocks** | `src/blocks/<family>/<Block>/` | A ControlFreak-aware, presentational component: knows the app's data shapes and pure helpers, never routes or the API | MUI, every design-system tier, `src/lib/timeline/`, `react-i18next` |
| *(screens)* | `src/views/<module>/` | The app: reads routes, stores and the server, passes words through `t()` | anything |

The decision, in order: knows the app's records or reads a store/route → a screen's part; composes several base
components into a widget → a pattern; wraps one MUI job → a base component. A base component never imports a pattern.

Each section is a folder with an `index.ts` that is its **whole public surface**: import from
`design-system/components/dialogs`, never from `.../dialogs/ConfirmDialog/ConfirmDialog`. The registries are
`components/sections.ts` (`SECTIONS`) and `patterns/sections.ts` (`PATTERN_SECTIONS`), in gallery order.

## The sections

| Section | Components | Doc |
| --- | --- | --- |
| Dialogs | `BaseDialog`, `ConfirmDialog`, `DeleteManyDialog`, `FormDialog`, `FullScreenDialog`, `ProgressDialog` (+ `useCancellableJob`) | [dialogs.md](./sections/dialogs.md) |
| Tables | `TableFrame`, `SortHeaderCell`, `PickHeaderCell`, `PickCell`, `RowActionsCell`, `TablePager`, `EmptyTableRow`, `LoadingTableRow`, `NumberCell`, `DateCell`, `LabelChip`, `useTableUrlState` (+ `sortRows`) | [tables.md](./sections/tables.md) |
| Forms | `TextInputField`, `SearchField`, `SelectField`, `CheckboxField`, `SwitchField`, `RadioGroupField`, `SliderField`, `ColorField`, `CopyField`, `DateRangeFields`, `FileInputButton`, `FieldLabel`, `SideToggle`, `SettingsFrame` (+ `useDraft`), `SettingsSection` | [forms.md](./sections/forms.md) |
| Autocompletes | `SelectAutocomplete`, `SuggestAutocomplete`, `ChipsAutocomplete` | [autocompletes.md](./sections/autocompletes.md) |
| Feedback | `InlineAlert`, `FeedbackStrip`, `StatusText`, `StateBadge`, `AttentionMark`, `DurationText`, `SnackbarProvider` (+ `useSnackbar`) | [feedback.md](./sections/feedback.md) |
| States | `EmptyState`, `MissState`, `LoadingLine`, `LoadingSpinnerLine`, `ProgressLine`, `ProgressChip` | [states.md](./sections/states.md) |
| Toolbars | `IconAction`, `ToggleIconAction`, `HintButton`, `ActionBar`, `SelectionBar`, `ListScreenHeader`, `ViewToggle`, `FilterChips` | [toolbars.md](./sections/toolbars.md) |
| Navigation | `NavDrawer`, `Breadcrumbs`, `BackButton`, `ExpandToggle` | [navigation.md](./sections/navigation.md) |
| Tabs | `PanelTabs` | [tabs.md](./sections/tabs.md) |
| Menus | `AnchoredMenu`, `ContextMenu` | [menus.md](./sections/menus.md) |
| Lists | `RecordRow`, `FolderRow`, `PickerList`, `KeyValueList`, `StatusTimeline` | [lists.md](./sections/lists.md) |
| Cards | `CardGrid`, `RecordCard`, `FolderCard`, `IconCard` | [cards.md](./sections/cards.md) |
| Charts | `SeriesChart`, `Sparkline`, `StackedChart`, `ShareBars`, `MeterChip`, `SeatTable` | [charts.md](./sections/charts.md) |
| **Patterns:** Tables | `DataTable` — toolbar, filters, sortable/pickable columns, row actions, row links, groups, paging | [patterns/tables.md](./sections/patterns/tables.md) |
| **Patterns:** Trees | `TreeView` (a WAI-ARIA tree with the keyboard), `TreePicker` (a tree hung from a button) | [patterns/trees.md](./sections/patterns/trees.md) |
| **Patterns:** Forms | `UploadPanel` — a file picked or dropped, read, its problems shown | [patterns/forms.md](./sections/patterns/forms.md) |
| **Patterns:** Panels | `InspectorPanel` (title, tabs, close), `SplitPanes` (resizable splits) | [patterns/panels.md](./sections/patterns/panels.md) |
| **Patterns:** Timelines | `TimeAxis` (+ `timeScale`), `TraceTimeline`, `ReplayControls` (+ `useReplayClock`) — a compressed time scale, a tree of traces, replay | [patterns/timelines.md](./sections/patterns/timelines.md) |
| **Patterns:** Graphs | `CommitGraph` (+ `layoutCommitGraph`) — a git history as lanes: rails and merges in SVG, a row per commit, the keys and a selected commit's details | [patterns/graphs.md](./sections/patterns/graphs.md) |
| **Blocks** | `PlanStatusChip`, `TaskStatusChip`, `TurnStatusChip`, `WorkerBadge`, `UsageSummary`, `PlanTimeline`, `TimelineInspector`, `PermissionRequestCard`, `ApprovalCard` — ControlFreak's statuses, timeline and decision cards | [blocks.md](./blocks.md) |

The app's shell already uses some: `IconAction` (header), `NavDrawer` (narrow sidebar), `ConfirmDialog` (language
switch), `SnackbarProvider` (in `AppThemeWithLang`, so any screen calls `useSnackbar()`).

## The component rules

Checked over the source by each tier's `conventions.test.ts` (`src/test/tierConventions.ts`) where a test can:

- **A folder of four files** — `Name.tsx`, `Name.test.tsx`, `Name.gallery.tsx`, `index.ts` — re-exported from its
  section's `index.ts`. *(tested)*
- **A `testId` prop**, from which its parts' ids derive (`<testId>-confirm`). *(tested)*
- **No colour literal**: palette keys (`"text.secondary"`, `"primary.main"`, `"divider"`) or `alpha()` over one. A
  colour the palette lacks is a new token in every theme. *(tested)*
- **Logical properties only**: `marginInlineStart`, `paddingInline`, `borderInlineEnd`, `insetInlineStart`,
  `textAlign: "start"`. Never `ml`/`mr`/`pl`/`pr`/`left`/`right`. *(tested)*
- **Motion through `theme.transitions`**, never a literal `transition`, so reduced motion stops it. *(tested)*
- **A focus ring**: a `:focus-visible` rule spreads `theme.mixins.focusRing`. *(tested)*
- **Named by a required prop** (`VisibleLabel` from `components/a11y.ts`, or `string`): no control without an
  accessible name.
- **Words as props**: the design system has no catalog; a screen passes `t(...)`.
- **Portalled parts carry the direction** (`dir` from the theme), since a dialog or a menu renders outside the
  mirrored tree.
- **Its entry in the docs**: a heading in its section's doc. *(tested)*

## Dependencies outside the design system

A library a single screen needs, too heavy for every page, stays with that screen rather than in a section: a
section's `index.ts` is imported by most screens, and anything it re-exports risks the main chunk. Such a screen
themes the library from the palette itself, as a component would.

| Library | Screen | Why | How it fits |
| --- | --- | --- | --- |
| **CodeMirror 6** (`@codemirror/state`, `view`, `commands`, `search`, `merge`; MIT; approved 2026-11-28, JSW-34) | the three-way merge screen (`views/projects/MergeCodeEditor.tsx`, `codeMirrorSetup.ts`) | a merge needs a real code editor: line numbers, undo and redo, search, keymaps, and the lines that differ from git's base marked (`@codemirror/merge`'s diff, `Chunk`). Plain text fields have none of it; Monaco weighs megabytes, its diff is two-way only, and its right-to-left support is weak | Its colours are the palette's CSS variables (`paletteTheme`: `var(--mui-palette-…)`), so light, dark and every theme follow without a theme of its own; its focus ring is `theme.mixins.focusRing`. Its styles are CodeMirror's own style sheets, not emotion's, so the RTL plugin never flips them, and the editor carries `dir="ltr"`: code stays left to right on a Hebrew page. Its words (the search panel) come from the catalogs (`mergeScreen.editor`). It loads only on the screen's lazy route: that chunk went from 4.36 to 111 kB gzip (CodeMirror's view package is most of it); the main chunk has none of it |

The tests run it on jsdom with one stub (`src/test/setup.ts`: `Range` rects, which jsdom lacks); read its text through
`EditorView.findFromDOM`, not `toHaveValue` (`views/projects/mergeScreen.test.tsx`).

## The gallery — `src/design-system/gallery/`

- **Discovery**: every `*.gallery.tsx` under `components/` and `patterns/` is found by `import.meta.glob`
  (`discover.ts`) — a new component's demos appear with no registration. Its page is
  `/dev/design/<section>/<Name>` (base) or `/dev/design/patterns/<section>/<Name>`.
- **A gallery module** default-exports `{ section, title, demos: [{ name, render }] }` (`types.ts`) and declares no
  component: live state goes through `WithState`, a hook through `WithHook`, an open dialog through `DialogFrame`
  (it portals into the demo's box, so several dialogs show open side by side).
- **The preview** is its own theme — `buildTheme(theme, "light" | "dark", direction)`, one scheme, no CSS variables
  — with its own emotion cache and `dir`, so the switches (theme, scheme, LTR/RTL) change the preview only.
- **Tiers from outside**: `DesignGallery` takes `tiers` — a screen can hand in a third tier of the app's own
  domain components (the reference does, as "Blocks"), discovered the same way.
- The route (`src/views/dev/design/DesignMain.tsx`) is `lazy` and exists only under `import.meta.env.DEV`, so a
  production build has no gallery chunk.

## Adding a component

The checklist: [`adding-a-component.md`](./adding-a-component.md).
