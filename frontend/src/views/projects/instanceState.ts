import type { InstanceState, KeptState } from "../../api/types";
import type { StateBadgeState } from "../../design-system/components/feedback";
import type { ExpandableRowTone } from "../../design-system/components/lists";

/** How an instance's state reads as a badge, and as its row's tone (the Instances tab, the issue view). */
export const STATE_BADGE: Record<InstanceState, StateBadgeState> = {
  running: "done",
  stopped: "idle",
  absent: "idle",
  stale: "waiting",
  no_stack: "cancelled",
  error: "failed",
  wiped: "cancelled",
  gone: "cancelled",
};

export const STATE_TONE: Record<InstanceState, ExpandableRowTone> = {
  running: "success",
  stopped: "neutral",
  absent: "neutral",
  stale: "warning",
  no_stack: "neutral",
  error: "error",
  wiped: "neutral",
  gone: "neutral",
};

/** A wiped or gone instance (JSW-26): kept, read-only; the server refuses every action on it. */
export const isKept = (instance: { state: InstanceState }): instance is { state: KeptState } =>
  instance.state === "wiped" || instance.state === "gone";

/** An op (or a run) still queued or running. */
export const opLive = (op: { status: string } | null) => op !== null && (op.status === "queued" || op.status === "running");

export type When = (v: string) => string;
