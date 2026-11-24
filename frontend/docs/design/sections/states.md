# States — `src/design-system/components/states/`

Loading, empty and missing. Import from `components/states`.

Gallery: `/dev/design/states`.

## LoadingLine

- **Purpose** — the "reading…" line while a store's first read has not landed:
  `text.secondary`, `p: 2`, announced as a `status`.
- **Props** — `children`, `testId`.

## LoadingSpinnerLine

- **Purpose** — a small spinner before a line, the pair a `status` — the spinner `aria-hidden`, the words announced.
- **Props** — `children`, `size?: "small" | "medium"`, `testId`.
- **Variations** — small (beside `body2`), medium.

## EmptyState

- **Purpose** — an empty list: the words centred and muted (`py: 4`), with an
  optional icon above and action below.
- **Props** — `children`, `icon?`, `action?`, `testId`.
- **Variations** — words alone; with an icon and an action.

## MissState

- **Purpose** — nothing here (a URL naming a record that is not there): a
  centred note and one way back, the arrow pointing back in either direction.
- **Props** — `title?`, `children`, `backLabel`, `onBack?`, `backLink?`,
  `testId` (`-back`).
- **Variations** — title + words + a button; words only, back by a link.

## ProgressLine

- **Purpose** — a bar with a caption (6 px, rounded), named by its `label`
  and described by the caption; a determinate bar reports `aria-valuenow`,
  an indeterminate one none.
- **Props** — `value?` (0–100, clamped; absent: indeterminate), `label`
  (the bar's accessible name, required —), `caption?`, `announce?`
  ( — the caption a `status` live region, read out as it changes: an
  import's progress), `color?: "primary" | "success"`, `testId` (`-bar`,
  `-caption`).
- **Variations** — determinate; success (a coverage bar); indeterminate.

## ProgressChip

- **Purpose** — a small outlined chip that fills as something progresses
 : its words in view, and behind them a tint of the primary
  (`progressFillOf`, `theme/progressFill.ts`) reaching from the chip's inline
  start as far as its value — no separate bar. With a value it is a
  `progressbar` named by `progressLabel`, reporting `aria-valuenow`, and not a
  live region; the text over the fill is `text.primary`, measured over it in
  every theme (`themes/contrast.ts`); the fill moves through
  `theme.transitions`, so it steps under reduced motion. With a
  `secondaryValue` a second measure of the same progress runs
  beside it: a thin strip along the chip's bottom edge from the same inline
  start, the primary at full strength (`progressSecondaryFillOf`, measured at
  3:1 over the paper and over the fill); still one `progressbar`, its value
  the first measure's, its `progressLabel` naming both.
- **Props** — `label` (the words in view), `value?` (0–100, clamped; absent: a
  plain outlined chip), `progressLabel` (the accessible name, required with a
  `value` —), `secondaryValue?` (0–100, clamped, only with a `value`;
  absent: no strip), `testId` (`-fill`, `-secondary-fill`).
- **Variations** — filling; two measures; empty; full; no value (plain).
