/**
 * **A team's words** (JSW-61), pure: what a run's `team` reads as, and a built-in role's model and effort.
 */
import type { TFunction } from "i18next";

import type { BuiltinRole } from "../../api/teams";

/** A run's `team` as shown: a team's name, the built-in default's word, or null (`""`: its profile was picked for it,
 * or its kind has no role) when nothing is to be shown. */
export function runTeamText(team: string | undefined, t: TFunction): string | null {
  if (team === undefined || team === "") return null;
  return team === "built-in" ? t("teams.builtin") : team;
}

/** A built-in role as a line: `opus, high` (`sonnet` with no effort). */
export const builtinText = (role: BuiltinRole | undefined) =>
  role === undefined ? "" : role.effort === "" ? role.model : `${role.model}, ${role.effort}`;

/** The model families a seat's avatar tells apart, each with its mark and series slot (`seriesColor`). */
const FAMILIES: ReadonlyArray<{ match: RegExp; mark: string; slot: number }> = [
  { match: /opus/i, mark: "Op", slot: 0 },
  { match: /sonnet/i, mark: "So", slot: 1 },
  { match: /fable/i, mark: "Fa", slot: 2 },
  { match: /haiku/i, mark: "Ha", slot: 3 },
];

/** A profile's avatar on a team's table (JSW-61): its model family's mark and colour, so opus and sonnet are told apart
 * at a glance; another model, its own first letters on the last slot. */
export function modelMark(model: string): { mark: string; slot: number } {
  const family = FAMILIES.find((one) => one.match.test(model));
  if (family !== undefined) return { mark: family.mark, slot: family.slot };
  const bare = model.replace(/^claude-/i, "").replace(/[^A-Za-z0-9]/g, "");
  const mark = bare.slice(0, 2);
  return { mark: mark === "" ? "?" : mark.charAt(0).toUpperCase() + mark.slice(1).toLowerCase(), slot: 6 };
}
