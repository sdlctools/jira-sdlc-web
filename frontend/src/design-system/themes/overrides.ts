import { alpha, type Components, type CssVarsTheme, type Theme } from "@mui/material/styles";

import type { ComponentKnobs } from "./types";

/** A theme under `buildTheme` — with CSS variables (the app's) or without. */
type AnyTheme = Omit<Theme, "components"> & Partial<Pick<CssVarsTheme, "vars">>;

/**
 * The primary colour at `opacity`, as the scheme in use has it: a variable
 * reference in the app's theme (so the header's switch changes it), a
 * computed colour in a one-scheme theme.
 */
const primaryTint = (theme: AnyTheme, opacity: number): string =>
  theme.vars ? `rgba(${theme.vars.palette.primary.mainChannel} / ${opacity})` : alpha(theme.palette.primary.main, opacity);

/** A palette colour as the scheme in use has it — a variable, or the value. */
export const paletteColor = (theme: AnyTheme, pick: (palette: Theme["palette"]) => string): string =>
  pick((theme.vars?.palette ?? theme.palette) as Theme["palette"]);

/**
 * **The selected nav row**: `selected` means "the route you are on", so it
 * wants the weight of an active button, not MUI's faint tint, which is nearly
 * invisible against `background.sunken`. `accent`, when above 0, adds a bar
 * of that many pixels in the primary colour along the row's start edge.
 */
const selectedRowOverride = ({ radius, rest, hover, accent }: ComponentKnobs["selectedRow"]): Components<Theme>["MuiListItemButton"] => ({
  styleOverrides: {
    root: ({ theme }) => ({
      borderRadius: radius,
      "&.Mui-selected": {
        backgroundColor: primaryTint(theme, rest),
        ...(accent > 0 && { borderInlineStart: `${accent}px solid ${paletteColor(theme, (palette) => palette.primary.main)}` }),
        "&:hover": { backgroundColor: primaryTint(theme, hover) },
      },
    }),
  },
});

/** **Every button**: flat, its radius, and the knobs' outlined border. */
const buttonOverride = ({ buttonRadius, outlinedButtonBorder }: ComponentKnobs): Components<Theme>["MuiButton"] => ({
  defaultProps: { disableElevation: true },
  styleOverrides: {
    root: { borderRadius: buttonRadius },
    ...(outlinedButtonBorder !== null && {
      outlined: { borderWidth: outlinedButtonBorder, "&:hover": { borderWidth: outlinedButtonBorder } },
    }),
  },
});

/**
 * **A theme's component overrides, from its knobs** — what `buildTheme` puts
 * under the accessibility baseline's. A knob left `null` writes no override,
 * so MUI's own stands.
 */
export const componentOverrides = (knobs: ComponentKnobs): Components<Theme> => ({
  MuiButton: buttonOverride(knobs),
  MuiPaper: { styleOverrides: { root: { backgroundImage: "none" } } },
  MuiListItemButton: selectedRowOverride(knobs.selectedRow),
  ...(knobs.linkUnderline !== null && { MuiLink: { defaultProps: { underline: knobs.linkUnderline } } }),
  ...(knobs.chipFontWeight !== null && { MuiChip: { styleOverrides: { root: { fontWeight: knobs.chipFontWeight } } } }),
});
