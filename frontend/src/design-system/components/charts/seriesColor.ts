import type { Theme } from "@mui/material/styles";

import { SERIES_KEYS } from "../../themes/series";

/**
 * A series slot's colour — a CSS variable, so it follows the colour scheme. Slots past eight repeat
 * (`themes/series.ts`). A caller that draws one thing in several charts (a project) passes the same
 * slot everywhere, so the thing keeps its colour.
 */
export function seriesColor(theme: Theme, slot: number): string {
  const n = SERIES_KEYS.length;
  const key = SERIES_KEYS[((slot % n) + n) % n];
  // Outside the app's theme (a bare test render) there are no series: the primary colour stands in.
  const palette = theme.vars?.palette ?? theme.palette;
  return palette.series?.[key] ?? palette.primary.main;
}
