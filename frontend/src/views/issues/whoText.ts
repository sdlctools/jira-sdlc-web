import type { TFunction } from "i18next";

import type { TimelineWho } from "../../api/timeline";

/** Who did a step, as the Timeline tab names the recorded actor (JSW-48): a user's or an agent's name, the app's own
 * part, or "unknown" for a blank name; "" when nothing records anyone. */
export function whoText(who: TimelineWho | null, t: TFunction): string {
  if (who === null) return "";
  if (who.kind === "unknown") return t("timeline.who.unknown");
  if (who.kind === "app") return who.name === "" ? t("timeline.who.app") : t("timeline.who.appPart", { name: who.name });
  return who.name;
}
