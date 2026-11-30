/**
 * Teams (JSW-61, phase 1): a station's named set of worker profiles, one per role. A backlog request picks its team at
 * Plan it; every run of its issues takes its role's profile from that team, else from the station's default team,
 * else from the built-in default. The list is a read for anyone; creating, renaming, setting a role and setting the
 * default need staff (the `settings` right). No delete in phase 1.
 */
import { apiRequest } from "./client";
import type { WorkerProfile } from "./profiles";

/** The roles a team sets a profile for, in this order; `manager` (JSW-62): a job's manager runs' seat. */
export const TEAM_ROLES = ["assigner", "executor", "reviewer", "qa", "manager"] as const;
export type TeamRole = (typeof TEAM_ROLES)[number];

/** What a team's name may be (the server checks it too): lowercase, digits, `.`, `_`, `-`; never `built-in`. */
export const TEAM_NAME = /^[a-z0-9][a-z0-9._-]{0,39}$/;

export type Team = {
  id: number;
  name: string;
  /** The station's default team. */
  default: boolean;
  /** null: the built-in default for that role. */
  roles: Record<TeamRole, WorkerProfile | null>;
  created: string;
  updated: string;
};

/** A role's built-in model and effort (`""`: the CLI's default effort). */
export type BuiltinRole = { model: string; effort: string };

export type Teams = {
  /** By name. */
  teams: Team[];
  /** The station's default team's id; null: the built-in default applies. */
  default: number | null;
  builtin: Record<TeamRole, BuiltinRole>;
  roles: TeamRole[];
  /** This station's name. */
  station: string;
};

/** A team as a request (or the issue view) names it. */
export type TeamRef = { id: number; name: string };

/** A request's team change: team names, null for none. */
export type TeamChange = { by: string; at: string; from: string | null; to: string | null };

/** What a write sends: the roles named only (`null` clears one: the built-in default). `default: true` makes it the
 * station's default; `false` on the default leaves the station with none. */
export type TeamFields = { name?: string; roles?: Partial<Record<TeamRole, number | null>>; default?: boolean };

const send = (method: "POST" | "PATCH", body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const getTeams = () => apiRequest<Teams>("/teams/");

/** 400 `{error, fields?}` says why not (`fields.name`, `fields.roles`). */
export const createTeam = (fields: TeamFields & { name: string }) => apiRequest<Team>("/teams/", send("POST", fields));

export const updateTeam = (id: number, fields: TeamFields) => apiRequest<Team>(`/teams/${id}/`, send("PATCH", fields));
