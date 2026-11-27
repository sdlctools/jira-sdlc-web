import type { Landing } from "../../api/types";
import type { StateBadgeState } from "../../design-system/components/feedback";

/**
 * What the executor is told when a worktree is refreshed after another issue landed: the skill's notes, sent as they
 * are (machine-facing, like a CLI argument), not chrome.
 */
export const REFRESH_NOTE =
  "Another issue landed on the base branch since this branch was cut: bring this branch current with it (merge the base in, " +
  "resolve nothing by guessing: ask), run the tests, and push. Keep the issue's status and its pull request as they are.";

export const LANDING_BADGE: Record<Landing["status"], StateBadgeState> = {
  queued: "waiting",
  running: "running",
  done: "done",
  failed: "failed",
  cancelled: "cancelled",
};

export const landingLive = (landing: Landing | null) => landing !== null && (landing.status === "queued" || landing.status === "running");

