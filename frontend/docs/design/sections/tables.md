# Tables — `src/design-system/components/tables/`

The parts every table would otherwise write for itself. A table is still
the screen's own `TableHead` / `TableBody`; these are its frame, its standard
cells and rows, its pager and its URL state. Import from `components/tables`.

Gallery: `/dev/design/tables` — each part, and a whole table composed of all
of them over `useTableUrlState` (its URL state shows in the address bar).

## The decisions it settles

The comparison ended on five open questions; each has one answer here.

| Question | Answer |
| --- | --- |
| Where select-all lives | **in the pick column's header** (`PickHeaderCell`), the Lobby's rule — covering the rows the filters leave, on every page |
| How row actions show | a prop: `RowActionsCell reveal="always" \| "hover"` |
| One page-size set | `TABLE_PAGE_SIZES` = **25 / 50 / 100 / 250**, default 50 |
| Number alignment | **end-aligned**, tabular figures, `dir="ltr"` (`NumberCell`, `SortHeaderCell align="end"`) |
| Date format | **`YYYY-MM-DD`**, the reader's day, `dir="ltr"` in a `<time>` (`DateCell`); a partial date (`1848.03`) as given |

## TableFrame

- **Purpose** — the one region that scrolls, both ways (`flex: 1; minHeight:
  0`), around a small table with a sticky header set in 600, never wrapping.
- **Props** — `children`, a name — **`ariaLabel` or `caption`, one of the
  two** (`TableName`; a caption is visible, under the rows) —
  `density?: "normal" | "dense"` (dense: body cells `py: 0.25`),
  `stickyHeader?` (default true), `busy?` (`aria-busy` while the rows are
  read), `after?` (inside the scroll region, after the table), `testId` (the
  region; the table is `-table`, a caption `-caption`).
- **Accessible** — the scroll region is a named `region` that takes the focus
  (`tabIndex={0}`, the theme's ring), so a table with nothing focusable in it
  still scrolls from the keyboard.
- **Variations** — normal, dense, not sticky, named by a caption, busy.

## SortHeaderCell

- **Purpose** — a sortable column's header: its label a `TableSortLabel`,
  `aria-sort` on the column in use.
- **Props** — `column`, `label`, `sort`, `direction`, `onSort(column)`,
  `align?: "start" | "end"`, `width?`, `testId` (the sort button);
  `children?` — under the sort button in the same cell, its
  column's filter (`DataTable`'s `column.filter`).
- **Variations** — start-aligned; end-aligned (the arrow stays on the inner
  side, so the label lines up with its numbers in either direction).

## PickHeaderCell / PickCell

- **Purpose** — the pick column: select-all in its header (ticked, some, none,
  off with nothing to pick), a checkbox per row whose click never reaches the
  row.
- **Props** — `PickHeaderCell`: `total`, `picked`, `onToggleAll`, `label`,
  `testId`, `state?` (: the caller's own tri-state, for a select-all
  whose coverage is not the pickable rows). `PickCell`: `checked`,
  `indeterminate?` (: some, not all, of what the row stands for), `onToggle`,
  `label` (the row's own name), `testId`.
- **Variations** — none / some (indeterminate) / all / nothing to pick; a
  row standing for more than itself, partly picked.

## RowActionsCell

- **Purpose** — a row's actions in a cell of their own; a click there never
  reaches the row.
- **Props** — `children` (`IconAction`s), `reveal?: "always" | "hover"`
  (hover: shown on the hovered or focused row, always on a device that cannot
  hover), `testId`.

## TablePager

- **Purpose** — the pagination pinned under the frame, with the one page-size
  set.
- **Props** — `count`, `page`, `rowsPerPage`, `onPageChange(page)`,
  `onRowsPerPageChange(rows)`, `labelRowsPerPage`, `labelDisplayedRows?`
  (absent: the theme's locale bundle words it, as MUI's arrows' names are),
  `pageSizes?` (absent: `TABLE_PAGE_SIZES`; one alone is a fixed page — no
  select, no "Rows per page", for a narrow panel), `testId`. Also
  exports `TABLE_PAGE_SIZES`, `DEFAULT_TABLE_PAGE_SIZE`.
- **Variations** — the locale's count words; the caller's; a fixed page.

## EmptyTableRow / LoadingTableRow

- **Purpose** — a table with nothing to show, or still reading: one row across
  every column, inside the table, the header kept.
- **Props** — `colSpan`, `children` (the words), `testId`. `LoadingTableRow`
  adds a spinner (`aria-hidden`) and `aria-busy`, its line a `status`.

## NumberCell / DateCell

- **Purpose** — a number (end-aligned, tabular, `dir="ltr"`) and a date (the
  one format) in a table.
- **Props** — `NumberCell`: `value`, `format?`, `empty?` (default an en dash),
  `secondary?`, `testId?`. `DateCell`: `value` (a `Date`, a timestamp, an ISO
  string or a partial date such as `1848` or `1848.03`), `empty?`, `testId?`. `tableDate(value)` is
  the pure formatter.

## useTableUrlState (+ `sortRows`)

- **Purpose** — a table's sort and paging in the URL: `?sort=`, `?dir=`,
  `?page=`, `?rows=`, written with **history replace**, keeping **only what
  differs from the default**.
- **Options** — `columns` (the whitelist `?sort=` is checked against),
  `defaultSort`, `firstDirection?(column)` (per-column first direction, and the
  default sort's own), `pageSizes?`, `defaultRowsPerPage?`, `count?` (clamps
  the page).
- **Returns** — `sort`, `direction`, `page`, `rowsPerPage`, `pageSizes`,
  `sortBy(column)` (a new column opens its own way; the same one turns),
  `setPage`, `setRowsPerPage`, `setParams(patch, { keepPage? })` (a filter;
  `null` removes a key; any change but a page turn starts at page 0),
  `pageOf(rows)`.
- **`sortRows(rows, column, direction, valueOf, tieBreak?)`** — **missing
  values last in either direction**, numbers numerically, text numeric-aware
  (`1.10` after `1.9`), ties by the caller's rule; stable, non-mutating.

## Later additions

- `TablePager` has one set of page sizes (25 / 50 / 100 / 250, 50 by default)
  for every table.
- `PickHeaderCell` and `PickCell` take the ids `DataTable`'s `picks` hands
  them (`selectAllTestId`, `pickTestId`).

## LabelChip

- **Purpose** — a label as a small filled chip, a line high,
  beside words: a player's title in a table ("GM"). Not a control — it does
  nothing when pressed and takes no focus.
- **Props** — `label` (the letters in view), `tone: "primary" | "secondary"
  | "success" | "warning" | "info" | "error"` (`LabelChipTone` — the palette
  colours whose `contrastText` on `main` every theme measures,
  `themes/contrast.ts`), `name?` (what the letters stand for — read in their
  place, out of sight, and shown on hover: "Grandmaster"), `testId?`.
- **Accessible** — the letters are text, so the tone is never the only
  signal; with a `name` the letters are `aria-hidden` and the name is read.
- **Variations** (one demo each) — the six tones beside names; no name;
  Hebrew (RTL).

