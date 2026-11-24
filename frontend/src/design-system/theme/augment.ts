import type { CSSProperties } from "react";

import type { SeriesPalette } from "../themes/series";

/**
 * The app's additions to MUI's theme types — global once this file is in the
 * program, so it is imported (for its types) by `buildTheme.ts`.
 */
declare module "@mui/material/styles" {
  interface TypeBackground {
    /** The header's fill — translucent so the body shows through the blur. */
    translucent: string;
    /** Inset surface: the sidebar rail. */
    sunken: string;
  }

  /** The accessibility baseline's colours, one per scheme. */
  interface Palette {
    /** The keyboard focus ring, at 3:1 or better against every background. */
    focusRing: string;
    /** A form control's resting border (an outlined field), at 3:1 or better against every background. */
    controlBorder: string;
    /** The categorical series colours (`themes/series.ts`): a chart's lines, a ring's slices. */
    series: SeriesPalette;
  }

  interface PaletteOptions {
    focusRing?: string;
    controlBorder?: string;
    series?: SeriesPalette;
  }

  interface Mixins {
    /**
     * **The keyboard focus ring** — the theme's `focusRingWidth` in its
     * palette's `focusRing`, 2 px off the element. Spread it under
     * `&:focus-visible` on anything focusable that is not an MUI button (a
     * scrolling region, a plain link); MUI's buttons draw it already.
     */
    focusRing?: CSSProperties;
  }

  /** The monospace token (`typography.ts`) — machine words: ids, paths, flags. */
  interface TypographyVariants {
    fontFamilyMonospace?: string;
  }

  interface TypographyVariantsOptions {
    fontFamilyMonospace?: string;
  }
}
