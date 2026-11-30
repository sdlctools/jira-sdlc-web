import { Link as RouterLink, Navigate, useParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";

import { PanelTabs } from "../../design-system/components/tabs";
import ScreenHeader from "../shared/ScreenHeader";
import AgentsTab from "./AgentsTab";
import LeadTab from "./LeadTab";
import AppearanceTab from "./AppearanceTab";
import CredentialProfilesTab from "./CredentialProfilesTab";
import PricesTab from "./PricesTab";
import ProfilesTab from "./ProfilesTab";
import QaTab from "./QaTab";
import StationsTab from "./StationsTab";
import TeamsTab from "./TeamsTab";
import { usePageTitle } from "../main/pageTitle";

/** The tabs of `/settings/<tab>`. Settings is reached from the header's icon (`views/main/Layout.tsx`), not the sidebar. */
const TABS = ["appearance", "profiles", "teams", "credentials", "prices", "agents", "lead", "stations", "qa"] as const;
type SettingsTab = (typeof TABS)[number];

/** Each tab's name: its page title and its tab's label. */
const TAB_TITLE: Record<SettingsTab, string> = {
  appearance: "nav.settingsAppearance",
  profiles: "nav.settingsProfiles",
  teams: "nav.settingsTeams",
  credentials: "nav.settingsCredentials",
  prices: "nav.settingsPrices",
  agents: "nav.settingsAgents",
  lead: "nav.settingsLead",
  stations: "nav.settingsStations",
  qa: "nav.settingsQa",
};

const isTab = (tab: string | undefined): tab is SettingsTab => TABS.includes(tab as SettingsTab);

/**
 * **Settings**, one tab per segment of `/settings/<tab>`: this device's appearance, the workspace's worker profiles
 * (JSW-20) and its teams (JSW-61), the machine's credential profiles (JSW-37, staff), its model prices (JSW-38) and
 * its agent sessions (JSW-41, staff), the lead conversation and away mode (JSW-55, staff), on a hub, the stations it reads (JSW-45), and whether this station runs QA (JSW-51). `/settings` and an unknown
 * tab land on the first.
 */
export default function SettingsMain() {
  const { t } = useTranslation();
  const { tab } = useParams();
  const current = isTab(tab) ? tab : undefined;
  usePageTitle(current === undefined ? undefined : t(TAB_TITLE[current]));

  if (current === undefined) return <Navigate to={`/settings/${TABS[0]}`} replace />;

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <ScreenHeader title={t("pages.settings")} />
      <PanelTabs
        tabs={TABS.map((id) => ({ id, label: t(TAB_TITLE[id]), link: { component: RouterLink, to: `/settings/${id}` } }))}
        value={current}
        fullWidth={false}
        ariaLabel={t("settings.tabsLabel")}
        testId="settings-tabs"
      />
      {current === "appearance" && <AppearanceTab />}
      {current === "profiles" && <ProfilesTab />}
      {current === "teams" && <TeamsTab />}
      {current === "credentials" && <CredentialProfilesTab />}
      {current === "prices" && <PricesTab />}
      {current === "agents" && <AgentsTab />}
      {current === "lead" && <LeadTab />}
      {current === "stations" && <StationsTab />}
      {current === "qa" && <QaTab />}
    </Box>
  );
}
