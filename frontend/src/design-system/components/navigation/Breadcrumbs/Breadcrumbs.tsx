import type { ElementType, ReactNode } from "react";
import MuiBreadcrumbs from "@mui/material/Breadcrumbs";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";

import type { VisibleLabel } from "../../a11y";
import { linkProps, type LinkTarget } from "../../link";

/** One step of the chain: a place above the current one. */
export type Crumb = {
  /** Stable, for its test id (`<testId>-<id>`) — a folder's id, `root`. */
  id: string;
  label: VisibleLabel;
  /** Open it — or give a `link`. */
  onClick?: () => void;
  link?: LinkTarget;
};

export type BreadcrumbsProps = {
  /** The places above the current one, the top first. */
  crumbs: readonly Crumb[];
  /** Where the reader is — text, not a link, marked `aria-current="page"`. */
  current: ReactNode;
  /** The trail's accessible name ("Folders"). */
  ariaLabel: string;
  /** Between the steps. Default: MUI's `/`, which reads the same in every language. */
  separator?: ReactNode;
  /** The trail's test id; each crumb is `<testId>-<id>`, the current one `<testId>-current`. */
  testId: string;
  /** The current place's own test id (: a folder trail named it by the folder's id). */
  currentTestId?: string;
  /**
   * The element the current place is rendered as — `"h1"` where the trail
   * stands in for a screen's title (: a Project's header), so the
   * place is the page's heading. Default: a `p`, as before.
   */
  currentComponent?: ElementType;
};

/**
 * **Where the reader is in a nested tree** — MUI's `Breadcrumbs`,
 * which the hand-built folder trail re-created (and got the last separator
 * wrong). Every step above is a link-styled button (or a real link); the
 * current place is text (or, `currentComponent`, a heading). Names take
 * `dir="auto"`, and the trail runs the reading direction's way.
 */
function Breadcrumbs({
  crumbs,
  current,
  ariaLabel,
  separator,
  testId,
  currentTestId = `${testId}-current`,
  currentComponent,
}: BreadcrumbsProps) {
  return (
    <MuiBreadcrumbs aria-label={ariaLabel} separator={separator} data-testid={testId} sx={{ typography: "body2" }}>
      {crumbs.map((crumb) => (
        <Link
          key={crumb.id}
          onClick={crumb.onClick}
          underline="hover"
          color="inherit"
          dir="auto"
          data-testid={`${testId}-${crumb.id}`}
          sx={{ typography: "body2", verticalAlign: "baseline" }}
          {...(crumb.link === undefined ? { component: "button", type: "button" } : linkProps(crumb.link))}
        >
          {crumb.label}
        </Link>
      ))}
      <Typography
        variant="body2"
        {...(currentComponent === undefined ? {} : { component: currentComponent })}
        aria-current="page"
        dir="auto"
        data-testid={currentTestId}
        // A heading is a screen's title, a reader's name: it wraps anywhere rather than run out of the row.
        sx={{ color: "text.primary", fontWeight: 600, ...(currentComponent === undefined ? {} : { overflowWrap: "anywhere" }) }}
      >
        {current}
      </Typography>
    </MuiBreadcrumbs>
  );
}

export default Breadcrumbs;
