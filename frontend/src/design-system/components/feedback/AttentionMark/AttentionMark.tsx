import { keyframes } from "@emotion/react";
import Box from "@mui/material/Box";
import Tooltip from "@mui/material/Tooltip";
import NotificationImportantRounded from "@mui/icons-material/NotificationImportantRounded";

import { ATTENTION_PALETTE } from "./attention";

const pulse = keyframes`
  0%, 100% { opacity: 1; }
  50% { opacity: 0.35; }
`;

export type AttentionMarkProps = {
  /** What needs the reader ("Needs you"): the icon's accessible name and its tooltip. */
  label: string;
  size?: "small" | "medium";
  testId: string;
};

/**
 * **A thing waits on the reader** — a warning icon that pulses gently, so a row or a tile that needs the reader
 * stands out among the ones that don't; still under reduced motion (as `StateBadge`'s running icon). Named by its
 * label. Pair it with `attentionEdge` (`./attention.ts`) on the row or card it marks.
 */
function AttentionMark({ label, size = "small", testId }: AttentionMarkProps) {
  return (
    <Tooltip title={label}>
      <Box
        component="span"
        role="img"
        aria-label={label}
        data-testid={testId}
        sx={{ display: "inline-flex", flexShrink: 0, color: ATTENTION_PALETTE }}
      >
        <NotificationImportantRounded
          fontSize={size}
          sx={{ animation: `${pulse} 1.6s ease-in-out infinite`, "@media (prefers-reduced-motion: reduce)": { animation: "none" } }}
        />
      </Box>
    </Tooltip>
  );
}

export default AttentionMark;
