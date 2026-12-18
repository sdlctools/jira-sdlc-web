# Lists — `src/design-system/components/lists/`

Rows of saved things and pickers. Import from `components/lists`.

Gallery: `/dev/design/lists`.

## RecordRow

- **Purpose** — a saved record in a list: the name (`dir="auto"`) over a
  caption and an optional italic description, then Open (contained), the
  record's other actions and its pick, over a bottom divider.
- **Props** — `name`, `caption?`, `description?`, `primaryAction?: { label,
  onClick? | link? }`, `actions?`, `pick?: { checked, onToggle, label }`,
  `testId` (`-name`, `-open`, `-pick`).
- **Variations** — full; name and caption only; Open as a link, no pick.

## FolderRow

- **Purpose** — a folder in a list: one button over the icon, the name and the
  count (a drill-in or a real link), and the folder's actions at the row's end
  **outside** the button (MUI's `secondaryAction` role), laid out in flow so
  any number fit.
- **Props** — `name`, `count?`, `onOpen?`, `link?`, `icon?`, `actions?`,
  `testId` (`-open`, `-actions`).
- **Variations** — four actions; a link with its own icon and no actions.

## PickerList

- **Purpose** — pick one from a list: dense rows, the chosen one selected and
  `aria-current`, a tree's depth as an indent from the inline start (`2 +
  depth × 2.5`), icons with a logical gap; optionally framed and scrolling.
- **Props** — `items: { id: string | null, label, depth?, icon?, disabled?
  }[]` (`null` is the "none" row), `value: string | null | undefined`,
  `onChange(id)`, `ariaLabel`, `maxHeight?`, `testId` (rows `<testId>-<id>`,
  the none row `-none`).
- **Variations** — a folder tree; framed and scrolling with a row disabled.

## StatusTimeline

- **Purpose** — stages as a timeline (ported from talking-head-web, its
  vertical layout re-drawn without `@mui/lab`): a dot per stage coloured
  and marked by its state, joined by connectors, the stage's name with its
  state in words and an optional detail line. For a pipeline a reader
  follows while it runs (a Turn's phases).
- **States** — `done`, `running`, `failed`, `waiting` take the state
  palette's colours (`STATE_PALETTE`); `warning` stays `warning.main` with
  `PriorityHighRounded`. A `waiting` stage is an outlined dot.
- **Props** — `items` (`{ id, label, state, detail? }`), `stateLabels`,
  `ariaLabel`, `orientation?: "vertical" | "horizontal"` (default
  `vertical`; across, a line joins the dots, green once the stage before
  is done), `testId` (each stage `<testId>-<id>` with `data-state`, each
  connector `<testId>-<id>-connector`). Down the page a `detail` is a
  block (a `div`): it may hold a line of badges or a list of its own.
- **Variations** — a pipeline under way; across the page; a failed stage.

## KeyValueList

- **Purpose** — named values as a description list (`dl`): a term and its
  value per row, a value's direction its own.
- **Props** — `rows` (`{ id, label, value, dir? }`), `ariaLabel?`, `testId`.

## ExpandableRow

- **Purpose** — an item that opens in place (ported from talking-head-web; MUI's
  `Accordion`, controlled): a plate with an accent along its start edge, an
  optional badge in a circle (the item's number), the title with its chips, a
  one-line preview cut with an ellipsis and a compact state at the end; the
  item's full view opens under it. The plate is one button (`aria-expanded`,
  `aria-controls` the region) inside a heading. A list of them is a stack of
  separate plates, not a joined accordion.
- **Props** — `title`, `badge?`, `meta?` (beside the title; not interactive),
  `preview?` (`dir="auto"`), `trailing?` (hidden on narrow windows), `tone?:
  "neutral" | "info" | "success" | "warning" | "error"` (the accent; default
  `neutral`), `figures?` (a line of figures under the button, open or closed,
  wrapping on narrow windows: chips, a meter, links), `expanded`,
  `onChange(expanded)`, `headingLevel?: 2 | 3 | 4` (default 3), `children`,
  `testId` (`-summary`, `-details`, `-figures`).
- **Accessibility** — `figures` sits outside the button (the Accordion's heading
  slot renders it after the heading, before the region), so a link in it is not
  nested in the plate's button; `meta` and `preview` are inside it, never
  interactive.
- **Variations** — a list with one open and one needing a look; with a line of
  figures (chips and a link); title only.

## ClampedContent

- **Purpose** — content cut to a few lines and opened in place (a chat turn's
  message and reply): taller than `collapsedHeight` by more than a quarter of it,
  it stands at that height, its last lines fading out (a mask, so any background
  works), with a "Show more" button under it; open, "Show less". Shorter, it is
  shown whole with no button. Measured as it lays out (`ResizeObserver`).
- **Props** — `children`, `collapsedHeight` (px), `moreLabel`, `lessLabel`,
  `expanded?` (controlled), `defaultExpanded?` (default false),
  `onExpandedChange?(expanded)`, `testId` (`-content`, `-toggle`; `data-clamped`
  on the root).
- **Accessibility** — the button carries `aria-expanded` and `aria-controls` the
  content; clamped content stays in the page, so find in page and a screen
  reader still reach it.
- **Variations** — long (clamped); short (whole, no button); open at first, on a
  sunken background, in Hebrew.

## DisclosureRow

- **Purpose** — a one-line row that opens what it names under it, lighter than
  `ExpandableRow`'s plate: a full-width text button, a chevron at its start
  (the way the text runs, down when open, mirrored under RTL), the title cut
  with an ellipsis, `meta` at its end. Its content renders only while open, so a
  stack of them is a cheap outline (a repo's folders, a report behind its name).
- **Props** — `title` (required, the button's name), `meta?` (inside the button,
  never interactive), `expanded?` (controlled), `defaultExpanded?`,
  `onExpandedChange?(expanded)`, `children`, `testId` (`-toggle`, `-region`).
- **Accessibility** — `aria-expanded` on the button, `aria-controls` the region
  while open; the chevron is `aria-hidden`.
- **Variations** — an outline of folders with counts and chips; open at first; a
  long title cut; a Hebrew report.

## Later additions

- `RecordRow`, `RecordCard`, `FolderRow`, `FolderCard` — `openTestId`,
  `pickTestId`, `nameTestId`, `descriptionTestId`; a card's `detail` line; a
  card with neither `onOpen` nor `link` is not a button; `RowAction.ariaLabel`
  (a control named by its record).
- `PickerList` — `noneTestId`.
