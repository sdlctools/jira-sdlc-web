import AutorenewRounded from "@mui/icons-material/AutorenewRounded";
import BlockRounded from "@mui/icons-material/BlockRounded";
import CheckCircleRounded from "@mui/icons-material/CheckCircleRounded";
import ErrorRounded from "@mui/icons-material/ErrorRounded";
import HourglassTopRounded from "@mui/icons-material/HourglassTopRounded";
import RadioButtonUncheckedRounded from "@mui/icons-material/RadioButtonUncheckedRounded";
import type { SvgIconComponent } from "@mui/icons-material";

/** A generic state: where a thing is in its life, with no domain in it. */
export type StateBadgeState = "done" | "running" | "failed" | "waiting" | "cancelled" | "idle";

/** The palette key that colours each state — the one place these colours are named. */
export const STATE_PALETTE: Record<StateBadgeState, string> = {
  done: "success.main",
  running: "info.main",
  failed: "error.main",
  waiting: "warning.main",
  cancelled: "text.disabled",
  idle: "text.secondary",
};

/** The icon that marks each state — the one place these icons are named. */
export const STATE_ICON: Record<StateBadgeState, SvgIconComponent> = {
  done: CheckCircleRounded,
  running: AutorenewRounded,
  failed: ErrorRounded,
  waiting: HourglassTopRounded,
  cancelled: BlockRounded,
  idle: RadioButtonUncheckedRounded,
};
