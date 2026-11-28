# Forms — `src/design-system/components/forms/`

Fields and settings layouts. Import from `components/forms`. Every field takes its words as props and a `testId`
— on the **input** for a single control, so a test clicks or types into it
directly.

Gallery: `/dev/design/forms`.

## FieldLabel

- **Purpose** — the one field-label style: `body2`, 600.
- **Props** — `children`, `component?: "label" | "legend" | "span"`,
  `htmlFor?`, `id?`, `testId?`.
- **Variations** — a label for one control; a `legend` heading a `fieldset`.

## SwitchField / CheckboxField

- **Purpose** — a labelled switch or checkbox, with or without a help caption
  that also **describes** the control (`aria-describedby`).
- **Props** — `label`, `checked`, `onChange(checked)`, `help?`, `size?`,
  `disabled?`, `testId` (the input; the caption is `-help`), `testIdOn?:
  "input" | "control"` ( — `control` puts the id on MUI's switch or
  checkbox around the input, for a screen whose tests reach the input inside
  it). `CheckboxField` adds `indeterminate?`.
- **Variations** — small / medium, plain / captioned, disabled; indeterminate
  (checkbox); the test id on the control.

## RadioGroupField

- **Purpose** — one choice of several, as radios: a `fieldset`
  whose legend (the `FieldLabel` style) names the group, labelled radios the
  arrow keys move between, an optional help caption that describes it.
- **Props** — `label`, `options: { value, label, disabled? }[]`, `value`,
  `onChange(value)`, `row?`, `help?`, `size?` (default `small`), `disabled?`,
  `testId` (the `radiogroup`; each radio's input `<testId>-<value>`, the help
  `-help`).
- **Variations** — in a row; with a help caption that follows the choice; one
  under another, medium; a choice off and the whole group off.

## SideToggle

- **Purpose** — White / Black: small, exclusive, never empty.
- **Props** — `value`, `onChange`, `labels: { white, black, all? }`,
  `withAll?` (a first "all" button), `fullWidth?`, `disabled?`, `ariaLabel`,
  `testId` (buttons `-white`, `-black`, `-all`).
- **Variations** — two buttons; with "all"; full width; full width with "all".

## SliderField

- **Purpose** — a labelled slider: the label at the start, the value at the end
  (`dir="ltr"`), the slider under it, dimmed while off — its notice never
  (: a dimmed warning caption fell to 2.5:1), nor its header
  (: the dimmed value fell to 4.0:1), nor its help; the
  slider inset by its thumb's room at either end, so a thumb at the rail's
  end is never cut by the box around it.
- **Props** — `label`, `value`, `onChange(number)`, `min`, `max`, `step?`
  (`null` snaps the slider to its marks alone — MUI's own; the Hash slider's
  round sizes),
  `valueLabel?`, `marks?` (labelled marks, positioned by their value; the
  slider still steps by `step` — a caller whose marks are the only legal
  values makes them the step's grid, as a time slider of 1, 2, 5, 10 s
  does), `valueText?` (the value as words for a screen reader,
  `aria-valuetext`), `help?` (a neutral helper caption), `notice?` (a
  warning caption), `disabled?`, `input?` ( — a number box at the
  slider's end: `{ label, value, onChange, min, max, step?, unit?,
  emptyText?, disabled? }`, its name required with it; its value in its own
  unit, so a slider over marks' slots can take seconds; a number typed is held
  to its bounds — whole at step 1 — and reported at once, the box keeping the
  reader's text until they leave it or press Enter; with it the header shows
  the label alone, the box being the value; off on its own, or with the
  slider), `testId` (the parts `-value`, `-input`, `-number`, `-help`,
  `-notice`).
- **Variations** — the number; the caller's value words; disabled with a
  notice; marked with a help caption; with a number box; a number box in a
  unit of its own, off on the slider's last mark.

## SelectField

- **Purpose** — a small select with its label always shrunk.
- **Props** — `label`, `value`, `onChange`, `options: { value, label,
  disabled? }[]`, `emptyOption?` (a first `""` choice — "All categories"),
  `helperText?`, `disabled?`, `fullWidth?`, `optionDir?`, `testId` (the
  input; options `-option`). A value its options no longer hold still shows.
  It is at least 160 px wide **or as wide as its container where that is
  narrower** (`min-width: min(160px, 100%)`), so a grid of selects in
  a half-panel column — the mask editor's twelve — fits without `fullWidth`.
  `labelHidden?`: the label read, not drawn — a filter under its
  column's header, whose place names it — the outline without a notch.
- **Variations** — with an "any" choice; its label hidden (a column filter); required, full width; in a column
  narrower than its floor; disabled with a helper.

## SearchField

- **Purpose** — a words box: a search glyph, the words (`dir="auto"`), a clear
  button while there are any, Escape to clear.
- **Props** — `value`, `onChange`, `placeholder?`, `label?`, `clearLabel`,
  `fullWidth?`, `autoFocus?`, `testId` (the input; `-clear`).

## DateRangeFields

- **Purpose** — two date fields side by side, each bounding the other.
- **Props** — `value: { from, to }` (`YYYY-MM-DD`, `""` open), `onChange`,
  `fromLabel`, `toLabel`, `disabled?`, `testId` (inputs `-from`, `-to`).

## FileInputButton

- **Purpose** — a button that picks files: a `label` over a hidden
  `<input type="file">`, emptied after each pick so the same file reads again.
- **Props** — `label`, `accept` (a string or a list), `onFiles(files)`,
  `multiple?`, `variant?`, `size?`, `startIcon?` (`null` for none),
  `disabled?`, `testId` (the button; the input is `-input`), `inputTestId?`
  ( — the input's own id, for a screen whose tests named it).

## SettingsSection / SettingsFrame (+ `useDraft`)

- **Purpose** — a settings screen: sections (an overline heading over a
  divider, then the fields) in the one scrolling region, over a fixed foot with
  Save (contained) and Cancel (text). The frame is a form: Enter in a one-line
  field saves.
- **Props** — `SettingsSection`: `title`, `description?`, `children`,
  `fold?` ( — `{ summary?, defaultExpanded? }`: the heading a
  disclosure button, `aria-expanded` and `aria-controls` over the
  description and the fields, which stay mounted while folded; the summary
  one line after the title, cut where it runs short, the button's
  description; folded at first unless `defaultExpanded`; absent, always
  open), `testId` (`-title`; with `fold` `-toggle`, `-summary`, `-content`). `SettingsFrame`: `children`, `onSave`, `onCancel`,
  `saveLabel`, `cancelLabel`, `saveDisabled?`, `busy?`, `footer?`, `testId`
  (`-body`, `-save`, `-cancel`).
- **`useDraft(initial, same?)`** → `{ draft, update(patch), dirty, reset,
  commit }` — the draft Save and Cancel act on.

## CopyField

- **Purpose** — machine words to copy (an id, a token, a URL): its label over a
  read-only field in the theme's monospace, `dir="ltr"`, and a copy button
  that says it copied.
- **Props** — `label`, `value`, `copyLabel`, `copiedLabel`, `failedLabel`,
  `disabled?`, `disabledHint?`, `maxRows?`, `testId`.

## ColorField

- **Purpose** — a colour, picked or typed : a swatch over a checkerboard (a translucent colour shows as one)
  that opens the system's colour picker, and a text input (`dir="ltr"`) that
  takes `#rgb`, `#rgba`, `#rrggbb`, `#rrggbbaa`, `rgb()` or `rgba()` — the
  forms a translucent token needs, which the native picker cannot write.
  The picker keeps a translucent colour's alpha (`rgba(r, g, b, a)`, MUI's
  own way of writing it). While the text is not a colour the field is
  invalid, says so and reports nothing; a new `value` from outside (an undo)
  replaces the text.
- **Props** — `label`, `value`, `onChange(colour)` (only ever a valid one),
  `pickerLabel` (the swatch's accessible name), `invalidText`, `help?` (a
  caption that describes the input — the editor's contrast ratio),
  `helpTone?: "success" | "error" | "warning" | "neutral"`, `disabled?`,
  `id?` (for a host that moves focus to it), `testId` (the text input; the
  parts `-picker` and `-swatch`).
- **Variations** — opaque; translucent; a passing caption; a failing one;
  disabled. The demos take their colours from the theme in view — a gallery
  draws no colour literal.

## TextInputField

- **Purpose** — one line of words: the label always shrunk above
  it (as `SelectField`'s), a caption that describes it, an invalid state.
- **Props** — `label`, `value`, `onChange(text)`, `helperText?`, `error?`,
  `placeholder?`, `dir?: "ltr" | "auto"` (machine words, or a reader's own),
  `disabled?`, `id?`, `multiline?` (two to six lines, spell-checked —),
  `rows?` (with `multiline`: from this many lines to twice that), `monospace?`
  (the theme's monospace face, not spell-checked: a file or code),
  `type?: "text" | "number" | "date" | "datetime-local"` (the value still a
  string, `""` for none —), `readOnly?` (read and copied, never changed: a
  file shown beside the one edited), `inputRef?` (the input element, for a host
  that moves its caret: an editor's hunks), `onKeyDown?` (a host's own
  shortcuts, before the input acts), `testId` (the input).
- **Variations** — a reader's words; machine words with a caption and a
  placeholder; invalid; disabled; read only; several lines; a number; a date; a
  date and a time.

## Later additions

- `DateRangeFields` — `bounds?: { min?, max? }` (neither end leaves the span —
  a collection's first and last record) and `inputTestIds?: { from?, to? }`.
- `RadioGroupField` — `optionTestId?(value)`: a radio's own id.
- `SelectField` — `testIdOn?: "input" | "display"`.
- `SideToggle` — `buttonTestIds?`.
- `SearchField` — the words box of a list or a table's filters.
