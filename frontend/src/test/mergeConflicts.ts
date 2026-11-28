import type { MergeConflicts } from "../api/types";

/** An instance with no merge conflict read (JSW-32): not paused, no pairs, nothing unreadable. */
export const NO_MERGE: MergeConflicts = {
  paused: false, reason: "", base: [], pairs: [], errors: [], error: "", checked_at: null, worktree: "",
};

/** One that is: paused by the gate, with the base rows behind it, and a pairwise warning. */
export const mergeConflicts = (over: Partial<MergeConflicts>): MergeConflicts => ({ ...NO_MERGE, ...over });
