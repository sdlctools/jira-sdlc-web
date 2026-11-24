# Cards — `src/design-system/components/cards/`

Card grids. Import from `components/cards`. `RecordCard` and `FolderCard` are one shape
(`cardShell.tsx`): an outlined card, a **square** action area on top, then a
caption row whose two lines are always there — so in one grid a folder stands
exactly as tall as the records beside it.

Gallery: `/dev/design/cards` — the previews are drawn in the theme's own
squares.

## CardGrid

- **Purpose** — as many columns as fit at a card size's least width, and
  **`gridAutoRows: max-content`** (an `auto` row in a box of definite height is
  stretched and squashes its cards).
- **Props** — `children`, `size?: "compact" | "medium" | "comfortable"`
  (160 / 220 / 260 px), `scroll?` (be the one scrolling region), `ariaLabel?`
  (a named `group`), `testId`.
- **Variations** — compact, medium, comfortable.

## RecordCard

- **Purpose** — a saved record as a card: the preview in a square that opens
  it, the name and its line, the actions and the pick.
- **Props** — `preview`, `name`, `caption?`, `onOpen?` / `link?`,
  `openLabel` (the square's accessible name), `actions?`, `pick?`
  (`indeterminate?` —), `testId`
  (`-open`, `-name`, `-pick`).
- **Variations** — full; name only, opened by a link.

## FolderCard

- **Purpose** — a folder as a card: a large icon on a tinted square where a
  record card has its preview, then the same caption row.
- **Props** — `name`, `count?`, `onOpen?` / `link?`, `openLabel`, `icon?`,
  `actions?`, `pick?` (: a lobby picks folders and records alike, a
  folder's covering its whole subtree), `testId`.
- **Variations** — with a count and an action; its own icon, no count; picked
  and partly picked.

## IconCard

- **Purpose** — a way somewhere as a card: an icon in the primary colour
  beside the label (and a line), the whole card one action area.
- **Props** — `icon`, `label`, `description?`, `onClick?` / `link?`, `testId`
  (`-open`).
- **Variations** — Home's cards in a medium grid; with a description, as a
  button.

## StatTile

- **Purpose** — one figure on a dashboard: what is counted in a small line,
  the figure large under it (`dir="ltr"` inside, so a number or a duration
  reads left to right in every language), and an optional breakdown below.
  With `onOpen` or a `link` the whole tile is one action area, the way into
  the rows it counts.
- **Props** — `label`, `value`, `detail?` (badges with counts, or a line),
  `onOpen?` / `link?`, `testId` (`-open`, `-value`, `-detail`).
- **Variations** — figures only; with a breakdown, as a button or a link; a
  line of detail and a long label; a Hebrew label.
