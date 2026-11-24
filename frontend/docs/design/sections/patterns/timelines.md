# Timelines patterns — `src/design-system/patterns/timelines/`

Generic time widgets: a compressed time scale, its axis, a tree of
traces with bars and markers, and replay controls. Import from
`patterns/timelines`. Where a pattern belongs in the hierarchy:
[`README.md`](../../README.md).

Gallery: `/dev/design/patterns/timelines/TimeAxis`,
`/dev/design/patterns/timelines/TraceTimeline` and
`/dev/design/patterns/timelines/ReplayControls`.

All times are epoch milliseconds (`number`); `null` means "not yet".
Colours come only from `STATE_PALETTE` (in `components/feedback`) and
the theme palette. Under the app's CSS-variable theme `theme.palette`
holds the light values, so SVG colours are read from `theme.vars` and
set through `style` (a `var()` does not resolve in a presentation
attribute), with `fillOpacity` for transparency; the app's
`CssBaseline` already gives the scrollbars the scheme's colours. The
bars area is SVG; there is no canvas.

## TimeAxis

- **Purpose** — the ruler over a trace: ticks and labels, gap breaks
  and the "now" line, drawn as SVG over a `TimeScale`.
- **The scale** (`timeScale.ts`, pure, exported from the section) —
  `findIdleGaps(intervals, range, minGapMs)` returns the idle stretches
  longer than `minGapMs` where no (merged, clipped) interval is active,
  including stretches at the range's start and end.
  `createTimeScale({ range, width, gaps?, gapWidth = 28 })` shares the
  width left after one fixed `gapWidth` per gap proportionally to time;
  inside a gap `x(t)` moves proportionally across that `gapWidth`, and
  `invert(px)` is its inverse. `ticks(target?)` picks a "nice" step
  (1 s … 1 d) for the visible time and never lands inside a gap; hour
  and day steps align to local time (a non-whole-hour zone's hours do
  not start on the UTC hour). The gap label is the scale's
  `formatDuration`, mirroring the one in `components/feedback`.
  `formatTick(t, stepMs)` is `HH:MM:SS` under a minute's step, `HH:MM`
  under a day's, and `D MMM HH:MM` at a day or more, 24 h, local time.
- **Labels** — tick labels are placed with a fixed per-character
  width estimate: each is clamped inside the axis (the first anchored
  at its start, the last at its end, mirrored under RTL), a label is
  dropped when it would touch a kept neighbour, and none sits within
  the gap break's width plus 24 px. The gap's duration sits below the
  axis line, centred in the break. The "now" label moves to the other
  side of its line, or hides, when it would touch a tick or gap label.
- **Props** — `scale`, `now?` + `nowLabel?` (a vertical line and its
  label when `now` is inside the range), `height?` (default 28),
  `testId` (parts `-tick-<t>`, `-tick-label-<t>`, `-gap-<start>`,
  `-gap-label-<start>`, `-line`, `-now`, `-now-label`).
- **Variations** — ticks with an idle gap and a now line; seconds.

## TraceTimeline

- **Purpose** — the trace view: a tree column (indent per depth,
  expand toggle, label, meta) beside a bars area that shares its rows,
  a `TimeAxis` on top. The bars area scrolls horizontally; the tree
  column stays at the inline start and both scroll together vertically.
- **Data** — `TraceNode { id, label, meta?, state, bars, markers,
  children? }`; a `TraceBar { id, start, end (null: running, drawn to
  `now` or the range end), state, label?, waits? }` is a rounded bar
  filled `alpha(STATE_PALETTE[state], 0.85)` whose `waits` stretches
  are hatched (an SVG pattern in a palette colour), and a running bar's
  end moves through `theme.transitions`. A `TraceMarker { id, at,
  state, kind, label }` sits on its row's centre line: review ◆,
  approval ●, merge ▲, permission ■, other •, named by its `label`.
  A bar's `label` is drawn only when it fits inside the bar with
  padding and clear of every marker on its row; otherwise it is
  left out.
- **Idle gaps** — stretches over every bar longer than `minGapMs`
  (default 10 min) are compressed by the scale to a 28 px break. A
  caller that already knows them passes `gaps` (used as given, so they
  stay put during replay); otherwise they are computed from the bars
  with running bars counted as ending at the range end, for the same
  reason.
- **Keyboard** (WAI-ARIA tree on the tree column: `role="tree"` /
  `treeitem`, `aria-expanded`, `aria-selected`, `aria-level`) — ↑/↓
  move the selection, → expands or moves to the first child, ←
  collapses or moves to the parent (the two swapped under RTL),
  Home/End, `*` expands all siblings; `+`/`-` zoom, `0` fits (keys
  with Ctrl, ⌘ or Alt are left to the browser). Clicking
  a row or its bar selects it. Zoom buttons change the drawn width;
  Ctrl/⌘ + wheel (a native non-passive listener) zooms around the
  pointer, keeping the time under it. **Fit** is the bars area's own visible width
  (its `clientWidth`, less its scrollbar gutter) — never the whole
  component's, which includes the tree column — so a fitted trace has
  no horizontal scrollbar and the whole range shows. Fit is the
  initial zoom and re-fits on resize (a `ResizeObserver`) until the
  reader zooms by hand.
- **Props** — `nodes`, `range`, `now?`, `nowLabel?`, `minGapMs?`,
  `expanded` + `onExpandedChange` (controlled), `selectedId` +
  `onSelect` (controlled), `gaps?`, `ariaLabel`, `hint`, `labels` (the zoom,
  fit, expand and collapse words), `rowHeight?` (default 28), `testId`.
- **Test ids** — `<testId>-row-<id>`, `-bar-<id>`, `-bar-label-<id>`, `-marker-<id>`,
  `-wait-<bar>-<n>`, `-toggle-<id>`, `-zoom-in`, `-zoom-out`, `-fit`,
  `-expand-all`, `-collapse-all`, `-bars-area` (the scroll container),
  `-axis…`, each row, bar and marker carrying `data-state`.
- **Variations** — three levels with parallel bars, a running bar, a
  retry, hatched waits, every marker kind and a long idle gap;
  collapsed with nothing selected.

## ReplayControls

- **Purpose** — play back recorded time: play/pause, jump to the
  start and end, a scrubber and a speed picker, built from
  `IconAction`, `SliderField` and `SelectField`. The position shows
  the replay clock (`formatTick`).
- **`useReplayClock`** (exported) — while `playing`, advances its own
  internal clock by `speed` × real elapsed time on a 50 ms timer (a
  slow parent render loses nothing; a changed incoming value that is
  not its own last emission resyncs it, as a scrub); pressing play at
  `range.end` rewinds to `range.start` first, and reaching the end
  sets `value` to the end and `playing` to false. No timer runs while
  paused. The scrubber is a `SliderField` with a real step (a nice
  step of about range / 200, at least 1 s), so its arrow keys scrub.
- **Props** — `range`, `value` + `onChange`, `playing` +
  `onPlayingChange`, `speed` + `onSpeedChange`, `speeds?` (default
  `[1, 10, 60, 600]`), `labels` (play, pause, speed, position, to
  start, to end), `testId`.
- **Test ids** — `<testId>-play`, `-to-start`, `-to-end`, `-position…`,
  `-speed`.
- **Variations** — a live replay over one hour; paused mid-way with
  Hebrew labels.
