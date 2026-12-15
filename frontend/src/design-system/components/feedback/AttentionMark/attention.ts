import type { Theme } from "@mui/material/styles";

/** The palette key a thing that needs the reader is marked in: the icon's, and the edge's. */
export const ATTENTION_PALETTE = "warning.main";

/**
 * The edge that marks a row or a card waiting on the reader: a warning-coloured line at its inline start (the left
 * in English, the right in Hebrew). Spread it into the `sx` of the element that carries it (`sx={(theme) => ({ …,
 * ...attentionEdge(theme) })}`); the same edge everywhere a thing is marked, beside an `AttentionMark`. A function of
 * the theme because a border side's colour is not one `sx` resolves from a palette key: the CSS variable under the
 * app's theme, the value under the gallery's.
 */
export const attentionEdge = (theme: Theme) => ({
  borderInlineStartWidth: 4,
  borderInlineStartStyle: "solid",
  borderInlineStartColor: (theme.vars ?? theme).palette.warning.main,
}) as const;
