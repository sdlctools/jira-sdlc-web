import type { ReactNode } from "react";
import { CacheProvider } from "@emotion/react";
import Box from "@mui/material/Box";
import { ThemeProvider, type SxProps, type Theme } from "@mui/material/styles";

import { ltrCache } from "./rtlCache";

/** The outer theme, left to right — everything else (the colour variables, the locale) as it is. */
const leftToRight = (outer: Theme): Theme => ({ ...outer, direction: "ltr" });

/**
 * **Always left to right**, whatever the language: a part of the page that
 * must not mirror under Hebrew (the header's bar). Inside it:
 *
 * - the **emotion cache** is `ltrCache` (`muiltr`, no RTL plugin), so
 *   `marginInlineStart`, `left` and MUI's own styles are not flipped;
 * - the **theme's `direction`** is `ltr`, for the components that read it
 *   (menus' placement, sliders, tab scrolling, drawers' anchors) — through
 *   `ThemeProvider`'s function form, which takes the outer theme as it is
 *   (its CSS colour variables are not rebuilt or injected again);
 * - the **`dir` attribute** is `ltr`, for the browser's own layout and text.
 *
 * Under English it changes nothing. The one sanctioned exception to "one
 * provider owns the look" (`AppThemeWithLang`, `.claude/rules/theming-and-languages.md`):
 * it overrides direction for its subtree only, never language or theme.
 */
export function ForceLTR({ children, sx, testId }: { children: ReactNode; sx?: SxProps<Theme>; testId?: string }) {
  return (
    <CacheProvider value={ltrCache}>
      <ThemeProvider theme={leftToRight}>
        <Box dir="ltr" data-testid={testId} sx={sx}>
          {children}
        </Box>
      </ThemeProvider>
    </CacheProvider>
  );
}
