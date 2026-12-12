import { useTranslation } from "react-i18next";

import { useNow } from "../shared/useNow";
import { ageText } from "./playgroundFormat";

/** How long ago a playground was made (JSW-122), read again each minute: "made 3 hr. ago". */
export default function PlaygroundAge({ created, testId }: { created: string; testId: string }) {
  const { t, i18n } = useTranslation();
  const now = useNow(60_000);
  return <span data-testid={testId}>{t("playgrounds.age", { age: ageText(created, now, i18n.language) })}</span>;
}
