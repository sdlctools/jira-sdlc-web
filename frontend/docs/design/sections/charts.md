# Charts — `src/design-system/components/charts/`

Figures drawn, in plain SVG (no chart library): the app's palette, a fixed
left-to-right reading. Import from `components/charts`.

Gallery: `/dev/design/charts`.

## SeriesChart

- **Purpose** — how a figure grew, value after value: a line over a shaded
  area, zero at the bottom and the largest value's dashed gridline and figure
  at the top. The last value is marked with its figure (and `endLabel`); the
  largest is marked too when it came earlier (`peakLabel`, e.g. before a
  compaction). Each point's figure is its tooltip (`pointTitle`). The plot
  stretches to its box's width; the marks are HTML over it, so they never
  stretch.
- **Props** — `values`, `label` (required: the image's name),
  `description?` (its accessible description: what it shows in words),
  `formatValue?`, `pointTitle?(index, value)`, `peakLabel?`, `endLabel?`,
  `height?` (default 160), `testId`; the parts are `-line`, `-point`, `-end`,
  `-end-label`, `-peak`.
- **Accessibility** — one `role="img"` named by `label` and described by
  `description`; the figures drawn are hidden from a screen reader (the
  description says them). Left to right under RTL (`dir="ltr"`, logical
  insets), as a series reads in its order.
- **Variations** — steady growth; a peak before the end; one value; none.

## Sparkline

- **Purpose** — the shape of a recent stretch beside a headline figure: a small line over a faint area, no axes and no
  figures. Zero sits at the bottom.
- **Props** — `values`, `label` (required: the image's name), `tone?` (`rise` success, `fall` error, `neutral`
  primary; default `neutral`), `height?` (default 48), `testId`; the part is `-line`.
- **Accessibility** — one `role="img"` named by `label`; left to right under RTL (`dir="ltr"`).
- **Variations** — neutral, rising, falling, all zero, none.

## StackedChart

- **Purpose** — several series stacked over one axis: areas (a flow over time) or a column per slot (counts), each
  series in its slot's colour (`palette.series`, `seriesColor`), with a legend, the largest total at the top, the
  first and last axis labels under it, and markers along the axis (a release). A slot's tooltip lists every series'
  value there.
- **Props** — `axis`, `series` (`{ id, label, values, slot }`), `variant?` (`area` | `bars`, default `area`),
  `markers?` (`{ index, title }`), `label` (required), `description?`, `formatValue?`, `height?` (default 220),
  `testId`; the parts are `-legend-<id>`, `-series-<id>`, `-max`, `-slot`, `-marker`.
- **Accessibility** — one `role="img"` named by `label` and described by `description`; the legend and the figures
  drawn are hidden from a screen reader (the description says them). Left to right under RTL.
- **Variations** — areas; bars with markers; one series with a Hebrew legend; none.

## ShareBars

- **Purpose** — a whole split into shares: per share its name, value and percentage as text, and a bar as long as its
  share, in a series slot's colour or the primary.
- **Props** — `items` (`{ id, label, value, percent, slot? }`), `label` (required: the list's name),
  `formatValue?`, `testId`; the part is `-row-<id>`.
- **Accessibility** — a list named by `label`; every figure is text, the bars are decoration (`aria-hidden`).
- **Variations** — shares in series colours (a Hebrew name among them); plain; empty.

## MeterChip

- **Purpose** — a share of a whole in a chip: its text ("275K / 1M") and a small bar as long as the share, neutral
  under `warnAt`, `warning` from it, `error` from `highAt` (the chip's border follows); an unknown whole (`max`
  null) draws no bar and makes up no share, the text says so. `meterTone(share, warnAt, highAt)` is its rule.
- **Props** — `value`, `max` (null = unknown), `text`, `label` (required: its accessible name), `description?` (the
  exact numbers: its tooltip and spoken value), `warnAt`, `highAt` (shares, 0–1), `caption?` (a visible name before the text, in the page's direction), `plain?` (no outline: a figure among others in a row), `testId`; the bar's fill is
  `-fill`, the root's `data-tone` its tone.
- **Accessibility** — a `meter` named by `label` (`aria-valuenow`, `aria-valuemax`, `aria-valuetext`); the text is
  always in view, so the colour is never the only signal; without a whole, the label is read before the text, out
  of sight. Numbers `dir="ltr"`. Not a control.
- **Variations** — under the warning, from it, from the high mark; an unknown whole (Hebrew words); with a caption; plain.

## SeatTable

- **Purpose** — a group drawn as a round table with a seat per member: a filled seat shows its occupant's avatar (a
  short `mark` in a ring of its series colour, so occupants of the same kind share a colour) with the name and the
  seat's role under it; an empty seat is a dashed ring with what it falls back to (`emptyLabel`). Any number of seats,
  spread evenly from the top, clockwise (mirrored under RTL); a seat above the table has its words above its avatar.
  The table and the chairs are an SVG, the seats HTML over it.
- **Props** — `title` (on the table, as written), `label` (required: the group's name), `seats`
  (`[{id, role, occupant: {name, mark, slot} | null, emptyLabel, label, hint?}]`; `label` is the seat's name as a
  button), `badge?` (a mark under the title: the default one), `onSeatSelect?(id, anchor)` (absent: read only),
  `expandedSeat?` (the seat whose menu is open), `disabled?`, `size?` (the square's side at most, default 360),
  `testId`; the parts are `-title`, `-badge`, `-table`, `-seat-<id>` (`-avatar` with `data-filled`, `-name`,
  `-empty`, `-role`).
- **Accessibility** — a `group` named by `label`, its seats a list; with `onSeatSelect` each seat is a button named by
  its `label` (`aria-haspopup="menu"`, `aria-expanded`), operated by click, Enter or Space, with the focus ring; the
  avatar is decoration (`aria-hidden`), the name and role are text, so colour is never the only signal; `hint` is a
  tooltip read with the seat.
- **Variations** — seats to pick (with an `AnchoredMenu`), read only, every seat empty, six seats and a long name, a
  Hebrew title, disabled.
