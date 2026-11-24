import type { ReactNode } from "react";
import Box from "@mui/material/Box";

export type FeedbackStripProps = {
  /** The border's colour: `info` (a note), `success` (unsaved changes ready to save), `neutral` (a summary). */
  tone: "info" | "success" | "neutral";
  children: ReactNode;
  /** Its height cap — px, or a share of its column (`"40%"`); past it the strip scrolls. */
  maxHeight?: number | string;
  /** A row of actions at its end (Update · Save as copy · Discard). */
  actions?: ReactNode;
  /** An accessible name — given one, it is a `region`. */
  ariaLabel?: string;
  testId: string;
};

const BORDER = { info: "info.main", success: "success.main", neutral: "divider" } as const;

/**
 * **The raised strip** a side panel repeats — a note (`info`), a
 * strip of unsaved changes (`success`), a summary (`neutral`): a paper box with a one-pixel border in its tone,
 * the same shape every time.
 */
function FeedbackStrip({ tone, children, maxHeight, actions, ariaLabel, testId }: FeedbackStripProps) {
  return (
    <Box
      role={ariaLabel === undefined ? undefined : "region"}
      aria-label={ariaLabel}
      data-testid={testId}
      data-tone={tone}
      sx={{
        flexShrink: 0,
        border: "1px solid",
        borderColor: BORDER[tone],
        borderRadius: 1,
        bgcolor: "background.paper",
        px: 1,
        py: 0.75,
        maxHeight,
        overflowY: maxHeight === undefined ? undefined : "auto",
        display: "flex",
        alignItems: "center",
        gap: 1,
        flexWrap: "wrap",
      }}
    >
      <Box sx={{ flex: "1 1 12rem", minWidth: 0 }}>{children}</Box>
      {actions !== undefined && <Box sx={{ display: "flex", gap: 0.5, flexShrink: 0, flexWrap: "wrap" }}>{actions}</Box>}
    </Box>
  );
}

export default FeedbackStrip;
