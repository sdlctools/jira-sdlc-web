import { useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";

import { databaseDown, onDatabaseDown } from "../../api/databaseDown";
import { InlineAlert } from "../../design-system/components/feedback";

/** **The app's database is down**: what it means and what to do, above every screen (the playground panel's, which has no
 * shell, too), until it is back. */
export default function DatabaseDownBanner() {
  const { t } = useTranslation();
  const down = useSyncExternalStore(onDatabaseDown, databaseDown);
  if (down === null) return null;
  return (
    <InlineAlert severity="error" title={t("databaseDown.title")} detail={down.start || undefined} testId="layout-database-down">
      {t("databaseDown.what")} {down.start !== "" && t("databaseDown.start")}
    </InlineAlert>
  );
}
