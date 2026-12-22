# Feedback — `src/design-system/components/feedback/`

Telling the reader what happened. Import from `components/feedback`.

Gallery: `/dev/design/feedback`.

## SnackbarProvider + `useSnackbar()`

- **Purpose** — the app's one snackbar and its queue.
  `src/main.tsx` mounts the provider once, inside `AppThemeWithLang`; a screen
  calls `const { show } = useSnackbar()` and
  `show({ message, severity?, action?, duration?, testId? })`.
- **Rules** (`snackbarQueue.ts`, pure) — one at a time, in order: a message
  arriving while one shows **cuts it short**, and each waits for the last to
  leave. A message is cut short only once it has **begun to enter** — MUI's
  `Snackbar` forwards only `onEnter` / `onExited` of its transition, and a
  snackbar closed before it was drawn open would never exit and stall the
  queue. A click elsewhere does not dismiss it (`clickaway`); Escape, its
  close button, its action and its timer do.
- **Message** — `severity` absent: a plain dark bar; present: a filled `Alert`
  (success, info, warning, error). `action: { label, onClick }` — one button,
  which also closes it. `duration` in ms (default 6000), `null` until
  dismissed. `testId` its own (else the provider's, `app-snackbar`); the parts
  `-message`, `-action`.
- **Announced by its weight** — an `error` or `warning` as an
  `alert` (read at once), anything else — plain, `success`, `info` — as a
  `status` (read when the reader is idle). A snackbar goes by itself, so an
  action in one must be reachable some other way too, or the message must
  stay (`duration: null`).
- **Outside a provider** `useSnackbar` throws, naming the fix: a test of a
  component that uses it wraps it in a `SnackbarProvider`.
- **Variations** — plain (3 s), each severity, with an action (10 s), until
  dismissed, a queue of three.

## InlineAlert

- **Purpose** — an alert in the page's flow, with an optional title, action,
  close, and a **detail block** — machine words in monospace, pinned `dir="ltr"`.
  The action goes under the words when the alert is too narrow for both.
- **Props** — `severity`, `title?`, `children`, `detail?`, `action?`,
  `onClose?`, `variant?: "standard" | "outlined"`, `dense?`, `testId`
  (`-detail`).
- **Variations** — error; error with a title and detail; success; outlined
  warning with an action; dense, dismissible info.

## FeedbackStrip

- **Purpose** — the raised strip: a paper box with a one-pixel border in its
  tone, optional actions at its end, optionally capped and scrolling.
- **Props** — `tone: "info" | "success" | "neutral"`, `children`,
  `maxHeight?`, `actions?`, `ariaLabel?` (a named `region`), `testId`.
- **Variations** — info (the comment block), success with actions (the changes
  strip), neutral and capped (the next-moves bar).

## StateBadge

- **Purpose** — a generic state as icon, colour and word: the one place a
  state meets its palette colour and icon (`STATE_PALETTE`, `STATE_ICON`),
  so every component that colours by state agrees.
- **States** — `done` (`success.main`, `CheckCircleRounded`), `running`
  (`info.main`, `AutorenewRounded`, turning and still under reduced motion),
  `failed` (`error.main`, `ErrorRounded`), `waiting` (`warning.main`,
  `HourglassTopRounded`), `cancelled` (`text.disabled`, `BlockRounded`),
  `idle` (`text.secondary`, `RadioButtonUncheckedRounded`).
- **Props** — `state`, `label` (the state's word; the accessible name of the
  `icon` variant), `variant?: "chip" | "text" | "icon"` (default `chip`),
  `size?: "small" | "medium"` (default `small`), `testId` (its root, with
  `data-state={state}`).
- **Variations** — every state as a chip; text; icon only; medium.

## AttentionMark

- **Purpose** — a thing waits on the reader (a step that waits on an answer): a
  warning-coloured icon (`NotificationImportantRounded`, `warning.main`)
  that pulses gently, so the one row or tile that needs the reader stands
  out; still under reduced motion.
- **Props** — `label` (its accessible name and tooltip), `size?: "small" |
  "medium"` (default `small`), `testId`.
- **With it** — `attentionEdge(theme)`, the marked row's or card's edge (4 px of
  `warning.main` at the inline start, so it moves to the right in Hebrew),
  spread into that element's `sx` (a function of the theme: a border side's
  colour is not a key `sx` resolves from the palette). Put it on an element
  that follows the page's direction: one with its own `dir` (a cell of user
  data, `dir="auto"`) turns it. `ATTENTION_PALETTE`, the colour's key.
  `DataTable`'s `rowAttention` and `ConversationGrid`'s tile `attention`
  use both.
- **Variations** — small; medium; with its edge.

## DurationText

- **Purpose** — how long something took or has taken so far, as a `<time>`
  (`dateTime="PT…S"`): two units at most (`0s`, `45s`, `4m 12s`, `1h 03m`,
  `2d 4h`; under a second and negative are `0s`).
- **Props** — `start`, `end` (epoch ms; `null` still going), `now?` (the
  clock for a running span: given, shown as is; absent, `Date.now()`
  re-rendered every second, the interval cleared on unmount), `testId`.
  Also exports the pure `formatDuration(ms)`.
- **Variations** — finished spans; a running span counting up.

## StatusText

- **Purpose** — a one-line outcome in its tone's colour, announced: an
  `error` as an `alert`, anything else as a `status`.
- **Props** — `tone: "error" | "success" | "warning" | "info" | "neutral"`
  (`neutral` the text's own colour —), `children`, `emphasis?`
  (`body2` in 600 rather than a caption — a result that is the line's point), `testId`.

## ToastStack

- **Purpose** — toasts that pile up in the window's bottom-end corner
  (bottom right in English, bottom left in Hebrew), several at once, the
  newest nearest the corner. Unlike `useSnackbar()` (one message at a time,
  in order) the caller owns the list, so a toast can carry its own buttons
  (the shell's new decisions: Allow / Deny, Answer).
- **Props** — `items: { key, content, severity?, duration? }[]` (oldest
  first), `onDismiss(key)` (its close button or its timer; the caller drops
  it), `max?` (default 4: only the newest are drawn), `closeLabel`, `label`
  (the region's name), `testId` (each toast `-<key>`, its `-close`).
- **Rules** — `duration` in ms, default `TOAST_DURATION_MS` (30 s), `null`
  until dismissed; the timer **pauses** while the pointer or the focus is on
  the toast and goes on with what was left. The edge takes the severity's
  colour (default `info`). The region is `aria-live="polite"`; the empty
  corner lets clicks through. What a toast says must be reachable elsewhere
  too (it goes by itself).
- **Variations** — piled up with a short timer; until dismissed.

## Later additions

- `SnackbarProvider` — mounted by `AppThemeWithLang` (was `main.tsx`), so any
  tree under the theme has the queue. An action takes `href?` — a real link
  (a new tab, a middle click) whose plain click runs `onClick` — and
  `testId?`: the snackbar sits outside the router, so a router link cannot
  render there; the screen passes `navigate` and `useHref`'s address.
- `FeedbackStrip` — `maxHeight` takes a CSS length too.
- `InlineAlert` — its detail in the theme's monospace token.
