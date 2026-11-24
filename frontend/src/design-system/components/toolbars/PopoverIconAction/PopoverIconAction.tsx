import { useState, type ReactNode } from "react";
import Badge from "@mui/material/Badge";
import Popover from "@mui/material/Popover";

import IconAction from "../IconAction/IconAction";

export type PopoverIconActionProps = {
  /** The tooltip and the button's accessible name; say the count in it ("Decisions, 3 waiting"). */
  label: string;
  /** The icon, `fontSize="small"`. */
  icon: ReactNode;
  /** A number on the icon; 0 or absent, no badge. Over `badgeMax` it reads `99+`. */
  count?: number;
  badgeMax?: number;
  /** The popover's body; `close` shuts it (after a link is followed, say). */
  children: (close: () => void) => ReactNode;
  /** The popover's width in px. Default 400. */
  width?: number;
  testId: string;
};

/**
 * **An icon action that opens a popover**, with an optional count
 * badge on its icon: a top bar's notifications, its inbox. The button
 * says `aria-haspopup="dialog"` and whether the popover is open; the
 * popover hangs from the button's end edge, and Escape or a click
 * outside closes it. The body is the caller's, given a `close`.
 */
function PopoverIconAction({ label, icon, count = 0, badgeMax = 99, children, width = 400, testId }: PopoverIconActionProps) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const close = () => setAnchor(null);
  return (
    <>
      <IconAction
        label={label}
        onClick={(event) => setAnchor(event.currentTarget)}
        popupOpen={anchor !== null}
        popupKind="dialog"
        color={anchor !== null ? "primary" : "default"}
        testId={testId}
      >
        <Badge badgeContent={count} max={badgeMax} color="error" invisible={count <= 0} data-testid={`${testId}-badge`}>
          {icon}
        </Badge>
      </IconAction>
      <Popover
        open={anchor !== null}
        anchorEl={anchor}
        onClose={close}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
        slotProps={{ paper: { sx: { width: `min(${width}px, calc(100vw - 32px))`, maxHeight: "70vh", display: "flex", flexDirection: "column" }, "data-testid": `${testId}-popover` } as object }}
      >
        {anchor !== null && children(close)}
      </Popover>
    </>
  );
}

export default PopoverIconAction;
