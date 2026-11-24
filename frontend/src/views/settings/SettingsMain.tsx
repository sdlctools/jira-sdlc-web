import { Navigate, useParams } from "react-router";
import { useTranslation } from "react-i18next";

import ScreenHeader from "../shared/ScreenHeader";
import AppearanceTab from "./AppearanceTab";
import { usePageTitle } from "../main/pageTitle";

/** The tabs of `/settings/<tab>`. Settings is reached from the header's icon (`views/main/Layout.tsx`), not the sidebar. */
const TABS = ["appearance"] as const;
type SettingsTab = (typeof TABS)[number];

const isTab = (tab: string | undefined): tab is SettingsTab => TABS.includes(tab as SettingsTab);

/**
 * **Settings**, one tab per segment of `/settings/<tab>`. `/settings` and an
 * unknown tab land on the first.
 */
export default function SettingsMain() {
  const { t } = useTranslation();
  const { tab } = useParams();
  const current = isTab(tab) ? tab : undefined;
  usePageTitle(current === undefined ? undefined : t("nav.settingsAppearance"));

  if (current === undefined) return <Navigate to={`/settings/${TABS[0]}`} replace />;

  return (
    <>
      <ScreenHeader title={t("pages.settings")} />
      {current === "appearance" && <AppearanceTab />}
    </>
  );
}
