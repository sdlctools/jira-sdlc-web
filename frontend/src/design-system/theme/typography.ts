import type { Theme } from "@mui/material/styles";

/**
 * **The monospace stack** — machine words: an id, a path, a CLI flag, a
 * code. One token, `theme.typography.fontFamilyMonospace`, set by
 * `buildTheme` from a theme's `typography` (this, unless a theme says
 * otherwise).
 */
export const MONOSPACE_FONT_FAMILY = "ui-monospace, SFMono-Regular, Menlo, monospace";

/**
 * The theme's monospace stack — for an `sx` function (`fontFamily: monospaceOf`).
 * A theme `buildTheme` did not make (a bare test render) has none, and reads
 * the default.
 */
export const monospaceOf = (theme: Theme): string => theme.typography.fontFamilyMonospace ?? MONOSPACE_FONT_FAMILY;
