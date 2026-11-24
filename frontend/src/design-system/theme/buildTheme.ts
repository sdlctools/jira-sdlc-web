import { createTheme, type Theme } from "@mui/material/styles";

import { componentOverrides } from "../themes/overrides";
import type { ThemeDefinition } from "../themes/types";
import { accessibilityOverrides, focusRingOf, REDUCED_MOTION_TRANSITIONS } from "./accessibility";
import "./augment";
import { MONOSPACE_FONT_FAMILY } from "./typography";

/**
 * Which colour schemes a built theme carries:
 *
 * - **`"both"`** — the app's: light *and* dark as CSS variables
 *   (`cssVariables` + `colorSchemes`), the scheme picked by the
 *   `data-mui-color-scheme` attribute the colour-mode toggle sets, so a
 *   scheme change is a variable swap rather than a re-render of every styled
 *   node — which is what keeps the toggle instant.
 * - **`"light"` / `"dark"`** — one fixed scheme and **no variables**, so every
 *   palette value is a colour: a theme that can sit *inside* the app's
 *   without fighting it over the page's variables (the design gallery's
 *   preview), and what `themes/contrast.ts` measures.
 */
export type ThemeMode = "both" | "light" | "dark";

/** What else a built theme takes besides its definition and direction. */
export type BuildThemeOptions = {
  /**
   * The reader's system asks for reduced motion (`prefers-reduced-motion:
   * reduce`, `usePrefersReducedMotion`): no transition and no ripple.
   */
  reducedMotion?: boolean;
  /** MUI's locale bundles (`@mui/material/locale`), merged over it as `createTheme`'s own extra arguments are. */
  localization?: readonly object[];
};

/**
 * **Builds the MUI theme** for a theme definition, a mode (`ThemeMode`) and
 * a direction.
 *
 * Over the theme's own component overrides go the accessibility baseline's
 * (`accessibilityOverrides`): the focus ring, the target size, the control
 * border and — with `reducedMotion` — no ripple.
 */
export const buildTheme = (
  definition: ThemeDefinition,
  mode: ThemeMode,
  direction: "ltr" | "rtl",
  { reducedMotion = false, localization = [] }: BuildThemeOptions = {},
): Theme => {
  const colours =
    mode === "both"
      ? {
          cssVariables: { colorSchemeSelector: "data-mui-color-scheme" },
          colorSchemes: {
            light: { palette: definition.light },
            dark: { palette: definition.dark },
          },
        }
      : { palette: { ...definition[mode], mode } };
  const theme = createTheme(
    {
      direction,
      typography: { fontFamilyMonospace: MONOSPACE_FONT_FAMILY, ...definition.typography },
      shape: definition.shape,
      components: {
        ...componentOverrides(definition.components),
        ...accessibilityOverrides(definition.focusRingWidth, reducedMotion),
      },
      ...(reducedMotion && { transitions: REDUCED_MOTION_TRANSITIONS }),
      ...colours,
    },
    ...localization,
  );
  // The ring reads the palette as the theme has it — a variable in the app's.
  theme.mixins.focusRing = focusRingOf(theme, definition.focusRingWidth);
  return theme;
};
