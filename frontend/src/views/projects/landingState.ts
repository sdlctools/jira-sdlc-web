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
  // JSW-33: it waits for the merge conflict's resolution; a new landing carried it on.
  paused: "waiting",
  resumed: "idle",
};

/** Queued or merging: the screen asks again until it ends. */
export const landingLive = (landing: Landing | null) => landing !== null && (landing.status === "queued" || landing.status === "running");

/** Not ended yet: live, or paused on a merge conflict until its resolution approves (JSW-33). No Merge meanwhile; a
 * queued or paused one can be cancelled. */
export const landingPending = (landing: Landing | null) => landingLive(landing) || landing?.status === "paused";

