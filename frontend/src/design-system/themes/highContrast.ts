import { SERIES_DARK, SERIES_LIGHT } from "./series";
import type { ThemeDefinition } from "./types";

/**
 * **High contrast** — every text and control at WCAG AA or better in both
 * schemes, a 3 px focus ring on everything that takes the keyboard, strong
 * borders and dividers, square-ish corners, underlined links and a selected
 * nav row marked by a bar as well as a tint (ported from chessapp, where its
 * contrast is measured by tests).
 *
 * `contrastThreshold: 4.5` makes MUI pick a button's text colour by the AA
 * ratio for text, not its default 3.
 */
export const highContrastTheme: ThemeDefinition = {
  id: "high-contrast",
  labelKey: "settings.appearance.themes.high-contrast",
  light: {
    contrastThreshold: 4.5,
    primary: { main: "#0040c1" },
    error: { main: "#b00020" },
    warning: { main: "#8a4b00" },
    success: { main: "#00662a" },
    info: { main: "#00539c" },
    background: {
      default: "#ffffff",
      paper: "#ffffff",
      translucent: "rgba(255, 255, 255, 0.94)",
      sunken: "#f2f2f2",
    },
    text: { primary: "#000000", secondary: "#262626", disabled: "#595959" },
    divider: "#595959",
    focusRing: "#000000",
    controlBorder: "#262626",
    series: SERIES_LIGHT,
  },
  dark: {
    contrastThreshold: 4.5,
    primary: { main: "#8cc8ff" },
    error: { main: "#ff8a80" },
    warning: { main: "#ffd54f" },
    success: { main: "#7ee787" },
    info: { main: "#80d8ff" },
    background: {
      default: "#000000",
      paper: "#0a0a0a",
      translucent: "rgba(0, 0, 0, 0.94)",
      sunken: "#121212",
    },
    text: { primary: "#ffffff", secondary: "#e6e6e6", disabled: "#a6a6a6" },
    divider: "#a6a6a6",
    focusRing: "#ffffff",
    controlBorder: "#e6e6e6",
    series: SERIES_DARK,
  },
  // Thicker than the other themes' 2 px.
  focusRingWidth: 3,
  typography: {
    fontFamily: ["Roboto", "ui-sans-serif", "system-ui", "-apple-system", '"Segoe UI"', "sans-serif"].join(", "),
    h1: { fontSize: "clamp(28px, 4vw, 42px)", lineHeight: 1.1, fontWeight: 800 },
    h2: { fontSize: 24, fontWeight: 800 },
    h3: { fontSize: 19, fontWeight: 800 },
    button: { fontWeight: 700, textTransform: "none" },
  },
  shape: { borderRadius: 4 },
  components: {
    buttonRadius: 4,
    outlinedButtonBorder: 2,
    // A stronger tint, and a 3 px bar in the primary colour along the start edge.
    selectedRow: { radius: 4, rest: 0.24, hover: 0.32, accent: 3 },
    linkUnderline: "always",
    chipFontWeight: null,
  },
};
