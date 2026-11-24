import { SERIES_DARK, SERIES_LIGHT } from "./series";
import type { ThemeDefinition } from "./types";

/**
 * **The default theme** — ported value for value from chessapp's default
 * theme: a light scheme on a cool off-white page and a dark scheme on a
 * near-black one, the header's switch moving between the two. Colours that
 * are text are picked at WCAG AA.
 */
export const defaultTheme: ThemeDefinition = {
  id: "default",
  labelKey: "settings.appearance.themes.default",
  light: {
    // WCAG AA: a button's text colour is picked at 4.5:1, not MUI's 3.
    contrastThreshold: 4.5,
    primary: { main: "#2563eb" },
    // Darkened to AA as text on the page: MUI's #d32f2f, #ed6c02 and #0288d1.
    error: { main: "#d22c2c" },
    warning: { main: "#b45202" },
    info: { main: "#0273b1" },
    background: {
      default: "#eef2f7",
      paper: "#ffffff",
      translucent: "rgba(238, 242, 247, 0.85)",
      sunken: "#f8fafc",
    },
    text: { primary: "#1f2937", secondary: "#646e83" },
    divider: "#dfe5ee",
    focusRing: "#2563eb",
    controlBorder: "#7a8ba5",
    series: SERIES_LIGHT,
  },
  dark: {
    contrastThreshold: 4.5,
    primary: { main: "#60a5fa" },
    background: {
      default: "#0b0f16",
      paper: "#131a24",
      translucent: "rgba(11, 15, 22, 0.85)",
      sunken: "#0f1621",
    },
    text: { primary: "#e6ebf3", secondary: "#9aa6b7" },
    divider: "#26313f",
    focusRing: "#60a5fa",
    controlBorder: "#576880",
    series: SERIES_DARK,
  },
  focusRingWidth: 2,
  typography: {
    fontFamily: [
      "Roboto",
      "ui-sans-serif",
      "system-ui",
      "-apple-system",
      "BlinkMacSystemFont",
      '"Segoe UI"',
      "sans-serif",
    ].join(", "),
    h1: {
      fontSize: "clamp(28px, 4vw, 42px)",
      lineHeight: 1.05,
      letterSpacing: "-0.03em",
      fontWeight: 800,
    },
    h2: { fontSize: 24, letterSpacing: "-0.02em", fontWeight: 800 },
    h3: { fontSize: 19, letterSpacing: "-0.02em", fontWeight: 800 },
    button: { fontWeight: 700, textTransform: "none" },
  },
  shape: { borderRadius: 10 },
  components: {
    buttonRadius: 10,
    outlinedButtonBorder: null,
    // `selected` means "this is the route you are on", so it wants the weight
    // of an active nav button rather than MUI's faint tint, which is nearly
    // invisible against `background.sunken`.
    selectedRow: { radius: 10, rest: 0.16, hover: 0.24, accent: 0 },
    linkUnderline: null,
    chipFontWeight: null,
  },
};
