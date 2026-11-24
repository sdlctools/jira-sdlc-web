# Dialogs — `src/design-system/components/dialogs/`

The dialog family: one base and the five shapes the app's 22 dialog
compositions reduce to. Import from `components/dialogs` only. Every dialog
takes `testId` (its root) and derives its parts' ids from it, takes every word
as a prop, and passes `dialogProps` (anything else MUI's `Dialog` takes —
`container`, `keepMounted`, …) through. Each carries the theme's direction as
`dir`, so a portalled dialog reads the right way under Hebrew.

Gallery: `/dev/design/dialogs` — every variation open in its own frame
(`gallery/DialogFrame.tsx`).

## BaseDialog

- **Purpose** — the dialog every dialog is built on: a title, a body, an
  actions row, at one of two widths, labelled by its title.
- **Props** — `open`, `onClose`, `title`, `children?` (the body, in
  `DialogContent`), `actions?` (in `DialogActions`), `width?: "xs" | "sm" |
  "full"` (default `xs`; `full` the window's width less a margin, 8 px on a
  phone, 32 px from `sm`, and from `md` its height too, so a body can fill it
  exactly — a workspace, the MDX editor's sections), `fullWidth?` (default `true`), `dividers?`, `testId`,
  `dialogProps?`. Ids: `<testId>`, `-title`, `-content`, `-actions`.
- **Variations** — `xs` / `sm` / `full`; full width or sized to the content; dividers
  (a scrolling body); no actions row.

## ConfirmDialog

- **Purpose** — a question with two answers, Cancel then the confirm.
- **Props** — `open`, `onClose`, `onConfirm`, `title`, `message?` (one
  `DialogContentText`), `children?` (under it), `confirmLabel`,
  `cancelLabel`, `tone?: "default" | "destructive"`, `confirmVariant?:
  "contained" | "text"` (default contained), `busy?` (both buttons off, a
  spinner in the confirm, Escape ignored), `confirmDisabled?`, `width?`,
  `testId`, `confirmTestId?` ( — the confirm's own id, for a screen
  whose tests named it), `dialogProps?`. Ids: `-message`, `-cancel`,
  `-confirm`.
- **Variations** — default / destructive tone; contained / text confirm; the
  confirm under a screen's own id; busy.

## DeleteManyDialog

- **Purpose** — delete the picked rows: a destructive confirm with an error
  slot, so a failed write stays in the dialog beside the question.
- **Props** — as `ConfirmDialog` less `tone` / `confirmVariant` (its
  `confirmTestId` too), plus `error?` (an error `Alert`, `-error`).
- **Variations** — plain, with a failed delete, busy.

## FormDialog

- **Purpose** — a dialog that is a form: its fields, Cancel and Save.
- **Keyboard** — **Enter** in a one-line field submits; **Ctrl / ⌘ + Enter**
  submits from anywhere, a multiline field included, where a plain Enter is a
  new line; Enter mid-composition (an IME) and Shift + Enter do not. A
  `submitDisabled` or `busy` form submits by no route.
- **Props** — `open`, `onClose`, `onSubmit`, `title`, `children` (the fields),
  `submitLabel`, `cancelLabel`, `submitDisabled?`, `busy?`, `submitNote?`
  (: words beside the buttons, read with Save — why it is off, or a
  refusal; absent, the actions row is the buttons alone), `width?`,
  `testId`, `dialogProps?`. Ids: `-form`, `-cancel`, `-submit`,
  `-submit-note`.
- **Variations** — one-line (Enter), multiline at `sm` (Ctrl / ⌘ + Enter), busy,
  a note beside Save.

## ProgressDialog and `useCancellableJob`

- **Purpose** — a job under way, in a dialog, that can be cancelled until it
  starts writing.
- **`useCancellableJob()`** → `{ phase: "idle" | "working" | "writing",
  progress, busy, run, cancel }`. `run({ work(signal, report), write? })`
  answers `{ status: "done", value } | { status: "cancelled" } | { status:
  "failed", error }`. `cancel()` aborts the work and is **refused while
  writing**; a second `run` cancels the first; **unmounting cancels**; a work
  that throws once aborted is `cancelled`, never `failed`.
- **ProgressDialog props** — `open`, `title`, `children?` (above the bar),
  `progress?: { done, total } | null` (absent: indeterminate), `caption?`
  (the bar is named by the dialog's title and described by the caption),
  `cancelLabel`, `onCancel` (the button, Escape, the backdrop),
  `cancelDisabled?` (while writing), `width?`, `testId`, `dialogProps?`. Ids:
  `-progress`, `-caption`, `-cancel`.
- **Variations** — indeterminate, determinate, writing (Cancel off), and a
  live job in the gallery.

## FullScreenDialog

- **Purpose** — a dialog that takes the whole window: a header (title, the
  caller's controls, close at the inline end) over a body that fills the rest.
- **Props** — `open`, `onClose`, `title`, `closeLabel`, `actions?`,
  `children`, `testId`, `dialogProps?`. Ids: `-header`, `-title`, `-close`,
  `-body`.
- **Variations** — plain; with header actions.

## Later additions

- `BaseDialog` — `titleTestId`. `ConfirmDialog`, `DeleteManyDialog` —
  `cancelTestId`, `titleTestId`. `FormDialog` — `submitTestId`,
  `cancelTestId`.
- `ProgressDialog` — `barTestId`, `captionTestId`. With `useCancellableJob` it
  shows a long job's progress (an import, an indexing pass) with a Cancel that
  stops it.
