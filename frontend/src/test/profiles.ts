import type { WorkerProfile } from "../api/profiles";
import type { Team, Teams } from "../api/teams";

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

/** A team (JSW-61): every role on the built-in default unless given. */
export const team = (over: Partial<Team> & Pick<Team, "id" | "name">): Team => ({
  default: false, roles: { assigner: null, executor: null, reviewer: null, qa: null, manager: null },
  created: "2026-11-29T10:00:00Z", updated: "2026-11-29T10:00:00Z", ...over,
});

/** The station's teams: acme, the default, runs its executor on opus-high and its reviewer on sonnet-high; beta sets
 * only the assigner (fable-medium). */
export const TEAMS: Teams = {
  teams: [
    team({ id: 7, name: "acme", default: true, roles: { assigner: null, executor: PROFILES[2], reviewer: PROFILES[3], qa: null, manager: null } }),
    team({ id: 8, name: "beta", roles: { assigner: PROFILES[1], executor: null, reviewer: null, qa: null, manager: null } }),
  ],
  default: 7,
  builtin: {
    assigner: { model: "opus", effort: "high" }, executor: { model: "opus", effort: "high" },
    reviewer: { model: "sonnet", effort: "high" }, qa: { model: "sonnet", effort: "" },
    manager: { model: "opus", effort: "high" },
  },
  roles: ["assigner", "executor", "reviewer", "qa", "manager"],
  station: "hub",
};

/** The same station with no default team. */
export const TEAMS_NO_DEFAULT: Teams = { ...TEAMS, default: null, teams: TEAMS.teams.map((one) => ({ ...one, default: false })) };
