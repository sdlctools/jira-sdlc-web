import type { BacklogItemStatus, Impact, RequestStatus, Urgency } from "../../api/backlog";
import type { StateBadgeState } from "../../design-system/components/feedback";

/** How an item's status reads as a badge's colour. */
export const ITEM_STATE: Record<BacklogItemStatus, StateBadgeState> = {
  new: "idle", triaged: "waiting", in_request: "running", planned: "done", merged: "cancelled", rejected: "failed",
};

export const REQUEST_STATE: Record<RequestStatus, StateBadgeState> = {
  draft: "idle", planning: "running", planned: "done", failed: "failed", discarded: "cancelled",
};

/** Sort keys: the most urgent and the highest impact first when sorted ascending. */
export const URGENCY_RANK: Record<Urgency, number> = { now: 0, soon: 1, later: 2 };
export const IMPACT_RANK: Record<Impact, number> = { high: 0, medium: 1, low: 2 };

/** Refs as typed in a field: one per line, or comma-separated. */
export const parseRefs = (text: string) => [...new Set(text.split(/[\n,]/).map((r) => r.trim()).filter((r) => r !== ""))];
