import type { ReactNode } from "react";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

/**
 * The title — the header's own `h1` — **or** a `heading` node of the
 * screen's own that holds the page's `h1` itself (: a Project's
 * breadcrumbs trail, its current crumb the heading), in the title's place.
 */
type ListScreenHeaderTitle = { title: ReactNode; heading?: undefined } | { heading: ReactNode; title?: undefined };

export type ListScreenHeaderProps = ListScreenHeaderTitle & {
  /** The caption under the title — "12 items", "3 of 12". */
  count?: ReactNode;
  /** A back button, first in the row (a `BackButton`). */
  back?: ReactNode;
  /** The screen's actions, at the row's end. */
  actions?: ReactNode;
  /**
   * Let the **title** wrap to a second line instead of being cut with an
   * ellipsis (the saved lists, whose titles are a reader's folder names). The
   * *actions* drop under the title whenever the row runs short whatever this
   * says — see the component.
   */
  wrap?: boolean;
  /** A second row under the first — filters, a search box. */
  children?: ReactNode;
  /** The title's direction: `auto` for a name the reader typed. Not read with a `heading`. */
  titleDir?: "auto" | "ltr" | "rtl";
  /** The root's test id; the parts are `-title` (no `heading`), `-heading` (a `heading`'s box), `-count` and `-actions`. */
  testId: string;
};

/**
 * **A list screen's top bar**: back, the title over its count,
 * the actions — over a bottom divider, fixed above the one region that
 * scrolls. Five screens wrote it with three spacings; this is the one
 * (`pb: 1.5`, `mb: 0.5`, `gap: 1`). The title is the screen's heading (`h1`)
 * — or, given a `heading` instead, that node, which brings its own `h1`.
 *
 * **The row always wraps**: the title box may shrink to nothing
 * (`minWidth: 0`, so a long title ellipses), and with the actions pinned
 * (`flexShrink: 0`) a narrow square — 288 px at the 320 px viewport WCAG
 * 1.4.10 asks about — crushed the `h1` to zero width, which is a heading no
 * one can read. Wrapping moves the actions to a line of their own instead;
 * with room for both nothing wraps, so no window that fits them changes.
 * On their own line the actions are held to it (`maxWidth: 100%`) and wrap
 * among themselves: unshrinkable, they kept their one-line width and ran past
 * the edge once a screen had more than 288 px of them (a collection's page,
 * /).
 */
function ListScreenHeader({ title, heading, count, back, actions, wrap = false, children, titleDir, testId }: ListScreenHeaderProps) {
  return (
    <Box
      data-testid={testId}
      sx={{ flexShrink: 0, pb: 1.5, mb: 0.5, borderBottom: "1px solid", borderColor: "divider" }}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap" }}>
        {back}
        <Box sx={{ flexGrow: 1, minWidth: 0 }}>
          {heading === undefined ? (
            <Typography
              variant="subtitle1"
              component="h1"
              dir={titleDir}
              noWrap={!wrap}
              data-testid={`${testId}-title`}
              sx={{ fontWeight: 700, lineHeight: 1.3 }}
            >
              {title}
            </Typography>
          ) : (
            <Box data-testid={`${testId}-heading`}>{heading}</Box>
          )}
          {count !== undefined && (
            <Typography
              variant="caption"
              data-testid={`${testId}-count`}
              sx={{ display: "block", color: "text.secondary" }}
            >
              {count}
            </Typography>
          )}
        </Box>
        {actions !== undefined && (
          <Box
            data-testid={`${testId}-actions`}
            sx={{ display: "flex", alignItems: "center", gap: 1, flexShrink: 0, flexWrap: "wrap", maxWidth: "100%" }}
          >
            {actions}
          </Box>
        )}
      </Box>
      {children !== undefined && <Box sx={{ mt: 1.25 }}>{children}</Box>}
    </Box>
  );
}

export default ListScreenHeader;
