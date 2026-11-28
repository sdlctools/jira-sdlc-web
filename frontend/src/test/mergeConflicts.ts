import type { Grant, GrantsPayload, MergeConflicts, Resolution } from "../api/types";

/** An instance with no merge conflict read (JSW-32): not paused, no pairs, nothing unreadable, no resolution or grant. */
export const NO_MERGE: MergeConflicts = {
  paused: false, conflict: false, reason: "", sensitive: [], resolution: null, grant: null,
  base: [], pairs: [], errors: [], error: "", checked_at: null, worktree: "",
};

/** One that is: paused by the gate, with the base rows behind it, and a pairwise warning. */
export const mergeConflicts = (over: Partial<MergeConflicts>): MergeConflicts => ({ ...NO_MERGE, ...over });

/** A base row (JSW-33: with its sensitive files and recipes). */
export const baseRow = (over: Partial<MergeConflicts["base"][number]>): MergeConflicts["base"][number] => ({
  repo: ".", against: "origin/development", files: [], sensitive: [], recipes: [], ...over,
});

/** A grant in force (JSW-33): the project's, allowing. */
export const grant = (over: Partial<Grant>): Grant => ({
  id: 1, scope: "resolve-conflicts", level: "project", issue_key: "", allow: true, set_by: "ada", set_at: "2026-11-27T10:00:00Z",
  expires_at: null, cleared_by: "", cleared_at: null, state: "active", ...over,
});

/** A resolution of a pause (JSW-33): the agent resolving, asked for by a user. */
export const resolution = (over: Partial<Resolution>): Resolution => ({
  id: 1, status: "resolving", by: "agent", started_by: "s", grant: null, conflict: "conflicts with origin/development",
  sensitive: [], resolver_run: { id: 60, status: "running", outcome: "", marker: "", error: "" }, review_run: null, error: "",
  created: "2026-11-27T10:00:00Z", finished: null, screen: false, pushed: false, ...over,
});

/** `GET projects/<slug>/grants/` (JSW-33): the one settable scope, each level's grant, what resolves, the history. */
export const grantsPayload = (
  over: { project?: Grant | null; issue?: Grant | null; effective?: Grant | null; history?: Grant[] } = {},
): GrantsPayload => {
  const project = over.project ?? null;
  const issue = over.issue ?? null;
  return {
    scopes: [{ scope: "resolve-conflicts", project, issue, effective: over.effective !== undefined ? over.effective : issue ?? project }],
    settable: ["resolve-conflicts"],
    levels: ["project", "issue"],
    history: over.history ?? [issue, project].filter((g): g is Grant => g !== null),
  };
};
