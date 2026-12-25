import type { InstanceOp, InstanceState, KeptState } from "../../api/types";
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

/** The app's own stop of a landed issue's instance (backlog item 181), when that is the last thing done to it. */
export const landedStop = (op: InstanceOp | null) => (op !== null && op.action === "stop" && op.reason === "landed" ? op : null);

export type When = (v: string) => string;

/** The events that change what an instance's row shows (`docs/events.md`, JSW-42): the rows, their ops, runs, asks,
 * landings and pauses, grants, the issue's approval. */
export const INSTANCE_FAMILIES = ["instance.", "instances.", "instance_op.", "run.", "ask.", "landing.", "resolution.", "grant.", "issue."] as const;
