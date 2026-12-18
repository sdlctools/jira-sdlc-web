import { useId, useState, type ReactNode } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import { useTheme } from "@mui/material/styles";
import KeyboardArrowRightRoundedIcon from "@mui/icons-material/KeyboardArrowRightRounded";

import type { VisibleLabel } from "../../a11y";

export type DisclosureRowProps = {
  /** The row's words: what opens ("backend/", "./stack status"). Part of the button's name. */
  title: VisibleLabel;
  /** At the row's end, inside the button: a count, a few chips. Never interactive. */
  meta?: ReactNode;
  /** Controlled: open (true) or closed. Absent, it keeps its own, starting at `defaultExpanded`. */
  expanded?: boolean;
  /** Uncontrolled: open at first. Default false. */
  defaultExpanded?: boolean;
  onExpandedChange?: (expanded: boolean) => void;
  /** What opens under the row; rendered only while open. */
  children: ReactNode;
  /** The root's test id; the button is `<testId>-toggle`, the opened part `<testId>-region`. */
  testId: string;
};

/**
 * **A one-line row that opens what it names, under it** — lighter than `ExpandableRow`'s plate: a full-width text
 * button with a chevron at its start (pointing the way the text runs, down when open; mirrored under RTL), its title
 * cut with an ellipsis, and `meta` at its end. What it holds is rendered only while open, so a long list costs nothing
 * closed. A stack of them reads as a compact outline (a repo's folders, a report behind its name).
 */
function DisclosureRow({ title, meta, expanded, defaultExpanded = false, onExpandedChange, children, testId }: DisclosureRowProps) {
  const { direction, transitions } = useTheme();
  const id = useId();
  const [own, setOwn] = useState(defaultExpanded);
  const open = expanded ?? own;
  const toggle = () => {
    if (expanded === undefined) setOwn(!open);
    onExpandedChange?.(!open);
  };
  const transform = open ? "rotate(90deg)" : direction === "rtl" ? "scaleX(-1)" : "none";
  return (
    <Box data-testid={testId} sx={{ minWidth: 0 }}>
      <Button
        fullWidth
        color="inherit"
        onClick={toggle}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        data-testid={`${testId}-toggle`}
        sx={{ justifyContent: "flex-start", textAlign: "start", fontWeight: 400, px: 0.5, py: 0.25, minHeight: 32, gap: 0.75 }}
      >
        <KeyboardArrowRightRoundedIcon
          fontSize="small"
          aria-hidden
          sx={{ flex: "none", color: "text.secondary" }}
          // The theme's transition, so a reader who asks for reduced motion sees none.
          style={{ transform, transition: transitions.create("transform", { duration: 150 }) }}
        />
        <Box component="span" sx={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{title}</Box>
        {meta !== undefined && <Box component="span" sx={{ flex: "none", display: "inline-flex", alignItems: "center", gap: 0.75 }}>{meta}</Box>}
      </Button>
      {open && (
        <Box id={id} data-testid={`${testId}-region`} sx={{ paddingInlineStart: 3.5, pb: 0.5, minWidth: 0 }}>
          {children}
        </Box>
      )}
    </Box>
  );
}

export default DisclosureRow;
