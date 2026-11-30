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
