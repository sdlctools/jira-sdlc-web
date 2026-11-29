import type { ProjectProfiles, WorkerProfile } from "../api/profiles";

/** Worker profiles as the server seeds them (JSW-20), and one retired. */
export const profile = (over: Partial<WorkerProfile>): WorkerProfile => ({
  id: 1, name: "opus-high", model: "claude-opus-5-5", effort: "high", note: "", retired: false, ...over,
});

export const PROFILES: WorkerProfile[] = [
  profile({ id: 4, name: "fable-high", model: "claude-fable-5-2" }),
  profile({ id: 3, name: "fable-medium", model: "claude-fable-5-2", effort: "medium" }),
  profile({}),
  profile({ id: 2, name: "sonnet-high", model: "claude-sonnet-5-5" }),
  profile({ id: 9, name: "haiku-old", model: "claude-haiku-4-5", effort: "", retired: true }),
];

/** A project whose executor runs on opus-high and reviewer on sonnet-high; no other role set. */
export const PROJECT_PROFILES: ProjectProfiles = {
  defaults: { assigner: null, executor: PROFILES[2], qa: null, reviewer: PROFILES[3], landing: null, manager: null },
  profiles: PROFILES,
};
