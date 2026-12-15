# Navigation — `src/design-system/components/navigation/`

Moving between places. Import from `components/navigation`.

Gallery: `/dev/design/navigation` — switch the direction to see the arrows
turn.

## BackButton

- **Purpose** — the back arrow that starts a header: an `IconAction` whose
  arrow **points the way back** — left in LTR, right under RTL (an inline
  `transform`, which the RTL stylis plugin leaves alone).
- **Props** — `label` (where it goes), `onClick?`, `link?`, `edge?` (default
  `start`), `testId` (the icon is `-icon`).
- **Variations** — a button; a link.

## Breadcrumbs

- **Purpose** — where the reader is in a nested tree: MUI's `Breadcrumbs`,
  every step above a link-styled button (or a real link), the current place
  text with `aria-current="page"`, names `dir="auto"`.
- **Props** — `crumbs: { id, label, onClick?, link? }[]`, `current`,
  `ariaLabel`, `separator?` (default `/`), `testId` (each crumb
  `<testId>-<id>`, the current one `-current`), `currentComponent?` (the
  element the current place is — `"h1"` where the trail is a screen's title,
 , and then it wraps anywhere; default a `p`).
- **Variations** — a nested folder; the top alone; a chevron separator with
  the steps as links; as a list screen's title (`ListScreenHeader`'s
  `heading`, its current crumb the `h1`).

## ExpandToggle

- **Purpose** — a tree row's chevron: one rotation for every tree — closed, it
  points the way the text runs; open, down. `aria-expanded`, and its click
  never reaches the row.
- **Props** — `expanded`, `onToggle`, `label`, `controls?`, `testId`
  (`-icon`).
- **Variations** — closed, open.

## NavDrawer

- **Purpose** — a navigation sheet: what a rail becomes under a narrow window
 . A temporary drawer off the *start* edge of the window (MUI reads
  the theme's direction, so it opens from the right under RTL) over a
  backdrop, holding whatever the rail held.
- **Props** — `open`, `onClose`, `label` (**required** — it is a modal
  `dialog`), `children`, `width?` (280 px, never more than 85 % of the
  window), `id?` (so its opener can point at it), `testId` (the surface
  behind it is `-root`).
- **Variations** — the shell's navigation, a wider sheet.
- **Accessibility** — a named `role="dialog"` with `aria-modal`; it keeps the
  focus while open and hands it back to its opener; Escape and the backdrop
  close it. The caller closes it on a navigation.

## StageStepper

- **Purpose** — a process's stages across the page (a horizontal stepper):
  where it has been, where it is, what is still to come, and what the
  reader does next. Domain-free: a screen maps its own stages onto it
  (the issue view's strip, `views/issues/IssueStages.tsx`).
- **States** — the timeline's five (`StatusTimeline`'s dot, colours and
  marks: `done`, `running`, `failed`, `warning` for a stage under way that
  waits on the reader, `waiting` for one not reached yet), and two of its
  own drawn as a dashed outline: `skipped` (a dash) and `unknown` (a
  question mark). The line between two dots is the done colour as far as
  the process has reached: the stage before it passed (`done`, `skipped`,
  `unknown`) and the stage after it reached (anything but `waiting`).
- **Props** — `items` (`{ id, label, state, current?, detail?, action?,
  onSelect? }`), `stateLabels` (**required**, a word for each of the seven
  states), `ariaLabel` (**required**), `testId` (each stage `<testId>-<id>`
  with `data-state` and `data-current`, its button `-open`, its action
  `-action`, the line to the next `-connector` with `data-reached`). `current` marks the stage the flow is at (`aria-current="step"`,
  a ring round its dot, its action a contained button). `action` is
  `{ label, link?, onClick? }`: a `LinkTarget` or a handler, rendered beside
  the stage's words, never inside its button. `onSelect` makes the stage's
  name and state a button (a summary to open).
- **Layout** — an ordered list; each stage at least 120 px wide, the stages
  wrap onto more rows on a narrow window. Logical properties only, so it
  mirrors in RTL; it carries no direction-bearing icon.
- **Variations** — under way; the reader's turn with an action; failed and
  unknown; stages that open a summary; many stages wrapping.
