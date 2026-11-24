import type { ReactNode } from "react";

/**
 * **Words that name something** — a field's label, a dialog's
 * title, a button's text: anything React renders **but** nothing at all
 * (`null`, `undefined`, a boolean). A prop typed this way cannot be left
 * out or switched off, so the control it names always has an accessible
 * name. (An empty string still types; the gallery's axe check catches it.)
 */
export type VisibleLabel = Exclude<ReactNode, null | undefined | boolean>;

/**
 * **Read, not seen** — the `sx` that takes an element out of sight
 * but leaves it in the accessibility tree: a screen reader's hint, the page's
 * `h1` where the design has no visible title. `position: absolute`, so it
 * takes no room in any layout.
 */
export const visuallyHidden = {
  border: 0,
  clip: "rect(0 0 0 0)",
  height: "1px",
  width: "1px",
  margin: "-1px",
  overflow: "hidden",
  padding: 0,
  position: "absolute",
  whiteSpace: "nowrap",
} as const;

/**
 * **A native checkbox's mixed state**: MUI marks an indeterminate
 * `Checkbox` with `aria-checked="mixed"` alone, which WCAG's checks refuse on
 * a native `<input type="checkbox">` whose own state says otherwise. This ref
 * sets the input's DOM `indeterminate` too, so what a screen reader hears and
 * what the input reports agree. Pass it as the `Checkbox`'s `slotProps.input.ref`.
 */
export const nativeIndeterminate =
  (indeterminate: boolean) =>
  (input: HTMLInputElement | null): void => {
    if (input !== null) input.indeterminate = indeterminate;
  };
