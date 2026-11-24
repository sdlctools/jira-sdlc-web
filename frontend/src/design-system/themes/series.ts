/**
 * **The categorical series colours** — eight slots, one per series in a chart
 * (a project's line, a slice of a ring). Ported from the GitHub Web Viewer's
 * `themePrimitives.ts`, where the set was validated as a whole: lightness
 * band, chroma floor, adjacent-pair colour-vision separation (worst ΔE 9.1
 * light, 8.4 dark). The dark column is the same eight hues re-stepped for a
 * dark surface. Past eight series the slots repeat; a ninth hue invented at
 * runtime would be validated by nobody.
 *
 * Named slots rather than an array, because MUI turns palette *objects* into
 * CSS variables (`--mui-palette-series-s3`), which is what makes the dark
 * column apply.
 */
export const SERIES_KEYS = ["s1", "s2", "s3", "s4", "s5", "s6", "s7", "s8"] as const;

export type SeriesKey = (typeof SERIES_KEYS)[number];
export type SeriesPalette = Record<SeriesKey, string>;

const slots = (hexes: readonly string[]): SeriesPalette =>
  Object.fromEntries(SERIES_KEYS.map((key, index) => [key, hexes[index]])) as SeriesPalette;

// blue, orange, aqua, yellow, magenta, green, violet, red
export const SERIES_LIGHT = slots(["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#4a3aa7", "#e34948"]);
export const SERIES_DARK = slots(["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9", "#e66767"]);
