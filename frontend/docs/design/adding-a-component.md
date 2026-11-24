# Adding a component

One page, from the choice of tier to the commit. It is a checklist, not a second
copy of the rules: each tick says **what** and **how it is checked**, and the
rule itself lives where the link points. Every tick ends in one of two things:

- **`command` or `test file`** — something fails if the tick is skipped;
- **by review** — nothing does, so the reviewer looks.

Adding a **theme** is [`theming-and-languages.md`](../../.claude/rules/theming-and-languages.md) §2.

## 1. The tier

Ask in this order; the first yes decides ([`README.md` → The tiers](./README.md#the-tiers)).

- [ ] **Reads a store, a route, the server or global state, or knows the app's
      records?** It is a screen's part (`src/views/<module>/`), not the design
      system. Split its presentational part out if it is generic. — *by review*
- [ ] **Composes several base components into a whole widget, no domain?** A
      pattern (`patterns/<section>/`). — *by review*
- [ ] **Wraps one MUI job, no domain?** A base component (`components/<section>/`).
      — *by review*
- [ ] Before writing one: does the reference app (`~/projects/chess-app/chessapp-analyze-v1`,
      on the author's machine) already have it? Port it. — *by review*

## 2. The folder and its registration

- [ ] The folder is `<section>/<Name>/` with `Name.tsx`, `Name.test.tsx`,
      `Name.gallery.tsx` and `index.ts`, named for what it is. — the tier's
      `conventions.test.ts` (files); naming *by review*
- [ ] The section's `index.ts` has `export * from "./Name";`; a screen imports
      from that index, never the component's file. — the tier's
      `conventions.test.ts` (the re-export); a deep import *by review*
- [ ] The section is registered — a new one in `SECTIONS` (`components/sections.ts`)
      or `PATTERN_SECTIONS` (`patterns/sections.ts`) — and holds a component. —
      the tier's `conventions.test.ts`; `tsc` (the gallery's `GalleryModule<S>` names the id)
- [ ] It takes a `testId` and derives its parts' ids from it
      (`${testId}-row-${id}`). — the tier's `conventions.test.ts` (the prop);
      the derived ids *by review*
- [ ] Its words are props (screens pass `t(…)`): the design system reads no
      catalog. — *by review*
- [ ] A variation is an optional prop whose absence is today's behaviour, when
      the component changes a shared one. — *by review* (the existing tests
      passing unchanged is the evidence)

## 3. Theming and direction

The rules: [`README.md` → The component rules](./README.md#the-component-rules).

- [ ] **No colour literal** — a palette key or `alpha()` over one; a colour no
      token has is a **new token**, defined by every theme (`theme/augment.ts`,
      every theme's palettes). (Watch a demo `href` like `#2025`: it reads as
      hex.) — the tier's `conventions.test.ts` (no literal); `tsc` (every theme
      must define a new token); `themes/contrast.test.ts` (a text or control
      token is measured, if added to `contrast.ts`)
- [ ] **Logical properties**, never `marginLeft`, `paddingRight`, `pl`, `mr`,
      `textAlign: "left"` … — the tier's `conventions.test.ts`. A physical
      `left:` / `right:` offset, a `float`, and a directional icon that is not
      mirrored under `theme.direction` are *by review*.
- [ ] `dir="ltr"` on a token (a number, a date, an id), `dir="auto"` on a
      reader's own words; a portalled part carries the theme's direction. —
      *by review*; the gallery's RTL switch shows a miss
- [ ] Spacing, radius and typography from the theme; a `subtitle1` / `subtitle2`
      that is a section's heading says `component="h2"` (or `h3`). — *by review*

## 4. Accessibility (WCAG 2.2 AA)

- [ ] **Named by a required prop** — `VisibleLabel` (`components/a11y.ts`) or
      `string`, never optional; a name that goes with an optional part is
      required with it (a union). A `@ts-expect-error` case in the test proves
      it. — `yarn build` (the case); that the case exists is *by review*
- [ ] **Announced**: an outcome `role="status"`, an error `role="alert"`, a
      region being filled `aria-busy`, a progress bar named with its value, a
      spinner beside words `aria-hidden`. — the component's test, by role
- [ ] **Operable by keyboard**, no trap; a composite widget follows its
      WAI-ARIA pattern; a pointer-only shortcut is `aria-hidden` with
      `tabIndex={-1}` and has a keyboard way. — a `userEvent` keyboard test in
      `Name.test.tsx`; the pattern *by review*
- [ ] **A visible focus**: MUI's buttons draw the ring; anything else focusable
      spreads `theme.mixins.focusRing` under `&:focus-visible`. — the tier's
      `conventions.test.ts` (a `:focus-visible` rule in a file that never
      mentions `focusRing`)
- [ ] **Targets at least 24 px** (`MIN_TARGET_PX`); never pad a control below
      it. — *by review*
- [ ] **Motion through `theme.transitions`**, never a literal `transition`, so
      reduced motion stops it. — the tier's `conventions.test.ts`
- [ ] **Explained**: a widget whose keys are not a page's (a tree, a sortable or
      pickable table) takes a **required** `hint`, read with it through
      `aria-describedby` and out of sight (`visuallyHidden`); tabs name their
      panels (`idPrefix` + `tabPanelProps`). — `tsc` (the required prop); *by
      review* whether a new widget needs one
- [ ] **Headings**: a heading says so; a bold line is not one. — *by review*

## 5. The gallery

Build it standalone first: the gallery, on demo data, before any screen uses it.

- [ ] `Name.gallery.tsx` default-exports `GalleryModule<S>` and declares no
      component (live state through `gallery/WithState.tsx` / `WithHook.tsx`, a
      dialog open in place through `gallery/DialogFrame.tsx`); it needs no
      registration beyond its section. — `tsc`; the tier's `conventions.test.ts`
      (it has at least one demo)
- [ ] **A demo per variation and per state** — loading, empty, no match, one
      row, many rows, long names, disabled, an error. — *by review*
- [ ] **An RTL demo**: a Hebrew name or label somewhere a reader's words are
      shown. — *by review*
- [ ] Looked at under **every theme**, light and dark, both directions (the
      gallery's switches), and worked through **from the keyboard alone**. —
      *by review*

## 6. Tests

- [ ] Found **by role and name** (`getByRole(…, { name })`, `getByLabelText`),
      not by test id alone, and driven with `userEvent`. — *by review*
- [ ] Every variation's prop has a test; a required-prop type has its
      `@ts-expect-error` case. — `yarn build` (an unused `@ts-expect-error`
      fails); the coverage of a variation *by review*
- [ ] Rendered under axe: `await expectNoAxeViolations(...)` (`src/test/axe.ts`).
      — *by review*

## 7. The docs

- [ ] A **base component** has a heading (`## Name`) in its section's doc,
      [`sections/<section>.md`](./sections/) — purpose, props, variations. A
      **pattern** has one in [`sections/patterns/<section>.md`](./sections/patterns/).
      — the tier's `conventions.test.ts` (it fails when the entry, or the
      section's file, is missing)
- [ ] A new section also gets its section doc and its row in
      [`README.md`](./README.md#the-sections). — the same test (the file); the
      row *by review*
- [ ] A new prop or a variation updates the component's entry. — *by review*

## 8. Verification

- [ ] `yarn test:run` — green.
- [ ] `yarn lint` — no new finding.
- [ ] `yarn build` — clean (it type-checks, tests included), and nothing of the
      gallery in `dist/`: `grep -rlE "design-gallery|DesignGallery|\.gallery" dist/`
      finds no file (the gallery is a dev-only, lazily loaded route).
