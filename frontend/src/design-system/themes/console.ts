import { SERIES_DARK, SERIES_LIGHT } from "./series";
import type { ThemeDefinition } from "./types";

/** A Linux terminal's type: JetBrains Mono (bundled, `@fontsource-variable/jetbrains-mono`), then the monospace faces a Linux, macOS or Windows machine already has. */
const TERMINAL_FONT = [
  '"JetBrains Mono Variable"',
  '"JetBrains Mono"',
  '"DejaVu Sans Mono"',
  '"Ubuntu Mono"',
  '"Liberation Mono"',
  "ui-monospace",
  "Menlo",
  "Consolas",
  "monospace",
].join(", ");

/**
 * **Console** — a Linux terminal. Its colours are the Tango palette that
 * gnome-terminal and much of the Linux desktop ship as the ANSI colours:
 * the prompt's bright green as the accent, cyan, blue, magenta, yellow and
 * red for the rest, near-black pages with a faint green cast in dark and a
 * paper-white terminal in light. Everything is set in one monospace face,
 * corners are square, links are underlined, and the selected nav row carries
 * a bar like a block cursor.
 *
 * Each ANSI colour is taken to WCAG AA where it is text — darkened on the
 * light paper, lightened on the dark (ported from chessapp, where its
 * contrast is measured by tests).
 */
export const consoleTheme: ThemeDefinition = {
  id: "console",
  labelKey: "settings.appearance.themes.console",
  light: {
    // WCAG AA: a button's text colour is picked at 4.5:1, not MUI's 3.
    contrastThreshold: 4.5,
    // Tango's dark green, blue, cyan and red, darkened to AA as text on the paper.
    primary: { main: "#3b6e0a" },
    secondary: { main: "#06787a" },
    error: { main: "#a40000" },
    warning: { main: "#8f5b00" },
    info: { main: "#204a87" },
    success: { main: "#3b6e0a" },
    background: {
      default: "#f3f4ee",
      paper: "#fbfbf7",
      translucent: "rgba(243, 244, 238, 0.9)",
      sunken: "#ebede5",
    },
    text: { primary: "#1d261b", secondary: "#4c5a47" },
    divider: "#d2d7c9",
    focusRing: "#3b6e0a",
    controlBorder: "#737f6c",
    series: SERIES_LIGHT,
  },
  dark: {
    contrastThreshold: 4.5,
    // The prompt's bright green, and Tango's bright cyan, red, yellow and blue.
    primary: { main: "#8ae234" },
    secondary: { main: "#34e2e2" },
    error: { main: "#f25c5c" },
    warning: { main: "#fce94f" },
    info: { main: "#8fb4e0" },
    success: { main: "#8ae234" },
    background: {
      default: "#0e100e",
      paper: "#151915",
      translucent: "rgba(14, 16, 14, 0.9)",
      sunken: "#0b0d0b",
    },
    // Tango's terminal foreground (#d3d7cf), with the green cast of the pages.
    text: { primary: "#d3dcc9", secondary: "#9aab91" },
    divider: "#2e3a2c",
    focusRing: "#8ae234",
    controlBorder: "#62745d",
    series: SERIES_DARK,
  },
  focusRingWidth: 2,
  typography: {
    fontFamily: TERMINAL_FONT,
    // Machine words (ids, paths, flags) in the same face as everything else.
    fontFamilyMonospace: TERMINAL_FONT,
    h1: { fontSize: "clamp(24px, 3.2vw, 34px)", lineHeight: 1.15, fontWeight: 700 },
    h2: { fontSize: 20, fontWeight: 700 },
    h3: { fontSize: 17, fontWeight: 700 },
    button: { fontWeight: 700, textTransform: "none" },
  },
  shape: { borderRadius: 2 },
  components: {
    // A terminal draws square boxes.
    buttonRadius: 0,
    outlinedButtonBorder: null,
    // The row you are on carries a bar along its start, like a block cursor.
    selectedRow: { radius: 0, rest: 0.18, hover: 0.28, accent: 3 },
    linkUnderline: "always",
    chipFontWeight: 700,
  },
};
