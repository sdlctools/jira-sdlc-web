import type { PaletteOptions, ThemeOptions } from "@mui/material/styles";

import "../theme/augment";
import type { SeriesPalette } from "./series";

/**
 * One colour scheme's palette. The two accessibility colours are required,
 * so a theme cannot leave them to MUI's defaults — MUI's own outlined-field
 * border is 1.6:1, under WCAG's 3:1 for a control.
 */
type SchemePalette = PaletteOptions & { focusRing: string; controlBorder: string; series: SeriesPalette };

/**
 * **A theme is data**: everything that makes one look differ from another,
 * and nothing that builds it. `buildTheme` (`../theme/`) turns one into an
 * MUI theme carrying both colour schemes, light and dark. Adding a theme is a
 * file beside `default.ts`, an entry in `registry.ts` and its name in both
 * catalogs — no component change.
 */
export type ThemeDefinition = {
  /** Stable id — what the reader's choice is stored as. Never rename one. */
  id: string;
  /** Its name, a catalog key (`settings.appearance.themes.<id>`) in both languages. */
  labelKey: string;
  /** The light colour scheme's palette. */
  light: SchemePalette;
  /** The dark colour scheme's palette. */
  dark: SchemePalette;
  /** The keyboard focus ring's thickness in pixels — its colour is each palette's `focusRing`. */
  focusRingWidth: number;
  typography: ThemeOptions["typography"];
  shape: ThemeOptions["shape"];
  /** The component knobs — see {@link ComponentKnobs}. */
  components: ComponentKnobs;
};

/**
 * **The component knobs**: what a theme may change about MUI's components,
 * as values, which `overrides.ts` turns into MUI overrides. `null` leaves a
 * knob to MUI's own. Every theme's buttons are flat (no elevation) and its
 * papers carry no dark-mode gradient; those are not knobs.
 */
export type ComponentKnobs = {
  /** Every button's corner radius, in pixels. */
  buttonRadius: number;
  /** An outlined button's border width in pixels — `null` for MUI's 1 px. */
  outlinedButtonBorder: number | null;
  /**
   * The selected nav row: its radius, the primary tint's opacity at rest and
   * hovered, and a bar in the primary colour along its start edge, in pixels
   * (0 for none).
   */
  selectedRow: { radius: number; rest: number; hover: number; accent: number };
  /** When a link is underlined — `null` for MUI's own (`always`). */
  linkUnderline: "always" | "hover" | "none" | null;
  /** A chip's font weight — `null` for MUI's own. */
  chipFontWeight: number | null;
};
