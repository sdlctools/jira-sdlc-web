import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ExpandLessRoundedIcon from "@mui/icons-material/ExpandLessRounded";
import ExpandMoreRoundedIcon from "@mui/icons-material/ExpandMoreRounded";

export type ClampedContentProps = {
  /** What is shown: any content (Markdown drawn, a list). */
  children: ReactNode;
  /** Its height while clamped, in px: a few lines' worth (a line of body2 is about 20 px). */
  collapsedHeight: number;
  /** The toggle's words while clamped ("Show more") and while open ("Show less"). */
  moreLabel: string;
  lessLabel: string;
  /** Controlled: open (true) or clamped. Absent, it keeps its own, starting at `defaultExpanded`. */
  expanded?: boolean;
  /** Uncontrolled: open at first. Default false (clamped). */
  defaultExpanded?: boolean;
  /** The toggle was pressed: the state it asks for. */
  onExpandedChange?: (expanded: boolean) => void;
  /** The root's test id; the content is `<testId>-content`, the toggle `<testId>-toggle`. */
  testId: string;
};

/** Content shorter than this share above `collapsedHeight` isn't clamped: hiding two lines behind a button helps nobody. */
const SLACK = 1.25;

/**
 * **Content cut to a few lines, opened in place**: taller than `collapsedHeight` (by more than a quarter of it), it
 * stands at that height with its last lines fading out (a mask, so it fades on any background) and a "Show more"
 * button under it (`aria-expanded`, `aria-controls` the content); open, the button says "Show less". Shorter, it is
 * shown whole, with no button. Its height is measured as it lays out (a `ResizeObserver`), so a font, a width or new
 * text changes it. Everything stays in the page while clamped: find in page and a screen reader still reach it.
 */
function ClampedContent({
  children, collapsedHeight, moreLabel, lessLabel, expanded, defaultExpanded = false, onExpandedChange, testId,
}: ClampedContentProps) {
  const id = useId();
  const inner = useRef<HTMLDivElement>(null);
  const [own, setOwn] = useState(defaultExpanded);
  const [tall, setTall] = useState(false);
  const open = expanded ?? own;

  useLayoutEffect(() => {
    const node = inner.current;
    if (node !== null) setTall(node.scrollHeight > collapsedHeight * SLACK);
  }, [children, collapsedHeight]);
  useEffect(() => {
    const node = inner.current;
    if (node === null || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => setTall(node.scrollHeight > collapsedHeight * SLACK));
    observer.observe(node);
    return () => observer.disconnect();
  }, [collapsedHeight]);

  const clamped = tall && !open;
  const toggle = () => {
    const next = !open;
    if (expanded === undefined) setOwn(next);
    onExpandedChange?.(next);
  };
  return (
    <Box data-testid={testId} data-clamped={clamped ? "true" : "false"} sx={{ minWidth: 0 }}>
      <Box
        id={id}
        data-testid={`${testId}-content`}
        sx={clamped ? {
          maxHeight: collapsedHeight,
          overflow: "hidden",
          maskImage: "linear-gradient(to bottom, black 55%, transparent)",
          WebkitMaskImage: "linear-gradient(to bottom, black 55%, transparent)",
        } : undefined}
      >
        <Box ref={inner}>{children}</Box>
      </Box>
      {tall && (
        <Button
          size="small"
          onClick={toggle}
          aria-expanded={open}
          aria-controls={id}
          endIcon={open ? <ExpandLessRoundedIcon /> : <ExpandMoreRoundedIcon />}
          data-testid={`${testId}-toggle`}
          sx={{ mt: 0.25, marginInlineStart: -0.75 }}
        >
          {open ? lessLabel : moreLabel}
        </Button>
      )}
    </Box>
  );
}

export default ClampedContent;
