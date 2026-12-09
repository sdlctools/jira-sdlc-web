import type { Grant, GrantsPayload, MergeConflicts, Resolution } from "../api/types";

/** An instance with no merge conflict read (JSW-32): not paused, no pairs, nothing unreadable, no resolution or grant. */
export const NO_MERGE: MergeConflicts = {
  paused: false, conflict: false, reason: "", sensitive: [], resolution: null, grant: null,
  base: [], pairs: [], errors: [], error: "", checked_at: null, worktree: "",
};

/** One that is: paused by the story machine, with the base rows behind it, and a pairwise warning. */
export const mergeConflicts = (over: Partial<MergeConflicts>): MergeConflicts => ({ ...NO_MERGE, ...over });

/** A base row (JSW-33: with its sensitive files and recipes). */
export const baseRow = (over: Partial<MergeConflicts["base"][number]>): MergeConflicts["base"][number] => ({
  repo: ".", against: "origin/development", files: [], sensitive: [], recipes: [], ...over,
});

/** A grant in force (JSW-33): the project's, allowing. */
export const grant = (over: Partial<Grant>): Grant => ({
  id: 1, scope: "resolve-conflicts", level: "project", issue_key: "", allow: true, value: "", set_by: "ada", set_at: "2026-11-27T10:00:00Z",
  expires_at: null, cleared_by: "", cleared_at: null, state: "active", ...over,
});

/** A resolution of a pause (JSW-33): the agent resolving, asked for by a user. */
export const resolution = (over: Partial<Resolution>): Resolution => ({
  id: 1, status: "resolving", by: "agent", started_by: "s", grant: null, conflict: "conflicts with origin/development",
  sensitive: [], resolver_run: { id: 60, status: "running", outcome: "", marker: "", error: "" }, review_run: null, error: "",
  created: "2026-11-27T10:00:00Z", finished: null, screen: false, pushed: false, ...over,
});

/** A merge setting (JSW-44): the project's, letting agents merge when approved and green. */
export const mergeGrant = (over: Partial<Grant>): Grant => grant({ id: 20, scope: "merge", value: "approved-green", ...over });

/** `GET projects/<slug>/grants/` (JSW-33): the merge-conflict scope, each level's grant, what resolves, the history;
 * and the merge setting (JSW-44), none unless `merge` says. */
export const grantsPayload = (
  over: {
    project?: Grant | null; issue?: Grant | null; effective?: Grant | null; history?: Grant[];
    merge?: { project?: Grant | null; issue?: Grant | null; effective?: Grant | null };
  } = {},
): GrantsPayload => {
  const project = over.project ?? null;
  const issue = over.issue ?? null;
  const merge = { project: over.merge?.project ?? null, issue: over.merge?.issue ?? null };
  return {
    scopes: [
      { scope: "resolve-conflicts", project, issue, effective: over.effective !== undefined ? over.effective : issue ?? project },
      { scope: "merge", ...merge, effective: over.merge?.effective !== undefined ? over.merge.effective : merge.issue ?? merge.project },
    ],
    settable: ["resolve-conflicts", "merge"],
    levels: ["project", "issue"],
    history: over.history ?? [issue, project].filter((g): g is Grant => g !== null),
    merge_policies: ["approved-green", "approved"],
  };
};
