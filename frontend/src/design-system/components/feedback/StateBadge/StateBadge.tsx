import { keyframes } from "@emotion/react";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";

import { STATE_ICON, STATE_PALETTE, type StateBadgeState } from "./states";

const spin = keyframes`
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
`;

export type StateBadgeProps = {
  state: StateBadgeState;
  /** The state's word ("Running"); also the accessible name when `variant="icon"`. */
  label: string;
  /** `chip` (icon + word, outlined), `text` (icon + word, no outline), `icon` (icon only, tooltip = label). Default `chip`. */
  variant?: "chip" | "text" | "icon";
  size?: "small" | "medium";
  testId: string;
};

/**
 * **A generic state as icon, colour and word** — the one place a
 * state (`done`, `running`, `failed`, `waiting`, `cancelled`, `idle`) meets
 * its palette colour ({@link STATE_PALETTE}) and its icon ({@link STATE_ICON}),
 * so every component that colours by state agrees. The running icon turns,
 * and stands still under reduced motion. The root carries `data-state`.
 */
function StateBadge({ state, label, variant = "chip", size = "small", testId }: StateBadgeProps) {
  const Icon = STATE_ICON[state];
  const icon = (
    <Icon
      fontSize={size}
      sx={
        state === "running"
          ? { animation: `${spin} 1.4s linear infinite`, "@media (prefers-reduced-motion: reduce)": { animation: "none" } }
          : undefined
      }
    />
  );

  if (variant === "icon") {
    return (
      <Tooltip title={label}>
        <Box
          component="span"
          role="img"
          aria-label={label}
          data-testid={testId}
          data-state={state}
          sx={{ display: "inline-flex", color: STATE_PALETTE[state] }}
        >
          {icon}
        </Box>
      </Tooltip>
    );
  }

  if (variant === "text") {
    return (
      <Box
        component="span"
        data-testid={testId}
        data-state={state}
        sx={{ display: "inline-flex", alignItems: "center", gap: 0.5, color: STATE_PALETTE[state] }}
      >
        {icon}
        <Typography component="span" variant={size === "small" ? "caption" : "body2"} sx={{ color: "text.primary" }}>
          {label}
        </Typography>
      </Box>
    );
  }

  return (
    <Chip
      variant="outlined"
      size={size}
      icon={icon}
      label={label}
      data-testid={testId}
      data-state={state}
      sx={{ color: STATE_PALETTE[state], borderColor: STATE_PALETTE[state], "& .MuiChip-icon": { color: "inherit" }, "& .MuiChip-label": { color: "text.primary" } }}
    />
  );
}

export default StateBadge;
