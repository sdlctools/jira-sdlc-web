import type { ReactNode } from "react";
import Alert, { type AlertColor } from "@mui/material/Alert";
import AlertTitle from "@mui/material/AlertTitle";
import Box from "@mui/material/Box";

import { monospaceOf } from "../../../theme/typography";

export type InlineAlertProps = {
  severity: AlertColor;
  /** A bold first line. */
  title?: ReactNode;
  /** What happened, and what to do. */
  children: ReactNode;
  /**
   * Machine words under it — a parse error, a file name, an id — set in
   * monospace and pinned left to right, so they are never mirrored.
   */
  detail?: string;
  /** A button or two at its end ("Retry"): beside the words, or under them when there is no room for both. */
  action?: ReactNode;
  /** Its close button; absent, it cannot be dismissed. */
  onClose?: () => void;
  /** `outlined` for a quieter one inside a form. */
  variant?: "standard" | "outlined";
  /** Tighter padding, for a panel. */
  dense?: boolean;
  /** The alert's test id; the detail is `<testId>-detail`. */
  testId: string;
};

/**
 * **An alert in the page's flow**: MUI's `Alert` with an optional
 * title, action, close button, and an LTR detail block — a problem and
 * what exactly went wrong, the one inline error. Its role is
 * MUI's: `alert`. Its words take the whole row, so a field put among them
 * is as wide as the alert; an action sits beside them only while they keep a
 * readable width.
 */
function InlineAlert({ severity, title, children, detail, action, onClose, variant = "standard", dense = false, testId }: InlineAlertProps) {
  const words = (
    <>
      {title !== undefined && <AlertTitle sx={{ mb: 0.25 }}>{title}</AlertTitle>}
      {children}
      {detail !== undefined && (
        <Box
          component="pre"
          dir="ltr"
          data-testid={`${testId}-detail`}
          sx={{
            m: 0,
            mt: 0.5,
            whiteSpace: "pre-wrap",
            overflowWrap: "anywhere",
            typography: "caption",
            fontFamily: monospaceOf,
            textAlign: "start",
          }}
        >
          {detail}
        </Box>
      )}
    </>
  );
  return (
    <Alert severity={severity} variant={variant} onClose={onClose} data-testid={testId} sx={{ ...(dense && { py: 0.25 }), "& .MuiAlert-message": { flexGrow: 1 } }}>
      {action == null ? words : (
        // `rem`, not a breakpoint: the alert's own width decides, wherever it sits.
        <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "flex-start", columnGap: 2, rowGap: 1 }}>
          <Box sx={{ flex: "1 1 12rem", minWidth: 0 }}>{words}</Box>
          <Box sx={{ flex: "0 1 auto", minWidth: 0, mt: -0.5 }}>{action}</Box>
        </Box>
      )}
    </Alert>
  );
}

export default InlineAlert;
